from odoo import models
from odoo.exceptions import AccessError, UserError

from odoo.addons.wb_license_client.models.wb_license_client import license_required
from odoo.addons.wb_voip.models import PRODUKT_CODE as VOIP_CODE
from odoo.addons.wb_voip.models.wb_voip_anruf import FINALE_ZUSTAENDE
from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

from . import PRODUKT_CODE
from .holen import _id_pruefen


class WbVoipSkriptLaufKampagne(models.Model):
    """Link a script run of the call list to the agent's call once the call is known."""

    _inherit = 'wb.voip.skript.lauf'

    @nur_voip_benutzer
    @license_required(VOIP_CODE)
    @license_required(PRODUKT_CODE)
    def wb_voip_kampagne_anruf_setzen(self, anruf_id):
        """Link this own run (started with the card, before dialling) to the caller's call.

        The call must be the caller's own and belong to the opportunity of the run. Answers given
        so far get the call as well; a run already linked keeps its call. Like a run started from
        the softphone, the run ends with the call (``wb_voip_skript``).

        :return: ``True`` if linked, ``False`` if the call already has a run of this version or the
            run has ended
        """
        anruf_id = _id_pruefen(self.env, anruf_id)
        if len(self) != 1:
            raise UserError(self.env._("Invalid request."))
        lauf = self._eigener_gesperrt()
        anruf = self.env['wb.voip.anruf'].browse(anruf_id).exists()
        if not anruf:
            raise UserError(self.env._("The call was not found."))
        anruf.check_access('read')
        if anruf.user_id != self.env.user:
            # Administratoren sehen alle Anrufe, verknüpft wird nur der eigene
            raise AccessError(self.env._("This is not your call."))
        if lauf.anruf_id:
            if lauf.anruf_id == anruf:
                return True
            raise UserError(self.env._("The script run already belongs to another call."))
        # sudo: Vergleich mit dem Vorgang des Anrufs (Feld nur für Administratoren lesbar)
        if not lauf.lead_id or anruf.sudo().lead_id != lauf.lead_id:
            raise UserError(self.env._("The call does not belong to the opportunity of the script run."))
        # Eindeutig je Anruf und Fassung (Index im Skript-Modul): über alle Läufe prüfen (sudo)
        if lauf.beendet or lauf.search_count(
                [('anruf_id', '=', anruf.id), ('fassung_id', '=', lauf.fassung_id.id)], limit=1):
            return False
        # lauf ist sudo (eigener Lauf, oben gesperrt und geprüft); Antworten bekommen den Anruf ebenfalls
        lauf.write({'anruf_id': anruf.id})
        lauf.antwort_ids.filtered(lambda antwort: not antwort.anruf_id).write({'anruf_id': anruf.id})
        if anruf.zustand in FINALE_ZUSTAENDE:
            # Der Anruf war schon zu Ende (z. B. besetzt): wie beim Ende eines verknüpften Anrufs
            lauf._beenden()
        return True
