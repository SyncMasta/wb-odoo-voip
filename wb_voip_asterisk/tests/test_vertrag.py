import socket
import time

from odoo.exceptions import AccessError
from odoo.tests import tagged

from odoo.addons.wb_voip_anlagen.models.wb_voip_adapter import FAEHIGKEITEN, WbVoipAdapter
from odoo.addons.wb_voip_anlagen.tools import cache
from odoo.addons.wb_voip_anlagen.tools.adapter import AdapterNichtErreichbar
from odoo.addons.wb_voip_asterisk.models.asterisk_adapter import AsteriskFehler, WbVoipAsterisk
from odoo.addons.wb_voip_asterisk.tools.ami import ERLAUBTE_AKTIONEN, SETVAR_VARIABLE

from .common import AMI_SECRET, AsteriskCase, AsteriskTastenCase

# ganzes Modul (Adapter und AMI-Sitzung): eine abgelehnte Lampe darf nur einmal warnen
LOGGER_MODUL = 'odoo.addons.wb_voip_asterisk'
# Nur Anlagen ohne Schnittstelle (Kennziffern) brauchen diese Methoden
WAEHLAUFTRAG = {'_zustand_bestaetigt', '_waehlauftrag_merken', '_waehlauftrag_ergebnis'}
ZIEL = '00493023125150'


@tagged('wb_voip_asterisk', 'post_install', '-at_install')
class TestVertrag(AsteriskCase):
    """Contract ``wb.voip.adapter`` over AMI: capabilities, extensions, forwarding, do not disturb, devices."""

    def test_vertrag_vollstaendig(self):
        vertrag = {name for name, wert in vars(WbVoipAdapter).items()
                   if callable(wert) and name.startswith('_') and not name.startswith('__')}
        self.assertIn('_weiterleitung_setzen', vertrag)
        for name in sorted(vertrag - WAEHLAUFTRAG):
            with self.subTest(methode=name):
                self.assertIn(name, vars(WbVoipAsterisk))

    def test_faehigkeiten(self):
        # nur AMI: die Anrufliste (CDR-Datenbank) prüft test_cdr_db
        self.anlage.write({'asterisk_cdr_host': False})
        erwartet = {'weiterleitung', 'anrufschutz', 'geraete', 'intern'}
        faehig = self.api._faehigkeiten(self.anlage)
        self.assertEqual(faehig, erwartet)
        self.assertLessEqual(faehig, FAEHIGKEITEN)
        self.assertNotIn('anrufliste', faehig)
        self.assertNotIn('anrufbeantworter', faehig)
        # ohne Secret: nichts
        self.anlage.write({'asterisk_ami_secret': False})
        self.assertEqual(self.api._faehigkeiten(self.anlage), set())
        self.anlage.write({'asterisk_ami_secret': AMI_SECRET})
        self.assertEqual(self.api._faehigkeiten(self.anlage), erwartet)
        # Schnittstelle aus: nichts
        self.anlage.adapter_aktiv = False
        self.assertEqual(self.api._faehigkeiten(self.anlage), set())
        # Fähigkeiten fragen die Anlage nicht
        self.assertEqual(self.aktionen(), [])

    def test_kennung_und_intern(self):
        api, anlage = self.api, self.anlage
        self.assertEqual(api._nebenstelle_kennung(anlage, ' 1001 '), '1001')
        self.assertIsNone(api._nebenstelle_kennung(anlage, 'amt1'))
        self.assertIsNone(api._nebenstelle_kennung(anlage, '1003'))
        self.assertIsNone(api._nebenstelle_kennung(anlage, ''))
        self.assertIsNone(api._nebenstelle_kennung(anlage, None))
        self.assertEqual(api._ist_intern(anlage, '1002'), '1002')
        self.assertEqual(api._ist_intern(anlage, ' 1002 '), '1002')
        self.assertIsNone(api._ist_intern(anlage, 'TelA'))
        self.assertIsNone(api._ist_intern(anlage, '1003'))
        self.assertIsNone(api._ist_intern(anlage, None))
        self.assertEqual(api._interne_nummer(anlage, '1001'), '1001')
        self.assertIsNone(api._interne_nummer(anlage, 'TelA'))
        self.assertIsNone(api._interne_nummer(anlage, None))

    def test_weiterleitung(self):
        api, anlage = self.api, self.anlage
        # Standard: Lampen aus
        self.assertIsNone(api._weiterleitung_lesen(anlage, '1001'))
        api._weiterleitung_setzen(anlage, '1001', ZIEL)
        self.assertEqual(self.fake.astdb[('CF', '1001')], ZIEL)
        self.assertNotIn('Setvar', self.aktionen())
        self.assertEqual(api._weiterleitung_lesen(anlage, '1001'), ZIEL)
        api._weiterleitung_setzen(anlage, '1001', None)
        self.assertNotIn(('CF', '1001'), self.fake.astdb)
        self.assertIsNone(api._weiterleitung_lesen(anlage, '1001'))
        # Ausschalten ohne Eintrag ist kein Fehler
        api._weiterleitung_setzen(anlage, '1001', None)
        self.assertNotIn('Setvar', self.aktionen())
        # Lampen an (FreePBX): Gerätestatus Custom:CF<Nst>
        self.lampen_an()
        api._weiterleitung_setzen(anlage, '1001', ZIEL)
        self.assertEqual(self.fake.globale['DEVICE_STATE(Custom:CF1001)'], 'BUSY')
        api._weiterleitung_setzen(anlage, '1001', None)
        self.assertEqual(self.fake.globale['DEVICE_STATE(Custom:CF1001)'], 'NOT_INUSE')
        # Profil Asterisk: nie Setvar, auch mit eingeschalteten Lampen
        self.lampen_an(profil='asterisk')
        with self.fake.sperre:
            self.fake.aufrufe.clear()
        api._weiterleitung_setzen(anlage, '1001', ZIEL)
        api._weiterleitung_setzen(anlage, '1001', None)
        self.assertNotIn('Setvar', self.aktionen())

    def test_ziel_ungueltig(self):
        for ziel in ('0049 30', '1001\nX', '+49-30', '1' * 33, 'abc'):
            with self.subTest(ziel=ziel), self.assertRaises(AsteriskFehler):
                self.api._weiterleitung_setzen(self.anlage, '1001', ziel)
        self.assertNotIn('DBPut', self.aktionen())
        self.assertNotIn(('CF', '1001'), self.fake.astdb)

    def test_anrufschutz(self):
        api, anlage = self.api, self.anlage
        self.lampen_an()
        self.assertFalse(api._anrufschutz_lesen(anlage, '1001'))
        api._anrufschutz_setzen(anlage, '1001', True)
        self.assertEqual(self.fake.astdb[('DND', '1001')], 'YES')
        self.assertEqual(self.fake.globale['DEVICE_STATE(Custom:DND1001)'], 'BUSY')
        self.assertTrue(api._anrufschutz_lesen(anlage, '1001'))
        api._anrufschutz_setzen(anlage, '1001', False)
        self.assertNotIn(('DND', '1001'), self.fake.astdb)
        self.assertEqual(self.fake.globale['DEVICE_STATE(Custom:DND1001)'], 'UNAVAILABLE')
        self.assertFalse(api._anrufschutz_lesen(anlage, '1001'))
        # Fremd gesetzter Wert (z. B. von Hand in der AstDB) gilt als an
        self.fake.astdb[('DND', '1001')] = '1'
        self.assertTrue(api._anrufschutz_lesen(anlage, '1001'))
        # Schalten in einer Sitzung: DBPut und Setvar zwischen einem Login und einem Logoff
        with self.fake.sperre:
            self.fake.aufrufe.clear()
        api._anrufschutz_setzen(anlage, '1001', True)
        self.assertEqual(self.aktionen(), ['Challenge', 'Login', 'DBPut', 'Setvar', 'Logoff'])

    def test_nur_erlaubte_aktionen_gesendet(self):
        # nur AMI: die Anrufliste (CDR-Datenbank) prüft test_cdr_db
        self.anlage.write({'asterisk_cdr_host': False})
        api, anlage = self.api, self.anlage
        api._faehigkeiten(anlage)
        api._verbindung_testen(anlage)
        api._nebenstelle_kennung(anlage, '1001')
        api._interne_nummer(anlage, '1001')
        api._ist_intern(anlage, '1002')
        api._weiterleitung_setzen(anlage, '1001', ZIEL)
        api._weiterleitung_lesen(anlage, '1001')
        api._weiterleitung_setzen(anlage, '1001', None)
        api._anrufschutz_setzen(anlage, '1001', True)
        api._anrufschutz_lesen(anlage, '1001')
        api._anrufschutz_setzen(anlage, '1001', False)
        api._ab_zugang(self.user_a)
        api._geraete(anlage)
        aktionen = set(self.aktionen())
        self.assertLessEqual(aktionen, set(ERLAUBTE_AKTIONEN) - {'Setvar'})
        # Lampen an: Setvar kommt dazu, nur für die Lampen
        self.lampen_an()
        api._weiterleitung_setzen(anlage, '1001', ZIEL)
        api._anrufschutz_setzen(anlage, '1001', True)
        self.assertIn('Setvar', self.aktionen())
        self.assertLessEqual(set(self.aktionen()), set(ERLAUBTE_AKTIONEN))
        for block in self.fake.aufrufe:
            if block.get('Action') == 'Setvar':
                self.assertRegex(block['Variable'], SETVAR_VARIABLE)
                self.assertNotIn('Channel', block)

    def test_lampe_nur_fuer_ziffern(self):
        """A named endpoint has no lamp (``Custom:DND<ext>`` takes digits only); AstDB still switches."""
        self.lampen_an()
        self.api._anrufschutz_setzen(self.anlage, 'TelA', True)
        self.assertEqual(self.fake.astdb[('DND', 'TelA')], 'YES')
        self.assertNotIn('Setvar', self.aktionen())
        # rein numerisch, aber länger als 20 Ziffern: keine Lampe (Setvar nähme sie nicht an), AstDB schon
        lang = '1' * 21
        self.api._anrufschutz_setzen(self.anlage, lang, True)
        self.api._weiterleitung_setzen(self.anlage, lang, ZIEL)
        self.assertEqual(self.fake.astdb[('DND', lang)], 'YES')
        self.assertEqual(self.fake.astdb[('CF', lang)], ZIEL)
        self.assertNotIn('Setvar', self.aktionen())
        # 20 Ziffern: Lampe
        grenze = '1' * 20
        self.api._anrufschutz_setzen(self.anlage, grenze, True)
        self.assertEqual(self.fake.globale[f'DEVICE_STATE(Custom:DND{grenze})'], 'BUSY')

    def test_lampen_schalter_nur_system(self):
        with self.assertRaises(AccessError):
            self.anlage.with_user(self.user_manager).write({'asterisk_geraetestatus': True})

    def test_lampe_ohne_call_recht(self):
        self.lampen_an()
        self.fake.rechte = {'system'}
        with self.assertLogs(LOGGER_MODUL, 'WARNING') as protokoll:
            self.api._anrufschutz_setzen(self.anlage, '1001', True)
            self.api._weiterleitung_setzen(self.anlage, '1001', ZIEL)
            self.api._anrufschutz_setzen(self.anlage, '1001', False)
        self.assertNotIn(('DND', '1001'), self.fake.astdb)
        self.assertEqual(self.fake.astdb[('CF', '1001')], ZIEL)
        self.assertEqual(self.fake.globale, {})
        self.assertEqual(self.anzahl('Setvar'), 3)
        self.assertEqual(len(protokoll.records), 1)
        self.assertNotIn(AMI_SECRET, protokoll.output[0])
        self.assertNotIn('localhost', protokoll.output[0])

    def test_endpunkte_gecacht(self):
        self.assertEqual(self.api._nebenstelle_kennung(self.anlage, '1001'), '1001')
        self.assertEqual(self.api._nebenstelle_kennung(self.anlage, '1002'), '1002')
        self.assertEqual(self.api._ist_intern(self.anlage, '1002'), '1002')
        self.assertEqual(self.anzahl('PJSIPShowEndpoints'), 1)
        enc = self.anlage.sudo().asterisk_ami_secret_enc
        for schluessel, (_zeit, wert) in cache._PEER_CACHE.items():
            self.assertNotIn(AMI_SECRET, repr(schluessel))
            self.assertNotIn(enc, repr(schluessel))
            self.assertNotIn(AMI_SECRET, repr(wert))
        self.assertIn(('asterisk_endpunkte'), {schluessel[1] for schluessel in cache._PEER_CACHE})
        # neues Secret (hier derselbe Klartext, neues Chiffrat): neuer Abruf
        self.anlage.write({'asterisk_ami_secret': AMI_SECRET})
        self.assertEqual(self.api._nebenstelle_kennung(self.anlage, '1001'), '1001')
        self.assertEqual(self.anzahl('PJSIPShowEndpoints'), 2)

    def test_keine_endpunkte(self):
        self.fake.endpunkte[:] = []
        self.assertIsNone(self.api._nebenstelle_kennung(self.anlage, '1001'))
        self.assertEqual(self.api._geraete(self.anlage), [])

    def test_geraete_und_laden(self):
        geraete = self.api._geraete(self.anlage)
        self.assertEqual([g['peer_name'] for g in geraete], ['1001', '1002', 'TelA'])
        self.assertEqual(geraete[0], {'peer_name': '1001', 'name': '1001', 'nebenstelle': '1001'})
        self.assertEqual(geraete[2], {'peer_name': 'TelA', 'name': 'TelA', 'nebenstelle': False})
        # ungecacht: jeder Aufruf fragt die Anlage
        self.api._geraete(self.anlage)
        self.assertEqual(self.anzahl('PJSIPShowEndpoints'), 2)

        self.user_a.write({'wb_voip_sip_benutzer': '1001'})
        ergebnis = self.anlage.action_wb_voip_asterisk_geraete_laden()
        self.assertEqual(ergebnis['params']['type'], 'success')
        Geraet = self.env['wb.voip.geraet'].with_context(active_test=False)
        liste = Geraet.search([('anlage_id', '=', self.anlage.id)])
        self.assertEqual(sorted(liste.mapped('peer_name')), ['1001', '1002', 'TelA'])
        self.assertEqual(liste.filtered(lambda g: g.peer_name == '1001').user_id, self.user_a)
        self.assertFalse(liste.filtered(lambda g: g.peer_name == '1002').user_id)
        # zweiter Lauf: nichts Neues
        self.anlage.action_wb_voip_asterisk_geraete_laden()
        self.assertEqual(Geraet.search_count([('anlage_id', '=', self.anlage.id)]), 3)
        # nur Systemverwaltung
        with self.assertRaises(AccessError):
            self.anlage.with_user(self.user_manager).action_wb_voip_asterisk_geraete_laden()

    def test_verbindung_testen(self):
        # nur AMI: die Anrufliste (CDR-Datenbank) prüft test_cdr_db
        self.anlage.write({'asterisk_cdr_host': False})
        ergebnis = self.anlage.with_user(self.user_manager).action_asterisk_testen()
        params = ergebnis['params']
        self.assertEqual(params['type'], 'success')
        self.assertEqual(params['message'], 'AMI connected, 4 endpoints.')
        self.assertNotIn('localhost', params['message'])
        self.assertNotIn(str(self.fake.port), params['message'])
        self.assertIn('Ping', self.aktionen())
        self.fake.stoerungen.add('login_falsch')
        params = self.anlage.with_user(self.user_manager).action_asterisk_testen()['params']
        self.assertEqual(params['type'], 'danger')
        self.assertEqual(params['message'], 'Asterisk rejects the AMI login.')
        # nur VoIP-Verwaltung
        with self.assertRaises(AccessError):
            self.anlage.with_user(self.user_a).action_asterisk_testen()

    def test_fehlertexte(self):
        # nur AMI: ohne CDR-Datenbank meldet „Verbindung testen“ den AMI-Fehler unverändert (beide Teile: test_cdr_db)
        self.anlage.write({'asterisk_cdr_host': False})
        # Gegenstelle spricht kein AMI (falsches Banner): unverständlich, nicht „nicht erreichbar“
        self.fake.stoerungen.add('falsches_banner')
        with self.assertRaises(AsteriskFehler) as fehler:
            self.api._verbindung_testen(self.anlage)
        self.assertEqual(str(fehler.exception), 'Asterisk sent an unintelligible response.')
        self.assertNotIsInstance(fehler.exception, AdapterNichtErreichbar)
        self.assertNotIn('localhost', str(fehler.exception))
        self.fake.stoerungen.clear()
        self.fake.rechte = set()
        with self.assertRaises(AsteriskFehler) as fehler:
            self.api._weiterleitung_lesen(self.anlage, '1001')
        self.assertEqual(str(fehler.exception), 'Asterisk refused the action (check the permissions of the AMI user: '
                                                'class system, and call for lamps).')
        self.anlage.adapter_aktiv = False
        with self.assertRaises(AsteriskFehler) as fehler:
            self.api._weiterleitung_lesen(self.anlage, '1001')
        self.assertEqual(str(fehler.exception), 'Asterisk is not set up.')

    def test_tls_fehlertext(self):
        # TLS an, die Gegenstelle spricht aber ohne TLS: eigener Text, kein „nicht erreichbar“ (kein neuer Versuch)
        self.anlage.write({'asterisk_ami_tls': True})
        with self.assertRaises(AsteriskFehler) as fehler:
            self.api._weiterleitung_lesen(self.anlage, '1001')
        self.assertEqual(str(fehler.exception),
                         'TLS to Asterisk failed (certificate not valid or TLS not offered on this port).')
        self.assertNotIsInstance(fehler.exception, AdapterNichtErreichbar)
        self.assertNotIn('localhost', str(fehler.exception))
        self.assertNotIn('Login', self.aktionen())

    def test_dbget_ohne_dbgetcomplete(self):
        """Asterisk 16/18 (FreePBX 15/16) may end DBGet without DBGetComplete: keys still read at once."""
        self.fake.astdb[('CF', '1001')] = ZIEL
        self.fake.astdb[('DND', '1001')] = 'YES'
        for stoerungen in ({'ohne_dbgetcomplete'}, {'dbgetcomplete_spaet'}):
            with self.subTest(stoerungen=stoerungen):
                self.fake.stoerungen.clear()
                self.fake.stoerungen.update(stoerungen)
                beginn = time.monotonic()
                self.assertEqual(self.api._weiterleitung_lesen(self.anlage, '1001'), ZIEL)
                self.assertTrue(self.api._anrufschutz_lesen(self.anlage, '1001'))
                self.assertLess(time.monotonic() - beginn, 3)

    def test_nicht_erreichbar(self):
        # freier Port ohne Dienst (wird mit dem Test zurückgerollt)
        with socket.socket() as frei:
            frei.bind(('127.0.0.1', 0))
            port = frei.getsockname()[1]
        self.anlage.write({'asterisk_ami_port': port})
        with self.assertRaises(AdapterNichtErreichbar) as fehler:
            self.api._weiterleitung_lesen(self.anlage, '1001')
        self.assertIsInstance(fehler.exception, AsteriskFehler)
        self.assertEqual(str(fehler.exception), 'Asterisk is unreachable.')
        self.assertNotIn(str(port), str(fehler.exception))

    def test_ziel_gesperrt(self):
        # nur AMI: ohne CDR-Datenbank meldet „Verbindung testen“ den AMI-Fehler unverändert
        self.anlage.write({'asterisk_ami_host': '169.254.169.254', 'asterisk_cdr_host': False})
        self.assertTrue(self.anlage.sudo().asterisk_ami_secret_enc)
        with self.assertRaises(AsteriskFehler) as fehler:
            self.api._verbindung_testen(self.anlage)
        self.assertEqual(str(fehler.exception), 'The PBX address is not allowed.')
        self.assertNotIsInstance(fehler.exception, AdapterNichtErreichbar)
        self.assertEqual(self.aktionen(), [])
        # Loopback nur mit Systemparameter
        self.anlage.write({'asterisk_ami_host': 'localhost'})
        self.env['ir.config_parameter'].sudo().set_param('wb_voip_asterisk.loopback_erlaubt', False)
        with self.assertRaises(AsteriskFehler) as fehler:
            self.api._verbindung_testen(self.anlage)
        self.assertEqual(str(fehler.exception), 'The PBX address is not allowed.')
        self.assertEqual(self.aktionen(), [])


@tagged('wb_voip_asterisk', 'post_install', '-at_install')
class TestVertragTasten(AsteriskTastenCase):
    """Contract cases seen through the quick keys of the core."""

    def test_benannter_endpunkt_keine_kennung(self):
        """Endpoint name ≠ extension: no identifier, grey keys, never a guessed AstDB key."""
        self.user_a.write({'wb_voip_nebenstelle': '100'})
        self.fake.endpunkte[:] = ['TelA']
        self.assertIsNone(self.api._nebenstelle_kennung(self.anlage, '100'))
        zustand = self.zustand()
        self.assertTrue(all(taste['aktiv'] is None for taste in zustand['tasten']))
        zustand = self.schalten(self.taste_dnd)
        self.assertEqual(zustand['fehler'], 'The extension does not exist on the PBX.')
        self.schalten(self.taste_handy)
        self.assertNotIn('DBPut', self.aktionen())
        self.assertNotIn('DBDel', self.aktionen())
        self.assertEqual(self.fake.astdb, {})

    def test_ab_nicht_moeglich(self):
        self.assertIsNone(self.api._ab_zugang(self.user_a))
        for methode, args in (('_ab_lesen', (None,)), ('_ab_setzen', (None, True, 'sofort', 20))):
            with self.subTest(methode=methode), self.assertRaises(AsteriskFehler) as fehler:
                getattr(self.api, methode)(self.anlage, *args)
            self.assertEqual(str(fehler.exception), 'The answering machine cannot be switched on Asterisk.')
        zustand = self.zustand()
        self.assertFalse(zustand['fehler'])
        # Die AB-Taste bietet der Kern für diese Anlage nicht an (keine Fähigkeit): nie aktiv
        self.assertIsNone(self.aktiv(zustand).get('AB'))
        self.assertIsNotNone(self.aktiv(zustand)['Nicht stören'])
        zustand = self.schalten(self.taste_ab)
        self.assertTrue(zustand['fehler'])
        self.assertIsNone(self.aktiv(zustand).get('AB'))
        self.assertNotIn('DBPut', self.aktionen())
