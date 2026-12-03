from odoo import fields, models, tools
from odoo.tools import SQL


class WbVoipSkriptEinwandStatistik(models.Model):
    """How often objections were used, per script version, objection and hour (read-only report).

    Built from ``wb.voip.skript.lauf.einwand_log``; holds neither answers nor agents.
    """

    _name = 'wb.voip.skript.einwand.statistik'
    _description = 'Call script objection statistics'
    _auto = False
    _order = 'datum desc, id desc'
    _rec_name = 'einwand_id'

    skript_id = fields.Many2one('wb.voip.skript', string='Script', readonly=True)
    fassung_id = fields.Many2one('wb.voip.skript.fassung', string='Version', readonly=True)
    einwand_id = fields.Many2one('wb.voip.skript.einwand', string='Objection', readonly=True)
    company_id = fields.Many2one('res.company', string='Company', readonly=True)
    # Auf die Stunde gekürzt (UTC): die Ansicht gruppiert nach Tag in der Zeitzone des Benutzers
    datum = fields.Datetime(string='Date', readonly=True)
    anzahl = fields.Integer(string='Count', readonly=True, aggregator='sum')

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        # Keine Spalte mit Agent oder Antwort: die Auswertung zeigt nur die Häufigkeit (Art. 9,
        # keine Leistungskontrolle je Agent). Einträge mit unbekanntem Einwand fallen weg (JOIN).
        self.env.cr.execute(SQL(
            """
            CREATE VIEW %s AS (
                SELECT row_number() OVER (ORDER BY stat.datum, stat.einwand_id) AS id, stat.*
                  FROM (
                    SELECT f.skript_id AS skript_id,
                           lauf.fassung_id AS fassung_id,
                           e.id AS einwand_id,
                           lauf.company_id AS company_id,
                           date_trunc('hour', (eintrag->>'zeit')::timestamp) AS datum,
                           count(*) AS anzahl
                      FROM wb_voip_skript_lauf lauf
                      JOIN wb_voip_skript_fassung f ON f.id = lauf.fassung_id
                     CROSS JOIN LATERAL jsonb_array_elements(
                           CASE WHEN jsonb_typeof(lauf.einwand_log) = 'array'
                                THEN lauf.einwand_log ELSE '[]'::jsonb END) AS eintrag
                      JOIN wb_voip_skript_einwand e
                        ON e.fassung_id = lauf.fassung_id
                       AND e.id::text = eintrag->>'einwand_id'
                     WHERE eintrag->>'zeit' IS NOT NULL
                     GROUP BY f.skript_id, lauf.fassung_id, e.id, lauf.company_id,
                              date_trunc('hour', (eintrag->>'zeit')::timestamp)
                  ) AS stat
            )
            """,
            SQL.identifier(self._table)))
