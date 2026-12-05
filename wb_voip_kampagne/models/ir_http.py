from odoo import models


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    def session_info(self):
        """Add ``wb_voip_kampagne_variante``: the call list workplace of the current user.

        The browser mounts the softphone tab "Lists" and the bar on the opportunity only for the
        matching variant (a change takes effect after reloading the page).
        """
        info = super().session_info()
        if self.env.user._is_internal():
            info['wb_voip_kampagne_variante'] = self.env.user._wb_voip_kampagne_variante()
        return info
