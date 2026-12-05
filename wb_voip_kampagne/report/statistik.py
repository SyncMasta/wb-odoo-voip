from odoo import api, fields, models, tools
from odoo.exceptions import UserError
from odoo.tools import SQL
from odoo.tools.sql import column_exists

from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

# Kontextschlüssel der Aktion: zeigt Spalte und Gruppierung „Agent“ (nur Anzeige; maßgeblich ist die Ansicht)
KONTEXT_AGENT = 'wb_voip_kampagne_agent_auswertung'
EINWAND_AKTION = 'wb_voip_skript.wb_voip_skript_einwand_statistik_action'


class WbVoipKampagneStatistik(models.Model):
    """Call list statistics (read-only report, spec 7.9): one row per booking and per open entry.

    Booking rows count attempts, reached calls, closings and carry the duration of the call if its
    call log says "reached"; open-entry rows count the pool (no date, no agent). Aggregated in pivot
    and graph: sums, and the average duration over reached calls only (``NULL`` elsewhere).
    Holds only ids, counts and durations: no number, no name, no note.
    """

    _name = 'wb.voip.kampagne.statistik'
    _description = 'Call list statistics'
    _auto = False
    _order = 'datum desc, id desc'
    _rec_name = 'liste_id'

    liste_id = fields.Many2one('wb.voip.kampagne.liste', string='Call list', readonly=True)
    company_id = fields.Many2one('res.company', string='Company', readonly=True)
    # Buchungstag in der Zeitzone der Firma (beim Buchen festgehalten, siehe Buchung.tag); offene
    # Einträge haben keinen Tag
    datum = fields.Date(string='Date', readonly=True)
    # Kein groups-Attribut: Feldgruppen sind statisch und können dem Firmenschalter nicht folgen. Die
    # Ansicht selbst liefert den Agenten nur, wenn die Firma der Liste den Schalter gesetzt hat
    agent_id = fields.Many2one('res.users', string='Agent', readonly=True)
    offen = fields.Integer(string='Open', readonly=True, aggregator='sum')
    versuche = fields.Integer(string='Attempts', readonly=True, aggregator='sum')
    erreicht = fields.Integer(string='Reached', readonly=True, aggregator='sum')
    abschluesse = fields.Integer(string='Closings', readonly=True, aggregator='sum')
    dauer_erreicht_s = fields.Float(
        string='Avg. call duration (s)', readonly=True, aggregator='avg', digits=(16, 0))

    def _dauer_sql(self):
        """Return the SQL of the call duration of the booking's call log ``p`` (and its call ``an``).

        With the PBX layer (``wb_voip_anlagen``, used by ``wb_voip_ansitel``) the call list sync of the
        PBX writes the measured duration into the call (``wb_voip_anruf.dauer_sek``); the log keeps the
        value of the browser from the end of the call. There is no separate PBX duration field, so the
        call's duration is preferred when that layer is installed; 0 on the call (not measured, e.g. no
        answer known) falls back to the log. Checked when the view is built: installing the layer later
        needs an update of this module to switch over.
        """
        Anruf = self.env['wb.voip.anruf']
        mit_anlage = 'wb_voip_herkunft' in Anruf._fields and column_exists(
            self.env.cr, Anruf._table, 'wb_voip_herkunft')
        if mit_anlage:
            return SQL("COALESCE(NULLIF(an.dauer_sek, 0), p.dauer_sek)")
        return SQL("p.dauer_sek")

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        # Agent nur mit Firmenschalter der Listenfirma (K47): ohne Schalter ist die Spalte NULL, damit
        # weder Gruppieren noch Suchen nach Agent Leistungsdaten je Person ergibt (BetrVG/DSGVO).
        # Dauer nur, solange das Protokoll „erreicht“ sagt (eine Korrektur auf Mailbox zählt sofort).
        # Ids: Buchungen gerade, offene Einträge ungerade, damit beide Teile eindeutig und stabil bleiben
        self.env.cr.execute(SQL(
            """
            CREATE VIEW %(tabelle)s AS (
                SELECT b.id::bigint * 2 AS id,
                       b.liste_id AS liste_id,
                       l.company_id AS company_id,
                       b.tag AS datum,
                       CASE WHEN c.wb_voip_kampagne_agent_auswertung THEN b.user_id END AS agent_id,
                       0 AS offen,
                       1 AS versuche,
                       CASE WHEN b.ergebnis = 'erreicht' THEN 1 ELSE 0 END AS erreicht,
                       CASE WHEN a.ist_abschluss THEN 1 ELSE 0 END AS abschluesse,
                       CASE WHEN p.ergebnis = 'erreicht' THEN (%(dauer)s)::float END AS dauer_erreicht_s
                  FROM wb_voip_kampagne_buchung b
                  JOIN wb_voip_kampagne_liste l ON l.id = b.liste_id
                  LEFT JOIN res_company c ON c.id = l.company_id
                  LEFT JOIN wb_voip_kampagne_abschluss a ON a.id = b.abschluss_id
                  LEFT JOIN wb_voip_protokoll p ON p.id = b.protokoll_id
                  LEFT JOIN wb_voip_anruf an ON an.id = p.anruf_id
                UNION ALL
                SELECT e.id::bigint * 2 + 1 AS id,
                       e.liste_id AS liste_id,
                       l.company_id AS company_id,
                       NULL::date AS datum,
                       NULL::integer AS agent_id,
                       1 AS offen,
                       0 AS versuche,
                       0 AS erreicht,
                       0 AS abschluesse,
                       NULL::float AS dauer_erreicht_s
                  FROM wb_voip_kampagne_eintrag e
                  JOIN wb_voip_kampagne_liste l ON l.id = e.liste_id
                 WHERE e.zustand = 'offen'
            )
            """,
            tabelle=SQL.identifier(self._table), dauer=self._dauer_sql()))

    @api.model
    @nur_voip_benutzer
    def action_oeffnen(self):
        """Return the window action of the statistics (menu, via server action)."""
        return self._aktion()

    @api.model
    def _aktion(self, domain=None):
        """Return the window action of the statistics, limited by ``domain`` (server-side only).

        The context tells the views whether to offer the agent column: only if one of the active
        companies has the switch set. Display only; the view returns no agent without the switch.
        """
        self.check_access('read')
        aktion = self.env['ir.actions.act_window']._for_xml_id('wb_voip_kampagne.statistik_action')
        aktion['context'] = {
            KONTEXT_AGENT: any(self.env.companies.mapped('wb_voip_kampagne_agent_auswertung')),
        }
        if domain:
            aktion['domain'] = domain
        return aktion


class WbVoipKampagneListe(models.Model):
    _inherit = 'wb.voip.kampagne.liste'

    @nur_voip_benutzer
    def action_statistik(self):
        """Open the statistics of this call list."""
        self.ensure_one()
        self.check_access('read')
        return self.env['wb.voip.kampagne.statistik']._aktion([('liste_id', '=', self.id)])

    @nur_voip_benutzer
    def action_einwaende(self):
        """Open the objection statistics of the list's call script (all uses of the script).

        ``wb_voip_skript`` counts objections per script version, not per call list; a script used in
        several lists shows the objections of all of them.
        """
        self.ensure_one()
        self.check_access('read')
        self.env['wb.voip.skript.einwand.statistik'].check_access('read')
        if not self.skript_id:
            raise UserError(self.env._("The call list has no call script."))
        aktion = self.env['ir.actions.act_window']._for_xml_id(EINWAND_AKTION)
        aktion['domain'] = [('skript_id', '=', self.skript_id.id)]
        return aktion
