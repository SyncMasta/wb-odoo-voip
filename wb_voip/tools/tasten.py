"""Keyboard shortcuts of the softphone: defaults, notation and checks.

The browser side (``static/src/tasten/tastenkuerzel.js``) keeps the same lists; the test
``test_tasten`` compares both so they cannot drift apart.
"""
import re

# Befehle der Schnittstelle (Task 1) plus die Favoriten-Plätze 1 bis 9
BEFEHLE = ('annehmen', 'auflegen', 'halten', 'stumm', 'uebergabe', 'softphone')
FAVORIT_PLAETZE = 9
FAVORIT_BEFEHLE = tuple(f'favorit_{n}' for n in range(1, FAVORIT_PLAETZE + 1))
ALLE_BEFEHLE = BEFEHLE + FAVORIT_BEFEHLE

# Höchstens so viele eigene Einträge (es gibt nur 15 Befehle; die Grenze fängt Müll ab)
MAX_EINTRAEGE = 20

# Standardbelegung. Gewählt so, dass kein Standardkürzel von Odoo (Alt+Shift+Buchstabe, Alt+Buchstabe)
# oder vom Browser überschrieben wird; Favoriten liegen auf Strg+Umschalt+Ziffer, weil Alt+Umschalt+4
# in Odoo-Buchhaltungsformularen belegt ist.
STANDARD = {
    'annehmen': 'Alt+Shift+Y',
    'auflegen': 'Alt+Shift+E',
    'halten': 'Alt+Shift+H',
    'stumm': 'Alt+Shift+S',
    'uebergabe': 'Alt+Shift+R',
    'softphone': 'Alt+Shift+P',
    **{f'favorit_{n}': f'Ctrl+Shift+{n}' for n in range(1, FAVORIT_PLAETZE + 1)},
}

# Schreibweise: Ctrl, Alt, Shift, Meta in dieser Reihenfolge, dann die Taste
_KUERZEL = re.compile(r'(Ctrl\+)?(Alt\+)?(Shift\+)?(Meta\+)?([A-Z0-9]|F(?:[1-9]|1[0-2]))')

# Tasten, die der Browser oder das Betriebssystem belegt
RESERVIERT_BROWSER = frozenset({
    'F1', 'F3', 'F5', 'F6', 'F10', 'F11', 'F12', 'Alt+F4',
    'Ctrl+R', 'Ctrl+W', 'Ctrl+T', 'Ctrl+N', 'Ctrl+L', 'Ctrl+Q', 'Ctrl+F5',
    'Ctrl+Shift+R', 'Ctrl+Shift+N', 'Ctrl+Shift+T', 'Ctrl+Shift+W', 'Ctrl+Shift+Q',
    # Lesezeichenleiste, Lesezeichen, Profil, Downloads (Firefox), Verlauf löschen, Caret-Browsing
    'Ctrl+Shift+B', 'Ctrl+Shift+O', 'Ctrl+Shift+M', 'Ctrl+Shift+Y', 'Ctrl+Shift+Delete', 'F7',
    # Bearbeiten, Suchen, Drucken, Lesezeichen, Verlauf, Downloads usw.
    'Ctrl+C', 'Ctrl+V', 'Ctrl+X', 'Ctrl+A', 'Ctrl+Z', 'Ctrl+Y', 'Ctrl+S', 'Ctrl+P', 'Ctrl+F',
    'Ctrl+D', 'Ctrl+H', 'Ctrl+J', 'Ctrl+U', 'Ctrl+O', 'Ctrl+B', 'Ctrl+E', 'Ctrl+G', 'Ctrl+I',
    'Ctrl+M',
    # Tab-Wechsel
    'Ctrl+0', 'Ctrl+1', 'Ctrl+2', 'Ctrl+3', 'Ctrl+4', 'Ctrl+5', 'Ctrl+6', 'Ctrl+7', 'Ctrl+8', 'Ctrl+9',
    # Entwicklerwerkzeuge
    'Ctrl+Shift+I', 'Ctrl+Shift+J', 'Ctrl+Shift+C', 'Ctrl+Shift+P',
    # macOS
    'Meta+C', 'Meta+V', 'Meta+Q', 'Meta+L', 'Meta+D',
})

# Kürzel, die Odoo selbst belegt (Befehlspalette, Alt+Umschalt-Knöpfe der Standardansichten)
RESERVIERT_ODOO = frozenset({
    'Ctrl+K',
    *(f'Alt+Shift+{t}' for t in 'ACDGIMNOQTUVX4'),
})

_ALT_EINZELN = re.compile(r'Alt\+[A-Z0-9]')


def kuerzel_gueltig(kuerzel):
    """Return True if ``kuerzel`` is written in the canonical notation and usable."""
    treffer = isinstance(kuerzel, str) and _KUERZEL.fullmatch(kuerzel)
    if not treffer:
        return False
    ctrl, alt, _shift, meta, taste = treffer.groups()
    # Ohne Strg, Alt oder Meta würde eine Buchstabentaste das Tippen stören; Funktionstasten dürfen allein stehen
    return bool(ctrl or alt or meta) or taste.startswith('F') and len(taste) > 1


def kuerzel_reserviert(kuerzel):
    """Return ``'browser'``, ``'altgr'``, ``'odoo'`` or ``None`` for a valid shortcut."""
    # Ctrl+Alt ist AltGr auf deutschen Tastaturen: Annehmen/Auflegen würden Zeichen wie „@“ verschlucken
    if kuerzel.startswith('Ctrl+Alt+'):
        return 'altgr'
    if kuerzel in RESERVIERT_BROWSER:
        return 'browser'
    # Alt+Buchstabe/Ziffer sind die Zugriffstasten der Odoo-Oberfläche
    if kuerzel in RESERVIERT_ODOO or _ALT_EINZELN.fullmatch(kuerzel):
        return 'odoo'
    return None


def belegung(eigene):
    """Return the effective assignment: defaults overridden by the user's own entries."""
    return {**STANDARD, **(eigene or {})}


def kurz(wert, grenze=40):
    """Return ``wert`` as text, cut to ``grenze`` characters, for error messages."""
    text = str(wert)
    return text if len(text) <= grenze else text[:grenze] + '…'
