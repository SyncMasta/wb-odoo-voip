from odoo.exceptions import ValidationError
from odoo.tests import BaseCase, tagged

from odoo.addons.wb_voip_skript.tools import bedingung


def _blatt(frage, op, wert=None):
    knoten = {'frage': frage, 'op': op}
    if wert is not None:
        knoten['wert'] = wert
    return knoten


def _verschachtelt(tiefe):
    """Return a tree of the given depth: ``und`` nodes around one leaf (the leaf counts as a level)."""
    baum = _blatt('alter', 'nicht_leer')
    for _i in range(tiefe - 1):
        baum = {'und': [baum]}
    return baum


@tagged('wb_voip_skript', 'post_install', '-at_install')
class TestBedingung(BaseCase):
    """Condition trees: evaluation, missing answers, limits and validation."""

    def test_gleich_und_oder(self):
        baum = {'und': [
            _blatt('raucher', 'gleich', True),
            {'oder': [_blatt('alter', 'groesser', 50), _blatt('alter', 'kleiner', 18)]},
        ]}
        self.assertTrue(bedingung.pruefen(baum, {'raucher': True, 'alter': 51}))
        self.assertFalse(bedingung.pruefen(baum, {'raucher': True, 'alter': 49}))
        self.assertFalse(bedingung.pruefen(baum, {'raucher': False, 'alter': 51}))

    def test_fehlende_antwort_ist_leer(self):
        self.assertTrue(bedingung.pruefen(_blatt('raucher', 'leer'), {}))
        self.assertFalse(bedingung.pruefen(_blatt('raucher', 'gleich', True), {}))
        self.assertFalse(bedingung.pruefen(_blatt('raucher', 'nicht_leer'), {}))
        # Leere Werte zählen wie fehlende, False und 0 sind echte Antworten
        for wert in (None, '', ' \t', []):
            with self.subTest(wert=wert):
                self.assertTrue(bedingung.pruefen(_blatt('x', 'leer'), {'x': wert}))
                self.assertFalse(bedingung.pruefen(_blatt('x', 'ungleich', 'a'), {'x': wert}))
        for wert in (False, 0):
            with self.subTest(wert=wert):
                self.assertTrue(bedingung.pruefen(_blatt('x', 'nicht_leer'), {'x': wert}))

    def test_bedingung_tiefe_begrenzt(self):
        bedingung.validieren(_verschachtelt(5), {'alter'})
        with self.assertRaises(ValidationError):
            bedingung.validieren(_verschachtelt(6), {'alter'})
        with self.assertRaises(ValidationError):
            bedingung.pruefen(_verschachtelt(6), {'alter': 1})

    def test_unbekannter_key_abgelehnt(self):
        bedingung.validieren(_blatt('alter', 'groesser', 50), {'alter'})
        with self.assertRaises(ValidationError):
            bedingung.validieren(_blatt('raucher', 'gleich', True), {'alter'})
        with self.assertRaises(ValidationError):
            bedingung.validieren({'oder': [_blatt('alter', 'leer'), _blatt('raucher', 'leer')]}, {'alter'})

    def test_unbekannter_op_abgelehnt(self):
        with self.assertRaises(ValidationError):
            bedingung.validieren(_blatt('alter', 'regex', '.*'), {'alter'})
        with self.assertRaises(ValidationError):
            bedingung.pruefen(_blatt('alter', '__class__', 1), {'alter': 1})

    def test_knotenzahl_und_wert_begrenzt(self):
        viele = {'oder': [_blatt('alter', 'leer')] * 49}
        bedingung.validieren(viele, {'alter'})  # 50 Knoten
        with self.assertRaises(ValidationError):
            bedingung.validieren({'oder': [_blatt('alter', 'leer')] * 50}, {'alter'})
        ungueltig = (
            'x' * 201, ['a'] * 51, [['a']], {'a': 1}, float('nan'), float('inf'), 2 ** 53, object(),
        )
        for wert in ungueltig:
            with self.subTest(wert=wert):
                with self.assertRaises(ValidationError):
                    bedingung.validieren(_blatt('alter', 'gleich', wert), {'alter'})
        for wert in ('x' * 200, ['a'] * 50, 1.5, -3, False, [1, 'a', True]):
            with self.subTest(wert=wert):
                bedingung.validieren(_blatt('alter', 'gleich', wert), {'alter'})

    def test_aufbau_abgelehnt(self):
        for baum in (
            [], 'x', {}, {'und': []}, {'und': 'x'}, {'und': [], 'oder': []},
            {'frage': 'alter'}, {'frage': 'alter', 'op': 'gleich'},
            {'frage': 'alter', 'op': 'leer', 'extra': 1}, {'frage': '', 'op': 'leer'},
            {'frage': 1, 'op': 'leer'}, {'frage': 'alter', 'op': 'leer', 'wert': 1},
        ):
            with self.subTest(baum=baum):
                with self.assertRaises(ValidationError):
                    bedingung.validieren(baum, {'alter', ''})
        # Keine Bedingung: immer sichtbar
        bedingung.validieren(None, set())
        self.assertTrue(bedingung.pruefen(None, {}))

    def test_vergleiche_streng(self):
        # True und 1 sind verschieden (wie im JS-Spiegel)
        self.assertFalse(bedingung.pruefen(_blatt('x', 'gleich', 1), {'x': True}))
        self.assertFalse(bedingung.pruefen(_blatt('x', 'gleich', True), {'x': 1}))
        self.assertTrue(bedingung.pruefen(_blatt('x', 'gleich', 2), {'x': 2.0}))
        self.assertFalse(bedingung.pruefen(_blatt('x', 'gleich', '2'), {'x': 2}))
        self.assertFalse(bedingung.pruefen(_blatt('x', 'groesser', True), {'x': 2}))
        self.assertTrue(bedingung.pruefen(_blatt('x', 'ungleich', 'a'), {'x': 'b'}))
        # Datum als ISO-Text vergleichbar, sonstiger Text nicht
        self.assertTrue(bedingung.pruefen(_blatt('d', 'groesser', '2026-01-31'), {'d': '2026-02-01'}))
        self.assertFalse(bedingung.pruefen(_blatt('d', 'groesser', 'a'), {'d': 'b'}))
        # Mehrfachauswahl: Reihenfolge egal; enthält auf Liste und Text
        self.assertTrue(bedingung.pruefen(_blatt('m', 'gleich', ['a', 'b']), {'m': ['b', 'a']}))
        self.assertFalse(bedingung.pruefen(_blatt('m', 'gleich', ['a', 'b']), {'m': ['a', 'a']}))
        self.assertTrue(bedingung.pruefen(_blatt('m', 'enthaelt', 'b'), {'m': ['a', 'b']}))
        self.assertTrue(bedingung.pruefen(_blatt('t', 'enthaelt', 'iet'), {'t': 'Miete'}))
        self.assertFalse(bedingung.pruefen(_blatt('t', 'enthaelt', 'mie'), {'t': 'Miete'}))

    def test_verwendete_keys(self):
        baum = {'und': [_blatt('a', 'leer'), {'oder': [_blatt('b', 'leer'), _blatt('a', 'gleich', 1)]}]}
        self.assertEqual(bedingung.verwendete_keys(baum), {'a', 'b'})
        self.assertEqual(bedingung.verwendete_keys(None), set())

    def test_op_kein_text(self):
        for op in (['gleich'], {'a': 1}, None, 1):
            with self.subTest(op=op):
                with self.assertRaises(ValidationError):
                    bedingung.validieren({'frage': 'alter', 'op': op, 'wert': 1}, {'alter'})
        with self.assertRaises(ValidationError):
            bedingung.validieren(_blatt('alter', 'gleich', float(2 ** 53)), {'alter'})
