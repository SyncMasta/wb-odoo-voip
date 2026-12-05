import ipaddress
import socket
from unittest.mock import patch

import requests

from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.wb_voip.tools import netz
from odoo.addons.wb_voip_transkript.models import adapter_whisper
from odoo.addons.wb_voip_transkript.models.adapter import TranskriptFehler

from .common import TranskriptCase
from .test_adapter_voxtral import FakeAntwort

ADAPTER = 'wb.voip.transkript.adapter.whisper'
AUFTRAG = 'wb.voip.transkript.auftrag'
MODUL = 'odoo.addons.wb_voip_transkript.models.adapter_whisper'
SCHLUESSEL = 'whisper-schluessel-geheim'
HOST = 'whisper.example.org'
SPUREN = [('0', b'ton-spur-0'), ('1', b'ton-spur-1')]
ANTWORTEN = {
    b'ton-spur-0': {'language': 'german', 'text': 'Guten Tag. Wie kann ich helfen?', 'segments': [
        {'id': 0, 'start': 0.0, 'end': 2.4, 'text': ' Guten Tag.'},
        {'id': 1, 'start': 5.0, 'end': 6.5, 'text': ' Wie kann ich helfen?'}]},
    b'ton-spur-1': {'language': 'german', 'text': 'Eine Frage zur Police.', 'segments': [
        {'id': 0, 'start': 2.6, 'end': 4.8, 'text': ' Eine Frage zur Police.'}]},
}


def _aufloesung(*adressen):
    """Fake ``getaddrinfo`` result for the given IP addresses (never real DNS)."""
    ergebnis = []
    for ip in adressen:
        if ':' in ip:
            ergebnis.append((socket.AF_INET6, socket.SOCK_STREAM, 6, '', (ip, 443, 0, 0)))
        else:
            ergebnis.append((socket.AF_INET, socket.SOCK_STREAM, 6, '', (ip, 443)))
    return ergebnis


@tagged('wb_voip_transkript', 'post_install', '-at_install')
class TestAdapterWhisper(TranskriptCase):
    """Own Whisper server (OpenAI-compatible) with patched ``requests`` and DNS (no network)."""

    def setUp(self):
        super().setUp()
        self._lizenz_vtrs()
        self.firma = self.env.company
        self.anbieter = self._bereit(self.firma)
        self.anbieter.write({'code': 'whisper', 'modell': 'Systran/faster-whisper-small',
                             'basis_url': 'https://%s' % HOST})
        self.anbieter.api_key = False
        self.adapter = self.env[ADAPTER]
        self.kunde = self.env['res.partner'].create({'name': 'Kunde Muster', 'phone': '+49 170 1234567'})
        self.auftrag = self.env[AUFTRAG].create({
            'user_id': self.user_t.id, 'company_id': self.firma.id, 'art': 'gespraech',
            'anbieter_id': self.anbieter.id, 'zustand': 'hochgeladen', 'format': 'kanaele',
            'kanaele': 2, 'dauer_sek': 30, 'partner_id': self.kunde.id})
        self.aufrufe = []
        self.dns = []
        # Name des Servers löst standardmäßig auf eine private Adresse auf
        self._dns('10.0.0.7')
        # requests.post darf nie benutzt werden (kein Weg an der festen Adresse vorbei)
        patcher = patch(MODUL + '.requests.post', side_effect=AssertionError('requests.post benutzt'))
        self.post = patcher.start()
        self.addCleanup(patcher.stop)

    def _dns(self, *adressen, fehler=None):
        def aufloesen(host, port, *args, **kwargs):
            self.dns.append(host)
            if fehler:
                raise fehler
            # IP-Literale ohne DNS, wie das echte getaddrinfo
            try:
                return _aufloesung(str(ipaddress.ip_address(host)))
            except ValueError:
                return _aufloesung(*adressen)

        patcher = patch.object(netz.socket, 'getaddrinfo', side_effect=aufloesen)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _anfrage(self, antworten=None, fehler=None):
        """Patch ``requests.Session.request``; answers by track (file content), calls are recorded."""
        def request(methode, url, **kwargs):
            self.aufrufe.append(dict(kwargs, methode=methode, url=url))
            if fehler:
                raise fehler
            dateien = kwargs.get('files')
            if not dateien:
                return (antworten or {}).get('get') or FakeAntwort(200, {'data': []})
            inhalt = dateien['file'][1]
            antwort = (antworten or {}).get(inhalt)
            return antwort if antwort is not None else FakeAntwort(200, ANTWORTEN[inhalt])

        patcher = patch(MODUL + '.requests.Session.request', side_effect=request)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _spuren(self, spuren=SPUREN):
        patcher = patch.object(type(self.env[AUFTRAG]), '_spuren', lambda auftrag: list(spuren))
        patcher.start()
        self.addCleanup(patcher.stop)

    # --- Vertrag ---

    def test_faehigkeiten_format(self):
        self.assertEqual(self.adapter._faehigkeiten(self.anbieter), frozenset({'kanaele', 'mix'}))
        self.assertEqual(self.adapter._aufnahmeformat(self.anbieter), 'kanaele')
        self.assertIsNone(self.adapter._max_dauer_min(self.anbieter))
        self.assertEqual(self.anbieter._adapter()._name, ADAPTER)

    def test_ohne_schluessel_nutzbar(self):
        # eigener Server ohne Schlüssel: Anbieter gilt beim Start als nutzbar, Voxtral ohne Schlüssel nicht
        anruf = self._anruf(self.user_t)
        self.assertFalse(self.anbieter.api_key_gesetzt)
        self.assertEqual(anruf._wb_voip_transkript_anbieter(self.firma), self.anbieter)
        self.anbieter.write({'code': 'voxtral'})
        self.assertFalse(anruf._wb_voip_transkript_anbieter(self.firma))

    def test_senden_ohne_netz(self):
        self._anfrage()
        extern_id = self.adapter._senden(self.auftrag, SPUREN, 'audio/webm')
        self.assertEqual(extern_id, 'sync-%d' % self.auftrag.id)
        self.assertEqual(self.aufrufe, [])
        self.assertEqual(self.adapter._status(self.auftrag), 'fertig')
        # ein unlesbarer Schlüssel lässt den Auftrag schon beim Senden scheitern
        self.anbieter.api_key = SCHLUESSEL
        with patch.object(type(self.anbieter), '_api_key',
                          side_effect=UserError("API key unreadable, please enter it again.")):
            with self.assertRaises(TranskriptFehler) as ctx:
                self.adapter._senden(self.auftrag, SPUREN, 'audio/webm')
        self.assertEqual(ctx.exception.art, 'dauerhaft')
        self.assertEqual(self.aufrufe, [])

    # --- Netzprüfung (Review Focus 4) ---

    def test_whisper_ziel_gesperrt(self):
        self._anfrage()
        self._spuren()
        gesperrt = ['http://%s' % HOST, 'http://x', 'https://127.0.0.1', 'https://169.254.169.254',
                    'https://[::1]', 'https://[::ffff:127.0.0.1]', 'https://0.0.0.0', 'https://224.0.0.1',
                    'https://user:pw@%s' % HOST, 'https://%s/?x=1' % HOST, 'https://%s/#a' % HOST,
                    'https://%s:0' % HOST, 'https://%s:99999' % HOST, 'https://%s:abc' % HOST,
                    'https://%s/a b' % HOST, 'https://%s/\n' % HOST, 'ftp://%s' % HOST, 'https://', '', False,
                    'https://-x.example.org']
        for url in gesperrt:
            with self.subTest(url=url), self.assertRaises(ValidationError):
                self.anbieter.write({'basis_url': url})
        # gültige Adresse: ab hier scheitert nur noch die Auflösung des Namens
        self.anbieter.basis_url = 'https://%s' % HOST
        self.assertEqual(self.anbieter.basis_url, 'https://%s' % HOST)
        # Name, der auf eine gesperrte Adresse auflöst: Prüfung vor jeder Anfrage, kein Request
        for ip in ('::1', '127.0.0.1', '169.254.169.254', '::ffff:169.254.169.254'):
            with self.subTest(ip=ip):
                self._dns(ip)
                self.dns.clear()
                with self.assertRaises(TranskriptFehler) as ctx:
                    self.adapter._ergebnis(self.auftrag)
                self.assertEqual((ctx.exception.art, ctx.exception.text),
                                 ('dauerhaft', 'Target address not allowed'))
                self.assertEqual(self.dns, [HOST])
                with self.assertRaises(TranskriptFehler):
                    self.adapter._verbindung_testen(self.anbieter)
        # ein gesperrter Eintrag unter mehreren sperrt das ganze Ziel
        self._dns('10.0.0.7', '127.0.0.1')
        with self.assertRaises(TranskriptFehler):
            self.adapter._ergebnis(self.auftrag)
        self.assertEqual(self.aufrufe, [])
        self.post.assert_not_called()

    def test_whisper_private_netze_erlaubt(self):
        self._anfrage()
        self._spuren([('m', b'ton-spur-0')])
        for url, ziel in (('https://10.0.0.5', 'https://10.0.0.5:443/v1/audio/transcriptions'),
                          ('https://192.168.1.10:8443/', 'https://192.168.1.10:8443/v1/audio/transcriptions'),
                          ('https://[fd00::5]/whisper', 'https://[fd00::5]:443/whisper/v1/audio/transcriptions')):
            with self.subTest(url=url):
                self.anbieter.basis_url = url
                self.aufrufe.clear()
                self.adapter._ergebnis(self.auftrag)
                self.assertEqual(self.aufrufe[0]['url'], ziel)

    def test_whisper_feste_adresse(self):
        # Verbindung zur geprüften IP, der Name bleibt Host-Header und TLS-Name (kein DNS-Rebinding)
        self._anfrage()
        self._spuren([('m', b'ton-spur-0')])
        self.anbieter.basis_url = 'https://%s:8443/stt/' % HOST
        self.dns.clear()
        self.adapter._ergebnis(self.auftrag)
        self.assertEqual(self.dns, [HOST])
        aufruf = self.aufrufe[0]
        self.assertEqual(aufruf['url'], 'https://10.0.0.7:8443/stt/v1/audio/transcriptions')
        self.assertEqual(aufruf['headers']['Host'], '%s:8443' % HOST)
        self.assertIs(aufruf['allow_redirects'], False)
        transport = adapter_whisper._FesteAdresse(HOST)
        self.assertEqual(transport.poolmanager.connection_pool_kw['server_hostname'], HOST)
        self.assertEqual(transport.poolmanager.connection_pool_kw['assert_hostname'], HOST)
        # Standardport: Host-Header ohne Port
        self.anbieter.basis_url = 'https://%s' % HOST
        self.aufrufe.clear()
        self.adapter._ergebnis(self.auftrag)
        self.assertEqual(self.aufrufe[0]['headers']['Host'], HOST)

    def test_whisper_umleitung_nicht_gefolgt(self):
        umleitung = FakeAntwort(302, {'segments': []})
        self._anfrage({b'ton-spur-0': umleitung})
        self._spuren([('m', b'ton-spur-0')])
        with self.assertRaises(TranskriptFehler) as ctx:
            self.adapter._ergebnis(self.auftrag)
        self.assertEqual((ctx.exception.art, ctx.exception.text), ('dauerhaft', 'HTTP 302'))

    # --- Anfrage und Ergebnis ---

    def test_whisper_openai_format(self):
        self._anfrage()
        self._spuren()
        ergebnis = self.adapter._ergebnis(self.auftrag)
        # je Spur ein Aufruf
        self.assertEqual(len(self.aufrufe), 2)
        for aufruf, (spur, ton) in zip(self.aufrufe, SPUREN):
            self.assertEqual(aufruf['methode'], 'post')
            self.assertEqual(aufruf['url'], 'https://10.0.0.7:443/v1/audio/transcriptions')
            self.assertEqual(aufruf['timeout'], (5, 300))
            self.assertNotIn('verify', aufruf)
            name, inhalt, mimetype = aufruf['files']['file']
            self.assertEqual((inhalt, mimetype), (ton, 'audio/webm'))
            self.assertTrue(name.endswith('.webm'))
            daten = dict(aufruf['data'])
            self.assertEqual(daten, {'model': 'Systran/faster-whisper-small', 'language': 'de',
                                     'response_format': 'verbose_json'})
        self.assertEqual([(s['spur'], s['start'], s['ende'], s['text']) for s in ergebnis['segmente']], [
            ('0', 0.0, 2.4, 'Guten Tag.'),
            ('1', 2.6, 4.8, 'Eine Frage zur Police.'),
            ('0', 5.0, 6.5, 'Wie kann ich helfen?'),
        ])
        self.assertEqual(ergebnis['text'], 'Guten Tag. Eine Frage zur Police. Wie kann ich helfen?')

    def test_whisper_mix_und_standardmodell(self):
        self.anbieter.write({'modell': False, 'sprache': False})
        self._anfrage()
        self._spuren([('m', b'ton-spur-1')])
        ergebnis = self.adapter._ergebnis(self.auftrag)
        self.assertEqual(len(self.aufrufe), 1)
        daten = dict(self.aufrufe[0]['data'])
        self.assertEqual(daten['model'], 'whisper-1')
        self.assertNotIn('language', daten)
        self.assertEqual([s['spur'] for s in ergebnis['segmente']], ['m'])

    def test_whisper_ohne_schluessel(self):
        self._anfrage()
        self._spuren()
        self.adapter._ergebnis(self.auftrag)
        for aufruf in self.aufrufe:
            self.assertNotIn('Authorization', aufruf['headers'])
        # mit Schlüssel als Bearer
        self.anbieter.api_key = SCHLUESSEL
        self.aufrufe.clear()
        self.adapter._ergebnis(self.auftrag)
        self.assertEqual(self.aufrufe[0]['headers']['Authorization'], 'Bearer ' + SCHLUESSEL)

    # --- Fehler ---

    def test_fehlerabbildung(self):
        faelle = [
            ('503', FakeAntwort(503, {}), None, 'voruebergehend', 'HTTP 503'),
            ('429', FakeAntwort(429, {}), None, 'voruebergehend', 'HTTP 429'),
            ('timeout', None, requests.exceptions.Timeout('x'), 'voruebergehend', 'Timeout'),
            ('verbindung', None, requests.exceptions.ConnectionError('x'), 'voruebergehend', 'Connection error'),
            ('ssl', None, requests.exceptions.SSLError('x'), 'voruebergehend', 'Connection error'),
            ('401', FakeAntwort(401, {}), None, 'dauerhaft', 'HTTP 401'),
            ('json', FakeAntwort(200, None, text='<html>'), None, 'dauerhaft', 'Invalid response from the provider'),
        ]
        for name, antwort, ausnahme, art, text in faelle:
            with self.subTest(name):
                self._anfrage({b'ton-spur-0': antwort} if antwort else None, fehler=ausnahme)
                self._spuren()
                with self.assertRaises(TranskriptFehler) as ctx:
                    self.adapter._ergebnis(self.auftrag)
                self.assertEqual((ctx.exception.art, ctx.exception.text), (art, text))

    def test_dns_fehler_voruebergehend(self):
        self._anfrage()
        self._spuren()
        self._dns(fehler=socket.gaierror(-2, 'Name or service not known'))
        with self.assertRaises(TranskriptFehler) as ctx:
            self.adapter._ergebnis(self.auftrag)
        self.assertEqual((ctx.exception.art, ctx.exception.text), ('voruebergehend', 'Name resolution failed'))
        self.assertEqual(self.aufrufe, [])

    def test_fehlertext_ohne_schluessel(self):
        self.anbieter.api_key = SCHLUESSEL
        spiegel = FakeAntwort(401, {'message': 'Unauthorized: ' + SCHLUESSEL}, text='Bearer ' + SCHLUESSEL)
        self._anfrage({b'ton-spur-0': spiegel})
        self._spuren()
        self.auftrag.write({'zustand': 'gesendet', 'extern_id': 'sync-1'})
        with self.assertLogs('odoo.addons.wb_voip_transkript', level='DEBUG') as logs:
            self.auftrag._schritt_abholen()
        self.assertEqual((self.auftrag.zustand, self.auftrag.fehler_text), ('fehler', 'HTTP 401'))
        for text in logs.output + [self.auftrag.fehler_text]:
            self.assertNotIn(SCHLUESSEL, text)
        self._anfrage(fehler=requests.exceptions.ConnectionError('Bearer ' + SCHLUESSEL))
        with self.assertRaises(TranskriptFehler) as ctx:
            self.adapter._ergebnis(self.auftrag)
        self.assertNotIn(SCHLUESSEL, repr(ctx.exception))

    # --- Verbindungstest ---

    def test_verbindung_testen_ohne_schluessel(self):
        self._anfrage()
        ergebnis = self.anbieter.with_user(self.user_tm).with_context(lang='en_US').action_verbindung_testen()
        self.assertEqual(ergebnis['params']['type'], 'success')
        self.assertIn(HOST, ergebnis['params']['message'])
        aufruf = self.aufrufe[0]
        self.assertEqual((aufruf['methode'], aufruf['url']), ('get', 'https://10.0.0.7:443/v1/models'))
        self.assertEqual(aufruf['timeout'], (5, 30))
        self.assertNotIn('Authorization', aufruf['headers'])
        # Fehler: Meldung nennt Adresse und HTTP-Status
        self._anfrage({'get': FakeAntwort(404, {})})
        ergebnis = self.anbieter.with_user(self.user_tm).with_context(lang='en_US').action_verbindung_testen()
        self.assertEqual(ergebnis['params']['type'], 'danger')
        self.assertIn('https://%s' % HOST, ergebnis['params']['message'])
        self.assertIn('HTTP 404', ergebnis['params']['message'])
        with self.assertRaises(UserError):
            self.adapter._verbindung_testen(self.anbieter)

    # --- Zusammenspiel mit den Crons ---

    def test_ablauf_ueber_crons(self):
        self._anfrage()
        self._spuren()
        self.env[AUFTRAG]._cron_senden()
        self.assertEqual((self.auftrag.zustand, self.auftrag.extern_id), ('gesendet', 'sync-%d' % self.auftrag.id))
        self.assertEqual(self.aufrufe, [])
        self.env[AUFTRAG]._cron_abholen()
        self.assertEqual(self.auftrag.zustand, 'transkribiert')
        self.assertEqual(len(self.aufrufe), 2)
        self.assertEqual([s['spur'] for s in self.auftrag._ergebnis_lesen()['segmente']], ['0', '1', '0'])

    def test_voruebergehender_fehler_wiederholt_spaeter(self):
        self._anfrage({b'ton-spur-1': FakeAntwort(503, {})})
        self._spuren()
        self.auftrag.write({'zustand': 'gesendet', 'extern_id': 'sync-1'})
        self.auftrag._schritt_abholen()
        self.assertEqual((self.auftrag.zustand, self.auftrag.versuche, self.auftrag.fehler_text),
                         ('gesendet', 1, 'HTTP 503'))
