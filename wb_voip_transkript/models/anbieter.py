from odoo import fields, models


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
