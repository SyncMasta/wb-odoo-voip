"""19.0.4.0.0: the forwarding field names of 19.0.2.x are removed.

Saved references to the old names (filters, export templates, window actions, record rules) are switched to the
new names before the old fields disappear from the registry. Server actions with Python code are only reported:
code is never rewritten.
"""
import logging
import re

from lxml import etree
from psycopg2.extras import Json

_logger = logging.getLogger(__name__)

# (model, old field name, new field name); the new fields live in wb_voip_anlagen
UMBENENNUNGEN = [
    ('res.users', 'wb_voip_ansitel_nebenstelle', 'wb_voip_nebenstelle'),
    ('res.users', 'wb_voip_ansitel_tastenleiste', 'wb_voip_tastenleiste'),
    ('wb.voip.anlage', 'ansitel_aktiv', 'adapter_aktiv'),
    ('wb.voip.anlage', 'ansitel_cdr_stand', 'abgleich_stand'),
    ('wb.voip.anlage', 'ansitel_cdr_ab', 'abgleich_ab'),
    ('wb.voip.anlage', 'ansitel_geraet_ids', 'geraet_ids'),
    ('wb.voip.anlage', 'ansitel_interne_ziele', 'interne_ziele'),
    ('wb.voip.anruf', 'wb_voip_cdr_linkedid', 'wb_voip_abgleich_gruppe'),
]
NEU_JE_MODELL = {}
for _modell, _alt, _neu in UMBENENNUNGEN:
    NEU_JE_MODELL.setdefault(_modell, {})[_alt] = _neu
ALTE_NAMEN = sorted({alt for _m, alt, _n in UMBENENNUNGEN})

# Exportpfad ``a/b``, auch mit ``/.id`` am Ende
_EXPORT_PFAD = re.compile(r'(?<![\w/])[A-Za-z_]\w*(?:/\.?[A-Za-z_]\w*)*(?![\w/])')
# Ein Name, gegebenenfalls als Pfad (``a.b`` in Domains, Kontexten, Sortierungen; ``a/b`` in Exporten)
_PFAD = re.compile(r'(?<![\w.])[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*(?![\w.])')
# Grobe Vorprüfung (Teilstring): findet auch ``default_<alt>``
_ALT_TEIL = re.compile('|'.join(map(re.escape, ALTE_NAMEN)))
_ALT_WORT = re.compile(r'\b(?:%s)\b' % '|'.join(map(re.escape, ALTE_NAMEN)))


def _beziehungen(cr):
    """Return ``{(modell, feld): zielmodell}`` of all relational fields."""
    cr.execute("SELECT model, name, relation FROM ir_model_fields WHERE relation IS NOT NULL")
    return {(modell, feld): ziel for modell, feld, ziel in cr.fetchall()}


def _pfad_umschreiben(modell, segmente, beziehungen, wurzeln=None):
    """Return the segments with every old name of the model it belongs to replaced (walking the relations).

    ``wurzeln`` maps a leading name to the model the rest of the path continues with (``user`` -> ``res.users``).
    """
    neu = []
    aktuell = modell
    if wurzeln and len(segmente) > 1 and segmente[0] in wurzeln:
        neu.append(segmente[0])
        aktuell = wurzeln[segmente[0]]
        segmente = segmente[1:]
    for segment in segmente:
        ersatz = NEU_JE_MODELL.get(aktuell, {}).get(segment)
        neu.append(ersatz or segment)
        aktuell = beziehungen.get((aktuell, ersatz or segment)) if aktuell else None
    return neu


def umschreiben(text, modell, beziehungen, trenner='.', wurzeln=None, kontext=False):
    """Replace old field names in ``text`` (domain, context, sort, export path) of ``modell``.

    Only whole names and only where the field belongs to one of the three models: ``x_ansitel_aktiv_neu`` or the
    same name on a foreign model stays untouched. With ``kontext`` the keys ``default_<old>`` are switched too.
    """
    if not text or not modell or not _ALT_TEIL.search(text):
        return text
    alte = NEU_JE_MODELL.get(modell, {})
    if kontext and alte:
        text = re.sub(
            r'(?<!\w)default_(%s)(?!\w)' % '|'.join(map(re.escape, alte)),
            lambda treffer: 'default_' + alte[treffer.group(1)], text)

    def ersetzen(treffer):
        segmente = treffer.group(0).split(trenner)
        return trenner.join(_pfad_umschreiben(modell, segmente, beziehungen, wurzeln))

    muster = _PFAD if trenner == '.' else _EXPORT_PFAD
    return muster.sub(ersetzen, text)


def _tabelle_umschreiben(cr, beziehungen, tabelle, modell_sql, spalten, wurzeln=None):
    """Rewrite ``spalten`` of ``tabelle`` rows; ``modell_sql`` delivers the model name of the row. Return the count."""
    cr.execute(f"SELECT id, {modell_sql} AS modell, {', '.join(spalten)} FROM {tabelle}")  # noqa: S608
    geaendert = 0
    for zeile in cr.fetchall():
        zeilen_id, modell, *werte = zeile
        neue = [umschreiben(wert, modell, beziehungen, wurzeln=wurzeln, kontext=(spalte == 'context'))
                if isinstance(wert, str) else wert for spalte, wert in zip(spalten, werte)]
        if neue != werte:
            zuweisung = ', '.join(f'{spalte} = %s' for spalte in spalten)
            cr.execute(f"UPDATE {tabelle} SET {zuweisung} WHERE id = %s", [*neue, zeilen_id])  # noqa: S608
            geaendert += 1
    return geaendert


# Attribute mit Ausdrücken über Feldnamen (``name``/``for`` sind Feldnamen und werden getrennt behandelt)
_AUSDRUCK_ATTRIBUTE = ('invisible', 'readonly', 'required', 'column_invisible', 'domain', 'context', 'expr',
                       'filter_domain')
# ``domain`` und ``context`` eines Beziehungsfelds gelten für das Zielmodell
_ZIELMODELL_ATTRIBUTE = ('domain', 'context')


def _knoten_umschreiben(knoten, modell, beziehungen):
    """Rewrite old names in an arch node and its children; return the number of changed attributes."""
    anzahl = 0
    if knoten.tag == 'field' and knoten.get('name'):
        feld = knoten.get('name')
        ersatz = NEU_JE_MODELL.get(modell, {}).get(feld)
        if ersatz:
            knoten.set('name', ersatz)
            anzahl += 1
            feld = ersatz
        kind_modell = beziehungen.get((modell, feld))
    else:
        kind_modell = modell
        if knoten.tag == 'label' and knoten.get('for'):
            ersatz = NEU_JE_MODELL.get(modell, {}).get(knoten.get('for'))
            if ersatz:
                knoten.set('for', ersatz)
                anzahl += 1
    for attribut in [*_AUSDRUCK_ATTRIBUTE, *(a for a in knoten.attrib if a.startswith('decoration-'))]:
        wert = knoten.get(attribut)
        if wert:
            ziel = kind_modell if knoten.tag == 'field' and attribut in _ZIELMODELL_ATTRIBUTE else modell
            neu = umschreiben(wert, ziel, beziehungen, kontext=(attribut == 'context'))
            if neu != wert:
                knoten.set(attribut, neu)
                anzahl += 1
    for kind in knoten:
        if isinstance(kind.tag, str):
            anzahl += _knoten_umschreiben(kind, kind_modell, beziehungen)
    return anzahl


def _ansichten_umschreiben(cr, beziehungen):
    """Switch customer views (no XML ID) to the new names; return ``(rewritten, only_named)`` view and node counts.

    Views of modules are only named: their module update replaces them. The model of an inheriting view is that of
    its parent.
    """
    cr.execute("SELECT id, model, inherit_id FROM ir_ui_view")
    kopf = {zeile[0]: zeile for zeile in cr.fetchall()}  # id -> (id, model, inherit_id)

    def modell_von(ansicht_id, tiefe=0):
        zeile = kopf.get(ansicht_id)
        if not zeile or tiefe > 20:
            return None
        return zeile[1] or (modell_von(zeile[2], tiefe + 1) if zeile[2] else None)

    cr.execute("SELECT id, arch_db FROM ir_ui_view WHERE arch_db::text ~ %s", [_ALT_TEIL.pattern])
    kandidaten = cr.fetchall()
    cr.execute("SELECT res_id FROM ir_model_data WHERE model = 'ir.ui.view'")
    modul_ansichten = {zeile[0] for zeile in cr.fetchall()}
    umgeschrieben, knoten, nur_genannt = [], 0, []
    for ansicht_id, arch in kandidaten:
        # arch_db ist übersetzbar: jsonb je Sprache (oder reiner Text)
        sprachen = arch if isinstance(arch, dict) else {None: arch}
        modell = modell_von(ansicht_id)
        neue, anzahl = {}, 0
        for sprache, text in sprachen.items():
            neu_text = text
            if text:
                try:
                    wurzel = etree.fromstring(
                        text.encode(), etree.XMLParser(resolve_entities=False, no_network=True))
                    if ansicht_id not in modul_ansichten:
                        geaendert = _knoten_umschreiben(wurzel, modell, beziehungen)
                        if geaendert:
                            neu_text, anzahl = etree.tostring(wurzel, encoding='unicode'), anzahl + geaendert
                except (etree.XMLSyntaxError, ValueError) as fehler:
                    _logger.warning("wb_voip_ansitel 19.0.4.0.0: view %s could not be read (%s), check it by hand",
                                    ansicht_id, fehler)
                    neu_text = text
            neue[sprache] = neu_text
        if anzahl:
            cr.execute("UPDATE ir_ui_view SET arch_db = %s WHERE id = %s",
                       [Json(neue) if isinstance(arch, dict) else neue[None], ansicht_id])
            umgeschrieben.append(ansicht_id)
            knoten += anzahl
        # Ansichten von Modulen ersetzt deren Update; nur Kundenansichten sind hier offen
        if ansicht_id not in modul_ansichten and any(text and _ALT_WORT.search(text) for text in neue.values()):
            nur_genannt.append(ansicht_id)
    return umgeschrieben, knoten, nur_genannt


def _felder_ids(cr):
    """Return ``{(modell, feldname): id}`` of ``ir_model_fields`` for the old and the new names."""
    namen = [(modell, name) for modell, alt, neu in UMBENENNUNGEN for name in (alt, neu)]
    cr.execute("SELECT model, name, id FROM ir_model_fields WHERE (model, name) IN %s", [tuple(namen)])
    return {(modell, name): feld_id for modell, name, feld_id in cr.fetchall()}


def _relation_umhaengen(cr, tabelle, spalte, abbildung, partner=None):
    """Point rows of ``tabelle.spalte`` from old to new field ids (``abbildung`` ``{alt: neu}``); return the count.

    For a relation table ``partner`` is its other column: a row that already exists for the new field is not doubled
    (the leftover old row is deleted with the old field).
    """
    anzahl = 0
    for alt, neu in abbildung.items():
        doppelt = (f' AND NOT EXISTS (SELECT 1 FROM "{tabelle}" r WHERE r."{partner}" = "{tabelle}"."{partner}" '  # noqa: S608
                   f'AND r."{spalte}" = %s)') if partner else ''
        cr.execute(f'UPDATE "{tabelle}" SET "{spalte}" = %s WHERE "{spalte}" = %s{doppelt}',  # noqa: S608
                   [neu, alt, *([neu] if partner else [])])
        anzahl += cr.rowcount
    return anzahl


def _felder_umhaengen(cr, beziehungen):
    """Keep what Odoo would delete with the old fields: defaults, update actions, automation triggers, manual fields.

    Return the counts. Things that cannot be matched are logged by id, never dropped silently.
    """
    ids = _felder_ids(cr)
    abbildung, ohne_neu = {}, []
    for modell, alt, neu in UMBENENNUNGEN:
        if (modell, alt) in ids:
            if (modell, neu) in ids:
                abbildung[ids[(modell, alt)]] = ids[(modell, neu)]
            else:
                ohne_neu.append(f'{modell}.{alt}')
    if ohne_neu:
        _logger.warning("wb_voip_ansitel 19.0.4.0.0: no new field found for %s; defaults, actions and automations "
                        "on them are lost with the old field", ohne_neu)
    zaehler = {'ir_default': 0, 'ir_act_server': 0, 'base_automation': 0, 'manual_fields': 0}
    if abbildung:
        zaehler['ir_default'] = _relation_umhaengen(cr, 'ir_default', 'field_id', abbildung)
        zaehler['ir_act_server'] = _relation_umhaengen(cr, 'ir_act_server', 'update_field_id', abbildung)
        # Auslösefelder der Automationen: Beziehungstabellen laut ``ir_model_fields`` (nur wenn base_automation da ist)
        cr.execute("""
            SELECT relation_table, column1, column2 FROM ir_model_fields
             WHERE model = 'base.automation' AND ttype = 'many2many' AND relation = 'ir.model.fields'
               AND relation_table IS NOT NULL
        """)
        for tabelle, eigene, fremde in cr.fetchall():
            cr.execute("SELECT to_regclass(%s)", [tabelle])
            if cr.fetchone()[0]:
                zaehler['base_automation'] += _relation_umhaengen(cr, tabelle, fremde, abbildung, partner=eigene)
    # Filterdomänen der Automationen (nur wenn base_automation installiert ist)
    cr.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'base_automation' "
               "AND column_name IN ('filter_domain', 'filter_pre_domain')")
    spalten = [zeile[0] for zeile in cr.fetchall()]
    if spalten:
        zaehler['base_automation'] += _tabelle_umschreiben(
            cr, beziehungen, 'base_automation', '(SELECT model FROM ir_model WHERE id = base_automation.model_id)',
            spalten)
    # Pfad der Aktion „Datensatz aktualisieren“ (von ihrem Modell aus gesehen)
    cr.execute("SELECT a.id, m.model, a.update_path FROM ir_act_server a JOIN ir_model m ON m.id = a.model_id "
               "WHERE a.state = 'object_write' AND a.update_path IS NOT NULL")
    for aktion_id, modell, pfad in cr.fetchall():
        neu = umschreiben(pfad, modell, beziehungen)
        if neu != pfad:
            cr.execute("UPDATE ir_act_server SET update_path = %s WHERE id = %s", [neu, aktion_id])
            zaehler['ir_act_server'] += 1
    # Manuelle Felder: ``related``/``depends`` sind nur Text; ``compute`` (Code) wird nie umgeschrieben
    cr.execute("SELECT id, model, related, depends FROM ir_model_fields WHERE related IS NOT NULL OR depends IS NOT NULL")
    for feld_id, modell, related, depends in cr.fetchall():
        neu_related = umschreiben(related, modell, beziehungen) if related else related
        neu_depends = umschreiben(depends, modell, beziehungen) if depends else depends
        if (neu_related, neu_depends) != (related, depends):
            cr.execute("UPDATE ir_model_fields SET related = %s, depends = %s WHERE id = %s",
                       [neu_related, neu_depends, feld_id])
            zaehler['manual_fields'] += 1
            _logger.info("wb_voip_ansitel 19.0.4.0.0: field %s: related/depends switched to the new names", feld_id)
    cr.execute("SELECT id FROM ir_model_fields WHERE state = 'manual' AND compute IS NOT NULL AND compute ~ %s",
               [_ALT_TEIL.pattern])
    rechnend = [zeile[0] for zeile in cr.fetchall()]
    if rechnend:
        _logger.warning("wb_voip_ansitel 19.0.4.0.0: manual fields compute with code that uses removed names, "
                        "please adapt by hand (field ids %s)", rechnend)
    return zaehler


def migrate(cr, version):
    """Switch saved references from the old to the new field names; report server actions with code."""
    beziehungen = _beziehungen(cr)
    zaehler = {
        'ir_filters': _tabelle_umschreiben(
            cr, beziehungen, 'ir_filters', 'model_id', ['domain', 'context', 'sort']),
        'ir_act_window': _tabelle_umschreiben(
            cr, beziehungen, 'ir_act_window', 'res_model', ['domain', 'context']),
        'ir_rule': _tabelle_umschreiben(
            cr, beziehungen, 'ir_rule', '(SELECT model FROM ir_model WHERE id = ir_rule.model_id)', ['domain_force'],
            wurzeln={'user': 'res.users'}),
    }
    zaehler.update(_felder_umhaengen(cr, beziehungen))
    ansichten, knoten, ansichten_offen = _ansichten_umschreiben(cr, beziehungen)
    zaehler['ir_ui_view'] = len(ansichten)
    if ansichten:
        _logger.info("wb_voip_ansitel 19.0.4.0.0: customer views rewritten (ids %s, %s attributes)", ansichten, knoten)
    if ansichten_offen:
        _logger.warning(
            "wb_voip_ansitel 19.0.4.0.0: views still use removed field names and were not rewritten, please "
            "check them by hand (ids %s)", ansichten_offen)
    # Exporte: der Pfad läuft vom Modell des Exports über Beziehungsfelder, getrennt durch "/"
    cr.execute("""
        SELECT l.id, e.resource, l.name FROM ir_exports_line l JOIN ir_exports e ON e.id = l.export_id
         WHERE l.name ~ %s
    """, [r'\m(%s)\M' % '|'.join(ALTE_NAMEN)])
    zaehler['ir_exports_line'] = 0
    for zeilen_id, modell, name in cr.fetchall():
        neu = umschreiben(name, modell, beziehungen, trenner='/')
        if neu != name:
            cr.execute("UPDATE ir_exports_line SET name = %s WHERE id = %s", [neu, zeilen_id])
            zaehler['ir_exports_line'] += 1
    # Serveraktionen mit Code werden nie umgeschrieben, nur genannt
    cr.execute("SELECT id, code FROM ir_act_server WHERE state = 'code' ORDER BY id")
    betroffen = [aktion_id for aktion_id, code in cr.fetchall() if code and _ALT_WORT.search(code)]
    if betroffen:
        _logger.warning(
            "wb_voip_ansitel 19.0.4.0.0: server actions with code still use removed field names, please adapt "
            "them by hand (ids %s)", betroffen)
    _logger.info(
        "wb_voip_ansitel 19.0.4.0.0: references switched to the new field names: %s; server actions to check: %s",
        zaehler, len(betroffen))
