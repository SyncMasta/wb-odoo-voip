from odoo import fields, models
from odoo.exceptions import AccessError

from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

from .abschluss import ergebnis_auswahl

ZUSTAENDE = [
    ('offen', 'Open'),
    ('in_arbeit', 'In progress'),
    ('wiedervorlage', 'Callback'),
    ('zugeordnet', 'Assigned'),
    ('erschoepft', 'Exhausted'),
    ('entfernt', 'Removed'),
]
HERKUENFTE = [('filter', 'Filter'), ('webhook', 'Webhook'), ('manuell', 'Manual')]
GRUPPE_MANAGER = 'wb_voip_kampagne.group_manager'


class WbVoipKampagneEintrag(models.Model):
    """A lead on a call list (one per list and lead)."""

    _name = 'wb.voip.kampagne.eintrag'
    _description = 'Call list entry'
    _order = 'erstellt_am, id'
    _rec_name = 'lead_id'

    liste_id = fields.Many2one(
        'wb.voip.kampagne.liste', string='Call list', required=True, index=True, ondelete='cascade')
    lead_id = fields.Many2one(
        'crm.lead', string='Opportunity', required=True, index=True, ondelete='cascade')
    # Firma der Liste, nicht des Vorgangs: Vorgänge ohne Firma stehen in der Liste ihrer Firma
    company_id = fields.Many2one(related='liste_id.company_id', store=True, index=True)
    nummer_e164 = fields.Char(related='lead_id.wb_voip_nummer_e164', store=True, index=True)
    zustand = fields.Selection(ZUSTAENDE, string='State', required=True, default='offen', index=True)
    versuche = fields.Integer(string='Attempts', default=0)
    letzter_versuch = fields.Datetime(string='Last attempt')
    letztes_ergebnis = fields.Selection(selection=lambda self: ergebnis_auswahl(self.env), string='Last result')
    letzter_abschluss_id = fields.Many2one(
        'wb.voip.kampagne.abschluss', string='Last closing code', ondelete='set null')
    zustaendig_id = fields.Many2one('res.users', string='Responsible agent', index=True, ondelete='set null')
    wiedervorlage_am = fields.Datetime(string='Callback at', index=True)
    sperre_user_id = fields.Many2one('res.users', string='Locked by', ondelete='set null')
    sperre_bis = fields.Datetime(string='Locked until')
    # Freitext des Agenten zur letzten Buchung ohne Protokoll; nie im Chatter (kann besondere Kategorien
    # enthalten). Lesen: Verwalter; Bearbeiter nur über die Karte, solange er den Eintrag hält. Geleert bei
    # Rückgabe in den Topf ohne Buchung, Entfernen, gewonnenem/verlorenem Vorgang und Buchung mit Protokoll
    letzte_notiz = fields.Text(string='Last note', groups='wb_voip_kampagne.group_manager')
    # Rückruf-Aktivität des Agenten zur Wiedervorlage: erledigt mit der Buchung des Rückrufs, gelöscht,
    # wenn die Wiedervorlage ohne Rückruf zurück in den Topf geht oder der Eintrag entfernt wird
    wiedervorlage_aktivitaet_id = fields.Many2one(
        'mail.activity', string='Callback activity', readonly=True, ondelete='set null')
    herkunft = fields.Selection(HERKUENFTE, string='Source', required=True, default='manuell')
    # Vorschläge für das Gesprächsskript aus dem Webhook ``{Frage-Key: Text}``. Nur der Server liest sie:
    # beim ersten Start des Listen-Skripts durch den Agenten, der den Eintrag hält, wandern sie in den Lauf
    # und werden hier geleert; ebenso bei Übergabe an den Verkäufer, beim Entfernen und bei
    # gewonnenem/verlorenem Vorgang (Datensparsamkeit). Gespeichert nur bei Listen mit Skript
    vorbelegung = fields.Json(string='Script suggestions', copy=False, groups='base.group_system')
    erstellt_am = fields.Datetime(string='Added on', default=fields.Datetime.now, readonly=True)

    _liste_lead_eindeutig = models.UniqueIndex(
        '(liste_id, lead_id)', "The opportunity is already on this call list.")

    @nur_voip_benutzer
    def action_entfernen(self):
        """Take the entries off their list (state ``entfernt``); the filter sync never re-adds them."""
        if not self.env.user.has_group(GRUPPE_MANAGER):
            raise AccessError(self.env._("For call list managers only."))
        self.check_access('write')
        self._wiedervorlage_aktivitaet_loeschen()
        # Notiz wird mit dem Entfernen nicht mehr gebraucht (K18, Datensparsamkeit)
        self.write({'zustand': 'entfernt', 'sperre_user_id': False, 'sperre_bis': False, 'letzte_notiz': False})
        # sudo: Vorschläge sind nur für den Server lesbar und schreibbar
        self.sudo().write({'vorbelegung': False})
        return True
