import hashlib

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError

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


def nummer_hash(env, nummer_e164):
    """Return the SHA-256 of database UUID and number; the number itself is never stored."""
    # sudo: Systemparameter liest nur der Server; der Salz verlässt ihn nicht
    salz = env['ir.config_parameter'].sudo().get_param('database.uuid') or ''
    return hashlib.sha256(f'{salz}{nummer_e164}'.encode()).hexdigest()


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    wb_voip_einwilligung = fields.Selection(
        EINWILLIGUNG_ARTEN, string='Consent to call', default='keine', required=True,
        tracking=True, copy=False, index=True)
    wb_voip_einwilligung_datum = fields.Datetime(string='Consent date', copy=False)
    wb_voip_einwilligung_text = fields.Text(string='Consent wording', copy=False)
    wb_voip_einwilligung_quelle = fields.Char(string='Consent source', copy=False)
    # Rohdaten der Quelle (z. B. Formularfelder); nur Manager, weil sie Personendaten enthalten können
    wb_voip_einwilligung_nachweis = fields.Text(
        string='Consent evidence', copy=False, groups='wb_voip_kampagne.group_manager')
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
        # Neue Vorgänge sofort in passende Anruflisten (scheitert nie, siehe _abgleich_neue_leads)
        self.env['wb.voip.kampagne.liste']._abgleich_neue_leads(leads)
        return leads

    def write(self, vals):
        if not self.env.su:
            serverfelder.pruefen(self.env, vals, _NUR_SERVER)
        neu = vals.get('wb_voip_einwilligung')
        ohne_datum = self.browse()
        if neu and neu != 'keine' and 'wb_voip_einwilligung_datum' not in vals:
            # Beginnt die Einwilligung erst jetzt (vorher keine oder ohne Datum), gilt der Zeitpunkt der Änderung
            ohne_datum = self.filtered(
                lambda l: l.wb_voip_einwilligung == 'keine' or not l.wb_voip_einwilligung_datum)
        ergebnis = super().write(vals)
        if ohne_datum:
            super(CrmLead, ohne_datum).write({'wb_voip_einwilligung_datum': fields.Datetime.now()})
        if _GEWONNEN_VERLOREN.intersection(vals):
            self._wb_voip_kampagne_notizen_leeren()
        return ergebnis

    def _wb_voip_kampagne_notizen_leeren(self):
        """Clear the last note of the call list entries of won or lost leads (K18, data minimization)."""
        erledigt = self.with_context(active_test=False).filtered(lambda l: l.won_status != 'pending')
        if not erledigt:
            return
        # sudo: Aufräumen des Servers; wer den Vorgang gewinnt oder verliert, darf Einträge und ihre
        # Notizen meist nicht lesen
        eintraege = self.env['wb.voip.kampagne.eintrag'].sudo().search(
            [('lead_id', 'in', erledigt.ids), ('letzte_notiz', '!=', False)])
        eintraege.write({'letzte_notiz': False})

    def unlink(self):
        # Nachweis vor dem Löschen: Der Vorgang geht, der Beleg der Einwilligung bleibt (Art. 7 Abs. 1
        # DSGVO, § 7 UWG) und enthält die Nummer nur als Hash
        nachweise = []
        for lead in self.filtered(lambda l: l.wb_voip_einwilligung != 'keine'):
            datum = lead.wb_voip_einwilligung_datum or fields.Datetime.now()
            nachweise.append({
                'company_id': (lead.company_id or self.env.company).id,
                'nummer_hash': nummer_hash(self.env, lead.wb_voip_nummer_e164) if lead.wb_voip_nummer_e164 else False,
                'art': lead.wb_voip_einwilligung,
                'datum': datum,
                'text': lead.wb_voip_einwilligung_text,
                'quelle': lead.wb_voip_einwilligung_quelle,
                'loeschen_ab': datum + relativedelta(years=NACHWEIS_JAHRE),
            })
        if nachweise:
            # sudo: Beleg entsteht beim Löschen auch für Benutzer, die den Nachweis nie lesen dürfen
            self.env['wb.voip.kampagne.einwilligung_nachweis'].sudo().create(nachweise)
        return super().unlink()
