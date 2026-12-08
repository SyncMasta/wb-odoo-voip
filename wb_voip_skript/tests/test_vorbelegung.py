from types import SimpleNamespace
from unittest.mock import patch

from odoo.addons.wb_voip_skript.models.lauf import WbVoipSkriptLauf, _vorschlag_umwandeln

from .test_lauf import LaufCase


def _frage(typ, optionen=None):
    return SimpleNamespace(typ=typ, optionen=optionen)


class TestVorschlagUmwandeln(LaufCase):
    """Free text from a web form converted per question type; anything unfit is dropped."""

    def test_text(self):
        self.assertEqual(_vorschlag_umwandeln(_frage('text'), '  seit 2010 \n'), 'seit 2010')
        self.assertIsNone(_vorschlag_umwandeln(_frage('text'), '   '))
        self.assertIsNone(_vorschlag_umwandeln(_frage('text'), None))
        self.assertIsNone(_vorschlag_umwandeln(_frage('text'), 42))
        # Steuerzeichen: verworfen statt Fehler
        self.assertIsNone(_vorschlag_umwandeln(_frage('text'), 'a\x00b'))
        self.assertEqual(len(_vorschlag_umwandeln(_frage('text'), 'x' * 5000)), 2000)

    def test_janein(self):
        for text in ('ja', 'Ja', 'yes', 'TRUE', '1', 'x'):
            self.assertIs(_vorschlag_umwandeln(_frage('janein'), text), True, text)
        for text in ('nein', 'No', 'false', '0'):
            self.assertIs(_vorschlag_umwandeln(_frage('janein'), text), False, text)
        self.assertIsNone(_vorschlag_umwandeln(_frage('janein'), 'vielleicht'))

    def test_zahl(self):
        self.assertEqual(_vorschlag_umwandeln(_frage('zahl'), '12'), 12)
        self.assertEqual(_vorschlag_umwandeln(_frage('zahl'), '1,5'), 1.5)
        self.assertEqual(_vorschlag_umwandeln(_frage('zahl'), '-3.25'), -3.25)
        self.assertIsNone(_vorschlag_umwandeln(_frage('zahl'), '12 Stück'))
        # Tausender- oder Dezimaltrenner? Mehrdeutig: kein Vorschlag
        self.assertIsNone(_vorschlag_umwandeln(_frage('zahl'), '5.000'))
        self.assertIsNone(_vorschlag_umwandeln(_frage('zahl'), '5,000'))
        self.assertEqual(_vorschlag_umwandeln(_frage('zahl'), '5000'), 5000)
        self.assertIsNone(_vorschlag_umwandeln(_frage('zahl'), '1e400'))
        self.assertIsNone(_vorschlag_umwandeln(_frage('zahl'), '9' * 20))

    def test_datum(self):
        self.assertEqual(_vorschlag_umwandeln(_frage('datum'), '2026-12-24'), '2026-12-24')
        self.assertEqual(_vorschlag_umwandeln(_frage('datum'), '4.7.2027'), '2027-07-04')
        self.assertIsNone(_vorschlag_umwandeln(_frage('datum'), '31.02.2027'))
        self.assertIsNone(_vorschlag_umwandeln(_frage('datum'), 'morgen'))

    def test_auswahl(self):
        frage = _frage('auswahl', ['Haus', 'Wohnung'])
        self.assertEqual(_vorschlag_umwandeln(frage, 'wohnung'), 'Wohnung')
        self.assertIsNone(_vorschlag_umwandeln(frage, 'Zelt'))

    def test_mehrfach(self):
        frage = _frage('mehrfach', ['Kfz', 'Haftpflicht', 'Hausrat'])
        self.assertEqual(_vorschlag_umwandeln(frage, 'kfz; Hausrat, kfz | Zelt'), ['Kfz', 'Hausrat'])
        self.assertIsNone(_vorschlag_umwandeln(frage, 'Zelt'))


class TestVorbelegung(LaufCase):
    """Suggestions from the hook ``_wb_voip_vorbelegung`` in a run."""

    def _mit_vorbelegung(self, roh):
        return patch.object(WbVoipSkriptLauf, '_wb_voip_vorbelegung', lambda *_args: roh)

    def test_vorschlag_im_schritt_und_verbraucht(self):
        with self._mit_vorbelegung({'raucher': 'ja', 'seit_wann': '2010', 'menge': '20 Stück',
                                    'sport': 'Ja', 'fremd': 'x'}):
            lauf, zustand = self._starten(self._anruf())
        fragen = {f['key']: f for f in zustand['schritt']['fragen']}
        self.assertIs(fragen['raucher']['vorschlag'], True)
        self.assertEqual(fragen['seit_wann']['vorschlag'], '2010')
        self.assertIsNone(fragen['raucher']['wert'])
        # Unpassendes (Zahl mit Text) und unbekannte Keys fallen weg, Auswahl nach Option
        self.assertEqual(lauf.sudo().vorbelegung, {'raucher': True, 'seit_wann': '2010', 'sport': 'ja'})
        # Nichts gespeichert, bis der Agent weitergeht; er kann den Vorschlag ändern
        self.assertFalse(lauf.sudo().antwort_ids)
        zustand = lauf.wb_voip_skript_weiter({'raucher': True, 'seit_wann': 'seit 2012'}, False)
        antworten = {a.key: a._wert() for a in lauf.sudo().antwort_ids}
        self.assertEqual(antworten, {'raucher': True, 'seit_wann': 'seit 2012'})
        # Vorschläge des Schritts sind verbraucht, die übrigen bleiben bis zu ihrem Schritt
        self.assertEqual(lauf.sudo().vorbelegung, {'sport': 'ja'})
        self.assertEqual(zustand['schritt']['id'], self.s5b.id)
        self.assertNotIn('vorschlag', zustand['schritt']['fragen'][0])

    def test_ausgeblendete_frage_nicht_gespeichert(self):
        with self._mit_vorbelegung({'raucher': 'nein', 'seit_wann': '2010'}):
            lauf, _zustand = self._starten(self._anruf())
        # Nicht raucher: Folgefrage ausgeblendet, ihr Vorschlag verfällt ohne Antwort
        lauf.wb_voip_skript_weiter({'raucher': False}, False)
        self.assertEqual({a.key for a in lauf.sudo().antwort_ids}, {'raucher'})
        self.assertFalse(lauf.sudo().vorbelegung)

    def test_kein_vorschlag_fuer_beantwortete_frage(self):
        with self._mit_vorbelegung({'raucher': 'ja'}):
            lauf, _zustand = self._starten(self._anruf())
        lauf.wb_voip_skript_weiter({'raucher': False}, False)
        lauf.sudo().vorbelegung = {'raucher': True}
        lauf.wb_voip_skript_zurueck(True)
        zustand = lauf._zustand()
        frage = zustand['schritt']['fragen'][0]
        # Zurück verwirft die Antwort des verlassenen Schritts, nicht die des Startschritts
        self.assertIs(frage['wert'], False)
        self.assertNotIn('vorschlag', frage)

    def test_beenden_leert_vorschlaege(self):
        with self._mit_vorbelegung({'sport': 'nein'}):
            lauf, _zustand = self._starten(self._anruf())
        lauf.sudo()._beenden()
        self.assertFalse(lauf.sudo().vorbelegung)
        self.assertNotIn('vorschlag', lauf._zustand()['schritt']['fragen'][0])

    def test_besondere_kategorie_nie_vorbelegt(self):
        _skript, fassung, start, _ende = self._einfach()
        self._frage(start, 'diagnose', besondere_kategorie=True)
        fassung.with_user(self.editor).action_veroeffentlichen()
        with self._mit_vorbelegung({'raucher': 'nein', 'diagnose': 'Asthma'}):
            lauf, zustand = self._starten(self._anruf(), fassung=fassung)
        self.assertEqual(lauf.sudo().vorbelegung, {'raucher': False})
        fragen = {f['key']: f for f in zustand['schritt']['fragen']}
        self.assertNotIn('vorschlag', fragen['diagnose'])

    def test_feld_nur_fuer_server(self):
        with self._mit_vorbelegung({'raucher': 'ja'}):
            lauf, _zustand = self._starten(self._anruf())
        # Der Agent liest seinen Lauf, aber nicht das Feld (nur über _zustand)
        self.assertNotIn('vorbelegung', lauf.fields_get())
        self.assertNotIn('vorbelegung', lauf.read()[0])

    def test_ohne_erweiterung_keine_vorschlaege(self):
        lauf, zustand = self._starten(self._anruf())
        self.assertFalse(lauf.sudo().vorbelegung)
        self.assertTrue(all('vorschlag' not in f for f in zustand['schritt']['fragen']))
