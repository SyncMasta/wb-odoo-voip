from odoo import models

from .aufnahme import GRUPPE_BENUTZER


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    def session_info(self):
        """Add ``wb_voip_transkript_benutzer``: the softphone shows the record button only to
        users of the transcript user group (the server checks everything again on start)."""
        info = super().session_info()
        info['wb_voip_transkript_benutzer'] = bool(
            info.get('wb_voip_aktiv') and self.env.user.has_group(GRUPPE_BENUTZER))
        return info
