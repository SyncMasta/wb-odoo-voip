from odoo import fields, models, tools
from odoo.tools import SQL


class WbVoipSkriptEinwandStatistik(models.Model):
    """How often objections were used, per script version, objection and day (read-only report).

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
    # Kalendertag in UTC: Einwände kurz nach Mitternacht Ortszeit zählen zum Vortag
    datum = fields.Date(string='Date', readonly=True)
    anzahl = fields.Integer(string='Count', readonly=True, aggregator='sum')

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        # Keine Spalte mit Agent oder Antwort: die Auswertung zeigt nur die Häufigkeit (Art. 9,
        # keine Leistungskontrolle je Agent). Einträge mit unbekanntem Einwand fallen weg (JOIN).
        # Der Tag wird ohne Cast aus "zeit" gebildet: ein ungültiger Eintrag (von Hand geändert)
        # fällt weg, statt die ganze Ansicht mit einem Fehler abbrechen zu lassen. CASE sichert,
        # dass make_date nur nach bestandenem Muster läuft; der Vergleich mit to_char verwirft
        # Tage, die es nicht gibt (z. B. 31.02.: make_date plus Tage liefe in den März).
        self.env.cr.execute(SQL(
            """
            CREATE VIEW %s AS (
                SELECT row_number() OVER (ORDER BY stat.datum, stat.einwand_id) AS id, stat.*
                  FROM (
                    SELECT f.skript_id AS skript_id,
                           lauf.fassung_id AS fassung_id,
                           e.id AS einwand_id,
                           lauf.company_id AS company_id,
                           tag.datum AS datum,
                           count(*) AS anzahl
                      FROM wb_voip_skript_lauf lauf
                      JOIN wb_voip_skript_fassung f ON f.id = lauf.fassung_id
                     CROSS JOIN LATERAL jsonb_array_elements(
                           CASE WHEN jsonb_typeof(lauf.einwand_log) = 'array'
                                THEN lauf.einwand_log ELSE '[]'::jsonb END) AS eintrag
                     CROSS JOIN LATERAL (
                           SELECT CASE WHEN jsonb_typeof(eintrag) = 'object'
                                        AND eintrag->>'zeit'
                                            ~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])'
                                       THEN make_date(substr(eintrag->>'zeit', 1, 4)::int,
                                                      substr(eintrag->>'zeit', 6, 2)::int, 1)
                                            + (substr(eintrag->>'zeit', 9, 2)::int - 1)
                                  END AS roh) AS kandidat
                     CROSS JOIN LATERAL (
                           SELECT CASE WHEN to_char(kandidat.roh, 'YYYY-MM-DD')
                                            = substr(eintrag->>'zeit', 1, 10)
                                       THEN kandidat.roh END AS datum) AS tag
                      JOIN wb_voip_skript_einwand e
                        ON e.fassung_id = lauf.fassung_id
                       AND e.id::text = eintrag->>'einwand_id'
                     WHERE tag.datum IS NOT NULL
                     GROUP BY f.skript_id, lauf.fassung_id, e.id, lauf.company_id, tag.datum
                  ) AS stat
            )
            """,
            SQL.identifier(self._table)))
