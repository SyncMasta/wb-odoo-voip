import json
import os
from unittest.mock import patch

import requests

from odoo.tests import tagged

from odoo.addons.wb_voip_transkript.models.adapter import TranskriptFehler

from .common import TranskriptCase

ADAPTER = 'wb.voip.transkript.adapter.voxtral'
AUFTRAG = 'wb.voip.transkript.auftrag'
MODUL = 'odoo.addons.wb_voip_transkript.models.adapter_voxtral'
SCHLUESSEL = 'test-schluessel-geheim'
SPUREN = [('0', b'ton-spur-0'), ('1', b'ton-spur-1')]


def _antwort_datei(name):
    with open(os.path.join(os.path.dirname(__file__), 'antworten', name), encoding='utf-8') as datei:
        return json.load(datei)


class FakeAntwort:
    """Minimal stand-in for ``requests.Response``."""

    def __init__(self, status=200, daten=None, text=''):
        self.status_code = status
        self._daten = daten
        self.text = text or (json.dumps(daten) if daten is not None else '')

    def json(self):
        if self._daten is None:
            raise ValueError('kein JSON')
        return self._daten


@tagged('wb_voip_transkript', 'post_install', '-at_install')
class TestAdapterVoxtral(TranskriptCase):
    """Mistral Voxtral adapter with a patched ``requests`` (no network, spec 8)."""

    def setUp(self):
        super().setUp()
        self._lizenz_vtrs()
        self.firma = self.env.company
        self.anbieter = self._bereit(self.firma)
        self.anbieter.write({'code': 'voxtral', 'modell': False})
        self.anbieter.api_key = SCHLUESSEL
        self.adapter = self.env[ADAPTER]
        self.kunde = self.env['res.partner'].create({'name': 'Kunde Muster', 'phone': '+49 170 1234567'})
        self.auftrag = self.env[AUFTRAG].create({
            'user_id': self.user_t.id, 'company_id': self.firma.id, 'art': 'gespraech',
            'anbieter_id': self.anbieter.id, 'zustand': 'hochgeladen', 'format': 'kanaele',
            'kanaele': 2, 'dauer_sek': 30, 'partner_id': self.kunde.id})
        self.aufrufe = []

    def _post(self, antworten=None, fehler=None):
        """Patch ``requests.post``; answers by track (content of the file), calls are recorded."""
        standard = {b'ton-spur-0': _antwort_datei('voxtral_spur0.json'),
                    b'ton-spur-1': _antwort_datei('voxtral_spur1.json')}

        def post(url, **kwargs):
            self.aufrufe.append(dict(kwargs, url=url))
            if fehler:
                raise fehler
            inhalt = kwargs['files']['file'][1]
            antwort = (antworten or {}).get(inhalt)
            if antwort is None:
                antwort = FakeAntwort(200, standard[inhalt])
            return antwort

        patcher = patch(MODUL + '.requests.post', side_effect=post)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _spuren(self, spuren=SPUREN):
        patcher = patch.object(type(self.env[AUFTRAG]), '_spuren', lambda auftrag: list(spuren))
        patcher.start()
        self.addCleanup(patcher.stop)

    # --- Vertrag ---

    def test_faehigkeiten_format_dauer(self):
        faehigkeiten = self.adapter._faehigkeiten(self.anbieter)
        self.assertEqual(faehigkeiten, frozenset({'kanaele', 'eu', 'woerterbuch'}))
        self.assertEqual(self.adapter._aufnahmeformat(self.anbieter), 'kanaele')
        # Doku widerspricht sich (60 min gegen 3 h): die niedrigere Angabe gilt
        self.assertEqual(self.adapter._max_dauer_min(self.anbieter), 60)
        self.assertEqual(self.anbieter._adapter()._name, ADAPTER)

    def test_senden_ohne_netz_und_schluessel_pflicht(self):
        self._post()
        extern_id = self.adapter._senden(self.auftrag, SPUREN, 'audio/webm')
        self.assertEqual(extern_id, 'voxtral-%d' % self.auftrag.id)
        self.assertEqual(self.aufrufe, [])
        self.assertEqual(self.adapter._status(self.auftrag), 'fertig')
        self.anbieter.api_key = False
        with self.assertRaises(TranskriptFehler) as ctx:
            self.adapter._senden(self.auftrag, SPUREN, 'audio/webm')
        self.assertEqual((ctx.exception.art, ctx.exception.text), ('dauerhaft', 'API key missing'))

    # --- Anfrage und Ergebnis ---

    def test_senden_header_und_format(self):
        self._post()
        self._spuren()
        self.adapter._ergebnis(self.auftrag)
        # je Spur ein Aufruf
        self.assertEqual(len(self.aufrufe), 2)
        for aufruf, (spur, ton) in zip(self.aufrufe, SPUREN):
            self.assertEqual(aufruf['url'], 'https://api.mistral.ai/v1/audio/transcriptions')
            self.assertEqual(aufruf['headers'], {'Authorization': 'Bearer ' + SCHLUESSEL})
            self.assertEqual(aufruf['timeout'], (5, 600))
            self.assertNotIn('verify', aufruf)
            name, inhalt, mimetype = aufruf['files']['file']
            self.assertEqual((inhalt, mimetype), (ton, 'audio/webm'))
            self.assertTrue(name.endswith('.webm'))
            daten = aufruf['data']
            self.assertIn(('language', 'de'), daten)
            self.assertIn(('timestamp_granularities', 'segment'), daten)
            self.assertIn(('model', 'voxtral-mini-transcribe-3'), daten)
            self.assertNotIn('diarize', dict(daten))
            self.assertFalse([wert for schluessel, wert in daten if schluessel == 'context_bias'])

    def test_modell_und_sprache_vom_anbieter(self):
        self.anbieter.write({'modell': 'voxtral-small-transcribe-3', 'sprache': 'en'})
        self._post()
        self._spuren([('m', b'ton-spur-0')])
        self.adapter._ergebnis(self.auftrag)
        self.assertIn(('model', 'voxtral-small-transcribe-3'), self.aufrufe[0]['data'])
        self.assertIn(('language', 'en'), self.aufrufe[0]['data'])
        # ohne Sprache: Auto-Erkennung, kein Feld
        self.anbieter.sprache = False
        self.aufrufe.clear()
        self.adapter._ergebnis(self.auftrag)
        self.assertNotIn('language', dict(self.aufrufe[0]['data']))

    def test_eu_endpunkt(self):
        self.anbieter.region = 'EU'
        self._post()
        self._spuren()
        self.adapter._ergebnis(self.auftrag)
        self.assertEqual(self.aufrufe[0]['url'], 'https://api.eu.mistral.ai/v1/audio/transcriptions')

    def test_ergebnis_spuren_gemischt(self):
        self._post()
        self._spuren()
        ergebnis = self.adapter._ergebnis(self.auftrag)
        self.assertEqual([(s['spur'], s['start'], s['ende'], s['text']) for s in ergebnis['segmente']], [
            ('0', 0.0, 2.4, 'Guten Tag hier Muster'),
            ('1', 2.6, 4.8, 'Ich habe eine Frage zur Police'),
            ('0', 5.0, 6.5, 'Wie kann ich helfen'),
        ])
        self.assertEqual(ergebnis['sprache'], 'de')
        self.assertEqual(ergebnis['text'], 'Guten Tag hier Muster Ich habe eine Frage zur Police Wie kann ich helfen')

    def test_ergebnis_ohne_segmente_nutzt_text(self):
        antworten = {b'ton-spur-0': FakeAntwort(200, {'text': 'Nur Text', 'language': None, 'segments': []}),
                     b'ton-spur-1': FakeAntwort(200, {'text': '', 'segments': []})}
        self._post(antworten)
        self._spuren()
        ergebnis = self.adapter._ergebnis(self.auftrag)
        self.assertEqual(ergebnis['segmente'], [{'spur': '0', 'start': 0.0, 'ende': 30.0, 'text': 'Nur Text'}])
        # Sprache unbekannt: die eingestellte
        self.assertEqual(ergebnis['sprache'], 'de')

    def test_ergebnis_ungueltige_antwort(self):
        for antwort in (FakeAntwort(200, None, text='<html>'), FakeAntwort(200, ['x']),
                        FakeAntwort(200, {'segments': 'x'}),
                        FakeAntwort(200, {'segments': [{'text': 'a', 'start': 'x', 'end': 1}]})):
            with self.subTest(antwort=antwort.text[:20]):
                self._post({b'ton-spur-0': antwort})
                self._spuren()
                with self.assertRaises(TranskriptFehler) as ctx:
                    self.adapter._ergebnis(self.auftrag)
                self.assertEqual(ctx.exception.art, 'dauerhaft')

    def test_woerterbuch_wird_uebergeben(self):
        self.firma.sudo().wb_voip_transkript_woerterbuch = 'Rürup\n\n  Riester  \nBU-Police\n'
        self._post()
        self._spuren()
        self.adapter._ergebnis(self.auftrag)
        for aufruf in self.aufrufe:
            begriffe = [wert for schluessel, wert in aufruf['data'] if schluessel == 'context_bias']
            self.assertEqual(begriffe, ['Rürup', 'Riester', 'BU-Police'])

    def test_woerterbuch_wird_gekappt(self):
        self.firma.sudo().wb_voip_transkript_woerterbuch = '\n'.join('Begriff%d' % n for n in range(150))
        self.firma.sudo().wb_voip_transkript_woerterbuch = 'L' * 300 + '\n' + self.firma.sudo().wb_voip_transkript_woerterbuch
        self._post()
        self._spuren()
        self.adapter._ergebnis(self.auftrag)
        begriffe = [wert for schluessel, wert in self.aufrufe[0]['data'] if schluessel == 'context_bias']
        self.assertEqual(len(begriffe), 100)
        self.assertEqual(begriffe[0], 'L' * 100)

    # --- Fehler ---

    def test_fehlerabbildung(self):
        faelle = [
            ('429', FakeAntwort(429, {}), None, 'voruebergehend', 'HTTP 429'),
            ('503', FakeAntwort(503, {}), None, 'voruebergehend', 'HTTP 503'),
            ('500', FakeAntwort(500, {}), None, 'voruebergehend', 'HTTP 500'),
            ('timeout', None, requests.exceptions.Timeout('x'), 'voruebergehend', 'Timeout'),
            ('verbindung', None, requests.exceptions.ConnectionError('x'), 'voruebergehend', 'Connection error'),
            ('400', FakeAntwort(400, {}), None, 'dauerhaft', 'HTTP 400'),
            ('401', FakeAntwort(401, {}), None, 'dauerhaft', 'HTTP 401'),
            ('403', FakeAntwort(403, {}), None, 'dauerhaft', 'HTTP 403'),
            ('413', FakeAntwort(413, {}), None, 'dauerhaft', 'HTTP 413'),
            ('422', FakeAntwort(422, {}), None, 'dauerhaft', 'HTTP 422'),
        ]
        for name, antwort, ausnahme, art, text in faelle:
            with self.subTest(name):
                self._post({b'ton-spur-0': antwort} if antwort else None, fehler=ausnahme)
                self._spuren()
                with self.assertRaises(TranskriptFehler) as ctx:
                    self.adapter._ergebnis(self.auftrag)
                self.assertEqual((ctx.exception.art, ctx.exception.text), (art, text))

    def test_fehlertext_ohne_schluessel(self):
        # der Anbieter spiegelt den Schlüssel im Antworttext: weder Meldung noch Log noch Auftrag dürfen ihn tragen
        spiegel = FakeAntwort(401, {'message': 'Unauthorized: ' + SCHLUESSEL}, text='Bearer ' + SCHLUESSEL)
        self._post({b'ton-spur-0': spiegel})
        self._spuren()
        self.auftrag.write({'zustand': 'gesendet', 'extern_id': 'voxtral-1'})
        with self.assertLogs('odoo.addons.wb_voip_transkript', level='DEBUG') as logs:
            self.auftrag._schritt_abholen()
        self.assertEqual(self.auftrag.zustand, 'fehler')
        self.assertEqual(self.auftrag.fehler_text, 'HTTP 401')
        for text in logs.output + [self.auftrag.fehler_text, repr(self.auftrag.message_ids.mapped('body'))]:
            self.assertNotIn(SCHLUESSEL, text)
        # auch eine Ausnahme mit dem Schlüssel im Text gelangt nicht in die Meldung
        self._post(fehler=requests.exceptions.ConnectionError('Bearer ' + SCHLUESSEL))
        with self.assertRaises(TranskriptFehler) as ctx:
            self.adapter._ergebnis(self.auftrag)
        self.assertNotIn(SCHLUESSEL, ctx.exception.text)
        self.assertNotIn(SCHLUESSEL, repr(ctx.exception))

    def test_verbindung_testen(self):
        def get(url, **kwargs):
            self.aufrufe.append(dict(kwargs, url=url))
            return FakeAntwort(200, {'data': []})

        with patch(MODUL + '.requests.get', side_effect=get):
            text = self.adapter._verbindung_testen(self.anbieter)
        self.assertNotIn(SCHLUESSEL, text)
        self.assertEqual(self.aufrufe[0]['url'], 'https://api.mistral.ai/v1/models')
        self.assertEqual(self.aufrufe[0]['headers'], {'Authorization': 'Bearer ' + SCHLUESSEL})
        self.assertEqual(self.aufrufe[0]['timeout'], (5, 30))
        with patch(MODUL + '.requests.get', return_value=FakeAntwort(401, {})):
            with self.assertRaises(TranskriptFehler) as ctx:
                self.adapter._verbindung_testen(self.anbieter)
        self.assertEqual(ctx.exception.text, 'HTTP 401')

    # --- Zusammenspiel mit den Crons ---

    def test_ablauf_ueber_crons(self):
        self._post()
        self._spuren()
        self.env[AUFTRAG]._cron_senden()
        self.assertEqual((self.auftrag.zustand, self.auftrag.extern_id),
                         ('gesendet', 'voxtral-%d' % self.auftrag.id))
        self.assertEqual(self.aufrufe, [])
        self.env[AUFTRAG]._cron_abholen()
        self.assertEqual(self.auftrag.zustand, 'transkribiert')
        self.assertEqual(len(self.aufrufe), 2)
        ergebnis = self.auftrag._ergebnis_lesen()
        self.assertEqual([s['spur'] for s in ergebnis['segmente']], ['0', '1', '0'])

    def test_voruebergehender_fehler_wiederholt_spaeter(self):
        self._post({b'ton-spur-1': FakeAntwort(503, {})})
        self._spuren()
        self.auftrag.write({'zustand': 'gesendet', 'extern_id': 'voxtral-1'})
        self.auftrag._schritt_abholen()
        self.assertEqual(self.auftrag.zustand, 'gesendet')
        self.assertEqual(self.auftrag.versuche, 1)
        self.assertEqual(self.auftrag.fehler_text, 'HTTP 503')
