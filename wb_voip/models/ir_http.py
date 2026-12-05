from odoo import models

from .res_users import UEBERGABE_WARTEZEIT_STANDARD


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    def session_info(self):
        """Add ``wb_voip_aktiv`` (only then the browser starts the phone service) and
        ``wb_voip_manager`` (shows setup hints to VoIP administrators)
        and ``wb_voip_fenster`` (softphone window position and size of the current user)
        and ``wb_voip_favoriten`` (favourites window settings of the current user)
        and ``wb_voip_favorit_uebergabe`` (transfer mode for favourites of the current user)
        and ``wb_voip_uebergabe_wartezeit`` (wait of the transfer on answer, seconds)
        and ``wb_voip_tasten`` (effective keyboard shortcuts of the current user)."""
        info = super().session_info()
        info['wb_voip_aktiv'] = self.env.user._wb_voip_session_aktiv()
        info['wb_voip_manager'] = bool(
            info['wb_voip_aktiv'] and self.env.user.has_group('wb_voip.group_wb_voip_manager'))
        # Lage und Größe des Softphone-Fensters (nur eigene Werte)
        info['wb_voip_fenster'] = self.env.user._wb_voip_fenster_info()
        # Lage, Größe und Zustand des Favoriten-Fensters (nur eigene Werte)
        info['wb_voip_favoriten'] = self.env.user._wb_voip_favoriten_info()
        # Übergabe beim Klick auf einen Favoriten (nur eigene Einstellung)
        info['wb_voip_favorit_uebergabe'] = self.env.user.sudo().wb_voip_favorit_uebergabe or 'rueckfrage'
        # Wartezeit der Übergabe bei Annahme (nur eigene Einstellung)
        info['wb_voip_uebergabe_wartezeit'] = (
            self.env.user.sudo().wb_voip_uebergabe_wartezeit or UEBERGABE_WARTEZEIT_STANDARD)
        # Tastenkürzel: wirksame Belegung (Standard ergänzt) nur des eigenen Benutzers
        info['wb_voip_tasten'] = self.env.user._wb_voip_tasten_info()
        return info
