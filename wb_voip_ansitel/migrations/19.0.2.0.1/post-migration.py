# Cron-Namen der ausgelieferten Serveraktionen: ``ir_cron.cron_name`` wird aus dem Namen der Serveraktion
# berechnet gespeichert und hat die Umstellung auf die englische Quellsprache (19.0.2.0.0) nicht mitgemacht.
# (XML-ID der Serveraktion, bisheriger deutscher Name, neuer englischer Name)
CRONS = [
    ('ir_cron_ansitel_abgleich_ir_actions_server',
     'WB VoIP Ansitel: Abgleich mit der Anrufliste', 'WB VoIP Ansitel: Call list reconciliation'),
]
# Seit 19.0.3.0.0 liegt der Cron in wb_voip_anlagen (Umzug per pre_init_hook vor dieser Migration)
UMGEZOGEN = {'ir_cron_ansitel_abgleich_ir_actions_server': 'ir_cron_abgleich_ir_actions_server'}


def cron_namen_nachziehen(cr):
    """Set ``ir_cron.cron_name`` to the English name where it still has the old German one.

    Idempotent; a name that the customer changed stays. Returns the number of changed crons.
    """
    geaendert = 0
    for xmlid, alt, neu in CRONS:
        cr.execute('''
            UPDATE ir_cron c SET cron_name = %s
              FROM ir_model_data d
             WHERE d.model = 'ir.actions.server'
               AND ((d.module = 'wb_voip_ansitel' AND d.name = %s) OR (d.module = 'wb_voip_anlagen' AND d.name = %s))
               AND c.ir_actions_server_id = d.res_id AND c.cron_name = %s
        ''', [neu, xmlid, UMGEZOGEN.get(xmlid, xmlid), alt])
        geaendert += cr.rowcount
    return geaendert


def migrate(cr, version):
    """Bring the stored cron names in line with the English source."""
    cron_namen_nachziehen(cr)
