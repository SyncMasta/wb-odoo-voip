import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

import requests

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import HttpCase, tagged

from odoo.addons.wb_voip.tools import geheimnis
from odoo.addons.wb_voip_transkript.controllers.hook import ratenbegrenzer_zuruecksetzen
from odoo.addons.wb_voip_transkript.models.adapter import TranskriptFehler

from .common import TranskriptCase
from .test_adapter_voxtral import FakeAntwort, _antwort_datei

ADAPTER = 'wb.voip.transkript.adapter.sally'
AUFTRAG = 'wb.voip.transkript.auftrag'
MODUL = 'odoo.addons.wb_voip_transkript.models.adapter_sally'
SCHLUESSEL = 'sally_user_api_test-schluessel-geheim'
TON = b'ton-gemischt'
SPUREN = [('m', TON)]

BASIS = 'https://api.sally.io/v1.0'
VERZ = 'a1000000-0000-4000-8000-000000000001'
VERZ_GESPERRT = 'a1000000-0000-4000-8000-000000000009'
UPLOAD_ID = 'a1000000-0000-4000-8000-000000000003'
REC = 'a1000000-0000-4000-8000-000000000004'
ZUS_ID = 'a1000000-0000-4000-8000-000000000006'
MITGLIED = BASIS + '/me/directories/memberships'
AUFNAHMEN = BASIS + '/directories/%s/recordings' % VERZ
UPLOADS = AUFNAHMEN + '/uploads'
FINALIZE = UPLOADS + '/%s/finalize' % UPLOAD_ID
AUFNAHME = AUFNAHMEN + '/' + REC
TRANSKRIPT = AUFNAHME + '/transcription'
ZUSAMMENFASSUNGEN = AUFNAHME + '/summaries'
ZUSAMMENFASSUNG = BASIS + '/directories/%s/summaries/%s' % (VERZ, ZUS_ID)
WEBHOOKS = BASIS + '/directories/%s/webhooks' % VERZ


def _zusammenfassungen(faellig_in=3):
    """Summaries of the fixture with the placeholder due date ``faellig_in`` days from today."""
    liste = _antwort_datei('sally_zusammenfassungen.json')
    datum = fields.Date.today() + timedelta(days=faellig_in)
    for zusammenfassung in liste:
        for eintrag in zusammenfassung['sectionItems'] or []:
            if eintrag['dueDate'] == 'FAELLIG_IN_3_TAGEN':
                eintrag['dueDate'] = '%sT00:00:00Z' % datum.isoformat()
    return liste


class SallyBasis(TranskriptCase):
    """Fake Sally API through a patched ``requests.request`` (no network)."""

    def setUp(self):
        super().setUp()
        self._lizenz_vtrs()
        self.firma = self.env.company
        self.anbieter = self._bereit(self.firma)
        self.anbieter.write({'code': 'sally', 'sprache': 'de', 'modell': False})
        self.anbieter.api_key = SCHLUESSEL
        self.adapter = self.env[ADAPTER]
        self.kunde = self.env['res.partner'].create({'name': 'Kunde Muster', 'phone': '+49 170 1234567'})
        self.auftrag = self.env[AUFTRAG].create({
            'user_id': self.user_t.id, 'company_id': self.firma.id, 'art': 'gespraech',
            'anbieter_id': self.anbieter.id, 'zustand': 'hochgeladen', 'format': 'mix',
            'kanaele': 1, 'dauer_sek': 30, 'partner_id': self.kunde.id})
        self.aufrufe = []
        self.antworten = {}
        self.fehler = None
        self._standard()
        patcher = patch(MODUL + '.requests.request', side_effect=self._anfrage)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _standard(self):
        self.antworten.update({
            ('GET', MITGLIED): FakeAntwort(200, _antwort_datei('sally_mitgliedschaften.json')),
            ('POST', UPLOADS): FakeAntwort(200, _antwort_datei('sally_upload.json')),
            ('PUT', _antwort_datei('sally_upload.json')['uploadUrl']): FakeAntwort(201, None),
            ('POST', FINALIZE): FakeAntwort(200, _antwort_datei('sally_finalize.json')),
            ('GET', AUFNAHME): FakeAntwort(200, _antwort_datei('sally_aufnahme.json')),
            ('GET', TRANSKRIPT): FakeAntwort(200, _antwort_datei('sally_transkript.json')),
            ('GET', ZUSAMMENFASSUNGEN): FakeAntwort(200, _zusammenfassungen()),
            ('GET', ZUSAMMENFASSUNG): FakeAntwort(200, {'recordingId': REC}),
            ('POST', WEBHOOKS): FakeAntwort(200, {'webhookId': 'a1000000-0000-4000-8000-0000000000e1'}),
        })

    def _anfrage(self, methode, url, **kwargs):
        self.aufrufe.append(dict(kwargs, methode=methode.upper(), url=url))
        if self.fehler:
            raise self.fehler
        antwort = self.antworten.get((methode.upper(), url))
        if antwort is None:
            return FakeAntwort(404, {'statusCode': 404, 'message': 'Not found'})
        return antwort

    def _aufrufe(self, methode=None, url=None):
        return [a for a in self.aufrufe if (methode is None or a['methode'] == methode)
                and (url is None or a['url'] == url)]

    def _spuren(self, spuren=SPUREN):
        patcher = patch.object(type(self.env[AUFTRAG]), '_spuren', lambda auftrag: list(spuren))
        patcher.start()
        self.addCleanup(patcher.stop)

    def _ausloeser(self):
        return patch.object(type(self.env['ir.cron']), '_trigger', autospec=True)


@tagged('wb_voip_transkript', 'post_install', '-at_install')
class TestAdapterSally(SallyBasis):
    """Sally.io adapter built only from Sally's public API documentation."""

    # --- Vertrag ---

    def test_sally_faehigkeiten_format(self):
        self.assertEqual(self.adapter._faehigkeiten(self.anbieter),
                         frozenset({'mix', 'zusammenfassung', 'aufgaben', 'webhook', 'eu'}))
        self.assertEqual(self.adapter._aufnahmeformat(self.anbieter), 'mix')
        self.assertIsNone(self.adapter._max_dauer_min(self.anbieter))
        self.assertTrue(self.adapter._schluessel_pflicht(self.anbieter))
        self.assertEqual(self.anbieter._adapter()._name, ADAPTER)

    def test_sally_verzeichnis_pruefen(self):
        for wert in ('../x', 'a b', 'a' * 65, 'a/b'):
            with self.subTest(wert=wert), self.assertRaises(ValidationError):
                self.anbieter.write({'sally_verzeichnis': wert})
        self.anbieter.sally_verzeichnis = VERZ
        self.assertEqual(self.anbieter.sally_verzeichnis, VERZ)

    # --- Senden und Status ---

    def test_sally_upload_und_status(self):
        extern_id = self.adapter._senden(self.auftrag, SPUREN, 'audio/webm')
        self.assertEqual(extern_id, REC)
        self.assertEqual([(a['methode'], a['url']) for a in self.aufrufe], [
            ('GET', MITGLIED), ('POST', UPLOADS),
            ('PUT', _antwort_datei('sally_upload.json')['uploadUrl']), ('POST', FINALIZE)])
        for aufruf in self.aufrufe:
            self.assertEqual(aufruf['timeout'], (5, 30))
            self.assertIs(aufruf['allow_redirects'], False)
            self.assertNotIn('verify', aufruf)
        api = [a for a in self.aufrufe if a['methode'] != 'PUT']
        for aufruf in api:
            self.assertEqual(aufruf['headers']['Authorization'], 'Bearer ' + SCHLUESSEL)
        anmeldung = self._aufrufe('POST', UPLOADS)[0]['json']
        self.assertEqual(anmeldung['mimeType'], 'audio/webm')
        self.assertEqual(anmeldung['sizeBytes'], len(TON))
        self.assertTrue(anmeldung['fileName'].endswith('.webm'))
        # Dateiname ohne Kontakt- oder Nummernangaben
        self.assertNotIn('Muster', anmeldung['fileName'])
        hochladen = self._aufrufe('PUT')[0]
        self.assertEqual(hochladen['data'], TON)
        self.assertEqual(hochladen['headers']['x-ms-blob-type'], 'BlockBlob')
        # der Schlüssel geht nie an die Speicheradresse
        self.assertNotIn('Authorization', hochladen['headers'])
        self.assertEqual(self._aufrufe('POST', FINALIZE)[0]['json'], {'languageCode': 'de', 'speakerCount': 2})
        # Verzeichnis eingetragen: keine Abfrage der Mitgliedschaften
        self.anbieter.write({'sally_verzeichnis': VERZ, 'sprache': False})
        self.aufrufe.clear()
        self.adapter._senden(self.auftrag, SPUREN, 'audio/webm')
        self.assertFalse(self._aufrufe('GET', MITGLIED))
        self.assertEqual(self._aufrufe('POST', FINALIZE)[0]['json'], {'speakerCount': 2})

        # Status: Transkription läuft
        self.auftrag.write({'zustand': 'gesendet', 'extern_id': REC})
        laeuft = dict(_antwort_datei('sally_aufnahme.json'), isTranscriptionCompleted=False,
                      isTranscriptionSucceeded=False, transcriptionCompletionReason='unknown')
        self.antworten[('GET', AUFNAHME)] = FakeAntwort(200, laeuft)
        self.assertEqual(self.adapter._status(self.auftrag), 'wartet')
        # Transkript fertig, Zusammenfassung noch nicht
        self._standard()
        offen = [dict(z, isSummarizationCompleted=False, isSummarizationSucceeded=False)
                 for z in _zusammenfassungen()]
        self.antworten[('GET', ZUSAMMENFASSUNGEN)] = FakeAntwort(200, offen)
        self.assertEqual(self.adapter._status(self.auftrag), 'wartet')
        self.antworten[('GET', ZUSAMMENFASSUNGEN)] = FakeAntwort(200, [])
        self.assertEqual(self.adapter._status(self.auftrag), 'wartet')
        # bleibt die Zusammenfassung zu lange aus, gilt der Auftrag mit Transkript als fertig
        self.auftrag.write({'zustand_seit': fields.Datetime.now() - timedelta(minutes=61)})
        self.assertEqual(self.adapter._status(self.auftrag), 'fertig')
        self.auftrag.write({'zustand_seit': fields.Datetime.now()})
        # beides fertig
        self._standard()
        self.assertEqual(self.adapter._status(self.auftrag), 'fertig')
        abfrage = self._aufrufe('GET', AUFNAHME)[-1]
        self.assertIn('isTranscriptionCompleted', abfrage['params']['fields'])
        # Transkription ohne Ergebnis beendet: dauerhaft, Grund aus der festen Liste
        for grund, text in (('noSpokenAudio', 'Transcription failed at the provider (noSpokenAudio)'),
                            ('quotaExceeded', 'Transcription failed at the provider (quotaExceeded)'),
                            ('<b>neu</b>', 'Transcription failed at the provider (unknown)')):
            with self.subTest(grund=grund):
                fehlgeschlagen = dict(_antwort_datei('sally_aufnahme.json'), isTranscriptionSucceeded=False,
                                      transcriptionCompletionReason=grund)
                self.antworten[('GET', AUFNAHME)] = FakeAntwort(200, fehlgeschlagen)
                with self.assertRaises(TranskriptFehler) as ctx:
                    self.adapter._status(self.auftrag)
                self.assertEqual((ctx.exception.art, ctx.exception.text), ('dauerhaft', text))

    def test_sally_upload_abgelehnt(self):
        ticket = _antwort_datei('sally_upload.json')
        faelle = [
            ('http', dict(ticket, uploadUrl='http://beispielkonto.blob.core.windows.net/x'), 'Invalid upload address'),
            ('fremder_host', dict(ticket, uploadUrl='https://127.0.0.1/x'), 'Invalid upload address'),
            ('benutzer', dict(ticket, uploadUrl='https://a:b@beispielkonto.blob.core.windows.net/x'),
             'Invalid upload address'),
            ('zu_gross', dict(ticket, maxBytes=len(TON) - 1), 'Recording too large for the provider'),
            ('kopf', dict(ticket, requiredHeaders={'Authorization': 'x'}), 'Invalid response from the provider'),
            ('ohne_id', dict(ticket, uploadId=None), 'Invalid response from the provider'),
        ]
        for name, antwort, text in faelle:
            with self.subTest(name):
                self.aufrufe.clear()
                self.antworten[('POST', UPLOADS)] = FakeAntwort(200, antwort)
                with self.assertRaises(TranskriptFehler) as ctx:
                    self.adapter._senden(self.auftrag, SPUREN, 'audio/webm')
                self.assertEqual((ctx.exception.art, ctx.exception.text), ('dauerhaft', text))
                self.assertFalse(self._aufrufe('PUT'))
        # ungültige Kennung der Aufnahme
        self._standard()
        for kennung in ('../x', '', None, 'a' * 65):
            with self.subTest(kennung=kennung):
                self.antworten[('POST', FINALIZE)] = FakeAntwort(200, {'recordingId': kennung})
                with self.assertRaises(TranskriptFehler) as ctx:
                    self.adapter._senden(self.auftrag, SPUREN, 'audio/webm')
                self.assertEqual(ctx.exception.art, 'dauerhaft')
        # zwei Spuren passen nicht zum Format mix
        with self.assertRaises(TranskriptFehler):
            self.adapter._senden(self.auftrag, [('0', TON), ('1', TON)], 'audio/webm')

    # --- Ergebnis ---

    def test_sally_zusammenfassung_und_aufgaben(self):
        self.auftrag.write({'zustand': 'gesendet', 'extern_id': REC})
        ergebnis = self.adapter._ergebnis(self.auftrag)
        # Sprecher ohne Zuordnung zu Mitarbeiter oder Kontakt, leere Segmente entfallen, nach Zeit sortiert
        self.assertEqual([(s['spur'], s['start'], s['ende'], s['text']) for s in ergebnis['segmente']], [
            ('?', 0.0, 2.4, 'Guten Tag.'),
            ('?', 2.6, 4.8, 'Eine Frage zur Police.'),
            ('?', 5.0, 6.5, 'Wie kann ich <b>helfen</b>?'),
        ])
        self.assertEqual(ergebnis['text'], 'Guten Tag. Eine Frage zur Police. Wie kann ich <b>helfen</b>?')
        self.assertEqual(ergebnis['sprache'], 'de-DE')
        # Zusammenfassung in der Sprache des Anbieters, bereinigt
        html = ergebnis['zusammenfassung_html']
        self.assertIn('Kunde fragt nach einem Angebot.', html)
        self.assertIn('Angebot bis Freitag.', html)
        self.assertIn('Police', html)
        self.assertNotIn('English summary', html)
        self.assertNotIn('<script', html)
        self.assertNotIn('onerror', html)
        self.assertLess(html.index('Kunde fragt'), html.index('Angebot bis Freitag'))
        self.assertLess(html.index('Angebot bis Freitag'), html.index('Police'))
        # Aufgaben im Format von Spec 8.3, Fälligkeit als Tage ab heute
        self.assertEqual(ergebnis['aufgaben'], [
            {'titel': 'Angebot senden', 'notiz': 'Mit Staffelpreisen', 'faellig_in_tagen': 3, 'fuer': 'ich'},
            {'titel': 'Rückruf', 'notiz': '', 'faellig_in_tagen': 0, 'fuer': 'ich'},
        ])
        self.env['wb.voip.zusammenfassung.adapter']._antwort_pruefen({
            'zusammenfassung_html': html, 'aufgaben': ergebnis['aufgaben'], 'themen': []})
        abfrage = self._aufrufe('GET', ZUSAMMENFASSUNGEN)[-1]
        self.assertEqual(abfrage['params']['includeDetails'], 'true')
        # Grenzen: Titel gekürzt, Fälligkeit höchstens 365 Tage, vergangene Fälligkeit 0
        liste = _zusammenfassungen(faellig_in=900)
        liste[1]['sectionItems'][2]['subject'] = 'x' * 300
        liste[1]['sectionItems'][2]['description'] = 'y' * 3000
        self.antworten[('GET', ZUSAMMENFASSUNGEN)] = FakeAntwort(200, liste)
        aufgabe = self.adapter._ergebnis(self.auftrag)['aufgaben'][0]
        self.assertEqual((len(aufgabe['titel']), len(aufgabe['notiz']), aufgabe['faellig_in_tagen']), (200, 2000, 365))
        liste = _zusammenfassungen(faellig_in=-5)
        self.antworten[('GET', ZUSAMMENFASSUNGEN)] = FakeAntwort(200, liste)
        self.assertEqual(self.adapter._ergebnis(self.auftrag)['aufgaben'][0]['faellig_in_tagen'], 0)
        # keine passende Sprache: erste gelungene Zusammenfassung; keine: nur das Transkript
        self.anbieter.sprache = 'fr'
        self.antworten[('GET', ZUSAMMENFASSUNGEN)] = FakeAntwort(200, _zusammenfassungen())
        self.assertIn('English summary', self.adapter._ergebnis(self.auftrag)['zusammenfassung_html'])
        self.antworten[('GET', ZUSAMMENFASSUNGEN)] = FakeAntwort(200, [])
        ohne = self.adapter._ergebnis(self.auftrag)
        self.assertNotIn('zusammenfassung_html', ohne)
        self.assertNotIn('aufgaben', ohne)
        self.assertEqual(len(ohne['segmente']), 3)

    def test_sally_ablauf_ueber_crons(self):
        self._spuren()
        Auftrag = self.env[AUFTRAG]
        Auftrag._cron_senden()
        self.assertEqual((self.auftrag.zustand, self.auftrag.extern_id), ('gesendet', REC))
        Auftrag._cron_abholen()
        self.assertEqual(self.auftrag.zustand, 'transkribiert')
        self.assertEqual({s['spur'] for s in self.auftrag._ergebnis_lesen()['segmente']}, {'?'})
        # Sally fasst selbst zusammen: kein eigener Zusammenfasser nötig
        self.assertFalse(self.auftrag.zusammenfasser_id)
        Auftrag._cron_zusammenfassen()
        self.assertEqual(self.auftrag.zustand, 'zusammengefasst')
        self.assertIn('Kunde fragt nach einem Angebot.', self.auftrag.zusammenfassung)
        self.assertNotIn('<script', self.auftrag.zusammenfassung)
        aufgaben = json.loads(self.auftrag.aufgaben_json)
        self.assertEqual([a['titel'] for a in aufgaben], ['Angebot senden', 'Rückruf'])
        # Sally kann nicht löschen: nichts beim Anbieter vorgemerkt
        self.assertFalse(self.auftrag.anbieter_loeschen_ab)

    # --- Löschen ---

    def test_sally_loeschen(self):
        self.assertNotIn('loeschen', self.adapter._faehigkeiten(self.anbieter))
        self.auftrag.write({'zustand': 'gesendet', 'extern_id': REC})
        with self.assertRaises(TranskriptFehler) as ctx:
            self.adapter._loeschen(self.auftrag)
        self.assertEqual((ctx.exception.art, ctx.exception.text),
                         ('dauerhaft', 'Deleting is not supported by the provider'))
        self.assertEqual(self.aufrufe, [])
        # Löschwunsch (z. B. Widerruf): Hinweis an die Transkript-Manager, kein Lösch-Cron
        with patch.object(type(self.auftrag), '_manuell_loeschen_melden', autospec=True) as melden:
            self.auftrag._anbieter_daten_entfernen()
        melden.assert_called_once()
        self.assertFalse(self.auftrag.anbieter_loeschen_ab)
        self.assertEqual(self.aufrufe, [])
        # endgültiger Fehler: ebenfalls nichts zum Löschen vorgemerkt
        self.auftrag._endgueltig('Test')
        self.assertFalse(self.auftrag.anbieter_loeschen_ab)
        self.assertEqual(self.aufrufe, [])

    # --- Fehler ---

    def test_sally_fehlerabbildung(self):
        faelle = [
            ('429', FakeAntwort(429, {'statusCode': 429, 'code': 'FUP_LIMIT_EXCEEDED'}), None,
             'voruebergehend', 'HTTP 429'),
            ('503', FakeAntwort(503, {}), None, 'voruebergehend', 'HTTP 503'),
            ('timeout', None, requests.exceptions.Timeout('x'), 'voruebergehend', 'Timeout'),
            ('verbindung', None, requests.exceptions.ConnectionError('x'), 'voruebergehend', 'Connection error'),
            ('401', FakeAntwort(401, {}), None, 'dauerhaft', 'HTTP 401'),
            ('403', FakeAntwort(403, {'code': 'TRANSCRIPT_DOWNLOAD_PREVENTED'}), None, 'dauerhaft', 'HTTP 403'),
            ('409', FakeAntwort(409, {'code': 'RECORDING_EXISTS_CHOICE_REQUIRED'}), None, 'dauerhaft', 'HTTP 409'),
            ('302', FakeAntwort(302, {}), None, 'dauerhaft', 'HTTP 302'),
            ('json', FakeAntwort(200, None, text='<html>'), None, 'dauerhaft', 'Invalid response from the provider'),
            ('liste', FakeAntwort(200, [1, 2]), None, 'dauerhaft', 'Invalid response from the provider'),
        ]
        self.auftrag.write({'zustand': 'gesendet', 'extern_id': REC})
        for name, antwort, ausnahme, art, text in faelle:
            with self.subTest(name):
                self._standard()
                self.fehler = ausnahme
                if antwort:
                    self.antworten[('GET', AUFNAHME)] = antwort
                with self.assertRaises(TranskriptFehler) as ctx:
                    self.adapter._status(self.auftrag)
                self.assertEqual((ctx.exception.art, ctx.exception.text), (art, text))
        self.fehler = None
        self._standard()
        # ungültige Segmente
        for segment in ({'startTime': 'x', 'endTime': 1, 'text': 'a'}, {'startTime': 0, 'endTime': 1, 'text': 5}, 'x'):
            with self.subTest(segment=segment):
                self.antworten[('GET', TRANSKRIPT)] = FakeAntwort(200, {'speakers': [], 'segments': [segment]})
                with self.assertRaises(TranskriptFehler) as ctx:
                    self.adapter._ergebnis(self.auftrag)
                self.assertEqual(ctx.exception.text, 'Invalid response from the provider')

    def test_sally_verzeichnis_fehler(self):
        einziges = _antwort_datei('sally_mitgliedschaften.json')[0]
        faelle = [
            ([], 'No Sally directory for this API key'),
            ([dict(einziges, isBlocked=True)], 'No Sally directory for this API key'),
            ([einziges, dict(einziges, directoryId='a1000000-0000-4000-8000-000000000002')],
             'Several Sally directories, please enter the directory ID'),
            ([dict(einziges, directoryId='../x')], 'No Sally directory for this API key'),
        ]
        for liste, text in faelle:
            with self.subTest(text=text, anzahl=len(liste)):
                self.antworten[('GET', MITGLIED)] = FakeAntwort(200, liste)
                with self.assertRaises(TranskriptFehler) as ctx:
                    self.adapter._senden(self.auftrag, SPUREN, 'audio/webm')
                self.assertEqual((ctx.exception.art, ctx.exception.text), ('dauerhaft', text))
                self.assertFalse(self._aufrufe('POST', UPLOADS))
        # ohne Schlüssel kein Aufruf
        self._standard()
        self.aufrufe.clear()
        self.anbieter.api_key = False
        with self.assertRaises(TranskriptFehler) as ctx:
            self.adapter._senden(self.auftrag, SPUREN, 'audio/webm')
        self.assertEqual((ctx.exception.art, ctx.exception.text), ('dauerhaft', 'API key missing'))
        self.assertEqual(self.aufrufe, [])

    def test_sally_fehlertext_ohne_schluessel(self):
        spiegel = FakeAntwort(401, {'message': 'Unauthorized: ' + SCHLUESSEL}, text='Bearer ' + SCHLUESSEL)
        self.antworten[('GET', AUFNAHME)] = spiegel
        self.auftrag.write({'zustand': 'gesendet', 'extern_id': REC})
        with self.assertLogs('odoo.addons.wb_voip_transkript', level='DEBUG') as logs:
            self.auftrag._schritt_abholen()
        self.assertEqual((self.auftrag.zustand, self.auftrag.fehler_text), ('fehler', 'HTTP 401'))
        for text in logs.output + [self.auftrag.fehler_text]:
            self.assertNotIn(SCHLUESSEL, text)
        self.fehler = requests.exceptions.ConnectionError('Bearer ' + SCHLUESSEL)
        with self.assertRaises(TranskriptFehler) as ctx:
            self.adapter._status(self.auftrag)
        self.assertNotIn(SCHLUESSEL, repr(ctx.exception))

    # --- Verbindungstest ---

    def test_sally_verbindung_testen(self):
        ergebnis = self.anbieter.with_user(self.user_tm).with_context(lang='en_US').action_verbindung_testen()
        self.assertEqual(ergebnis['params']['type'], 'success')
        self.assertEqual(ergebnis['params']['message'], 'The connection to Sally works.')
        self.assertEqual([(a['methode'], a['url']) for a in self.aufrufe], [('GET', MITGLIED)])
        # eingetragenes Verzeichnis, auf das der Schlüssel keinen Zugriff hat
        self.anbieter.sally_verzeichnis = 'a1000000-0000-4000-8000-000000000002'
        with self.assertRaises(UserError) as ctx:
            self.adapter.with_context(lang='en_US')._verbindung_testen(self.anbieter)
        self.assertIn('not accessible', str(ctx.exception))
        self.anbieter.sally_verzeichnis = VERZ_GESPERRT
        with self.assertRaises(UserError):
            self.adapter._verbindung_testen(self.anbieter)
        self.antworten[('GET', MITGLIED)] = FakeAntwort(401, {})
        self.anbieter.sally_verzeichnis = False
        with self.assertRaises(UserError) as ctx:
            self.adapter.with_context(lang='en_US')._verbindung_testen(self.anbieter)
        self.assertIn('HTTP 401', str(ctx.exception))


def _anfrage_fake(pfad, koerper):
    """Stand-in for ``odoo.http.request`` as seen by ``_webhook_pruefen``."""
    return SimpleNamespace(httprequest=SimpleNamespace(path=pfad, get_data=lambda cache=True: koerper))


@tagged('wb_voip_transkript', 'post_install', '-at_install')
class TestSallyWebhook(SallyBasis, HttpCase):
    """Sally webhooks are per account (no per-job URL, no signature): a secret path token per
    provider, the job is found by ``recordingId``; the body is never taken as a result."""

    def setUp(self):
        super().setUp()
        ratenbegrenzer_zuruecksetzen()
        self.addCleanup(ratenbegrenzer_zuruecksetzen)
        self.anbieter.write({'nutzt_webhook': True, 'sally_verzeichnis': VERZ})

    def _einrichten(self):
        """Send once so that the webhook is registered; return the path of its URL."""
        self.adapter._senden(self.auftrag, SPUREN, 'audio/webm')
        url = self._aufrufe('POST', WEBHOOKS)[-1]['json']['url']
        return urlsplit(url).path

    def test_sally_webhook_einrichten(self):
        pfad = self._einrichten()
        anmeldung = self._aufrufe('POST', WEBHOOKS)[0]
        self.assertEqual(anmeldung['headers']['Authorization'], 'Bearer ' + SCHLUESSEL)
        self.assertEqual({k: v for k, v in anmeldung['json'].items() if k != 'url'},
                         {'event': 'summary.ready', 'name': 'WB VoIP', 'directoryWide': False})
        self.assertTrue(pfad.startswith('/wb_voip_transkript/hook/sally/'))
        token = pfad.rsplit('/', 1)[1]
        self.assertGreaterEqual(len(token), 32)
        # nur verschlüsselt gespeichert
        gespeichert = self.env['ir.config_parameter'].sudo().get_param(self.anbieter._webhook_parameter())
        self.assertNotIn(token, gespeichert)
        self.assertEqual(geheimnis.entschluesseln(self.env, gespeichert), token)
        self.assertEqual(self.anbieter._webhook_token(), token)
        # zweiter Auftrag: kein zweiter Webhook
        self.adapter._senden(self.auftrag, SPUREN, 'audio/webm')
        self.assertEqual(len(self._aufrufe('POST', WEBHOOKS)), 1)
        # Anbieter gelöscht: Token mit gelöscht
        weiterer = self.env['wb.voip.transkript.anbieter'].create({'name': 'Sally 2', 'code': 'sally'})
        weiterer._webhook_token_speichern('t' * 43)
        parameter = weiterer._webhook_parameter()
        self.assertTrue(self.env['ir.config_parameter'].sudo().get_param(parameter))
        weiterer.unlink()
        self.assertFalse(self.env['ir.config_parameter'].sudo().get_param(parameter))

    def test_sally_webhook_einrichten_fehler(self):
        # Anmeldung scheitert: Senden gelingt trotzdem; Token bleibt (gleiche Adresse beim nächsten Versuch),
        # der Merker nicht, das nächste Senden versucht es genau einmal neu
        self.antworten[('POST', WEBHOOKS)] = FakeAntwort(403, {})
        self.assertEqual(self.adapter._senden(self.auftrag, SPUREN, 'audio/webm'), REC)
        token = self.anbieter._webhook_token()
        self.assertTrue(token)
        self.assertFalse(self.anbieter._webhook_angemeldet())
        self._standard()
        self.adapter._senden(self.auftrag, SPUREN, 'audio/webm')
        self.assertTrue(self.anbieter._webhook_angemeldet())
        self.assertEqual(self.anbieter._webhook_token(), token)
        anmeldungen = self._aufrufe('POST', WEBHOOKS)
        self.assertEqual(len(anmeldungen), 2)
        self.assertEqual(anmeldungen[0]['json']['url'], anmeldungen[1]['json']['url'])
        self.adapter._senden(self.auftrag, SPUREN, 'audio/webm')
        self.assertEqual(len(self._aufrufe('POST', WEBHOOKS)), 2)
        # ohne Haken kein Webhook
        self.anbieter.nutzt_webhook = False
        self.aufrufe.clear()
        self.adapter._senden(self.auftrag, SPUREN, 'audio/webm')
        self.assertFalse(self._aufrufe('POST', WEBHOOKS))

    def test_sally_webhook_einrichten_ohne_koerper(self):
        # 201 ohne JSON-Körper gilt als angemeldet; zweites Senden meldet nicht noch einmal an
        self.antworten[('POST', WEBHOOKS)] = FakeAntwort(201, None)
        self.adapter._senden(self.auftrag, SPUREN, 'audio/webm')
        self.assertTrue(self.anbieter._webhook_token())
        self.assertTrue(self.anbieter._webhook_angemeldet())
        self.adapter._senden(self.auftrag, SPUREN, 'audio/webm')
        self.assertEqual(len(self._aufrufe('POST', WEBHOOKS)), 1)

    def test_sally_webhook_anmeldung_fehler_stoppt_senden_nicht(self):
        # Anmeldung wirft (Datenbank, Schlüssel): Senden gelingt, extern_id bleibt, kein zweiter Upload
        self._spuren()
        Auftrag = self.env[AUFTRAG]
        for fehler in (UserError('x'), RuntimeError('x')):
            with self.subTest(fehler=type(fehler).__name__):
                self.aufrufe.clear()
                self.auftrag.write({'zustand': 'hochgeladen', 'extern_id': False, 'naechster_versuch': False})
                with patch.object(type(self.adapter), '_webhook_einrichten', autospec=True, side_effect=fehler), \
                        self.assertLogs('odoo.addons.wb_voip_transkript', level='WARNING') as logs:
                    Auftrag._cron_senden()
                self.assertEqual((self.auftrag.zustand, self.auftrag.extern_id), ('gesendet', REC))
                self.assertIn(type(fehler).__name__, '\n'.join(logs.output))
                Auftrag._cron_senden()
                self.assertEqual(len(self._aufrufe('PUT')), 1)
                self.assertEqual(self.auftrag.extern_id, REC)

    def test_sally_webhook_anmeldung_liest_frisch(self):
        # Der Parameter-Cache des Workers sagt „nicht angemeldet“, die Datenbank (anderer Worker) schon:
        # unter der Sperre zählt die Datenbank, kein zweiter Webhook; danach ist der Cache geleert
        self.assertFalse(self.anbieter._webhook_angemeldet())
        self.assertIsNone(self.anbieter._webhook_token())
        token = 'f' * 43
        self.env.cr.execute(
            "INSERT INTO ir_config_parameter (key, value) VALUES (%s, %s), (%s, %s)",
            (self.anbieter._webhook_parameter(), geheimnis.verschluesseln(self.env, token),
             'wb_voip_transkript.anbieter_%s.webhook_angemeldet' % self.anbieter.id, '1'))
        # Cache noch veraltet
        self.assertIsNone(self.anbieter._webhook_token())
        self.adapter._senden(self.auftrag, SPUREN, 'audio/webm')
        self.assertFalse(self._aufrufe('POST', WEBHOOKS))
        self.assertEqual(self.anbieter._webhook_token(), token)
        self.assertTrue(self.anbieter._webhook_angemeldet())

    def test_sally_webhook_pruefen(self):
        pfad = self._einrichten()
        self.aufrufe.clear()
        gut = json.dumps({'recordingId': REC, 'summary': 'Inhalt'}).encode()
        self.assertEqual(self.adapter._webhook_pruefen(self.anbieter, _anfrage_fake(pfad, gut)), REC)
        token = pfad.rsplit('/', 1)[1]
        falsch = token[:-1] + ('A' if token[-1] != 'A' else 'B')
        for name, anfrage in (
                ('falscher_token', _anfrage_fake(pfad.replace(token, falsch), gut)),
                ('ohne_token', _anfrage_fake('/wb_voip_transkript/hook/sally/', gut)),
                ('auftrag_token', _anfrage_fake('/wb_voip_transkript/hook/sally/' + 'x' * 43, gut)),
                ('kein_json', _anfrage_fake(pfad, b'<html>')),
                ('liste', _anfrage_fake(pfad, b'[1]')),
                ('ohne_kennung', _anfrage_fake(pfad, json.dumps({'summary': 'x'}).encode())),
                ('kennung_ungueltig', _anfrage_fake(pfad, json.dumps({'recordingId': '../x'}).encode()))):
            with self.subTest(name):
                self.assertIsNone(self.adapter._webhook_pruefen(self.anbieter, anfrage))
        # ohne Token beim Anbieter: nichts gilt
        self.env['ir.config_parameter'].sudo().set_param(self.anbieter._webhook_parameter(), False)
        self.assertIsNone(self.adapter._webhook_pruefen(self.anbieter, _anfrage_fake(pfad, gut)))
        self.assertEqual(self.aufrufe, [])

    def test_sally_webhook_nur_zusammenfassung(self):
        # Körper ohne recordingId (Payload der Hilfe-Seite): Kennung über die API nachschlagen
        pfad = self._einrichten()
        self.aufrufe.clear()
        koerper = json.dumps({'recordingSummaryId': ZUS_ID, 'summary': 'Inhalt'}).encode()
        self.assertEqual(self.adapter._webhook_pruefen(self.anbieter, _anfrage_fake(pfad, koerper)), REC)
        self.assertEqual([(a['methode'], a['url']) for a in self.aufrufe], [('GET', ZUSAMMENFASSUNG)])
        self.assertEqual(self.aufrufe[0]['params'], {'fields': 'recordingId'})

    def test_sally_webhook_http(self):
        pfad = self._einrichten()
        self.auftrag.write({'zustand': 'gesendet', 'extern_id': REC})
        abholen = self.env.ref('wb_voip_transkript.cron_abholen')

        def senden(url, daten):
            koerper = daten if isinstance(daten, str) else json.dumps(daten)
            antwort = self.url_open(url, data=koerper, headers={'Content-Type': 'application/json'})
            self.env.invalidate_all()
            return antwort

        with self._ausloeser() as ausloeser:
            antwort = senden(pfad, {'recordingId': REC, 'summary': '<script>x</script>'})
        self.assertEqual((antwort.status_code, antwort.json()), (200, {}))
        self.assertEqual([aufruf.args[0].id for aufruf in ausloeser.call_args_list], [abholen.id])
        # nichts aus dem Körper übernommen
        self.assertEqual(self.auftrag.zustand, 'gesendet')
        self.assertFalse(self.auftrag.zusammenfassung)
        token = pfad.rsplit('/', 1)[1]
        fremd = self.env[AUFTRAG].create({
            'user_id': self.user_t.id, 'company_id': self.firma.id, 'art': 'gespraech',
            'anbieter_id': self._bereit(self.env['res.company'].create({'name': 'Andere Firma'})).id,
            'zustand': 'gesendet', 'extern_id': 'a1000000-0000-4000-8000-000000000099', 'format': 'mix'})
        # falsches oder fehlendes Token: 404 ohne Hinweis, nichts angestoßen
        with self._ausloeser() as ausloeser:
            for url in (pfad.replace(token, 'x' * 43), pfad.rsplit('/', 1)[0] + '/kurz'):
                with self.subTest(url=url):
                    antwort = senden(url, {'recordingId': REC})
                    self.assertEqual((antwort.status_code, antwort.json()), (404, {}))
        ausloeser.assert_not_called()
        # gültiges Anbieter-Token ohne bekannten Auftrag: immer 200, nur Abholen für offene Aufträge
        # (Sallys Webhook feuert auch für Meetings außerhalb von Odoo; Fehlerantworten könnten ihn abschalten)
        self.antworten[('GET', ZUSAMMENFASSUNG)] = FakeAntwort(404, {})
        ohne_auftrag = [
            ('unbekannte_aufnahme', {'recordingId': 'a1000000-0000-4000-8000-000000000077'}),
            ('anderer_anbieter', {'recordingId': fremd.extern_id}),
            ('ohne_kennung', {'summary': 'x'}),
            ('nicht_aufloesbar', {'recordingSummaryId': ZUS_ID}),
            ('kein_json', '<html>'),
            ('zu_gross', {'recordingId': REC, 'x': 'y' * (70 * 1024)}),
        ]
        stand = (self.auftrag.zustand, self.auftrag.naechster_versuch, self.auftrag.zusammenfassung)
        for name, daten in ohne_auftrag:
            with self.subTest(name), self._ausloeser() as ausloeser:
                antwort = senden(pfad, daten)
                self.assertEqual((antwort.status_code, antwort.json()), (200, {}))
                self.assertEqual([aufruf.args[0].id for aufruf in ausloeser.call_args_list], [abholen.id])
                self.assertEqual((self.auftrag.zustand, self.auftrag.naechster_versuch,
                                  self.auftrag.zusammenfassung), stand)
                self.assertEqual(fremd.zustand, 'gesendet')
        # zu groß: Körper nicht gelesen, also auch keine Anfrage an Sally
        self.aufrufe.clear()
        with self._ausloeser():
            antwort = senden(pfad, {'recordingSummaryId': ZUS_ID, 'x': 'y' * (70 * 1024)})
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(self.aufrufe, [])
        # über der Grenze der Route (1 MiB) antwortet Odoo selbst mit 413, das Abfragen holt ab
        with self._ausloeser() as ausloeser:
            antwort = senden(pfad, {'x': 'y' * (1024 * 1024 + 10)})
        self.assertEqual(antwort.status_code, 413)
        ausloeser.assert_not_called()
        # ohne offene Aufträge des Anbieters: 200, kein Auslöser
        self.auftrag.write({'zustand': 'transkribiert'})
        with self._ausloeser() as ausloeser:
            antwort = senden(pfad, {'recordingId': 'a1000000-0000-4000-8000-000000000077'})
        self.assertEqual(antwort.status_code, 200)
        ausloeser.assert_not_called()
        self.auftrag.write({'zustand': 'gesendet'})
        # schon abgeholt: harmlos, kein Auslöser
        self.auftrag.write({'zustand': 'transkribiert'})
        with self._ausloeser() as ausloeser:
            antwort = senden(pfad, {'recordingId': REC})
        self.assertEqual(antwort.status_code, 200)
        ausloeser.assert_not_called()
