from odoo import api, fields, models


class WbVoipAnruf(models.Model):
    _inherit = 'wb.voip.anruf'

    # Veralteter Name (bis 19.0.2.x), leitet auf wb_voip_anlagen weiter; entfällt in 19.0.4.0.0
    wb_voip_cdr_linkedid = fields.Char(
        string='Call in the PBX (linkedid, deprecated)', related='wb_voip_abgleich_gruppe', readonly=False,
        compute_sudo=False)

    @api.model
    def _wb_voip_nur_server(self):
        return super()._wb_voip_nur_server() + ('wb_voip_cdr_linkedid',)
