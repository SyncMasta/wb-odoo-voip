from odoo import api, fields, models


class WbVoipAnruf(models.Model):
    _inherit = 'wb.voip.anruf'

    wb_voip_abgleich_gruppe = fields.Char(
        string='Call in the PBX (group)', copy=False, readonly=True, index='btree_not_null',
        help="Identifier of the call in the PBX call list; at most one call per user.")
    wb_voip_herkunft = fields.Selection(
        [('softphone', 'Softphone'), ('anlage', 'PBX call list')], string='Origin',
        default='softphone', readonly=True,
        help='"PBX call list": Odoo did not see the call (e.g. it was closed); '
             'the reconciliation created it.')
    wb_voip_geraet = fields.Char(string='Answered on (device)', copy=False, readonly=True)
    # Hash der zuletzt erzeugten Protokollbeschreibung: weicht sie ab, hat jemand sie von Hand geändert
    wb_voip_bemerkung_hash = fields.Char(string='Remark hash', copy=False, readonly=True)

    _wb_voip_abgleich_gruppe_je_benutzer = models.Constraint(
        'unique(user_id, wb_voip_abgleich_gruppe)',
        'This PBX call already exists for the user.')

    @api.model
    def _wb_voip_nur_server(self):
        return super()._wb_voip_nur_server() + (
            'wb_voip_abgleich_gruppe', 'wb_voip_herkunft', 'wb_voip_geraet', 'wb_voip_bemerkung_hash')
