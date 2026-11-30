"""Take over the data of ``wb_voip_ansitel`` 19.0.2.x on the first install of ``wb_voip_anlagen``.

Up to 19.0.2.x the quick keys, devices and the call list reconciliation lived in ``wb_voip_ansitel``.
``wb_voip_ansitel`` 19.0.3.0.0 depends on this module; updating it installs this module first, and
``pre_init_hook`` runs before its models are loaded:

1. renames the columns (``ALTER TABLE … RENAME COLUMN``),
2. renames the fields in ``ir_model_fields``,
3. moves the XML ids (models, fields, selections, constraints, access rights, keys, cron, views)
   to ``wb_voip_anlagen``, so that Odoo's clean-up at the end of the update finds no orphans and
   drops neither tables nor columns,
4. renames the system parameter for forwarding abroad,
5. renames the unique index and constraint,
6. sets ``adapter_typ = 'ansitel'`` where the Ansitel interface was set up.

Installing this module loads its data in install mode, which overwrites the delivered keys and the
cron even though they are ``noupdate``. ``pre_init_hook`` therefore remembers their values and
``post_init_hook`` writes them back. Without the old columns (fresh install) both do nothing. Only
counters go to the log.
"""
import logging

from psycopg2.extras import Json

from odoo.addons.base.models.ir_model import field_xmlid, selection_xmlid
from odoo.tools import sql

_logger = logging.getLogger(__name__)

ALT = 'wb_voip_ansitel'
NEU = 'wb_voip_anlagen'
# Woran der alte Stand zu erkennen ist
MERKMAL = ('res_users', 'wb_voip_ansitel_nebenstelle')

# Felder, die umziehen: (Modell, alter Name, neuer Name); gleicher Name = nur der Besitz wechselt
FELDER = [
    ('res.users', 'wb_voip_ansitel_nebenstelle', 'wb_voip_nebenstelle'),
    ('res.users', 'wb_voip_ansitel_tastenleiste', 'wb_voip_tastenleiste'),
    ('res.users', 'wb_voip_handy', 'wb_voip_handy'),
    ('wb.voip.anlage', 'ansitel_aktiv', 'adapter_aktiv'),
    ('wb.voip.anlage', 'ansitel_cdr_stand', 'abgleich_stand'),
    ('wb.voip.anlage', 'ansitel_cdr_ab', 'abgleich_ab'),
    ('wb.voip.anlage', 'ansitel_geraet_ids', 'geraet_ids'),
    ('wb.voip.anlage', 'ansitel_interne_ziele', 'interne_ziele'),
    ('wb.voip.anruf', 'wb_voip_cdr_linkedid', 'wb_voip_abgleich_gruppe'),
    ('wb.voip.anruf', 'wb_voip_herkunft', 'wb_voip_herkunft'),
    ('wb.voip.anruf', 'wb_voip_geraet', 'wb_voip_geraet'),
    ('wb.voip.anruf', 'wb_voip_bemerkung_hash', 'wb_voip_bemerkung_hash'),
]
# Modelle, die ganz umziehen (Tabelle bleibt)
MODELLE = ('wb.voip.taste', 'wb.voip.geraet')
# Unique-Index und Constraint: (Art, Tabelle, alter Name, neuer Name), dazu der Index der Spalte
DB_OBJEKTE = [
    ('index', 'res_users', 'res_users_wb_voip_ansitel_nebenstelle_eindeutig',
     'res_users_wb_voip_nebenstelle_je_anlage'),
    ('constraint', 'wb_voip_anruf', 'wb_voip_anruf_wb_voip_cdr_linkedid_je_benutzer',
     'wb_voip_anruf_wb_voip_abgleich_gruppe_je_benutzer'),
    ('index', 'wb_voip_anruf', 'wb_voip_anruf__wb_voip_cdr_linkedid_index',
     'wb_voip_anruf__wb_voip_abgleich_gruppe_index'),
]
# Neue Namen der Einträge in ir_model_constraint (Unique-Index und Constraint; der Spaltenindex hat keinen)
CONSTRAINT_NAMEN = ('res_users_wb_voip_nebenstelle_je_anlage', 'wb_voip_anruf_wb_voip_abgleich_gruppe_je_benutzer')
# Übrige XML-IDs (Daten, Ansichten, Aktionen, Menüs): alter Name -> neuer Name
XMLIDS = {
    'taste_ab': 'taste_ab',
    'taste_handy': 'taste_handy',
    'taste_dnd': 'taste_dnd',
    'ir_cron_ansitel_abgleich': 'ir_cron_abgleich',
    'ir_cron_ansitel_abgleich_ir_actions_server': 'ir_cron_abgleich_ir_actions_server',
    'wb_voip_taste_view_list': 'wb_voip_taste_view_list',
    'wb_voip_taste_view_form': 'wb_voip_taste_view_form',
    'wb_voip_taste_action': 'wb_voip_taste_action',
    'wb_voip_menu_taste': 'wb_voip_menu_taste',
    'wb_voip_geraet_view_list': 'wb_voip_geraet_view_list',
    'wb_voip_geraet_view_form': 'wb_voip_geraet_view_form',
    'wb_voip_geraet_view_search': 'wb_voip_geraet_view_search',
    'wb_voip_geraet_action': 'wb_voip_geraet_action',
    'wb_voip_menu_geraet': 'wb_voip_menu_geraet',
}
PARAMETER = [('wb_voip_ansitel.ausland_erlaubt', 'wb_voip_anlagen.ausland_erlaubt')]

# Ausgelieferte Tasten und Cron: diese Spalten setzt die Erstinstallation neu, der Hook stellt sie wieder her
TASTEN = ('taste_ab', 'taste_handy', 'taste_dnd')
TASTEN_SPALTEN = ('name', 'sequence', 'icon', 'art', 'ab_modus', 'ab_sekunden', 'ziel_art', 'ziel', 'active')
CRON_SPALTEN = ('interval_number', 'interval_type', 'active')
# Ausgelieferte Namen des alten Crons: sie weichen dem neuen Namen, ein eigener Name bleibt
CRON_NAMEN_AUSGELIEFERT = ('WB VoIP Ansitel: Call list reconciliation',
                           'WB VoIP Ansitel: Abgleich mit der Anrufliste')

class UmzugFehler(Exception):
    """The old state cannot be taken over without losing data; the install stops (nothing is changed)."""


# Zwischen pre_init_hook und post_init_hook (derselbe Prozess, dieselbe Transaktion) je Datenbank
_SICHERUNG = {}


def _tabelle(modell):
    return modell.replace('.', '_')


def _xmlid_name(volle_id):
    return volle_id.split('.', 1)[1]


def _modul_id(cr, name):
    cr.execute("SELECT id FROM ir_module_module WHERE name = %s", [name])
    zeile = cr.fetchone()
    return zeile[0] if zeile else None


def _objekt_da(cr, name):
    cr.execute("SELECT 1 FROM pg_class WHERE relname = %s", [name])
    return bool(cr.fetchone())


def _constraint_da(cr, tabelle, name):
    cr.execute("SELECT 1 FROM pg_constraint WHERE conname = %s AND conrelid = %s::regclass", [name, tabelle])
    return bool(cr.fetchone())


def _res_id(cr, modul, name):
    cr.execute("SELECT res_id FROM ir_model_data WHERE module = %s AND name = %s", [modul, name])
    zeile = cr.fetchone()
    return zeile[0] if zeile else None


def _sichern(cr):
    """Remember the values of the delivered keys and the cron before install mode overwrites them."""
    tasten = {}
    for xmlid in TASTEN:
        res_id = _res_id(cr, ALT, xmlid)
        if not res_id:
            continue
        spalten = [s for s in TASTEN_SPALTEN if sql.column_exists(cr, 'wb_voip_taste', s)]
        cr.execute(f'SELECT {", ".join(spalten)} FROM wb_voip_taste WHERE id = %s', [res_id])
        zeile = cr.fetchone()
        if zeile:
            tasten[res_id] = dict(zip(spalten, zeile))
    cron = None
    cron_id = _res_id(cr, ALT, 'ir_cron_ansitel_abgleich')
    if cron_id:
        cr.execute(f'SELECT {", ".join(CRON_SPALTEN)}, ir_actions_server_id FROM ir_cron WHERE id = %s',
                   [cron_id])
        zeile = cr.fetchone()
        if zeile:
            cron = {'id': cron_id, 'werte': dict(zip(CRON_SPALTEN, zeile[:-1])), 'name': None}
            cr.execute("SELECT name FROM ir_act_server WHERE id = %s", [zeile[-1]])
            name = (cr.fetchone() or [None])[0] or {}
            if name.get('en_US') in CRON_NAMEN_AUSGELIEFERT:
                # ausgeliefert: neuer Name; alte Übersetzungen weg, damit die neuen geladen werden
                cr.execute("UPDATE ir_act_server SET name = jsonb_build_object('en_US', name->>'en_US') "
                           "WHERE id = %s", [zeile[-1]])
            else:
                cron['name'] = name
    _SICHERUNG[cr.dbname] = {'tasten': tasten, 'cron': cron}
    return len(tasten) + bool(cron)


def pre_init_hook(env):
    """Move the data of ``wb_voip_ansitel`` 19.0.2.x to this module (see module docstring)."""
    cr = env.cr
    env.flush_all()
    _SICHERUNG.pop(cr.dbname, None)
    if not sql.column_exists(cr, *MERKMAL):
        _logger.info("[wb_voip_anlagen] Umzug: kein Bestand aus wb_voip_ansitel, nichts zu tun")
        return
    neu_id = _modul_id(cr, NEU)
    zaehler = dict.fromkeys(
        ('spalten', 'felder', 'xmlids', 'constraints', 'objekte', 'parameter', 'anlagen', 'gesichert'), 0)
    # Gibt es alte und neue Spalte, bricht der Umzug ab (bevor er etwas ändert): Odoo nutzte sonst die
    # neue, leere Spalte und die Werte blieben unbemerkt in der alten
    doppelt = [f'{_tabelle(modell)}.{alt}/{neu}' for modell, alt, neu in FELDER
               if alt != neu and sql.column_exists(cr, _tabelle(modell), alt)
               and sql.column_exists(cr, _tabelle(modell), neu)]
    if doppelt:
        raise UmzugFehler(
            "wb_voip_anlagen: cannot take over wb_voip_ansitel, old and new columns both exist: %s. "
            "Move the values into the new column and drop the old one, then install again." % ', '.join(doppelt))
    zaehler['gesichert'] = _sichern(cr)

    # 1. Spalten
    for modell, alt, neu in FELDER:
        tabelle = _tabelle(modell)
        if alt == neu or not sql.column_exists(cr, tabelle, alt):
            continue
        sql.rename_column(cr, tabelle, alt, neu)
        zaehler['spalten'] += 1

    # 2. Felder (umbenannte: alte Übersetzungen der Bezeichnung weg, die neuen kommen aus de.po)
    for modell, alt, neu in FELDER:
        if alt == neu:
            continue
        cr.execute("""
            UPDATE ir_model_fields
               SET name = %s,
                   field_description = jsonb_build_object('en_US', field_description->>'en_US'),
                   help = CASE WHEN help IS NULL THEN NULL ELSE jsonb_build_object('en_US', help->>'en_US') END
             WHERE model = %s AND name = %s
               AND NOT EXISTS (SELECT 1 FROM ir_model_fields WHERE model = %s AND name = %s)
        """, [neu, modell, alt, modell, neu])
        zaehler['felder'] += cr.rowcount

    # 3. XML-IDs
    paare = [(modell, neu) for modell, _alt, neu in FELDER]

    def gehoert_dazu(modell, feld):
        return modell in MODELLE or (modell, feld) in paare

    def verschieben(imd_id, name):
        cr.execute("""
            UPDATE ir_model_data SET module = %s, name = %s
             WHERE id = %s AND NOT EXISTS (SELECT 1 FROM ir_model_data WHERE module = %s AND name = %s)
        """, [NEU, name, imd_id, NEU, name])
        zaehler['xmlids'] += cr.rowcount

    cr.execute("""
        SELECT d.id, d.name FROM ir_model_data d
          JOIN ir_model m ON m.id = d.res_id
         WHERE d.module = %s AND d.model = 'ir.model' AND m.model IN %s
    """, [ALT, MODELLE])
    for imd_id, name in cr.fetchall():
        verschieben(imd_id, name)

    cr.execute("""
        SELECT d.id, f.model, f.name FROM ir_model_data d
          JOIN ir_model_fields f ON f.id = d.res_id
         WHERE d.module = %s AND d.model = 'ir.model.fields'
    """, [ALT])
    for imd_id, modell, feld in cr.fetchall():
        if gehoert_dazu(modell, feld):
            verschieben(imd_id, _xmlid_name(field_xmlid(NEU, modell, feld)))

    cr.execute("""
        SELECT d.id, f.model, f.name, s.value FROM ir_model_data d
          JOIN ir_model_fields_selection s ON s.id = d.res_id
          JOIN ir_model_fields f ON f.id = s.field_id
         WHERE d.module = %s AND d.model = 'ir.model.fields.selection'
    """, [ALT])
    for imd_id, modell, feld, wert in cr.fetchall():
        if gehoert_dazu(modell, feld):
            verschieben(imd_id, _xmlid_name(selection_xmlid(NEU, modell, feld, wert)))

    cr.execute("""
        SELECT d.id, d.name FROM ir_model_data d
          JOIN ir_model_access a ON a.id = d.res_id
          JOIN ir_model m ON m.id = a.model_id
         WHERE d.module = %s AND d.model = 'ir.model.access' AND m.model IN %s
    """, [ALT, MODELLE])
    for imd_id, name in cr.fetchall():
        verschieben(imd_id, name)

    for alt, neu in XMLIDS.items():
        cr.execute("SELECT id FROM ir_model_data WHERE module = %s AND name = %s", [ALT, alt])
        zeile = cr.fetchone()
        if zeile:
            verschieben(zeile[0], neu)

    # 5. Unique-Index, Constraint und Index der Spalte umbenennen (vor dem Umhängen der Einträge)
    for art, tabelle, alt, neu in DB_OBJEKTE:
        if art == 'constraint':
            if _constraint_da(cr, tabelle, alt) and not _objekt_da(cr, neu):
                cr.execute(f'ALTER TABLE "{tabelle}" RENAME CONSTRAINT "{alt}" TO "{neu}"')
                zaehler['objekte'] += 1
        elif _objekt_da(cr, alt) and not _objekt_da(cr, neu):
            cr.execute(f'ALTER INDEX "{alt}" RENAME TO "{neu}"')
            zaehler['objekte'] += 1
        cr.execute("UPDATE ir_model_constraint SET name = %s WHERE name = %s "
                   "AND NOT EXISTS (SELECT 1 FROM ir_model_constraint WHERE name = %s)", [neu, alt, neu])

    # Constraints (auch Fremdschlüssel der beiden Tabellen) gehören jetzt diesem Modul: Odoo entfernt sie
    # sonst bei einer Deinstallation von wb_voip_ansitel
    alt_id = _modul_id(cr, ALT)
    if alt_id and neu_id:
        cr.execute("""
            UPDATE ir_model_constraint c SET module = %s
             WHERE c.module = %s
               AND (c.model IN (SELECT id FROM ir_model WHERE model IN %s) OR c.name IN %s)
               AND NOT EXISTS (SELECT 1 FROM ir_model_constraint o WHERE o.name = c.name AND o.module = %s)
        """, [neu_id, alt_id, MODELLE, CONSTRAINT_NAMEN, neu_id])
        zaehler['constraints'] = cr.rowcount
        cr.execute("""
            SELECT d.id, c.name FROM ir_model_data d
              JOIN ir_model_constraint c ON c.id = d.res_id
             WHERE d.module = %s AND d.model = 'ir.model.constraint' AND c.module = %s
        """, [ALT, neu_id])
        for imd_id, name in cr.fetchall():
            verschieben(imd_id, f'constraint_{name}')

    # 4. Systemparameter
    for alt, neu in PARAMETER:
        cr.execute("""
            UPDATE ir_config_parameter SET key = %s
             WHERE key = %s AND NOT EXISTS (SELECT 1 FROM ir_config_parameter WHERE key = %s)
        """, [neu, alt, neu])
        zaehler['parameter'] += cr.rowcount

    # 6. Schnittstelle der Anlage: Ansitel, wo sie eingerichtet war
    cr.execute("ALTER TABLE wb_voip_anlage ADD COLUMN IF NOT EXISTS adapter_typ varchar")
    bedingung = ['adapter_aktiv IS TRUE'] if sql.column_exists(cr, 'wb_voip_anlage', 'adapter_aktiv') else []
    if sql.column_exists(cr, 'wb_voip_anlage', 'ansitel_api_url'):
        bedingung.append("COALESCE(ansitel_api_url, '') != ''")
    if bedingung:
        cr.execute(f"UPDATE wb_voip_anlage SET adapter_typ = 'ansitel' "
                   f"WHERE adapter_typ IS NULL AND ({' OR '.join(bedingung)})")
        zaehler['anlagen'] = cr.rowcount

    _logger.info("[wb_voip_anlagen] Umzug aus wb_voip_ansitel: %s",
                 ', '.join(f'{name} {anzahl}' for name, anzahl in zaehler.items()))


def post_init_hook(env):
    """Write back the values of the delivered keys and the cron remembered by ``pre_init_hook``."""
    cr = env.cr
    sicherung = _SICHERUNG.pop(cr.dbname, None)
    if not sicherung:
        return
    # Die Daten der Installation liegen evtl. noch im ORM-Cache: erst schreiben, sonst überschreibt der
    # spätere Flush die hier wiederhergestellten Werte
    env.flush_all()
    for taste_id, werte in sicherung['tasten'].items():
        spalten = list(werte)
        zuweisung = ', '.join(f'"{spalte}" = %s' for spalte in spalten)
        cr.execute(f'UPDATE wb_voip_taste SET {zuweisung} WHERE id = %s',
                   [Json(werte[s]) if isinstance(werte[s], dict) else werte[s] for s in spalten] + [taste_id])
    cron = sicherung['cron']
    if cron:
        werte = cron['werte']
        zuweisung = ', '.join(f'"{spalte}" = %s' for spalte in werte)
        cr.execute(f'UPDATE ir_cron SET {zuweisung} WHERE id = %s', [*werte.values(), cron['id']])
        if cron['name']:
            cr.execute("""
                UPDATE ir_act_server a SET name = %s FROM ir_cron c
                 WHERE c.id = %s AND a.id = c.ir_actions_server_id
            """, [Json(cron['name']), cron['id']])
            cr.execute("UPDATE ir_cron SET cron_name = %s WHERE id = %s",
                       [cron['name'].get('en_US'), cron['id']])
    env.invalidate_all()
    _logger.info("[wb_voip_anlagen] Umzug: %s Tasten und %s Cron wiederhergestellt",
                 len(sicherung['tasten']), int(bool(cron)))
