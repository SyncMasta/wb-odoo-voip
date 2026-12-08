import logging

from odoo import api, models
from odoo.tools import SQL

_logger = logging.getLogger(__name__)


class WbVoipSkriptLauf(models.Model):
    """Script runs of call list agents start with the answers the person entered in the web form."""

    _inherit = 'wb.voip.skript.lauf'

    @api.model
    def _wb_voip_vorbelegung(self, fassung, anruf, lead, partner):
        """Add the webhook suggestions of the entry the caller holds for ``lead`` and clear them there.

        Only the agent holding the edit lock of the lead's entry in an active list gets them, once,
        and only for the list's own script: the suggestions move into the run (which converts them
        and leaves out special categories).
        """
        vorbelegung = super()._wb_voip_vorbelegung(fassung, anruf, lead, partner)
        if not lead:
            return vorbelegung
        # sudo: Vorschläge liest nur der Server; maßgeblich ist die eigene Sperre des Aufrufers auf dem
        # Eintrag (wie beim Buchen), Vorgang und Fassung hat wb_voip_skript_starten schon geprüft.
        # Nur das Skript der Liste: ein anderes Skript am selben Vorgang verbraucht nichts
        eintraege = self.env['wb.voip.kampagne.eintrag'].sudo().search([
            ('lead_id', '=', lead.id), ('sperre_user_id', '=', self.env.uid),
            ('liste_id.active', '=', True), ('liste_id.skript_id', '=', fassung.skript_id.id),
            ('zustand', '!=', 'entfernt')])
        if not eintraege:
            return vorbelegung
        # Zwei gleichzeitige Starts (z. B. zwei Fenster) bekommen die Vorschläge nur einmal
        self.env.cr.execute(SQL('SELECT id FROM wb_voip_kampagne_eintrag WHERE id IN %s FOR UPDATE',
                                tuple(eintraege.ids)))
        eintraege.invalidate_recordset(['vorbelegung'])
        for eintrag in eintraege.filtered('vorbelegung'):
            vorbelegung = dict(eintrag.vorbelegung, **vorbelegung)
            eintrag.vorbelegung = False
            _logger.info("Skript-Vorbelegung aus Listeneintrag %s in Lauf übernommen", eintrag.id)
        return vorbelegung
