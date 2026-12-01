from psycopg2.extras import Json

# Ausgelieferte noupdate-Daten mit übersetzbaren Feldern:
# (Tabelle, Modell, XML-ID, Feld, bisher deutsch, neu englisch).
# Ein Update schreibt sie nicht neu; die Quellsprache ist seit 19.0.2.0.0 Englisch.
AUSLIEFERUNG = [
    ('wb_voip_taste', 'wb.voip.taste', 'taste_ab', 'name', 'AB', 'VM'),
    ('wb_voip_taste', 'wb.voip.taste', 'taste_handy', 'name', '→ Handy', '→ Mobile'),
    ('wb_voip_taste', 'wb.voip.taste', 'taste_dnd', 'name', 'Nicht stören', 'Do not disturb'),
    ('ir_act_server', 'ir.actions.server', 'ir_cron_ansitel_abgleich_ir_actions_server', 'name',
     'WB VoIP Ansitel: Abgleich mit der Anrufliste', 'WB VoIP Ansitel: Call list reconciliation'),
]
# Seit 19.0.3.0.0 liegen die Daten in wb_voip_anlagen (Umzug per pre_init_hook, der vor dieser Migration
# läuft): alte XML-ID -> neue XML-ID. Gesucht wird die alte, sonst die neue.
UMGEZOGEN = {
    'taste_ab': 'taste_ab',
    'taste_handy': 'taste_handy',
    'taste_dnd': 'taste_dnd',
    'ir_cron_ansitel_abgleich_ir_actions_server': 'ir_cron_abgleich_ir_actions_server',
}


def auslieferungstexte_umstellen(cr):
    """Switch delivered noupdate texts to the English source; German moves to ``de_DE``.

    Only values still in the delivered state are touched: ``en_US`` is replaced only if it
    still equals the old German text, ``de_DE`` is set to that text only if it is missing.
    Values changed by the customer stay as they are. Returns the number of changed values.
    """
    geaendert = 0
    for tabelle, modell, xmlid, feld, alt, neu in AUSLIEFERUNG:
        cr.execute(f'''
            SELECT t.id, t."{feld}"
              FROM "{tabelle}" t
              JOIN ir_model_data d ON d.res_id = t.id
             WHERE d.model = %s
               AND ((d.module = 'wb_voip_ansitel' AND d.name = %s) OR (d.module = 'wb_voip_anlagen' AND d.name = %s))
             ORDER BY d.module = 'wb_voip_ansitel' DESC
             LIMIT 1
        ''', [modell, xmlid, UMGEZOGEN.get(xmlid, xmlid)])
        zeile = cr.fetchone()
        if not zeile or not zeile[1]:
            continue
        datensatz_id, werte = zeile
        if werte.get('en_US') != alt:
            continue
        werte = dict(werte, en_US=neu)
        werte.setdefault('de_DE', alt)
        cr.execute(f'UPDATE "{tabelle}" SET "{feld}" = %s WHERE id = %s', [Json(werte), datensatz_id])
        if tabelle == 'ir_act_server':
            # ir_cron.cron_name ist aus dem Namen der Serveraktion berechnet gespeichert und zieht nicht nach
            cr.execute('UPDATE ir_cron SET cron_name = %s WHERE ir_actions_server_id = %s AND cron_name = %s',
                       [neu, datensatz_id, alt])
        geaendert += 1
    return geaendert


def migrate(cr, version):
    """Switch delivered noupdate texts to English, keeping German as ``de_DE``."""
    auslieferungstexte_umstellen(cr)
