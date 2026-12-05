import logging

from odoo import api, fields, models

from .ergebnis import BUCHUNG, BUCHUNG_KONTEXT

_logger = logging.getLogger(__name__)


class WbVoipProtokoll(models.Model):
    """Reached calls outside list work set the waiting time of the number in the call lists; every
    call extends the retention of the number's consent evidence."""

    _inherit = 'wb.voip.protokoll'

    @api.model_create_multi
    def create(self, vals_list):
        protokolle = super().create(vals_list)
        protokolle._wb_voip_kampagne_verwendet()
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
        list (the longest wins), see ``eintrag._sperrfrist_listen``. Skipped for bookings of a list
        (they set the waiting times themselves). Only the server marks a booking, with the Python
        object ``BUCHUNG`` as value: clients send context as JSON, also into sudo paths of the core
        that keep the client context (``wb_voip_beendet``). Unreached calls do not count. A failure is
        logged and never stops the call log.
        """
        if not self or self.env.context.get(BUCHUNG_KONTEXT) is BUCHUNG:
            return
        Eintrag = self.env['wb.voip.kampagne.eintrag']
        # sudo: Anruf, Vorgang und Firmen liest der Server; geschrieben wird nur nicht_vor
        for protokoll in self.sudo():
            try:
                with self.env.cr.savepoint():
                    firmen = protokoll.anruf_id.company_id or protokoll.user_id.company_ids
                    Eintrag._sperrfrist_listen(protokoll._wb_voip_kampagne_nummer(), firmen,
                                               protokoll.datum or fields.Datetime.now())
            except Exception as fehler:  # noqa: BLE001 - das Protokoll des Anrufs geht vor
                _logger.warning("Sperrfrist nach Protokoll %s nicht gesetzt (%s)", protokoll.id,
                                type(fehler).__name__)

    def _wb_voip_kampagne_verwendet(self):
        """Each call uses the consent of its number again: keep its evidence 5 years from the call
        (§ 7a UWG, K52). Like the waiting time, a failure is logged and never stops the call log."""
        Nachweis = self.env['wb.voip.kampagne.einwilligung_nachweis']
        # sudo: Anruf und Firmen liest der Server; geändert wird nur die Aufbewahrung der Nachweise
        for protokoll in self.sudo():
            try:
                with self.env.cr.savepoint():
                    firmen = protokoll.anruf_id.company_id or protokoll.user_id.company_ids
                    Nachweis._verwendung(protokoll._wb_voip_kampagne_nummer(), firmen,
                                         protokoll.datum or fields.Datetime.now())
            except Exception as fehler:  # noqa: BLE001 - das Protokoll des Anrufs geht vor
                _logger.warning("Nachweis-Aufbewahrung nach Protokoll %s nicht verlängert (%s)", protokoll.id,
                                type(fehler).__name__)

    def _wb_voip_kampagne_nummer(self):
        """Return the normalized number of the call (call, else linked lead) or ``False``."""
        self.ensure_one()
        if self.anruf_id.nummer_e164:
            return self.anruf_id.nummer_e164
        if self.res_model == 'crm.lead' and self.res_id:
            return self.env['crm.lead'].browse(self.res_id).exists().wb_voip_nummer_e164 or False
        return False
