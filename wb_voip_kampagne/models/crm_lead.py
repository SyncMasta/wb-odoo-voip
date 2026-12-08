import hashlib
import hmac

from dateutil.relativedelta import relativedelta
from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import plaintext2html

from odoo.addons.wb_voip.tools import serverfelder
from odoo.addons.wb_voip.tools.nummer import e164

EINWILLIGUNG_ARTEN = [
    ('ausdruecklich', 'Explicit consent'),
    ('bestandskunde', 'Existing customer'),
    ('b2b_mutmasslich', 'Presumed B2B interest'),
    ('keine', 'None'),
]
# Arten, die nur für Unternehmen gelten (Firmenregel)
FIRMEN_ARTEN = ('bestandskunde', 'b2b_mutmasslich')
# Nur der Server setzt diese Felder (sudo); Clients schicken beliebige Werte per RPC
_NUR_SERVER = ('wb_voip_erstkontakt_id',)
MAX_TEXT = 2000
MAX_NACHWEIS = 4000
# Aufbewahrung des Nachweises nach dem Löschen des Vorgangs
NACHWEIS_JAHRE = 5
# Felder, mit denen ein Vorgang gewonnen oder verloren wird (won_status ist berechnet)
_GEWONNEN_VERLOREN = frozenset({'active', 'stage_id', 'probability'})


# Einwilligungsfelder, deren Überschreiben vorher einen Nachweis sichert (K52)
EINWILLIGUNG_FELDER = frozenset({
    'wb_voip_einwilligung', 'wb_voip_einwilligung_datum', 'wb_voip_einwilligung_text',
    'wb_voip_einwilligung_quelle'})


def nummer_hash(env, nummer_e164):
    """Return HMAC-SHA256 of the number keyed with ``database.secret``; the number itself is never stored.

    A keyed hash instead of a salted one: phone numbers are few enough to be guessed from a plain
    hash by trying them all; without the secret of this database that is not possible.
    """
    # sudo: Systemparameter liest nur der Server; der Schlüssel verlässt ihn nie
    schluessel = env['ir.config_parameter'].sudo().get_param('database.secret') or ''
    return hmac.new(schluessel.encode(), (nummer_e164 or '').encode(), hashlib.sha256).hexdigest()


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    wb_voip_einwilligung = fields.Selection(
        EINWILLIGUNG_ARTEN, string='Consent to call', default='keine', required=True,
        tracking=True, copy=False, index=True)
    # Verlauf im Chatter (K52): wer Art, Datum, Wortlaut oder Quelle wann geändert hat
    wb_voip_einwilligung_datum = fields.Datetime(string='Consent date', copy=False, tracking=True)
    wb_voip_einwilligung_text = fields.Text(string='Consent wording', copy=False, tracking=True)
    wb_voip_einwilligung_quelle = fields.Char(string='Consent source', copy=False, tracking=True)
    # Rohdaten der Quelle (z. B. Formularfelder); nur Manager, weil sie Personendaten enthalten können
    wb_voip_einwilligung_nachweis = fields.Text(
        string='Consent evidence', copy=False, groups='wb_voip_kampagne.group_manager')
    # Notiz und nicht zugeordnete Felder eines Webhook-Eingangs (K53): können besondere Kategorien
    # enthalten und Vorgänge ohne Verkäufer sehen alle Agenten (K3); deshalb nur Verwalter, der
    # Inhaber der Sperre über die Karte. Bei der Übergabe an den Verkäufer in die Beschreibung
    wb_voip_kampagne_eingang_text = fields.Text(
        string='Webhook details', copy=False, groups='wb_voip_kampagne.group_manager')
    wb_voip_nummer_e164 = fields.Char(
        string='Phone number (E.164)', compute='_compute_wb_voip_nummer_e164', store=True, index=True)
    wb_voip_erstkontakt_id = fields.Many2one(
        'res.users', string='First contact by', readonly=True, copy=False, ondelete='set null')
    # Grundlage der Datensatzregel für Agenten (Sperre oder Zuständigkeit am Eintrag) und der
    # Art.-9-Leser; nur für Agenten, weil Einträge nur sie und Verwalter lesen
    wb_voip_kampagne_eintrag_ids = fields.One2many(
        'wb.voip.kampagne.eintrag', 'lead_id', string='Call list entries',
        groups='wb_voip_kampagne.group_agent')

    @api.depends('phone', 'country_id', 'partner_id.country_id', 'company_id.country_id')
    def _compute_wb_voip_nummer_e164(self):
        standard = self.env['res.partner']._wb_voip_standard_land()
        for lead in self:
            land = (lead.country_id.code or lead.partner_id.country_id.code
                    or lead.sudo().company_id.country_id.code or standard)
            lead.wb_voip_nummer_e164 = e164(lead.phone, land) or False

    @api.constrains('wb_voip_einwilligung', 'partner_id', 'partner_name')
    def _check_einwilligung_firma(self):
        for lead in self:
            if lead.wb_voip_einwilligung in FIRMEN_ARTEN and not lead._wb_voip_firmenregel():
                raise ValidationError(self.env._(
                    "This consent type is only valid for companies. Set a company contact or a "
                    "company name."))

    @api.constrains('wb_voip_einwilligung_text', 'wb_voip_einwilligung_nachweis')
    def _check_einwilligung_laenge(self):
        for lead in self:
            if len(lead.wb_voip_einwilligung_text or '') > MAX_TEXT:
                raise ValidationError(self.env._("The consent wording is too long."))
            # sudo: Länge prüft der Server auch für Benutzer ohne Leserecht auf das Feld
            if len(lead.sudo().wb_voip_einwilligung_nachweis or '') > MAX_NACHWEIS:
                raise ValidationError(self.env._("The consent evidence is too long."))

    def _wb_voip_firmenregel(self):
        """Return whether the lead belongs to a company (contact or company name)."""
        self.ensure_one()
        partner = self.partner_id
        if partner:
            return bool(partner.is_company or partner.parent_id.is_company)
        return bool(self.partner_name)

    def _wb_voip_einwilligung_ok(self, erlaubte):
        """Return whether the consent type is among ``erlaubte`` and the company rule is met."""
        self.ensure_one()
        art = self.wb_voip_einwilligung
        if art not in erlaubte:
            return False
        return art not in FIRMEN_ARTEN or self._wb_voip_firmenregel()

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                serverfelder.pruefen(self.env, vals, _NUR_SERVER)
            self = self.with_context(serverfelder.kontext_ohne_defaults(self.env, _NUR_SERVER))
        for vals in vals_list:
            if vals.get('wb_voip_einwilligung', 'keine') != 'keine':
                vals.setdefault('wb_voip_einwilligung_datum', fields.Datetime.now())
        leads = super().create(vals_list)
        leads.filtered('user_id')._wb_voip_kampagne_eingang_uebergeben()
        # Neue Vorgänge sofort in passende Anruflisten (scheitert nie, siehe _abgleich_neue_leads)
        self.env['wb.voip.kampagne.liste']._abgleich_neue_leads(leads)
        return leads

    def write(self, vals):
        if not self.env.su:
            serverfelder.pruefen(self.env, vals, _NUR_SERVER)
        if EINWILLIGUNG_FELDER.intersection(vals):
            # Vor dem Überschreiben einer Einwilligung ihren Stand sichern (K52, § 7a UWG): auch eine
            # ersetzte Einwilligung bleibt belegbar, von Hand wie per Webhook (K35)
            self.filtered(lambda l: l._wb_voip_einwilligung_ersetzt(vals))._wb_voip_einwilligung_sichern('ersetzt')
        neu = vals.get('wb_voip_einwilligung')
        neues_datum = self.browse()
        if neu and 'wb_voip_einwilligung_datum' not in vals:
            # Neue Art ohne Datum: das Datum der alten Art gilt nicht weiter. Eine Einwilligung gilt ab
            # jetzt (auch wenn sie bisher ohne Datum war), „keine“ hat kein Datum
            neues_datum = self.filtered(
                lambda l: l.wb_voip_einwilligung != neu or (neu != 'keine' and not l.wb_voip_einwilligung_datum))
        ergebnis = super().write(vals)
        if vals.get('user_id'):
            self._wb_voip_kampagne_eingang_uebergeben()
        if neues_datum:
            super(CrmLead, neues_datum).write(
                {'wb_voip_einwilligung_datum': fields.Datetime.now() if neu != 'keine' else False})
        if _GEWONNEN_VERLOREN.intersection(vals):
            self._wb_voip_kampagne_notizen_leeren()
        return ergebnis

    def _wb_voip_kampagne_eingang_uebergeben(self):
        """Move the webhook details of leads with a seller into the description and clear the field (K57).

        The call list hands them over in ``_weiter``; a seller set by hand, by import or on creation gets
        them the same way, so they never stay hidden in the manager-only field.
        """
        # sudo: das Feld lesen und leeren dürfen nur Verwalter; wer den Verkäufer setzt, durfte den
        # Vorgang schreiben, und die Beschreibung sieht danach nur, wer den Vorgang lesen darf
        for lead in self.sudo().filtered(lambda l: l.user_id and l.wb_voip_kampagne_eingang_text):
            lead.write({
                # escapet, nie interpretiert (wie bei der Übergabe in _weiter)
                'description': Markup(lead.description or '') + plaintext2html(lead.wb_voip_kampagne_eingang_text),
                'wb_voip_kampagne_eingang_text': False,
            })

    def _wb_voip_kampagne_notizen_leeren(self):
        """Clear last note and script suggestions of the entries of won or lost leads (K18, data minimization)."""
        erledigt = self.with_context(active_test=False).filtered(lambda l: l.won_status != 'pending')
        if not erledigt:
            return
        # sudo: Aufräumen des Servers; wer den Vorgang gewinnt oder verliert, darf Einträge und ihre
        # Notizen meist nicht lesen
        eintraege = self.env['wb.voip.kampagne.eintrag'].sudo().search([('lead_id', 'in', erledigt.ids)])
        eintraege.filtered(lambda e: e.letzte_notiz or e.vorbelegung).write(
            {'letzte_notiz': False, 'vorbelegung': False})

    def _wb_voip_einwilligung_ersetzt(self, vals):
        """Return whether ``vals`` change type, date, wording or source of an existing consent."""
        self.ensure_one()
        if self.wb_voip_einwilligung == 'keine':
            return False
        for name in EINWILLIGUNG_FELDER.intersection(vals):
            feld = self._fields[name]
            neu = feld.convert_to_record(feld.convert_to_cache(vals[name], self), self)
            if (neu or False) != (self[name] or False):
                return True
        return False

    def _wb_voip_letzte_verwendung(self):
        """Return the last use of the consent: the latest attempt in a call list, or ``False``.

        The attempt of the entry (``letzter_versuch``) and not the call log: every booking sets it,
        also without a call log, and it is one stored field per entry instead of a search over logs.
        """
        self.ensure_one()
        # sudo: Einträge liest der Server; Ergebnis ist nur ein Zeitpunkt
        versuche = self.env['wb.voip.kampagne.eintrag'].sudo().search(
            [('lead_id', '=', self.id), ('letzter_versuch', '!=', False)], order='letzter_versuch desc', limit=1)
        return versuche.letzter_versuch

    def _wb_voip_einwilligung_sichern(self, anlass):
        """Store the current consent of each lead (other than ``keine``) as evidence record.

        Number only as keyed hash; kept 5 years after the consent or its last use, whichever is
        later (§ 7a UWG). ``anlass``: ``geloescht`` (lead deleted) or ``ersetzt`` (consent overwritten).
        """
        nachweise = []
        for lead in self.filtered(lambda l: l.wb_voip_einwilligung != 'keine'):
            datum = lead.wb_voip_einwilligung_datum or fields.Datetime.now()
            verwendet = lead._wb_voip_letzte_verwendung()
            nachweise.append({
                'company_id': (lead.company_id or self.env.company).id,
                'nummer_hash': nummer_hash(self.env, lead.wb_voip_nummer_e164) if lead.wb_voip_nummer_e164 else False,
                'art': lead.wb_voip_einwilligung,
                'datum': datum,
                'text': lead.wb_voip_einwilligung_text,
                'quelle': lead.wb_voip_einwilligung_quelle,
                'anlass': anlass,
                'loeschen_ab': max(datum, verwendet or datum) + relativedelta(years=NACHWEIS_JAHRE),
            })
        if nachweise:
            # sudo: Beleg entsteht auch für Benutzer, die den Nachweis nie lesen dürfen (Agent, Webhook)
            self.env['wb.voip.kampagne.einwilligung_nachweis'].sudo().create(nachweise)

    def unlink(self):
        # Nachweis vor dem Löschen: Der Vorgang geht, der Beleg der Einwilligung bleibt (Art. 7 Abs. 1
        # DSGVO, § 7a UWG) und enthält die Nummer nur als Hash
        self._wb_voip_einwilligung_sichern('geloescht')
        return super().unlink()
