from odoo import api, fields, models
from odoo.exceptions import ValidationError


class WbVoipTranskriptAnbieter(models.Model):
    """Transcription or summary provider; the API key never lives in this record."""

    _name = 'wb.voip.transkript.anbieter'
    _description = 'WB VoIP Transcripts: Provider'
    _order = 'standard desc, name, id'

    name = fields.Char(string='Name', required=True)
    # Adapter-Auswahl: jeder Adapter ergänzt seinen Code per selection_add (ab Task 6)
    code = fields.Selection([], string='Adapter')
    art = fields.Selection(
        [('transkription', 'Transcription'), ('zusammenfassung', 'Summary')],
        string='Type', required=True, default='transkription')
    aktiv = fields.Boolean(string='Active', default=True)
    region = fields.Char(string='Region')
    modell = fields.Char(string='Model')
    sprache = fields.Char(string='Language', default='de')
    # nur Whisper: Adresse des eigenen Dienstes; Prüfung (nur https, keine internen Ziele) im Adapter
    basis_url = fields.Char(string='Base URL')
    nutzt_webhook = fields.Boolean(string='Uses webhook')
    company_id = fields.Many2one(
        'res.company', string='Company', required=True, index=True,
        default=lambda self: self.env.company)
    standard = fields.Boolean(string='Default')

    @api.constrains('standard', 'art', 'company_id')
    def _check_standard_eindeutig(self):
        # je Firma und Art höchstens ein Standard, sonst wäre die Auswahl beim Start zufällig
        for anbieter in self.filtered('standard'):
            if self.search_count([('id', '!=', anbieter.id), ('standard', '=', True),
                                  ('art', '=', anbieter.art),
                                  ('company_id', '=', anbieter.company_id.id)], limit=1):
                raise ValidationError(self.env._(
                    "There is already a default provider of this type for the company."))
