"""Helpers for guarded fields: only real changes count."""
from odoo import fields


def _normalisiert(feld, wert):
    """Return ``wert`` in a comparable form for ``feld`` (write value or current value)."""
    if feld.type == 'many2one':
        if hasattr(wert, 'id'):
            wert = wert.id
        elif isinstance(wert, (list, tuple)):
            wert = wert[0] if wert else False
        return wert or False
    if feld.type == 'date':
        return fields.Date.to_date(wert) or False
    if feld.type == 'datetime':
        return fields.Datetime.to_datetime(wert) or False
    if feld.type == 'boolean':
        return bool(wert)
    return wert or False


def geaenderte_felder(datensaetze, vals, felder):
    """Return the names of ``felder`` in ``vals`` whose value differs on at least one record.

    Contact merges and full re-imports write unchanged values; such writes are no change and must
    not be refused.
    """
    # sudo: nur der aktuelle Wert wird zum Vergleich gelesen, nichts geht an den Aufrufer
    datensaetze = datensaetze.sudo()
    geaendert = set()
    for name in set(vals) & set(felder):
        feld = datensaetze._fields[name]
        neu = _normalisiert(feld, vals[name])
        if any(_normalisiert(feld, satz[name]) != neu for satz in datensaetze):
            geaendert.add(name)
    return geaendert
