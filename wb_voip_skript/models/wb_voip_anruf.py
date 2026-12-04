from odoo import models

from odoo.addons.wb_voip.models.wb_voip_anruf import FINALE_ZUSTAENDE


class WbVoipAnruf(models.Model):
    _inherit = 'wb.voip.anruf'

    def write(self, vals):
        ergebnis = super().write(vals)
        if vals.get('zustand') in FINALE_ZUSTAENDE:
            self._wb_voip_skript_laeufe_beenden()
        return ergebnis

    def _wb_voip_skript_laeufe_beenden(self):
        """Finish the script runs of the calls: answers of special categories end with the call."""
        # sudo: Folge eines Zustandswechsels, den nur der Server schreibt (Serverfeld des Anrufs);
        # betroffen sind nur Läufe dieser Anrufe
        self.env['wb.voip.skript.lauf'].sudo().search(
            [('anruf_id', 'in', self.ids), ('beendet', '=', False)])._beenden()
