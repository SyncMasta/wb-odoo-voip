"""Conditions of call scripts: a small JSON tree, evaluated by walking dicts (never ``eval``).

Format::

    {"und": [<node>, ...]}
    {"oder": [<node>, ...]}
    {"frage": <question key>, "op": <op>, "wert": <value>}

This module is authoritative; ``static/src/bedingung.js`` mirrors ``pruefen`` for display only and
must behave identically. Change both together.
"""
import math
import re

from odoo.exceptions import ValidationError
from odoo.tools.translate import LazyTranslate

# Ohne Anfrage-Kontext (Tests, Cron) still auf Englisch statt Warnung mit Stack
_lt = LazyTranslate(__name__, default_lang='en_US')

# Grenzen gegen zu große oder zu tiefe Bäume (Speicher, Rekursion, Rechenzeit)
MAX_TIEFE = 5
MAX_KNOTEN = 50
MAX_TEXT = 200
MAX_LISTE = 50
MAX_KEY = 64
# Ganze Zahlen nur im Bereich, den JavaScript exakt darstellt (sonst wertet der Spiegel anders aus)
MAX_GANZZAHL = 2 ** 53 - 1

OPS_VERGLEICH = frozenset({'gleich', 'ungleich', 'groesser', 'kleiner', 'enthaelt'})
OPS_LEER = frozenset({'leer', 'nicht_leer'})
OPS = OPS_VERGLEICH | OPS_LEER
_LEERRAUM = ' \t\n\r'
_ISO_DATUM = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}')


class BedingungFehler(ValidationError):
    """``ValidationError`` that keeps the lazy message, so models can translate it with ``env._``."""

    def __init__(self, lazy):
        super().__init__(str(lazy))
        self.lazy = lazy


def meldung(fehler, env):
    """Return the message of ``fehler`` in the language of ``env``."""
    if isinstance(fehler, BedingungFehler):
        return env._(fehler.lazy)
    return str(fehler)


def _fehler(text):
    """Return a ``BedingungFehler`` for the lazy ``text`` (models translate it via ``meldung``)."""
    return BedingungFehler(text)


def _ist_zahl(wert):
    # bool ist in Python eine Unterklasse von int, gilt hier aber nicht als Zahl (wie in JS)
    return isinstance(wert, (int, float)) and not isinstance(wert, bool)


def _skalar_gueltig(wert):
    if isinstance(wert, bool):
        return True
    if isinstance(wert, str):
        return len(wert) <= MAX_TEXT
    if isinstance(wert, int):
        return abs(wert) <= MAX_GANZZAHL
    if isinstance(wert, float):
        # 2.0 und 2 sind in JSON/JS dieselbe Zahl, also dieselbe Grenze
        return math.isfinite(wert) and not (wert.is_integer() and abs(wert) > MAX_GANZZAHL)
    return False


def _wert_gueltig(wert):
    if isinstance(wert, list):
        return len(wert) <= MAX_LISTE and all(_skalar_gueltig(teil) for teil in wert)
    return _skalar_gueltig(wert)


def _struktur(baum):
    """Check shape and limits of ``baum`` and return the question keys it uses.

    Raises ``ValidationError`` on any deviation; ``None`` means "no condition".
    """
    keys = set()
    if baum is None:
        return keys
    knoten = 0
    # Iterativ mit eigenem Stapel: die Tiefe wird vor dem Absteigen geprüft
    stapel = [(baum, 1)]
    while stapel:
        teil, tiefe = stapel.pop()
        knoten += 1
        if tiefe > MAX_TIEFE:
            raise _fehler(_lt("A condition may be nested at most %s levels deep.", MAX_TIEFE))
        if knoten > MAX_KNOTEN:
            raise _fehler(_lt("A condition may have at most %s parts.", MAX_KNOTEN))
        if not isinstance(teil, dict):
            raise _fehler(_lt("Invalid condition."))
        if len(teil) == 1 and next(iter(teil)) in ('und', 'oder'):
            kinder = next(iter(teil.values()))
            if not isinstance(kinder, list) or not kinder or len(kinder) > MAX_KNOTEN:
                raise _fehler(_lt("Invalid condition."))
            stapel.extend((kind, tiefe + 1) for kind in kinder)
            continue
        frage, op = teil.get('frage'), teil.get('op')
        if not isinstance(frage, str) or not 1 <= len(frage) <= MAX_KEY:
            raise _fehler(_lt("Invalid condition."))
        if not isinstance(op, str) or op not in OPS:
            if isinstance(op, str) and len(op) <= MAX_KEY:
                raise _fehler(_lt("Unknown comparison in condition: %s", op))
            raise _fehler(_lt("Invalid condition."))
        erlaubt = {'frage', 'op', 'wert'} if op in OPS_VERGLEICH else {'frage', 'op'}
        if not set(teil) <= erlaubt or (op in OPS_VERGLEICH and 'wert' not in teil):
            raise _fehler(_lt("Invalid condition."))
        if 'wert' in teil and not _wert_gueltig(teil['wert']):
            raise _fehler(_lt("Invalid value in condition."))
        keys.add(frage)
    return keys


def aus_feld(wert):
    """Return the condition stored in a Json field (empty field or ``{}`` = no condition: ``None``)."""
    if wert is None or wert is False or wert == {}:
        return None
    return wert


def validieren(baum, erlaubte_keys):
    """Raise ``ValidationError`` unless ``baum`` is a valid condition using only ``erlaubte_keys``."""
    unbekannt = _struktur(baum) - set(erlaubte_keys)
    if unbekannt:
        raise _fehler(_lt("The condition refers to an unknown question: %s", min(unbekannt)))


def verwendete_keys(baum):
    """Return the set of question keys used by ``baum`` (raises ``ValidationError`` if invalid)."""
    return _struktur(baum)


def _leer(wert):
    if wert is None:
        return True
    if isinstance(wert, str):
        return not wert.strip(_LEERRAUM)
    if isinstance(wert, list):
        return not wert
    return False


def _gleich_skalar(links, rechts):
    if isinstance(links, bool) or isinstance(rechts, bool):
        return isinstance(links, bool) and isinstance(rechts, bool) and links == rechts
    if _ist_zahl(links) or _ist_zahl(rechts):
        return _ist_zahl(links) and _ist_zahl(rechts) and links == rechts
    return isinstance(links, str) and isinstance(rechts, str) and links == rechts


def _gleich(links, rechts):
    if isinstance(links, list) and isinstance(rechts, list):
        # Mehrfachauswahl: gleiche Menge, Reihenfolge egal; nur flache Listen
        return (len(links) == len(rechts)
                and all(any(_gleich_skalar(a, b) for b in rechts) for a in links)
                and all(any(_gleich_skalar(a, b) for a in links) for b in rechts))
    return _gleich_skalar(links, rechts)


def _vergleichbar(links, rechts):
    if _ist_zahl(links) and _ist_zahl(rechts):
        return True
    # Datum als ISO-Text (JJJJ-MM-TT): Textvergleich entspricht dem Datumsvergleich
    return all(isinstance(w, str) and _ISO_DATUM.fullmatch(w) for w in (links, rechts))


def _blatt(teil, antworten):
    op = teil['op']
    antwort = antworten.get(teil['frage'])
    if op == 'leer':
        return _leer(antwort)
    if op == 'nicht_leer':
        return not _leer(antwort)
    # Unbeantwortete Fragen erfüllen keinen Vergleich, auch nicht „ungleich“
    if _leer(antwort):
        return False
    wert = teil['wert']
    if op == 'gleich':
        return _gleich(antwort, wert)
    if op == 'ungleich':
        return not _gleich(antwort, wert)
    if op == 'groesser':
        return _vergleichbar(antwort, wert) and antwort > wert
    if op == 'kleiner':
        return _vergleichbar(antwort, wert) and antwort < wert
    # enthaelt
    if isinstance(antwort, list):
        return any(_gleich_skalar(teil_antwort, wert) for teil_antwort in antwort)
    return isinstance(antwort, str) and isinstance(wert, str) and wert in antwort


def _auswerten(teil, antworten):
    if 'und' in teil:
        return all(_auswerten(kind, antworten) for kind in teil['und'])
    if 'oder' in teil:
        return any(_auswerten(kind, antworten) for kind in teil['oder'])
    return _blatt(teil, antworten)


def pruefen(baum, antworten):
    """Return whether ``baum`` holds for ``antworten`` (question key → answer; missing = empty).

    ``None`` (no condition) is always true. Raises ``ValidationError`` if ``baum`` is invalid.
    """
    _struktur(baum)
    if baum is None:
        return True
    if not isinstance(antworten, dict):
        raise _fehler(_lt("Invalid answers."))
    return _auswerten(baum, antworten)
