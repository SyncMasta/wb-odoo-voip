"""Placeholders like ``{name}`` in the HTML text of script steps.

Only a fixed whitelist is supported; every value is HTML-escaped and inserted in a single pass
(no ``str.format``, no ``eval``), so values containing ``{...}`` are never expanded again.
"""
import re

from markupsafe import Markup, escape

# Platzhalter → (Datensatz, Feld); nur diese Felder werden je gelesen
FELDER = {
    'vorname': ('partner', 'firstname'),
    'nachname': ('partner', 'lastname'),
    'name': ('partner', 'name'),
    'vorgang': ('lead', 'name'),
    'firma': ('lead', 'partner_name'),
}
# Werte, die der Aufrufer selbst liefert (Name des Agenten, der Anrufliste)
EXTRAS = frozenset({'agent', 'liste'})

_MUSTER = re.compile(r'\{([A-Za-z_]{1,40})\}')


def _feldwert(datensatz, feld):
    """Return the field value if the *current user* may read it, else ''."""
    if not datensatz or len(datensatz) != 1 or feld not in datensatz._fields:
        return ''
    # Nie mit Superuser-Rechten lesen: Prüfung immer für den Benutzer des Datensatzes
    datensatz = datensatz.sudo(False)
    if not datensatz.has_access('read'):
        return ''
    if not datensatz._has_field_access(datensatz._fields[feld], 'read'):
        return ''
    wert = datensatz[feld]
    return wert if isinstance(wert, str) else ''


def ersetzen(text_html, lead, partner, extras):
    """Return ``text_html`` (already sanitized HTML) with known placeholders replaced.

    :param lead: ``crm.lead`` record in the user's environment, or ``None``
    :param partner: ``res.partner`` record in the user's environment, or ``None``
    :param extras: dict with optional ``agent`` and ``liste`` strings
    :return: ``Markup``; unknown or unreadable placeholders become empty
    """
    if not text_html:
        return Markup('')
    datensaetze = {'lead': lead, 'partner': partner}
    extras = extras or {}

    def _wert(treffer):
        name = treffer.group(1).lower()
        if name in FELDER:
            quelle, feld = FELDER[name]
            return str(escape(_feldwert(datensaetze[quelle], feld)))
        if name in EXTRAS:
            wert = extras.get(name)
            return str(escape(wert)) if isinstance(wert, str) else ''
        return ''

    # Ein Durchlauf: eingesetzte Werte werden nicht erneut untersucht
    return Markup(_MUSTER.sub(_wert, str(text_html)))
