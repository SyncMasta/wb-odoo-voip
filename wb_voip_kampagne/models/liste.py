import logging

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import SQL
from odoo.tools.safe_eval import datetime as safe_datetime
from odoo.tools.safe_eval import dateutil as safe_dateutil
from odoo.tools.safe_eval import safe_eval
from odoo.tools.safe_eval import time as safe_time

from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

from .abschluss import MAX_STUNDEN

_logger = logging.getLogger(__name__)

GRUPPE_AGENT = 'wb_voip_kampagne.group_agent'
GRUPPE_MANAGER = 'wb_voip_kampagne.group_manager'
# Vorgänge je Suche/Einfügen; hält Speicher und Sperrdauer bei großen Filtern klein
ABGLEICH_STAPEL = 1000
# Höchstzahl Vorgänge je manuellem Hinzufügen (RPC-Eingabe begrenzen)
MAX_HINZUFUEGEN = 10000
MAX_FILTER = 4000
NACHBEARBEITUNG_MAX = 600
STANDARD_FILTER = "[('user_id', '=', False)]"


def _standard_abschluesse(env):
    """Return the closing codes every new list starts with (names in the creating user's language)."""
    _ = env._
    return [
        {'sequence': 10, 'code': 'termin', 'name': _("Appointment"), 'ergebnis': 'erreicht',
         'folge': 'weiter', 'ist_abschluss': True, 'braucht_pflichtfragen': True},
        {'sequence': 20, 'code': 'interesse', 'name': _("Interested"), 'ergebnis': 'erreicht',
         'folge': 'weiter', 'braucht_pflichtfragen': True},
        {'sequence': 30, 'code': 'wiedervorlage', 'name': _("Call back"), 'ergebnis': 'erreicht',
         'folge': 'wiedervorlage'},
        {'sequence': 40, 'code': 'kein_interesse', 'name': _("Not interested"), 'ergebnis': 'erreicht',
         'folge': 'verloren'},
        {'sequence': 50, 'code': 'nicht_mehr_anrufen', 'name': _("Do not call again"),
         'ergebnis': 'erreicht', 'folge': 'sperren'},
        {'sequence': 60, 'code': 'nicht_erreicht', 'name': _("Not reached"), 'ergebnis': 'nicht_erreicht',
         'folge': 'topf'},
        {'sequence': 70, 'code': 'mailbox', 'name': _("Voicemail"), 'ergebnis': 'mailbox', 'folge': 'topf'},
        {'sequence': 80, 'code': 'besetzt', 'name': _("Busy"), 'ergebnis': 'besetzt', 'folge': 'topf'},
        {'sequence': 90, 'code': 'falsche_nummer', 'name': _("Wrong number"), 'ergebnis': 'falsche_nummer',
         'folge': 'entfernen'},
    ]


class WbVoipKampagneListe(models.Model):
    """A call list: which leads are called, by whom, when and with which closing codes."""

    _name = 'wb.voip.kampagne.liste'
    _description = 'Call list'
    _order = 'name, id'
    _check_company_auto = True

    name = fields.Char(string='Name', required=True)
    company_id = fields.Many2one(
        'res.company', string='Company', required=True, index=True, default=lambda self: self.env.company)
    active = fields.Boolean(string='Active', default=True)
    verwalter_ids = fields.Many2many(
        'res.users', 'wb_voip_kampagne_liste_verwalter_rel', 'liste_id', 'user_id', string='Managers',
        default=lambda self: self.env.user, domain=[('share', '=', False)])
    modus = fields.Selection(
        [('preview', 'Preview'), ('power', 'Power')], string='Mode', required=True, default='preview')
    nachbearbeitung_s = fields.Integer(string='Wrap-up time (s)', default=15)
    agent_ids = fields.Many2many(
        'res.users', 'wb_voip_kampagne_liste_agent_rel', 'liste_id', 'user_id', string='Agents',
        domain=[('share', '=', False)])
    team_ids = fields.Many2many(
        'crm.team', 'wb_voip_kampagne_liste_team_rel', 'liste_id', 'team_id', string='Agent teams')
    filter_domain = fields.Char(
        string='Filter', default=STANDARD_FILTER,
        help='Opportunities matching this filter are added to the list. Empty: only webhook and manual.')
    anrufzeit_mo = fields.Boolean(string='Monday', default=True)
    anrufzeit_di = fields.Boolean(string='Tuesday', default=True)
    anrufzeit_mi = fields.Boolean(string='Wednesday', default=True)
    anrufzeit_do = fields.Boolean(string='Thursday', default=True)
    anrufzeit_fr = fields.Boolean(string='Friday', default=True)
    anrufzeit_sa = fields.Boolean(string='Saturday', default=False)
    anrufzeit_so = fields.Boolean(string='Sunday', default=False)
    anrufzeit_von = fields.Float(string='Call from', default=9.0)
    anrufzeit_bis = fields.Float(string='Call until', default=20.0)
    versuche_max = fields.Integer(string='Max. attempts', default=5)
    sperrfrist_h = fields.Float(string='Waiting time (h)', default=72.0)
    einwilligung_arten = fields.Many2many(
        'wb.voip.kampagne.einwilligungsart', 'wb_voip_kampagne_liste_einwilligung_rel', 'liste_id', 'art_id',
        string='Accepted consent', default=lambda self: self._standard_einwilligung(),
        # Ohne Einwilligung wird nie gewählt (§ 7 UWG); die Art „keine“ ist hier nicht wählbar
        domain="[('code', '!=', 'keine')]")
    skript_id = fields.Many2one('wb.voip.skript', string='Call script', check_company=True, ondelete='set null')
    erschoepft_stage_id = fields.Many2one('crm.stage', string='Stage when exhausted', ondelete='set null')
    erschoepft_tag_ids = fields.Many2many(
        'crm.tag', 'wb_voip_kampagne_liste_tag_rel', 'liste_id', 'tag_id', string='Tags when exhausted')
    abschluss_ids = fields.One2many('wb.voip.kampagne.abschluss', 'liste_id', string='Closing codes')
    sperrfrist_ergebnis_ids = fields.One2many(
        'wb.voip.kampagne.sperrfrist_ergebnis', 'liste_id', string='Waiting time per result')
    eintrag_ids = fields.One2many('wb.voip.kampagne.eintrag', 'liste_id', string='Entries')

    @api.model
    def _standard_einwilligung(self):
        return self.env.ref('wb_voip_kampagne.einwilligungsart_ausdruecklich', raise_if_not_found=False)

    @api.model_create_multi
    def create(self, vals_list):
        listen = super().create(vals_list)
        listen._filter_als_bearbeiter_pruefen()
        # Standards nur, wenn die Anlage keine eigenen mitbringt
        abschluesse, regeln = [], []
        for liste, vals in zip(listen, vals_list):
            if 'abschluss_ids' not in vals:
                abschluesse += [dict(werte, liste_id=liste.id) for werte in _standard_abschluesse(self.env)]
            if 'sperrfrist_ergebnis_ids' not in vals:
                regeln.append({'liste_id': liste.id, 'ergebnis': 'besetzt', 'stunden': 0.5})
        self.env['wb.voip.kampagne.abschluss'].create(abschluesse)
        self.env['wb.voip.kampagne.sperrfrist_ergebnis'].create(regeln)
        return listen

    @api.constrains('nachbearbeitung_s', 'anrufzeit_von', 'anrufzeit_bis', 'versuche_max', 'sperrfrist_h')
    def _check_grenzen(self):
        for liste in self:
            if not 0 <= liste.nachbearbeitung_s <= NACHBEARBEITUNG_MAX:
                raise ValidationError(self.env._("The wrap-up time must be between 0 and 600 seconds."))
            if not 0 <= liste.anrufzeit_von < liste.anrufzeit_bis <= 24:
                raise ValidationError(self.env._("The call time must start before it ends (0 to 24 h)."))
            if liste.versuche_max < 1:
                raise ValidationError(self.env._("At least one attempt is required."))
            if not 0 <= liste.sperrfrist_h <= MAX_STUNDEN:
                raise ValidationError(self.env._("The waiting time must be between 0 and 8760 hours."))

    def write(self, vals):
        # Einträge tragen die Firma der Liste; nach einem Wechsel stünden Vorgänge der alten Firma
        # in der Liste der neuen
        if 'company_id' in vals:
            gewechselt = self.filtered(lambda l: l.company_id.id != vals['company_id'])
            # sudo: reine Existenzprüfung, unabhängig von Leserechten auf Einträge
            if gewechselt and self.env['wb.voip.kampagne.eintrag'].sudo().search_count(
                    [('liste_id', 'in', gewechselt.ids)], limit=1):
                raise UserError(self.env._("The company of a call list with entries cannot be changed."))
        ergebnis = super().write(vals)
        if 'filter_domain' in vals:
            self._filter_als_bearbeiter_pruefen()
        return ergebnis

    @api.constrains('einwilligung_arten')
    def _check_einwilligung_arten(self):
        for liste in self:
            if 'keine' in liste.einwilligung_arten.mapped('code'):
                raise ValidationError(self.env._("A call list cannot accept leads without consent."))

    @api.constrains('filter_domain')
    def _check_filter_domain(self):
        # Syntax und Feldnamen; Constraints laufen in Odoo 19 immer als sudo, die Rechte des
        # Bearbeiters prüft _filter_als_bearbeiter_pruefen aus create/write
        for liste in self:
            liste._filter_domain()

    def _filter_als_bearbeiter_pruefen(self):
        """Run the filter once with the editor's rights; raise ``ValidationError`` on missing access.

        Field groups and record rules of the editor apply (also along relations such as
        ``partner_id.…`` into other models and companies) before the sync runs the filter as sudo.
        Skipped for the server (``env.su``: cron, data files). Remaining gap: a condition that matched
        only permitted records when saved may match more later in the sudo sync (e.g. contacts of
        other companies); those leads then enter the list, the manager only learns that they match.
        """
        if self.env.su:
            return
        for liste in self:
            domain = liste._filter_domain()
            if domain is None:
                continue
            try:
                self.env['crm.lead'].search_count(domain, limit=1)
            except AccessError as fehler:
                raise ValidationError(self.env._("Invalid filter: %s", fehler)) from fehler

    # ------------------------------------------------------------------ Filter

    def _filter_eval_kontext(self):
        """Names the Odoo domain editor may write into a filter (dates relative to today)."""
        return {
            'datetime': safe_datetime,
            'dateutil': safe_dateutil,
            'time': safe_time,
            'relativedelta': safe_dateutil.relativedelta.relativedelta,
            'context_today': lambda: fields.Date.context_today(self),
        }

    def _filter_domain(self):
        """Return the list filter as a validated ``Domain`` on ``crm.lead`` (``None`` without filter).

        Parsed with ``safe_eval`` (Odoo sandbox, like record rules), never with ``eval``; raises
        ``ValidationError`` for syntax errors, non-domains and fields that ``crm.lead`` does not have.
        """
        self.ensure_one()
        text = (self.filter_domain or '').strip()
        if not text:
            return None
        if len(text) > MAX_FILTER:
            raise ValidationError(self.env._("The filter is too long."))
        try:
            wert = safe_eval(text, self._filter_eval_kontext())
            if not isinstance(wert, (list, tuple)):
                raise ValueError(self.env._("A filter must be a list of conditions."))
            domain = Domain(wert)
            # sudo: nur Prüfung der Feldnamen, unabhängig von Feldgruppen des Bearbeiters
            domain.validate(self.env['crm.lead'].sudo())
        except Exception as fehler:  # noqa: BLE001 - jede Fehlerart heißt hier „ungültiger Filter“
            raise ValidationError(self.env._("Invalid filter: %s", fehler)) from fehler
        return domain

    # ------------------------------------------------------------------ Agenten

    def _agenten(self):
        """Return the agents of the list: users set directly plus members of its teams (only agents)."""
        self.ensure_one()
        benutzer = (self.agent_ids | self.team_ids.member_ids).filtered('active')
        return benutzer.filtered(lambda u: u.has_group(GRUPPE_AGENT))

    def _verkaeufer_fuer(self, agent):
        """Return ``(seller, hint)`` for a lead ``agent`` moves on to the next stage.

        Preliminary rule: the agent himself, no hint (assignment groups replace it).
        """
        self.ensure_one()
        return agent, False

    def _einwilligung_codes(self):
        """Return the consent codes (``crm.lead.wb_voip_einwilligung``) this list accepts."""
        self.ensure_one()
        return set(self.einwilligung_arten.mapped('code'))

    # ------------------------------------------------------------------ Abgleich

    def _eintraege_einfuegen(self, lead_ids, herkunft):
        """Insert entries for ``lead_ids`` in one statement and return how many are new.

        ``ON CONFLICT`` instead of ORM ``create``: cron, create hook and manual adding may meet on
        the same (list, lead); a unique violation would abort the caller's transaction (also the
        creation of the lead) and log the failed statement. Manual adding reopens removed entries;
        the filter sync never does. Stored computed fields of the entry are filled here, too: keep
        this statement in step when adding new ones.
        """
        self.ensure_one()
        if not lead_ids:
            return 0
        Eintrag = self.env['wb.voip.kampagne.eintrag']
        self.env['crm.lead'].flush_model(['wb_voip_nummer_e164'])
        Eintrag.flush_model()
        bei_konflikt = SQL("DO NOTHING")
        if herkunft == 'manuell':
            bei_konflikt = SQL(
                "DO UPDATE SET zustand = 'offen', herkunft = EXCLUDED.herkunft, "
                "write_uid = EXCLUDED.write_uid, write_date = EXCLUDED.write_date "
                "WHERE %s.zustand = 'entfernt'", SQL.identifier(Eintrag._table))
        self.env.cr.execute(SQL(
            """
            INSERT INTO %(tabelle)s (liste_id, lead_id, company_id, nummer_e164, zustand, versuche, herkunft,
                                     erstellt_am, create_uid, create_date, write_uid, write_date)
            SELECT %(liste)s, lead.id, %(firma)s, lead.wb_voip_nummer_e164, 'offen', 0, %(herkunft)s,
                   NOW() AT TIME ZONE 'UTC', %(uid)s, NOW() AT TIME ZONE 'UTC', %(uid)s, NOW() AT TIME ZONE 'UTC'
              FROM crm_lead lead
             WHERE lead.id IN %(ids)s
            ON CONFLICT (liste_id, lead_id) %(bei_konflikt)s
            RETURNING id
            """,
            tabelle=SQL.identifier(Eintrag._table), liste=self.id, firma=self.company_id.id, herkunft=herkunft,
            uid=self.env.uid, ids=tuple(lead_ids), bei_konflikt=bei_konflikt))
        neu = Eintrag.browse(row[0] for row in self.env.cr.fetchall())
        Eintrag.invalidate_model()
        if neu:
            # Felder, die von Einträgen abhängen (z. B. Zähler an der Liste), neu berechnen lassen
            neu.modified(['liste_id', 'lead_id', 'zustand'], create=True)
        return len(neu)

    def _abgleich(self, lead_ids=None):
        """Add entries for the leads matching the list filter; return the number of new entries.

        Only active, open (neither won nor lost) leads of the list's company or without company.
        Removes nothing. Runs without a license check: no lead may get lost when the license ends.
        ``lead_ids`` limits the sync to these leads (create hook).
        """
        neu = 0
        Lead = self.env['crm.lead'].sudo().with_context(active_test=False)
        tabelle = SQL.identifier(self.env['wb.voip.kampagne.eintrag']._table)
        # sudo: Server-Abgleich für Cron und Anlage-Hook; je Liste nur Vorgänge ihrer Firma (unten)
        for liste in self.sudo():
            if not liste.active:
                continue
            filter_domain = liste._filter_domain()
            if filter_domain is None:
                continue
            domain = Domain.AND([
                filter_domain,
                Domain('company_id', 'in', [liste.company_id.id, False]),
                Domain('active', '=', True),
                Domain('won_status', '=', 'pending'),
                Domain('id', 'not any!', SQL("SELECT lead_id FROM %s WHERE liste_id = %s", tabelle, liste.id)),
            ])
            if lead_ids is not None:
                domain &= Domain('id', 'in', list(lead_ids))
            letzte_id = 0
            while True:
                stapel = Lead.search(domain & Domain('id', '>', letzte_id), order='id', limit=ABGLEICH_STAPEL)
                if not stapel:
                    break
                neu += liste._eintraege_einfuegen(stapel.ids, 'filter')
                letzte_id = stapel.ids[-1]
        return neu

    @api.model
    def _abgleich_neue_leads(self, leads):
        """Add freshly created leads to the matching lists; never raises.

        Called from ``crm.lead.create``: a broken list must not stop the creation of a lead (website,
        webhook, sales). Failures are logged without personal data and repaired by the next cron run.
        """
        if not leads:
            return
        # sudo: Der Anlegende darf Listen meist nicht lesen; nur Listen der Firmen der neuen Vorgänge,
        # Vorgänge ohne Firma passen zu jeder Liste (Firmenprüfung je Liste in _abgleich)
        domain = Domain('filter_domain', '!=', False)
        if all(lead.company_id for lead in leads.sudo()):
            domain &= Domain('company_id', 'in', leads.sudo().company_id.ids)
        for liste in self.sudo().search(domain):
            try:
                with self.env.cr.savepoint():
                    liste._abgleich(lead_ids=leads.ids)
            except Exception as fehler:  # noqa: BLE001 - Anlage des Vorgangs geht immer vor
                _logger.warning("Abgleich Liste %s für %s neue Vorgänge fehlgeschlagen (%s)",
                                liste.id, len(leads), type(fehler).__name__)

    @api.model
    def _cron_abgleich(self):
        """Sync all active lists with a filter; commits per list when running as cron."""
        im_cron = bool(self.env.context.get('ir_cron_progress_id'))
        # sudo: Cron des Servers über alle Firmen; _abgleich begrenzt jede Liste auf ihre Firma
        listen = self.sudo().search([('filter_domain', '!=', False)])
        for nummer, liste in enumerate(listen, start=1):
            try:
                with self.env.cr.savepoint():
                    neu = liste._abgleich()
                if neu:
                    _logger.info("Abgleich Liste %s: %s neue Einträge", liste.id, neu)
            except Exception as fehler:  # noqa: BLE001 - eine kaputte Liste hält die anderen nicht auf
                _logger.warning("Abgleich Liste %s fehlgeschlagen (%s)", liste.id, type(fehler).__name__)
            if im_cron and self.env['ir.cron']._commit_progress(1, remaining=len(listen) - nummer) <= 0:
                break

    # ------------------------------------------------------------------ Aktionen (Manager)

    def _nur_manager(self):
        if not self.env.user.has_group(GRUPPE_MANAGER):
            raise AccessError(self.env._("For call list managers only."))
        self.check_access('write')

    @nur_voip_benutzer
    def action_hinzufuegen(self, lead_ids):
        """Add leads to the list by hand (also removed ones); return the number of added entries."""
        self.ensure_one()
        self._nur_manager()
        if (not isinstance(lead_ids, (list, tuple)) or len(lead_ids) > MAX_HINZUFUEGEN
                or not all(isinstance(i, int) and not isinstance(i, bool) for i in lead_ids)):
            raise UserError(self.env._("Invalid opportunities."))
        leads = self.env['crm.lead'].browse(lead_ids).exists()
        leads.check_access('read')
        if leads.filtered(lambda l: l.company_id and l.company_id != self.company_id):
            raise UserError(self.env._("Only opportunities of the list's company can be added."))
        return self._eintraege_einfuegen(leads.ids, 'manuell')

    @nur_voip_benutzer
    def action_abgleich_starten(self):
        """Run the filter sync now (button on the list)."""
        self._nur_manager()
        neu = self._abgleich()
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'type': 'success', 'message': self.env._("%s new entries.", neu)},
        }
