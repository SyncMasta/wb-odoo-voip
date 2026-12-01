"""19.0.4.0.0: the forwarding field names of 19.0.2.x are removed.

Saved references to the old names (filters, export templates, window actions, record rules) are switched to the
new names before the old fields disappear from the registry. Server actions with Python code are only reported:
code is never rewritten.
"""
import logging
import re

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

# Ein Name, gegebenenfalls als Pfad (``a.b`` in Domains, Kontexten, Sortierungen; ``a/b`` in Exporten)
_PFAD = re.compile(r'(?<![\w.])[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*(?![\w.])')
_ALT_WORT = re.compile(r'\b(?:%s)\b' % '|'.join(map(re.escape, ALTE_NAMEN)))


def _beziehungen(cr):
    """Return ``{(modell, feld): zielmodell}`` of all relational fields."""
    cr.execute("SELECT model, name, relation FROM ir_model_fields WHERE relation IS NOT NULL")
    return {(modell, feld): ziel for modell, feld, ziel in cr.fetchall()}


def _pfad_umschreiben(modell, segmente, beziehungen):
    """Return the segments with every old name of the model it belongs to replaced (walking the relations)."""
    neu = []
    aktuell = modell
    for segment in segmente:
        ersatz = NEU_JE_MODELL.get(aktuell, {}).get(segment)
        neu.append(ersatz or segment)
        aktuell = beziehungen.get((aktuell, ersatz or segment)) if aktuell else None
    return neu


def umschreiben(text, modell, beziehungen, trenner='.'):
    """Replace old field names in ``text`` (domain, context, sort, export path) of ``modell``.

    Only whole names and only where the field belongs to one of the three models: ``x_ansitel_aktiv_neu`` or the
    same name on a foreign model stays untouched.
    """
    if not text or not modell or not _ALT_WORT.search(text):
        return text

    def ersetzen(treffer):
        segmente = treffer.group(0).split(trenner)
        return trenner.join(_pfad_umschreiben(modell, segmente, beziehungen))

    muster = _PFAD if trenner == '.' else re.compile(r'(?<![\w/])[A-Za-z_]\w*(?:/[A-Za-z_]\w*)*(?![\w/])')
    return muster.sub(ersetzen, text)


def _tabelle_umschreiben(cr, beziehungen, tabelle, modell_sql, spalten, nur_modell=None):
    """Rewrite ``spalten`` of ``tabelle`` rows; ``modell_sql`` delivers the model name of the row. Return the count."""
    cr.execute(f"SELECT id, {modell_sql} AS modell, {', '.join(spalten)} FROM {tabelle}")  # noqa: S608
    geaendert = 0
    for zeile in cr.fetchall():
        zeilen_id, modell, *werte = zeile
        neue = [umschreiben(wert, modell, beziehungen) if isinstance(wert, str) else wert for wert in werte]
        if neue != werte:
            zuweisung = ', '.join(f'{spalte} = %s' for spalte in spalten)
            cr.execute(f"UPDATE {tabelle} SET {zuweisung} WHERE id = %s", [*neue, zeilen_id])  # noqa: S608
            geaendert += 1
    return geaendert


def migrate(cr, version):
    """Switch saved references from the old to the new field names; report server actions with code."""
    beziehungen = _beziehungen(cr)
    zaehler = {
        'ir_filters': _tabelle_umschreiben(
            cr, beziehungen, 'ir_filters', 'model_id', ['domain', 'context', 'sort']),
        'ir_act_window': _tabelle_umschreiben(
            cr, beziehungen, 'ir_act_window', 'res_model', ['domain', 'context']),
        'ir_rule': _tabelle_umschreiben(
            cr, beziehungen, 'ir_rule', '(SELECT model FROM ir_model WHERE id = ir_rule.model_id)', ['domain_force']),
    }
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
