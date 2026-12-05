from odoo import api, fields, models
from odoo.exceptions import AccessError

from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

from ..models.res_company import EINSTELLUNG_FELDER, NACHWEIS_FELDER
from ..models.res_partner import GRUPPE_MANAGER
from ..tools.schutz import geaenderte_felder


class WbVoipTranskriptEinstellungenAssistent(models.TransientModel):
    """Transcript settings of one company for transcript managers.

    Transcript managers usually cannot open the general Odoo settings (system administrators only)
    and have no write access to companies; this wizard writes just the transcript fields after its
    own checks. Field names equal those of ``res.company``.
    """

    _name = 'wb.voip.transkript.einstellungen.assistent'
    _description = 'WB VoIP Transcripts: Settings'

    company_id = fields.Many2one('res.company', string='Company', required=True, readonly=True)

    wb_voip_transkript_avv_bestaetigt = fields.Boolean(string='Data processing agreement concluded')
    wb_voip_transkript_avv_am = fields.Date(string='Data processing agreement confirmed on', readonly=True)
    wb_voip_transkript_avv_user_id = fields.Many2one(
        'res.users', string='Data processing agreement confirmed by', readonly=True)
    wb_voip_transkript_dsfa_bestaetigt = fields.Boolean(string='Data protection impact assessment done')
    wb_voip_transkript_dsfa_am = fields.Date(string='Impact assessment confirmed on', readonly=True)
    wb_voip_transkript_dsfa_user_id = fields.Many2one(
        'res.users', string='Impact assessment confirmed by', readonly=True)
    wb_voip_transkript_betriebsrat = fields.Selection(
        [('vereinbarung', 'Works agreement concluded'), ('keiner', 'No works council')],
        string='Works council')
    wb_voip_transkript_betriebsrat_am = fields.Date(string='Works council confirmed on', readonly=True)
    wb_voip_transkript_betriebsrat_user_id = fields.Many2one(
        'res.users', string='Works council confirmed by', readonly=True)
    wb_voip_transkript_datenschutz_url = fields.Char(string='Privacy notice URL')
    wb_voip_transkript_ansage_text = fields.Html(string='Announcement text')
    wb_voip_transkript_ansage_fassung = fields.Integer(string='Announcement version', readonly=True)
    # im Assistenten ohne Anhang: die Datei landet erst beim Speichern an der Firma
    wb_voip_transkript_ansage_audio = fields.Binary(string='Announcement audio', attachment=False)
    wb_voip_transkript_aufbewahrung_monate = fields.Integer(string='Retain transcripts (months)')
    wb_voip_transkript_ton_frist_h = fields.Integer(string='Delete audio after (hours)')
    wb_voip_transkript_max_dauer_min = fields.Integer(string='Maximum recording length (minutes)')
    wb_voip_transkript_aufgaben_automatisch = fields.Boolean(string='Create tasks automatically')
    wb_voip_transkript_woerterbuch = fields.Text(string='Vocabulary')
    wb_voip_transkript_besondere_kategorien = fields.Boolean(
        string='Calls may contain special categories of data')
    wb_voip_transkript_anbieter_id = fields.Many2one(
        'wb.voip.transkript.anbieter', string='Default transcription provider',
        domain="[('art', '=', 'transkription'), ('company_id', '=', company_id)]")
    wb_voip_transkript_zusammenfasser_id = fields.Many2one(
        'wb.voip.transkript.anbieter', string='Default summary provider',
        domain="[('art', '=', 'zusammenfassung'), ('company_id', '=', company_id)]")

    def _pruefen(self, firma):
        """Raise ``AccessError`` unless the user is a transcript manager of ``firma``."""
        if not self.env.user.has_group(GRUPPE_MANAGER):
            raise AccessError(self.env._("For transcript managers only."))
        if not firma or firma not in self.env.user.company_ids:
            raise AccessError(self.env._("You can only change the settings of your own companies."))

    @api.model
    def default_get(self, fields_list):
        werte = super().default_get(fields_list)
        firma = self.env.company
        self._pruefen(firma)
        # sudo: Firmenwerte lesen; Gruppe und Firma oben geprüft
        firma_su = firma.sudo()
        werte['company_id'] = firma.id
        for name in (EINSTELLUNG_FELDER | NACHWEIS_FELDER) & set(fields_list):
            wert = firma_su[name]
            werte[name] = wert.id if isinstance(wert, models.BaseModel) else wert
        return werte

    @nur_voip_benutzer
    @api.model
    def action_oeffnen(self):
        """Return the action opening the transcript settings of the current company."""
        self._pruefen(self.env.company)
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Transcript settings"),
            'res_model': self._name,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
        }

    @nur_voip_benutzer
    def action_speichern(self):
        """Write the changed settings to the company; checkboxes set date and user there."""
        self.ensure_one()
        firma = self.company_id
        self._pruefen(firma)
        werte = {}
        for name in EINSTELLUNG_FELDER:
            wert = self[name]
            werte[name] = wert.id if isinstance(wert, models.BaseModel) else wert
        # sudo: Transkript-Manager haben kein Schreibrecht an res.company; Gruppe und Firma oben
        # geprüft, geschrieben werden nur die Transkript-Felder. Der Benutzer (env.uid) bleibt
        # erhalten, damit Datum und Benutzer der Häkchen ihn nennen.
        firma_su = firma.sudo()
        geaendert = geaenderte_felder(firma_su, werte, EINSTELLUNG_FELDER)
        if geaendert:
            firma_su.write({name: werte[name] for name in geaendert})
        return {'type': 'ir.actions.act_window_close'}
