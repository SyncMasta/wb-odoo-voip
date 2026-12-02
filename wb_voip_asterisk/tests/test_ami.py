import socket
import time
from unittest.mock import patch

from odoo.tests import BaseCase, tagged

from odoo.addons.wb_voip_asterisk.tools import ami, netz

from .common import AMI_HOST, AMI_SECRET
from .fake_ami import FakeAmi, selbstsigniert

# Eigener, auffälliger Benutzername: „odoo“ stünde schon im Namen des Loggers
BENUTZER = 'ami-nutzer-x7'
LOGGER = ami.__name__


@tagged('wb_voip_asterisk', 'post_install', '-at_install')
class TestAmi(BaseCase):
    """AMI client: short session, MD5 login, allow-list, limits; against the fake AMI on loopback."""

    def setUp(self):
        super().setUp()
        self.fake = FakeAmi(BENUTZER, AMI_SECRET).start()
        self.addCleanup(self.fake.stop)

    def _sitzung(self, port=None, **kwargs):
        port = port or self.fake.port
        werte = {
            # Loopback nur hier per Parameter freigegeben (Fake-Anlage auf 127.0.0.1)
            'adressen': netz.adressen_pruefen('127.0.0.1', port, loopback_erlaubt=True),
            'port': port, 'host_name': AMI_HOST, 'tls': False, 'tls_ca': None,
            'benutzer': BENUTZER, 'secret': AMI_SECRET,
        }
        werte.update(kwargs)
        return ami.AmiSitzung(**werte)

    def _fehler(self, art, funktion):
        with self.assertRaises(ami.AmiFehler) as kontext:
            funktion()
        self.assertEqual(kontext.exception.art, art)
        return kontext.exception

    def _ablauf(self):
        """Put, Get, Del and the endpoint list; returns the comparable results."""
        self.fake.endpunkte = ['1001', '1002', 'trunk1']
        with self._sitzung() as sitzung:
            sitzung.aktion('DBPut', Family='CF', Key='1001', Val='0049301234567')
            wert = [e['Val'] for e in sitzung.liste('DBGet', 'DBGetComplete', Family='CF', Key='1001')]
            endpunkte = [e['ObjectName'] for e in sitzung.liste('PJSIPShowEndpoints', 'EndpointListComplete')]
            sitzung.aktion('DBDel', Family='CF', Key='1001')
            weg = self._fehler('nicht_gefunden',
                               lambda: sitzung.liste('DBGet', 'DBGetComplete', Family='CF', Key='1001')).art
        return wert, endpunkte, weg

    def test_login_md5_und_logoff(self):
        with self._sitzung() as sitzung:
            self.assertEqual(sitzung.aktion('Ping')['Ping'], 'Pong')
        aufrufe = self.fake.aufrufe
        self.assertEqual(self.fake.aktionen(), ['Challenge', 'Login', 'Ping', 'Logoff'])
        self.assertEqual(aufrufe[0]['AuthType'], 'MD5')
        login = aufrufe[1]
        self.assertEqual(login['AuthType'], 'MD5')
        self.assertEqual(login['Events'], 'off')
        self.assertEqual(login['Username'], BENUTZER)
        self.assertNotIn('Secret', login)
        self.assertEqual(len(login['Key']), 32)
        # Geheimnis nie auf der Leitung
        self.assertNotIn(AMI_SECRET.encode(), self.fake.roh)
        # ActionID je Aktion neu
        ids = [block['ActionID'] for block in aufrufe]
        self.assertEqual(len(set(ids)), len(ids))
        self.assertTrue(all(len(aid) == 16 for aid in ids))
        # das Geheimnis ist nach der Anmeldung verworfen: keine zweite Sitzung mit demselben Objekt
        with self.assertRaises(RuntimeError):
            sitzung.__enter__()

    def test_dbget_dbput_dbdel(self):
        with self._sitzung() as sitzung:
            sitzung.aktion('DBPut', Family='CF', Key='1001', Val='0049301234567')
            self.assertEqual(self.fake.astdb, {('CF', '1001'): '0049301234567'})
            ereignisse = sitzung.liste('DBGet', 'DBGetComplete', Family='CF', Key='1001')
            self.assertEqual(len(ereignisse), 1)
            self.assertEqual(ereignisse[0]['Event'], 'DBGetResponse')
            self.assertEqual(ereignisse[0]['Val'], '0049301234567')
            sitzung.aktion('DBDel', Family='CF', Key='1001')
            self.assertEqual(self.fake.astdb, {})
            self._fehler('nicht_gefunden', lambda: sitzung.liste('DBGet', 'DBGetComplete', Family='CF', Key='1001'))
            self._fehler('nicht_gefunden', lambda: sitzung.aktion('DBDel', Family='DND', Key='1002'))
            # die Sitzung bleibt nach einer Fehlerantwort benutzbar
            self.assertEqual(sitzung.aktion('Ping')['Ping'], 'Pong')
        self.assertEqual(self.fake.aktionen()[-1], 'Logoff')

    def test_dbget_ohne_dbgetcomplete(self):
        """Asterisk 16/18 may end DBGet with ``DBGetResponse`` only: ``max_ereignisse=1`` does not wait."""
        self.fake.astdb[('CF', '1001')] = '0049301234567'
        for stoerungen in (set(), {'ohne_dbgetcomplete'}, {'dbgetcomplete_spaet'},
                           {'ohne_dbgetcomplete', 'fremde_ereignisse', 'byteweise'},
                           {'dbgetcomplete_spaet', 'fremde_ereignisse'}):
            with self.subTest(stoerungen=stoerungen):
                self.fake.stoerungen = stoerungen
                self.fake.aufrufe.clear()
                beginn = time.monotonic()
                with patch.object(ami, 'AMI_TIMEOUT', 1.0), self._sitzung() as sitzung:
                    for _ in range(2):
                        ereignisse = sitzung.liste('DBGet', 'DBGetComplete', max_ereignisse=1,
                                                   Family='CF', Key='1001')
                        self.assertEqual([e['Val'] for e in ereignisse], ['0049301234567'])
                        self.assertEqual(ereignisse[0]['Event'], 'DBGetResponse')
                    # ein spätes DBGetComplete der alten ActionID gilt der nächsten Aktion als fremd
                    self.assertEqual(sitzung.aktion('Ping')['Ping'], 'Pong')
                self.assertLess(time.monotonic() - beginn, 1.5)
                self.assertEqual(self.fake.aktionen(), ['Challenge', 'Login', 'DBGet', 'DBGet', 'Ping', 'Logoff'])
        # ohne max_ereignisse wartet die Liste auf DBGetComplete: bei Asterisk 16/18 ein Zeitlimit
        self.fake.stoerungen = {'ohne_dbgetcomplete'}
        with patch.object(ami, 'AMI_TIMEOUT', 0.5), self._sitzung() as sitzung:
            self._fehler('netz', lambda: sitzung.liste('DBGet', 'DBGetComplete', Family='CF', Key='1001'))
        # nur positive ganze Zahlen
        with self._sitzung() as sitzung:
            for falsch in (0, -1, True, '1', 1.0):
                with self.subTest(max_ereignisse=falsch), self.assertRaises(ValueError):
                    sitzung.liste('DBGet', 'DBGetComplete', max_ereignisse=falsch, Family='CF', Key='1001')

    def test_pjsip_endpunkte_liste(self):
        self.fake.endpunkte = ['1001', '1002', 'trunk1']
        with self._sitzung() as sitzung:
            liste = sitzung.liste('PJSIPShowEndpoints', 'EndpointListComplete')
        self.assertEqual([e['ObjectName'] for e in liste], ['1001', '1002', 'trunk1'])
        self.assertTrue(all(e['Event'] == 'EndpointList' for e in liste))
        self.assertEqual(liste[0]['DeviceState'], 'Not in use')

    def test_antwort_byteweise_und_fremde_ereignisse(self):
        ohne = self._ablauf()
        self.assertEqual(ohne, (['0049301234567'], ['1001', '1002', 'trunk1'], 'nicht_gefunden'))
        for stoerungen in ({'byteweise'}, {'fremde_ereignisse'}, {'byteweise', 'fremde_ereignisse'}):
            with self.subTest(stoerungen=stoerungen):
                self.fake.stoerungen = stoerungen
                self.assertEqual(self._ablauf(), ohne)

    def test_aktion_nicht_erlaubt(self):
        with self._sitzung() as sitzung:
            for aufruf in (lambda: sitzung.aktion('Command', Command='core stop now'),
                           lambda: sitzung.aktion('Originate'),
                           lambda: sitzung.aktion('GetConfig', Filename='pjsip.conf'),
                           lambda: sitzung.aktion('ModuleLoad'),
                           lambda: sitzung.aktion('Login'),
                           lambda: sitzung.liste('Command', 'CommandComplete'),
                           lambda: sitzung.aktion('dbput', Family='CF', Key='1', Val='2'),
                           # ein zweites Action-Feld schmuggelt keine Aktion hinein
                           lambda: sitzung.aktion('Ping', Action='Command'),
                           lambda: sitzung.aktion('Ping', ActionID='x')):
                with self.assertRaises(ValueError):
                    aufruf()
            self.assertEqual(self.fake.aktionen(), ['Challenge', 'Login'])
        self.assertEqual(self.fake.aktionen(), ['Challenge', 'Login', 'Logoff'])
        self.assertNotIn(b'Command', self.fake.roh)

    def test_setvar_nur_geraetestatus(self):
        # Standard: Lampen aus, Setvar wird nie gesendet
        with self._sitzung() as sitzung:
            with self.assertRaises(ValueError):
                sitzung.aktion('Setvar', Variable='DEVICE_STATE(Custom:DND1001)', Value='BUSY')
        self.assertEqual(self.fake.aktionen(), ['Challenge', 'Login', 'Logoff'])
        self.assertNotIn(b'Setvar', self.fake.roh)
        self.fake.aufrufe.clear()
        with self._sitzung(geraetestatus=True) as sitzung:
            sitzung.aktion('Setvar', Variable='DEVICE_STATE(Custom:DND1001)', Value='BUSY')
            sitzung.aktion('Setvar', Variable='DEVICE_STATE(Custom:CF1001)', Value='NOT_INUSE')
            for felder in ({'Variable': 'DEVICE_STATE(Custom:DND1001)', 'Value': 'BUSY', 'Channel': 'PJSIP/1001'},
                           {'Variable': 'FOO', 'Value': 'BUSY'},
                           {'Variable': 'DEVICE_STATE(Custom:XY1001)', 'Value': 'BUSY'},
                           {'Variable': 'DEVICE_STATE(Custom:CFB1001)', 'Value': 'BUSY'},
                           {'Variable': 'DEVICE_STATE(Custom:CFU1001)', 'Value': 'BUSY'},
                           {'Variable': 'DEVICE_STATE(Custom:DNDabc)', 'Value': 'BUSY'},
                           {'Variable': 'DEVICE_STATE(Custom:DND)', 'Value': 'BUSY'},
                           {'Variable': 'DEVICE_STATE(Custom:DND' + '1' * 21 + ')', 'Value': 'BUSY'},
                           {'Variable': 'DEVICE_STATE(Custom:DND1001)', 'Value': '${SHELL(id)}'},
                           {'Variable': 'DEVICE_STATE(Custom:DND1001)'}):
                with self.subTest(felder=felder), self.assertRaises(ValueError):
                    sitzung.aktion('Setvar', **felder)
        self.assertEqual(self.fake.globale, {'DEVICE_STATE(Custom:DND1001)': 'BUSY',
                                             'DEVICE_STATE(Custom:CF1001)': 'NOT_INUSE'})
        self.assertEqual(self.fake.aktionen(), ['Challenge', 'Login', 'Setvar', 'Setvar', 'Logoff'])

    def test_feld_mit_zeilenumbruch(self):
        with self._sitzung() as sitzung:
            for felder in ({'Family': 'CF', 'Key': '1001\r\nAction: Command'},
                           {'Family': 'CF', 'Key': '1001\nAction: Command'},
                           {'Family': 'CF\r', 'Key': '1001'},
                           {'Family': 'CF', 'Key': 'x' * (ami.FELD_MAX + 1)},
                           {'Family': 'CF', 'Key': '1001\x00'},
                           {'Family': 'CF', 'Key': None}):
                with self.subTest(felder=felder):
                    self._fehler('form', lambda: sitzung.liste('DBGet', 'DBGetComplete', **felder))
            self._fehler('form', lambda: sitzung.aktion('DBPut', **{'Family': 'CF', 'Key': '1', 'Val:x': '2'}))
            self.assertEqual(self.fake.aktionen(), ['Challenge', 'Login'])
        self.assertNotIn(b'Action: Command', self.fake.roh)
        # Zeilenumbruch im Benutzernamen: schon die Anmeldung wird nicht gesendet
        self.fake.aufrufe.clear()
        self._fehler('form', lambda: self._sitzung(benutzer='odoo\r\nAction: Command').__enter__())
        self.assertNotIn('Login', self.fake.aktionen())

    def test_rechte_fehlen(self):
        self.fake.rechte = {'call'}
        with self._sitzung() as sitzung:
            self._fehler('abgelehnt', lambda: sitzung.aktion('DBPut', Family='CF', Key='1001', Val='1'))
            self._fehler('abgelehnt', lambda: sitzung.liste('DBGet', 'DBGetComplete', Family='CF', Key='1001'))
            self._fehler('abgelehnt', lambda: sitzung.liste('PJSIPShowEndpoints', 'EndpointListComplete'))
        # DBGet genügt auch die Klasse reporting
        self.fake.rechte = {'reporting'}
        self.fake.astdb[('DND', '1001')] = 'YES'
        with self._sitzung(geraetestatus=True) as sitzung:
            self.assertEqual(sitzung.liste('DBGet', 'DBGetComplete', Family='DND', Key='1001')[0]['Val'], 'YES')
            self._fehler('abgelehnt', lambda: sitzung.aktion('Setvar', Variable='DEVICE_STATE(Custom:DND1001)',
                                                             Value='BUSY'))

    def test_setvar_abgelehnt_nur_debug(self):
        """A refused lamp is reported once by the adapter; the session logs it at DEBUG only."""
        self.fake.rechte = {'system'}
        with self._sitzung(geraetestatus=True) as sitzung:
            with self.assertLogs(LOGGER, level='DEBUG') as logs:
                self._fehler('abgelehnt', lambda: sitzung.aktion(
                    'Setvar', Variable='DEVICE_STATE(Custom:DND1001)', Value='BUSY'))
        self.assertEqual([r.levelname for r in logs.records], ['DEBUG'])
        # andere abgelehnte Aktionen bleiben Warnungen
        with self.assertLogs(LOGGER, level='WARNING'):
            with self._sitzung() as sitzung:
                self.fake.rechte = set()
                self._fehler('abgelehnt', lambda: sitzung.aktion('DBPut', Family='CF', Key='1001', Val='1'))

    def test_falsches_banner(self):
        self.fake.stoerungen = {'falsches_banner'}
        self._fehler('form', lambda: self._sitzung().__enter__())
        self.assertEqual(self.fake.aktionen(), [])

    def test_login_falsch(self):
        self.fake.stoerungen = {'login_falsch'}
        self._fehler('anmeldung', lambda: self._sitzung().__enter__())
        # MD5 wirklich geprüft: falsches Geheimnis, falscher Benutzer
        self.fake.stoerungen = set()
        self._fehler('anmeldung', lambda: self._sitzung(secret='falsch').__enter__())
        self._fehler('anmeldung', lambda: self._sitzung(benutzer='anderer').__enter__())
        with self._sitzung() as sitzung:
            sitzung.aktion('Ping')

    def test_zeitueberschreitung(self):
        self.fake.stoerungen = {'haengt'}
        beginn = time.monotonic()
        with patch.object(ami, 'AMI_TIMEOUT', 0.5):
            self._fehler('netz', lambda: self._sitzung().__enter__())
        self.assertLess(time.monotonic() - beginn, 2)

    def test_zeitueberschreitung_in_der_sitzung(self):
        with patch.object(ami, 'AMI_TIMEOUT', 0.5), self._sitzung() as sitzung:
            self.fake.stoerungen = {'haengt'}
            beginn = time.monotonic()
            self._fehler('netz', lambda: sitzung.aktion('Ping'))
            # nach einem Netzfehler kein Logoff mehr (würde nur wieder warten)
            self._fehler('netz', lambda: sitzung.aktion('Ping'))
        self.assertLess(time.monotonic() - beginn, 2)
        self.assertNotIn('Logoff', self.fake.aktionen())

    def test_gesamtzeit(self):
        # jedes Byte kommt rechtzeitig, die ganze Sitzung dauert aber zu lange
        self.fake.stoerungen = {'langsam'}
        beginn = time.monotonic()
        with patch.object(ami, 'AMI_GESAMT', 1.0):
            self._fehler('netz', lambda: self._sitzung().__enter__())
        self.assertLess(time.monotonic() - beginn, 2.5)

    def test_zu_gross(self):
        self.fake.stoerungen = {'riesig'}
        self.fake.astdb[('CF', '1001')] = '1'
        with self._sitzung() as sitzung:
            self._fehler('zu_gross', lambda: sitzung.liste('DBGet', 'DBGetComplete', Family='CF', Key='1001'))
        self.fake.stoerungen = set()
        self.fake.endpunkte = [str(1000 + i) for i in range(10)]
        with patch.object(ami, 'AMI_MAX_EREIGNISSE', 5), self._sitzung() as sitzung:
            self._fehler('zu_gross', lambda: sitzung.liste('PJSIPShowEndpoints', 'EndpointListComplete'))

    def test_tls_zertifikat_falsch(self):
        cert_pem, key_pem = selbstsigniert(AMI_HOST)
        self.fake.tls_cert_pem, self.fake.tls_key_pem = cert_pem, key_pem
        self.fake.stoerungen = {'tls'}
        # ohne passende CA: Zertifikat nicht vertrauenswürdig (eigene Art, kein Netzfehler)
        with self.assertLogs(LOGGER, level='WARNING') as logs:
            self._fehler('tls', lambda: self._sitzung(tls=True).__enter__())
        self.assertIn('SSLCertVerificationError', logs.output[0])
        # passende CA, aber anderer Hostname
        self._fehler('tls', lambda: self._sitzung(tls=True, tls_ca=cert_pem, host_name='anders.example.invalid')
                     .__enter__())
        # ohne TLS gegen einen TLS-Port: kein Banner, Zeitlimit (bleibt 'netz')
        with patch.object(ami, 'AMI_TIMEOUT', 0.5):
            self._fehler('netz', lambda: self._sitzung().__enter__())
        self.assertNotIn('Login', self.fake.aktionen())
        # mit TLS gegen einen Port ohne TLS: Handshake scheitert sofort ('tls')
        self.fake.stoerungen = set()
        self._fehler('tls', lambda: self._sitzung(tls=True, tls_ca=cert_pem).__enter__())
        self.assertNotIn('Login', self.fake.aktionen())
        self.fake.stoerungen = {'tls'}
        with self._sitzung(tls=True, tls_ca=cert_pem) as sitzung:
            self.assertEqual(sitzung.aktion('Ping')['Ping'], 'Pong')
        self.assertEqual(self.fake.aktionen(), ['Challenge', 'Login', 'Ping', 'Logoff'])

    def test_erste_erreichbare_adresse(self):
        frei = socket.socket()
        frei.bind(('127.0.0.1', 0))
        zu_port = frei.getsockname()[1]
        frei.close()
        # erste Adresse nicht erreichbar (Port zu), zweite ist die Fake-Anlage
        adressen = [(socket.AF_INET, '127.0.0.2'), (socket.AF_INET, '127.0.0.1')]
        with self._sitzung(adressen=adressen) as sitzung:
            sitzung.aktion('Ping')
        self._fehler('netz', lambda: self._sitzung(port=zu_port).__enter__())

    def test_socket_bei_jeder_ausnahme_geschlossen(self):
        offen = []
        echt = socket.socket

        def merken(*args, **kwargs):
            sock = echt(*args, **kwargs)
            # nur Sockets des Clients; accept() der Fake-Anlage baut ihre mit fileno
            if kwargs.get('fileno') is None:
                offen.append(sock)
            return sock

        class Abbruch(BaseException):
            """Stands for any non-OSError interruption (e.g. a worker being stopped)."""

        # Abbruch beim Verbinden und beim TLS-Aufbau (kein OSError)
        with patch.object(ami.socket, 'socket', side_effect=merken), \
                patch.object(echt, 'connect', side_effect=Abbruch):
            with self.assertRaises(Abbruch):
                self._sitzung().__enter__()
        with patch.object(ami.socket, 'socket', side_effect=merken), \
                patch.object(ami.ssl, 'create_default_context', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self._sitzung(tls=True).__enter__()
        self.assertEqual(len(offen), 2)
        self.assertTrue(all(sock.fileno() == -1 for sock in offen))

    def test_fehler_ohne_geheimnis(self):
        frei = socket.socket()
        frei.bind(('127.0.0.1', 0))
        zu_port = frei.getsockname()[1]
        frei.close()
        cert_pem, key_pem = selbstsigniert(AMI_HOST)
        self.fake.tls_cert_pem, self.fake.tls_key_pem = cert_pem, key_pem

        def mit(stoerungen, funktion, **kwargs):
            def ausfuehren():
                self.fake.stoerungen = stoerungen
                funktion(self._sitzung(**kwargs))
            return ausfuehren

        def anmelden(sitzung):
            sitzung.__enter__()

        def in_sitzung(aufruf):
            def ausfuehren(sitzung):
                with sitzung:
                    aufruf(sitzung)
            return ausfuehren

        faelle = [
            ('netz', mit(set(), anmelden, port=zu_port)),
            ('tls', mit({'tls'}, anmelden, tls=True)),
            ('anmeldung', mit({'login_falsch'}, anmelden)),
            ('form', mit({'falsches_banner'}, anmelden)),
            ('form', mit(set(), in_sitzung(lambda s: s.aktion('DBGet', Family='CF', Key=AMI_SECRET + '\n')))),
            ('zu_gross', mit({'riesig'}, in_sitzung(
                lambda s: s.liste('DBGet', 'DBGetComplete', Family='CF', Key='1001')))),
            ('nicht_gefunden', mit(set(), in_sitzung(lambda s: s.aktion('DBDel', Family='CF', Key='4711')))),
        ]
        self.fake.astdb[('CF', '1001')] = '1'
        with patch.object(ami, 'AMI_TIMEOUT', 0.5), self.assertLogs(LOGGER, level='DEBUG') as logs:
            for art, ausfuehren in faelle:
                with self.subTest(art=art):
                    fehler = self._fehler(art, ausfuehren)
                    for text in (str(fehler), repr(fehler), str(fehler.args)):
                        for geheim in (AMI_SECRET, BENUTZER, '127.0.0.1', AMI_HOST, str(self.fake.port)):
                            self.assertNotIn(geheim, text)
                    self.assertEqual(str(fehler), art)
                    # keine verkettete Ausnahme mit Treibertext (Adresse, Hostname)
                    self.assertIsNone(fehler.__cause__)
                    self.assertIsNone(fehler.__context__)
            self.fake.rechte = set()
            fehler = self._fehler('abgelehnt', mit(set(), in_sitzung(
                lambda s: s.aktion('DBPut', Family='CF', Key='1001', Val='1'))))
            self.assertEqual(str(fehler), 'abgelehnt')
        self.assertTrue(logs.records)
        for eintrag in logs.records:
            text = eintrag.getMessage()
            for geheim in (AMI_SECRET, BENUTZER, '127.0.0.1', AMI_HOST, str(self.fake.port)):
                self.assertNotIn(geheim, text)
        self.assertNotIn(AMI_SECRET.encode(), self.fake.roh)
        # Kein Objekt verrät das Geheimnis über repr
        sitzung = self._sitzung()
        self.assertNotIn(AMI_SECRET, repr(sitzung))
        self.assertNotIn(BENUTZER, repr(sitzung))
