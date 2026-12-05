import socket
from unittest.mock import patch

from odoo.tests import BaseCase, tagged

from odoo.addons.wb_voip_asterisk.tools import netz


def _aufloesung(*adressen):
    """Fake ``getaddrinfo`` result for the given IP addresses (never real DNS)."""
    ergebnis = []
    for ip in adressen:
        if ':' in ip:
            ergebnis.append((socket.AF_INET6, socket.SOCK_STREAM, 6, '', (ip, 5038, 0, 0)))
        else:
            ergebnis.append((socket.AF_INET, socket.SOCK_STREAM, 6, '', (ip, 5038)))
    return ergebnis


@tagged('wb_voip_asterisk', 'post_install', '-at_install')
class TestNetz(BaseCase):
    """Network targets: private networks allowed, loopback, link-local, multicast and reserved blocked."""

    def _pruefen(self, adressen, host='pbx.example.invalid', **kwargs):
        with patch.object(netz.socket, 'getaddrinfo', return_value=_aufloesung(*adressen)) as fake:
            ergebnis = netz.adressen_pruefen(host, 5038, **kwargs)
        fake.assert_called_once()
        return ergebnis

    def test_gesperrt(self):
        for ip in ('127.0.0.1', '127.1.2.3', '::1', '169.254.169.254', 'fe80::1', '224.0.0.1', 'ff02::1',
                   '0.0.0.0', '0.1.2.3', '::', '::ffff:127.0.0.1', '::ffff:169.254.169.254', '240.0.0.1',
                   '255.255.255.255'):
            with self.subTest(ip=ip), self.assertRaises(netz.ZielGesperrt):
                self._pruefen([ip])

    def test_erlaubt(self):
        for ip in ('192.168.1.10', '10.0.0.5', '172.16.3.4', 'fd00::5', '203.0.113.7', '2001:db8::7'):
            with self.subTest(ip=ip):
                familie = socket.AF_INET6 if ':' in ip else socket.AF_INET
                self.assertEqual(self._pruefen([ip]), [(familie, ip)])

    def test_loopback_erlaubt(self):
        self.assertEqual(self._pruefen(['127.0.0.1'], loopback_erlaubt=True), [(socket.AF_INET, '127.0.0.1')])
        self.assertEqual(self._pruefen(['::1'], loopback_erlaubt=True), [(socket.AF_INET6, '::1')])
        # die Freigabe gilt nur für Loopback
        with self.assertRaises(netz.ZielGesperrt):
            self._pruefen(['169.254.169.254'], loopback_erlaubt=True)

    def test_alle_adressen_geprueft(self):
        with self.assertRaises(netz.ZielGesperrt):
            self._pruefen(['192.168.1.10', '127.0.0.1'])
        with self.assertRaises(netz.ZielGesperrt):
            self._pruefen(['fe80::1', '10.0.0.5'])

    def test_doppelte_adressen_einmal(self):
        self.assertEqual(self._pruefen(['10.0.0.5', '10.0.0.5', 'fd00::5']),
                         [(socket.AF_INET, '10.0.0.5'), (socket.AF_INET6, 'fd00::5')])

    def test_ohne_adresse(self):
        with patch.object(netz.socket, 'getaddrinfo', return_value=[]):
            with self.assertRaises(netz.ZielGesperrt):
                netz.adressen_pruefen('pbx.example.invalid', 5038)

    def test_ungueltiger_host_oder_port(self):
        with patch.object(netz.socket, 'getaddrinfo') as fake:
            for host, port in (('http://x', 5038), ('a b', 5038), ('pbx.example.invalid', 0),
                               ('pbx.example.invalid', 65536)):
                with self.subTest(host=host, port=port), self.assertRaises(netz.ZielGesperrt):
                    netz.adressen_pruefen(host, port)
        fake.assert_not_called()

    def test_host_gueltig(self):
        for host in ('pbx.example.invalid', 'pbx', 'pbx-1.example.invalid.', '192.168.1.10', 'fd00::5',
                     '2001:db8::1', 'a' * 63 + '.example'):
            with self.subTest(host=host):
                self.assertTrue(netz.host_gueltig(host))
        for host in ('', None, 5038, 'http://x', 'x/y', 'user@x', 'a b', 'x\r\nAction: Command', 'x\n',
                     'x\t', '[fd00::5]', 'fe80::1%x\r\nAction: Command', 'fe80::1%a b', 'fe80::1%eth0',
                     'pbx.example\x00', 'pbx.exämple', 'pbx:5038', '-pbx.example', 'pbx-.example', 'pbx..example',
                     'a' * 64 + '.example', ('a' * 60 + '.') * 4 + 'abcdefghijklmn'):
            with self.subTest(host=host):
                self.assertFalse(netz.host_gueltig(host))

    def test_netz_reexport(self):
        # die Prüfung liegt im Kern (wb_voip); der alte Pfad liefert dieselben Objekte
        from odoo.addons.wb_voip.tools import netz as kern
        self.assertIs(netz.adressen_pruefen, kern.adressen_pruefen)
        self.assertIs(netz.host_gueltig, kern.host_gueltig)
        self.assertIs(netz.ZielGesperrt, kern.ZielGesperrt)
        self.assertIs(netz.socket, kern.socket)
