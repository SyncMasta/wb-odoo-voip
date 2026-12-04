from odoo import fields, models

from .abschluss import ergebnis_auswahl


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
