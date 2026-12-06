from odoo import SUPERUSER_ID, api

# Deutsche Gruppennamen vor 19.0.1.1.1: (XML-ID, bisher ausgeliefert, neu). Seit 19.0.1.1.1 steht das Recht
# vor der Gruppe, der Präfix entfällt. Ein Update lädt die de.po ohne Überschreiben, deshalb hier.
NAMEN = [
    ('wb_voip_kampagne.group_agent', 'WB VoIP Anruflisten: Agent', 'Agent'),
    ('wb_voip_kampagne.group_manager', 'WB VoIP Anruflisten: Verwalter', 'Verwalter'),
]


def gruppennamen_umstellen(env):
    """Replace the shipped German group names by the short ones; custom names stay.

    Only a German name that still equals the old shipped value is changed. Written as SQL on
    the ``de_DE`` key alone: an ORM write in German would also overwrite ``en_US`` in databases
    without English. Returns the number of changed groups.
    """
    geaendert = 0
    for xmlid, alt, neu in NAMEN:
        gruppe = env.ref(xmlid, raise_if_not_found=False)
        if not gruppe:
            continue
        gruppe.flush_recordset(['name'])
        env.cr.execute("""
            UPDATE res_groups SET name = jsonb_set(name, '{de_DE}', to_jsonb(%s::text))
             WHERE id = %s AND name->>'de_DE' = %s
        """, [neu, gruppe.id, alt])
        geaendert += env.cr.rowcount
        gruppe.invalidate_recordset(['name'])
    return geaendert


def migrate(cr, version):
    """Shorten the German group names (the privilege now stands in front of them)."""
    gruppennamen_umstellen(api.Environment(cr, SUPERUSER_ID, {}))
