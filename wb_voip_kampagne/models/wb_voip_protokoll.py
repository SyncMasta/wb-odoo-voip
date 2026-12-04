import datetime
import logging

from odoo import api, fields, models

from .ergebnis import BUCHUNG_KONTEXT

_logger = logging.getLogger(__name__)


class WbVoipProtokoll(models.Model):
    """Reached calls outside list work set the waiting time of the number in the call lists."""

    _inherit = 'wb.voip.protokoll'

    @api.model_create_multi
    def create(self, vals_list):
        protokolle = super().create(vals_list)
        protokolle.filtered(lambda p: p.ergebnis == 'erreicht')._wb_voip_kampagne_erreicht()
        return protokolle

    def write(self, vals):
        vorher = {p.id: p.ergebnis for p in self} if vals.get('ergebnis') == 'erreicht' else None
        ergebnis = super().write(vals)
        if vorher:
            self.filtered(lambda p: vorher.get(p.id) != 'erreicht')._wb_voip_kampagne_erreicht()
        return ergebnis

    def _wb_voip_kampagne_erreicht(self):
        """Set the waiting time of each call list with an open entry of the reached number.

        ``nicht_vor`` = date of the call + standard waiting time of the list, per company of the
        list (the longest wins). Skipped for bookings of a list (they set their own waiting time) and
        for the call the user is working on in a list right now (the booking follows; a callback
        must not be blocked by its own call). Only the server can mark a booking: the context key
        counts with sudo only, a client could send it with any RPC. Unreached calls do not count.
        A failure is logged and never stops the call log.
        """
        if not self or (self.env.su and self.env.context.get(BUCHUNG_KONTEXT)):
            return
        # sudo: Sperrfristen gelten für alle Listen der Firma, unabhängig davon, welche Listen und
        # Einträge der Benutzer lesen darf; geschrieben wird nur nicht_vor, nichts geht an den Benutzer
        Eintrag = self.env['wb.voip.kampagne.eintrag'].sudo()
        Nummer = self.env['wb.voip.kampagne.nummer'].sudo()
        for protokoll in self.sudo():
            try:
                with self.env.cr.savepoint():
                    nummer = protokoll._wb_voip_kampagne_nummer()
                    if not nummer or Eintrag.search_count([
                            ('nummer_e164', '=', nummer), ('zustand', '=', 'in_arbeit'),
                            ('sperre_user_id', '=', protokoll.user_id.id)], limit=1):
                        continue
                    firmen = protokoll.anruf_id.company_id or protokoll.user_id.company_ids
                    offen = Eintrag.search([
                        ('nummer_e164', '=', nummer), ('zustand', '=', 'offen'),
                        ('company_id', 'in', firmen.ids), ('liste_id.active', '=', True)])
                    datum = protokoll.datum or fields.Datetime.now()
                    for liste in offen.liste_id:
                        Nummer._sperre_setzen(
                            nummer, datum + datetime.timedelta(hours=liste.sperrfrist_h), company=liste.company_id)
            except Exception as fehler:  # noqa: BLE001 - das Protokoll des Anrufs geht vor
                _logger.warning("Sperrfrist nach Protokoll %s nicht gesetzt (%s)", protokoll.id,
                                type(fehler).__name__)

    def _wb_voip_kampagne_nummer(self):
        """Return the normalized number of the call (call, else linked lead) or ``False``."""
        self.ensure_one()
        if self.anruf_id.nummer_e164:
            return self.anruf_id.nummer_e164
        if self.res_model == 'crm.lead' and self.res_id:
            return self.env['crm.lead'].browse(self.res_id).exists().wb_voip_nummer_e164 or False
        return False
