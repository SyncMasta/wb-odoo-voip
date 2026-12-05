import logging
from datetime import timedelta

from odoo import api, fields, models

from .abschluss import ergebnis_auswahl

_logger = logging.getLogger(__name__)

# Aufbewahrung des Buchungsprotokolls (K49): Systemparameter, Standard ein Jahr
PARAM_TAGE = 'wb_voip_kampagne.buchung_tage'
STANDARD_TAGE = 365
# Löschen in Stapeln wie beim Eingangsprotokoll (kein Import aus eingang: dessen Klassen erben von der
# Liste, die beim Laden dieses Moduls noch nicht registriert ist)
LOESCH_STAPEL = 1000


class WbVoipKampagneBuchung(models.Model):
    """One booked result of a call list entry: the source of the call list statistics.

    The entry only keeps its last result; the statistics need every attempt with day, closing code,
    call log and agent. Holds no free text and no number. Written by the server only (booking);
    nobody but administrators reads it directly, because it names the agent of every booking: the
    statistics show the agent only with the company switch (``wb_voip_kampagne_agent_auswertung``).
    """

    _name = 'wb.voip.kampagne.buchung'
    _description = 'Call list booking'
    _order = 'datum desc, id desc'

    eintrag_id = fields.Many2one(
        'wb.voip.kampagne.eintrag', string='Entry', required=True, index=True, ondelete='cascade',
        readonly=True)
    liste_id = fields.Many2one(
        'wb.voip.kampagne.liste', string='Call list', required=True, index=True, ondelete='cascade',
        readonly=True)
    company_id = fields.Many2one(related='liste_id.company_id', store=True, index=True)
    user_id = fields.Many2one('res.users', string='Agent', ondelete='set null', readonly=True)
    datum = fields.Datetime(string='Booked on', required=True, readonly=True)
    # Kalendertag der Buchung in der Zeitzone der Firma, beim Buchen festgehalten: eine Buchung um
    # 00:30 Uhr Ortszeit zählt zu ihrem Ortstag, und eine spätere Änderung der Zeitzone verschiebt
    # keine vergangenen Tage
    tag = fields.Date(string='Day', required=True, index=True, readonly=True)
    # Abschlusscode bleibt verknüpft: „zählt als Abschluss“ wirkt in der Auswertung so, wie er gerade
    # eingestellt ist; ein gelöschter Code zählt nicht mehr als Abschluss
    abschluss_id = fields.Many2one(
        'wb.voip.kampagne.abschluss', string='Closing code', ondelete='set null', readonly=True)
    # Grundergebnis zum Zeitpunkt der Buchung (das Protokoll kann später korrigiert werden)
    ergebnis = fields.Selection(
        selection=lambda self: ergebnis_auswahl(self.env), string='Result', required=True, readonly=True)
    protokoll_id = fields.Many2one(
        'wb.voip.protokoll', string='Call log', index=True, ondelete='set null', readonly=True)

    # Ein Protokoll gehört zu höchstens einer Buchung: sonst zählte derselbe Anruf mehrfach
    _protokoll_eindeutig = models.UniqueIndex(
        '(protokoll_id) WHERE protokoll_id IS NOT NULL', "This call log has already been booked.")

    @api.model
    def _aufbewahrung_tage(self):
        """Return the retention in days (parameter ``wb_voip_kampagne.buchung_tage``; invalid → 365)."""
        # sudo: Systemparameter liest der Server, der Wert verlässt ihn nicht
        wert = self.env['ir.config_parameter'].sudo().get_param(PARAM_TAGE, '')
        try:
            tage = int(str(wert).strip())
        except ValueError:
            return STANDARD_TAGE
        return tage if tage >= 1 else STANDARD_TAGE

    @api.model
    def _cron_aufraeumen(self):
        """Delete bookings older than the retention, in batches; commits per batch only in a cron.

        Deleted bookings drop out of the statistics (data minimisation: the rows name the agent).
        """
        im_cron = bool(self.env.context.get('ir_cron_progress_id'))
        # sudo: Cron des Servers über alle Firmen; löscht nur, was die Aufbewahrung überschritten hat
        modell = self.sudo()
        domain = [('datum', '<', fields.Datetime.now() - timedelta(days=self._aufbewahrung_tage()))]
        geloescht = 0
        while True:
            stapel = modell.search(domain, limit=LOESCH_STAPEL, order='id')
            if not stapel:
                break
            anzahl = len(stapel)
            stapel.unlink()
            geloescht += anzahl
            if im_cron:
                rest = modell.search_count(domain)
                if self.env['ir.cron']._commit_progress(anzahl, remaining=rest) <= 0:
                    break
        if geloescht:
            _logger.info("Listenbuchungen: %s alte Einträge gelöscht", geloescht)
