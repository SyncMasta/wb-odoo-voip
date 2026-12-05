import json
from urllib.parse import urlsplit

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.tools import SQL

from ..tools.schutz import geaenderte_felder
from . import MAX_DAUER_MIN_STANDARD, TON_FRIST_H_MAX, TON_FRIST_H_STANDARD
from .res_partner import GRUPPE_MANAGER

PRAEFIX = 'wb_voip_transkript_'
AUFBEWAHRUNG_PARAMETER = 'wb_voip.aufbewahrung_monate'

# Einstellungen, die der Transkript-Manager an seiner Firma ändern darf (sonst nichts an res.company)
EINSTELLUNG_FELDER = frozenset(PRAEFIX + name for name in (
    'avv_bestaetigt', 'dsfa_bestaetigt', 'betriebsrat', 'datenschutz_url', 'ansage_text',
    'ansage_audio', 'aufbewahrung_monate', 'ton_frist_h', 'aufgaben_automatisch', 'woerterbuch',
    'besondere_kategorien', 'anbieter_id', 'zusammenfasser_id', 'max_dauer_min',
))
# Nachweis der Häkchen und Fassung der Ansage: setzt nur der Server
NACHWEIS_FELDER = frozenset(PRAEFIX + name for name in (
    'avv_am', 'avv_user_id', 'dsfa_am', 'dsfa_user_id', 'betriebsrat_am', 'betriebsrat_user_id',
    'ansage_fassung',
))

# Standard-Ansage, Fassung 1. Neutral gehalten: der Betreiber passt sie mit seinem
# Datenschutzbeauftragten an; Platzhalter ersetzt der Einwilligungsdialog (spätere Aufgabe).
ANSAGE_STANDARD = {
    'en_US': (
        '<p>Please note: {company} would like to record this call. The recording is used for an '
        'AI-assisted transcription and summary of our conversation. The audio is deleted shortly '
        'after processing; the transcript is kept in line with our retention periods. Your consent '
        'is voluntary and you can withdraw it at any time, also during the call. You can find more '
        'information in our privacy notice: {privacy_url}</p><p>Do you agree to the recording?</p>'
    ),
    'de_DE': (
        '<p>Bitte beachten Sie: {company} möchte dieses Gespräch aufzeichnen. Die Aufnahme dient der '
        'KI-gestützten Transkription und Zusammenfassung unseres Gesprächs. Der Ton wird kurz nach '
        'der Verarbeitung gelöscht, das Transkript wird im Rahmen unserer Aufbewahrungsfristen '
        'gespeichert. Ihre Einwilligung ist freiwillig und jederzeit widerrufbar, auch während des '
        'Gesprächs. Mehr dazu in unseren Datenschutzhinweisen: {privacy_url}</p>'
        '<p>Sind Sie mit der Aufnahme einverstanden?</p>'
    ),
}

# Häkchen (nicht gespeichert) → Felder mit Datum und Benutzer
HAKEN = {
    PRAEFIX + 'avv_bestaetigt': (PRAEFIX + 'avv_am', PRAEFIX + 'avv_user_id'),
    PRAEFIX + 'dsfa_bestaetigt': (PRAEFIX + 'dsfa_am', PRAEFIX + 'dsfa_user_id'),
}


def _aufbewahrung_standard(env):
    """Return the retention default (months) from the WB VoIP setting, 12 if unset or invalid."""
    # sudo: Systemparameter lesen nur Administratoren; gelesen wird ein unkritischer Zahlenwert
    wert = env['ir.config_parameter'].sudo().get_param(AUFBEWAHRUNG_PARAMETER, '12')
    try:
        return max(int(wert), 0)
    except (TypeError, ValueError):
        return 12


class ResCompany(models.Model):
    _inherit = 'res.company'

    # --- Pflichtangaben (Spec 6.4): je Häkchen Datum und Benutzer ---
    wb_voip_transkript_avv_bestaetigt = fields.Boolean(
        string='Data processing agreement concluded', compute='_compute_wb_voip_transkript_haken',
        inverse='_inverse_wb_voip_transkript_haken', groups=GRUPPE_MANAGER,
        help='A data processing agreement (Art. 28 GDPR) with the transcription provider exists.')
    wb_voip_transkript_avv_am = fields.Date(
        string='Data processing agreement confirmed on', readonly=True, copy=False, groups=GRUPPE_MANAGER)
    wb_voip_transkript_avv_user_id = fields.Many2one(
        'res.users', string='Data processing agreement confirmed by', readonly=True, copy=False,
        ondelete='set null', groups=GRUPPE_MANAGER)
    wb_voip_transkript_dsfa_bestaetigt = fields.Boolean(
        string='Data protection impact assessment done', compute='_compute_wb_voip_transkript_haken',
        inverse='_inverse_wb_voip_transkript_haken', groups=GRUPPE_MANAGER,
        help='A data protection impact assessment (Art. 35 GDPR) for call recording has been carried out.')
    wb_voip_transkript_dsfa_am = fields.Date(
        string='Impact assessment confirmed on', readonly=True, copy=False, groups=GRUPPE_MANAGER)
    wb_voip_transkript_dsfa_user_id = fields.Many2one(
        'res.users', string='Impact assessment confirmed by', readonly=True, copy=False,
        ondelete='set null', groups=GRUPPE_MANAGER)
    wb_voip_transkript_betriebsrat = fields.Selection(
        [('vereinbarung', 'Works agreement concluded'), ('keiner', 'No works council')],
        string='Works council', copy=False, groups=GRUPPE_MANAGER)
    wb_voip_transkript_betriebsrat_am = fields.Date(
        string='Works council confirmed on', readonly=True, copy=False, groups=GRUPPE_MANAGER)
    wb_voip_transkript_betriebsrat_user_id = fields.Many2one(
        'res.users', string='Works council confirmed by', readonly=True, copy=False,
        ondelete='set null', groups=GRUPPE_MANAGER)
    wb_voip_transkript_datenschutz_url = fields.Char(
        string='Privacy notice URL', groups=GRUPPE_MANAGER,
        help='https address of the privacy notice that the announcement refers to.')

    # --- Ansage ---
    wb_voip_transkript_ansage_text = fields.Html(
        string='Announcement text', translate=True, groups=GRUPPE_MANAGER,
        help='Read out or played before recording. Placeholders: {company}, {privacy_url}. '
             'Every change raises the version stored with each consent record.')
    wb_voip_transkript_ansage_fassung = fields.Integer(
        string='Announcement version', readonly=True, default=0, copy=False, groups=GRUPPE_MANAGER)
    wb_voip_transkript_ansage_audio = fields.Binary(
        string='Announcement audio', attachment=True, groups=GRUPPE_MANAGER,
        help='Optional recording of the announcement, played into the call before recording.')

    # --- Betrieb ---
    wb_voip_transkript_aufbewahrung_monate = fields.Integer(
        string='Retain transcripts (months)', groups=GRUPPE_MANAGER,
        default=lambda self: _aufbewahrung_standard(self.env),
        help='0 = never delete. Default: retention period of the WB VoIP call data.')
    wb_voip_transkript_ton_frist_h = fields.Integer(
        string='Delete audio after (hours)', default=TON_FRIST_H_STANDARD, groups=GRUPPE_MANAGER,
        help='The audio is deleted after the result, at the latest after this time, also on errors. '
             'At most 72 hours.')
    wb_voip_transkript_max_dauer_min = fields.Integer(
        string='Maximum recording length (minutes)', default=MAX_DAUER_MIN_STANDARD,
        groups=GRUPPE_MANAGER)
    wb_voip_transkript_aufgaben_automatisch = fields.Boolean(
        string='Create tasks automatically', default=False, groups=GRUPPE_MANAGER,
        help='Off: tasks found in the call are only suggested and the user picks them.')
    wb_voip_transkript_woerterbuch = fields.Text(
        string='Vocabulary', groups=GRUPPE_MANAGER,
        help='Technical terms and names, one per line, passed to providers that support it.')
    wb_voip_transkript_besondere_kategorien = fields.Boolean(
        string='Calls may contain special categories of data', groups=GRUPPE_MANAGER,
        help='E.g. health data (Art. 9 GDPR): the announcement then asks for explicit consent.')
    wb_voip_transkript_anbieter_id = fields.Many2one(
        'wb.voip.transkript.anbieter', string='Default transcription provider', groups=GRUPPE_MANAGER,
        ondelete='set null', domain="[('art', '=', 'transkription'), ('company_id', '=', id)]")
    wb_voip_transkript_zusammenfasser_id = fields.Many2one(
        'wb.voip.transkript.anbieter', string='Default summary provider', groups=GRUPPE_MANAGER,
        ondelete='set null', domain="[('art', '=', 'zusammenfassung'), ('company_id', '=', id)]")

    @api.depends('wb_voip_transkript_avv_am', 'wb_voip_transkript_dsfa_am')
    def _compute_wb_voip_transkript_haken(self):
        for firma in self:
            for haken, (datum, _benutzer) in HAKEN.items():
                firma[haken] = bool(firma[datum])

    def _inverse_wb_voip_transkript_haken(self):
        heute = fields.Date.context_today(self)
        for firma in self:
            werte = {}
            for haken, (datum, benutzer) in HAKEN.items():
                # Erneutes Setzen (Einstellungen speichern alles mit) behält Datum und Benutzer
                if firma[haken] and not firma[datum]:
                    werte.update({datum: heute, benutzer: self.env.user.id})
                elif not firma[haken] and firma[datum]:
                    werte.update({datum: False, benutzer: False})
            if werte:
                # sudo: Nachweisfelder sind serverseitig gesperrt; Feldgruppe (Transkript-Manager)
                # und Firma hat write() vor dem Inverse geprüft
                firma.sudo().write(werte)

    @api.constrains('wb_voip_transkript_ton_frist_h', 'wb_voip_transkript_max_dauer_min',
                    'wb_voip_transkript_aufbewahrung_monate')
    def _check_wb_voip_transkript_grenzen(self):
        for firma in self:
            if not 1 <= firma.wb_voip_transkript_ton_frist_h <= TON_FRIST_H_MAX:
                raise ValidationError(self.env._(
                    "The audio must be deleted after 1 to %s hours.", TON_FRIST_H_MAX))
            if firma.wb_voip_transkript_max_dauer_min < 1:
                raise ValidationError(self.env._("The maximum recording length must be at least one minute."))
            if firma.wb_voip_transkript_aufbewahrung_monate < 0:
                raise ValidationError(self.env._("The retention period cannot be negative."))

    @api.constrains('wb_voip_transkript_datenschutz_url')
    def _check_wb_voip_transkript_datenschutz_url(self):
        for firma in self:
            url = firma.wb_voip_transkript_datenschutz_url
            if not url:
                continue
            teile = urlsplit(url)
            if teile.scheme.lower() != 'https' or not teile.hostname or teile.username or ' ' in url:
                raise ValidationError(self.env._(
                    "The privacy notice URL must start with https:// and have a host, "
                    "e.g. https://example.com/privacy."))

    @api.constrains('wb_voip_transkript_anbieter_id', 'wb_voip_transkript_zusammenfasser_id')
    def _check_wb_voip_transkript_anbieter(self):
        for firma in self:
            for anbieter, art in ((firma.wb_voip_transkript_anbieter_id, 'transkription'),
                                  (firma.wb_voip_transkript_zusammenfasser_id, 'zusammenfassung')):
                # sudo: Art und Firma des gewählten Anbieters, auch wenn ein Administrator ohne
                # Transkript-Rolle speichert
                if anbieter and (anbieter.sudo().art != art or anbieter.sudo().company_id != firma):
                    raise ValidationError(self.env._(
                        "The default provider must be of the matching type and belong to the company."))

    # --- Schreibschutz ---

    def _wb_voip_transkript_schreiben_pruefen(self, vals):
        """Raise ``AccessError`` for writes this user may not do.

        Proof fields (date/user of the checkboxes, announcement version) are set by the server
        only. Transcript managers get write access to ``res.company`` from this module
        (``ir.model.access``) only for these settings: users without any other write access to
        companies are restricted here to the transcript fields of their own companies.
        """
        if self.env.su:
            return
        if NACHWEIS_FELDER & set(vals) and geaenderte_felder(self, vals, NACHWEIS_FELDER):
            raise AccessError(self.env._("These proof fields are set automatically."))
        if self._wb_voip_transkript_schreibrecht_sonst():
            return
        if set(vals) - EINSTELLUNG_FELDER - NACHWEIS_FELDER:
            raise AccessError(self.env._(
                "Transcript managers can only change the transcript settings of the company."))
        if self - self.env.user.company_ids:
            raise AccessError(self.env._("You can only change the settings of your own companies."))

    def _wb_voip_transkript_schreibrecht_sonst(self):
        """Return True if the user may write companies without this module's access line."""
        eigene = self.env.ref('wb_voip_transkript.access_res_company_transkript_manager',
                              raise_if_not_found=False)
        # sudo: Zugriffsregeln lesen nur Administratoren; geprüft wird nur das eigene Recht
        gruppen = self.env.user.sudo().all_group_ids.ids
        return bool(self.env['ir.model.access'].sudo().search_count([
            ('model_id.model', '=', 'res.company'), ('perm_write', '=', True), ('active', '=', True),
            ('id', '!=', eigene.id if eigene else 0),
            '|', ('group_id', '=', False), ('group_id', 'in', gruppen),
        ], limit=1))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                for name in NACHWEIS_FELDER & set(vals):
                    if vals[name]:
                        raise AccessError(self.env._("These proof fields are set automatically."))
        firmen = super().create(vals_list)
        # sudo: nur prüfen, ob schon ein Ansagetext da ist (Feldgruppe Transkript-Manager)
        ohne_text = firmen.filtered(lambda f: not f.sudo().wb_voip_transkript_ansage_text)
        ohne_text._wb_voip_transkript_ansage_standard()
        return firmen

    def write(self, vals):
        self._wb_voip_transkript_schreiben_pruefen(vals)
        ansage = PRAEFIX + 'ansage_text'
        betriebsrat = PRAEFIX + 'betriebsrat'
        # sudo: alter Wert nur zum Vergleich; Feldrechte prüft super().write()
        vorher = {firma.id: (firma[ansage], firma[betriebsrat])
                  for firma in self.sudo()} if {ansage, betriebsrat} & set(vals) else {}
        ergebnis = super().write(vals)
        # sudo: Nachweisfelder setzt nur der Server; die Rechte für vals hat super().write() geprüft
        for firma in self.sudo().filtered(lambda f: f.id in vorher):
            alt_text, alt_rat = vorher[firma.id]
            werte = {}
            # jede Änderung (in jeder Sprache) ist eine neue Fassung für den Einwilligungsnachweis
            if ansage in vals and (firma[ansage] or False) != (alt_text or False):
                werte[PRAEFIX + 'ansage_fassung'] = firma[PRAEFIX + 'ansage_fassung'] + 1
            if betriebsrat in vals and firma[betriebsrat] != alt_rat:
                werte.update({
                    PRAEFIX + 'betriebsrat_am': firma[betriebsrat] and fields.Date.context_today(self),
                    PRAEFIX + 'betriebsrat_user_id': firma[betriebsrat] and self.env.user.id,
                })
            if werte:
                firma.write(werte)
        return ergebnis

    def _wb_voip_transkript_ansage_standard(self):
        """Set the default announcement (English and German, version 1) on these companies.

        Called at installation (data file) and for new companies. Per SQL because the field holds
        all languages as JSON and German may not be installed yet.
        """
        if not self:
            return
        feld = PRAEFIX + 'ansage_text'
        self.flush_recordset([feld, PRAEFIX + 'ansage_fassung'])
        self.env.cr.execute(SQL(
            "UPDATE res_company SET wb_voip_transkript_ansage_text = %s::jsonb,"
            " wb_voip_transkript_ansage_fassung = 1"
            " WHERE id IN %s AND wb_voip_transkript_ansage_text IS NULL",
            json.dumps(ANSAGE_STANDARD), tuple(self.ids)))
        self.invalidate_recordset([feld, PRAEFIX + 'ansage_fassung'])

    @api.model
    def _wb_voip_transkript_ansage_installieren(self):
        """Data file hook: default announcement for all companies without one."""
        # sudo: läuft nur aus der Datendatei bei der Installation, für alle Firmen
        self.sudo().search([])._wb_voip_transkript_ansage_standard()

    # --- Bereitschaft ---

    def _wb_voip_transkript_bereit(self):
        """Return ``False`` if all mandatory declarations are set, else the first missing reason.

        The reason is a translated text for the user (language of the context).
        """
        self.ensure_one()
        # sudo: Pflichtangaben prüft auch der Start eines Benutzers ohne Manager-Rolle; es wird nur
        # ein Grund zurückgegeben, keine Werte
        firma = self.sudo()
        if not firma.wb_voip_transkript_avv_am:
            return self.env._(
                "The data processing agreement with the provider is not confirmed in the transcript settings.")
        if not firma.wb_voip_transkript_dsfa_am:
            return self.env._(
                "The data protection impact assessment is not confirmed in the transcript settings.")
        if not firma.wb_voip_transkript_betriebsrat:
            return self.env._(
                "Works agreement or \"no works council\" is not set in the transcript settings.")
        if not firma.wb_voip_transkript_datenschutz_url:
            return self.env._("The privacy notice URL is missing in the transcript settings.")
        if not firma.wb_voip_transkript_ansage_text:
            return self.env._("The announcement text is missing in the transcript settings.")
        return False

    # --- Menü ---

    @api.model
    def _wb_voip_transkript_einstellungen_oeffnen(self):
        """Return the action opening the transcript settings of the current company (managers only).

        Transcript managers usually cannot open the general Odoo settings (system administrators
        only), hence a form on the company with just these fields.
        """
        if not self.env.user.has_group(GRUPPE_MANAGER):
            raise AccessError(self.env._("For transcript managers only."))
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Transcript settings"),
            'res_model': 'res.company',
            'res_id': self.env.company.id,
            'view_mode': 'form',
            'views': [(self.env.ref('wb_voip_transkript.res_company_view_form_transkript').id, 'form')],
            'target': 'current',
        }
