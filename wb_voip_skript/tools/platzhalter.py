"""Placeholders like ``{name}`` in the HTML text of script steps.

Only a fixed whitelist is supported. Placeholders are replaced in text nodes only, never in tags or
attributes (a contact named ``javascript:…`` must not end up in ``<a href>``); values are inserted as
text and escaped when the HTML is written again. One pass per text node (no ``str.format``, no
``eval``), so values containing ``{...}`` are never expanded again.
"""
import re

from lxml import etree, html
from markupsafe import Markup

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
# Hülle um das Fragment beim Parsen; Name ohne Bedeutung für die Anzeige
_HUELLE = 'div'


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
            return _feldwert(datensaetze[quelle], feld)
        if name in EXTRAS:
            wert = extras.get(name)
            return wert if isinstance(wert, str) else ''
        return ''

    def _ersetzt(text):
        # Ein Durchlauf: eingesetzte Werte werden nicht erneut untersucht
        return _MUSTER.sub(_wert, text) if text else text

    # Gemeinsamer Elternknoten, damit auch Text vor dem ersten Element ein Textknoten ist
    wurzel = html.fragment_fromstring(str(text_html), create_parent=_HUELLE)
    for knoten in wurzel.iter():
        # Kommentare und Verarbeitungsanweisungen sind kein angezeigter Text
        if isinstance(knoten.tag, str):
            knoten.text = _ersetzt(knoten.text)
        if knoten is not wurzel:
            knoten.tail = _ersetzt(knoten.tail)
    # Werte werden hier als Text escaped; Attribute bleiben unverändert
    ergebnis = etree.tostring(wurzel, encoding='unicode', method='html')
    return Markup(ergebnis[len(_HUELLE) + 2:-(len(_HUELLE) + 3)])
