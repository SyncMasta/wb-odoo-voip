import base64
import hashlib
import hmac
import os
from datetime import datetime, timezone
from unittest.mock import patch

from cryptography.fernet import Fernet

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import freeze_time, tagged

from .common import WbVoipCase

MELDUNG = "Only system administrators may change the PBX connection data."


@tagged('wb_voip', 'post_install', '-at_install')
class TestAnlageVerbindung(WbVoipCase):
    """Connection data of a PBX may only be changed by the system administration."""

    def _system(self):
        return self.env.ref('base.user_admin')

    def test_manager_darf_verbindungsdaten_nicht_aendern(self):
        manager = self.anlage.with_user(self.user_manager)
        for feld, wert in (('ws_url', 'wss://fremd.example.invalid/ws'),
                           ('sip_domain', 'fremd.example.invalid'),
                           ('ice_server_urls', 'stun:fremd.example.invalid:3478')):
            with self.subTest(feld=feld), self.assertRaises(AccessError) as fehler:
                manager.write({feld: wert})
            self.assertEqual(str(fehler.exception), MELDUNG)
        self.assertEqual(self.anlage.ws_url, 'wss://anlage.test/ws')

    def test_manager_darf_land_nicht_aendern(self):
        # Das Land der Anlage gilt bei der Zielprüfung als Inland: kein Weg an der Auslandssperre vorbei
        land = self.anlage.country_id
        with self.assertRaises(AccessError) as fehler:
            self.anlage.with_user(self.user_manager).write({'country_id': self.env.ref('base.at').id})
        self.assertEqual(str(fehler.exception), MELDUNG)
        self.assertEqual(self.anlage.country_id, land)
        self.anlage.with_user(self._system()).write({'country_id': self.env.ref('base.at').id})
        self.assertEqual(self.anlage.country_id, self.env.ref('base.at'))

    def _neu_werte(self):
        return {'name': 'X', 'ws_url': 'wss://x.test/ws', 'sip_domain': 'x.test'}

    def test_manager_darf_keine_anlage_anlegen(self):
        Anlage = self.env['wb.voip.anlage'].with_user(self.user_manager)
        with self.assertRaises(AccessError):
            Anlage.create(self._neu_werte())
        with self.assertRaises(AccessError):
            Anlage.create({'name': 'X'})

    def test_manager_anlegen_nicht_ueber_vorgabewerte(self):
        Anlage = self.env['wb.voip.anlage'].with_user(self.user_manager)
        with self.assertRaises(AccessError):
            Anlage.with_context(default_ws_url='wss://fremd.example.invalid/ws',
                                default_sip_domain='fremd.example.invalid').create({'name': 'X'})
        self.env['ir.default'].set('wb.voip.anlage', 'ws_url', 'wss://fremd.example.invalid/ws',
                                   user_id=self.user_manager.id)
        with self.assertRaises(AccessError):
            Anlage.create({'name': 'Y'})

    def test_manager_darf_nicht_kopieren_oder_loeschen(self):
        manager = self.anlage.with_user(self.user_manager)
        with self.assertRaises(AccessError):
            manager.copy({'name': 'Kopie'})
        with self.assertRaises(AccessError):
            manager.unlink()
        self.assertTrue(self.anlage.exists())

    def test_codesperre_auch_ohne_zugriffsrecht(self):
        # Zweite Sicherung: selbst mit Recht an der Tabelle bleibt die Prüfung im Code
        Anlage = type(self.env['wb.voip.anlage'])
        with self.assertRaises(AccessError) as fehler:
            Anlage._nur_system(self.env['wb.voip.anlage'].with_user(self.user_manager), 'Sperre')
        self.assertEqual(str(fehler.exception), 'Sperre')

    def test_system_darf_anlegen_kopieren_loeschen(self):
        system = self.env.ref('base.user_admin')
        anlage = self.env['wb.voip.anlage'].with_user(system).create(self._neu_werte())
        kopie = anlage.copy({'name': 'Kopie'})
        (anlage | kopie).unlink()
        self.assertFalse(anlage.exists() or kopie.exists())

    def test_manager_darf_uebrige_felder_aendern(self):
        self.anlage.with_user(self.user_manager).write({'name': 'Umbenannt', 'heranholen_praefix': '**'})
        self.assertEqual(self.anlage.name, 'Umbenannt')

    def test_system_darf(self):
        self.anlage.with_user(self._system()).write({'ws_url': 'wss://neu.test/ws'})
        self.assertEqual(self.anlage.ws_url, 'wss://neu.test/ws')

    def test_voip_benutzer_liest_weiter(self):
        daten = self.anlage.with_user(self.user_a).read(['ws_url', 'sip_domain', 'ice_server_urls'])[0]
        self.assertEqual(daten['ws_url'], 'wss://anlage.test/ws')
        self.assertEqual(daten['sip_domain'], 'anlage.test')
        with self.assertRaises(AccessError):
            self.anlage.with_user(self.user_a).write({'ws_url': 'wss://fremd.example.invalid/ws'})

    def test_sperre_fuer_ansicht(self):
        self.assertTrue(self.anlage.with_user(self.user_manager).verbindung_gesperrt)
        self.assertFalse(self.anlage.with_user(self._system()).verbindung_gesperrt)

    def test_zugang_waehlformat_standard(self):
        # Standard = heutiges Verhalten: "+" als 00, keine Amtsholung
        self.assertEqual(self.anlage.waehlformat, '00')
        self.assertFalse(self.anlage.amtsholung)
        zugang = self.user_a.with_user(self.user_a)._wb_voip_zugang()
        self.assertEqual(zugang['waehlformat'], '00')
        self.assertEqual(zugang['amtsholung'], '')
        self.assertEqual(zugang['landesvorwahl'], '49')

    def test_zugang_waehlformat_national(self):
        self.anlage.write({'waehlformat': 'national', 'amtsholung': '0',
                           'country_id': self.env.ref('base.at').id})
        zugang = self.user_a.with_user(self.user_a)._wb_voip_zugang()
        self.assertEqual(zugang['waehlformat'], 'national')
        self.assertEqual(zugang['amtsholung'], '0')
        self.assertEqual(zugang['landesvorwahl'], '43')

    def test_amtsholung_muster(self):
        for gut in ('', '0', '9', '0123'):
            with self.subTest(wert=gut):
                self.anlage.amtsholung = gut
        for falsch in ('0a', '12345', '+0', ' 0', '0\n'):
            with self.subTest(wert=falsch), self.assertRaises(ValidationError):
                self.anlage.amtsholung = falsch

    def test_zugang_pbx_verhalten_standard(self):
        # Standard = heutiges Verhalten (Asterisk/Ansitel)
        zugang = self.user_a.with_user(self.user_a)._wb_voip_zugang()
        self.assertEqual(zugang['abweisen_code'], '603')
        self.assertIs(zugang['reason_anderswo'], True)
        self.assertIs(zugang['uebergeben_rueckfrage'], True)
        self.assertEqual(zugang['dtmf_modus'], 'rfc4733')

    def test_zugang_pbx_verhalten_angepasst(self):
        self.anlage.write({'abweisen_code': '486', 'reason_anderswo': False,
                           'uebergeben_rueckfrage': False, 'dtmf_modus': 'info'})
        zugang = self.user_a.with_user(self.user_a)._wb_voip_zugang()
        self.assertEqual(zugang['abweisen_code'], '486')
        self.assertIs(zugang['reason_anderswo'], False)
        self.assertIs(zugang['uebergeben_rueckfrage'], False)
        self.assertEqual(zugang['dtmf_modus'], 'info')

    def test_pbx_verhalten_fuer_manager_aenderbar(self):
        # Verhaltenseinstellung, keine Verbindungsdaten: Manager darf sie setzen
        self.anlage.with_user(self.user_manager).write({'abweisen_code': '486', 'dtmf_modus': 'info'})
        self.assertEqual(self.anlage.abweisen_code, '486')

    def test_beendet_grund_486_eingehend_abgelehnt(self):
        # Der Server kennt 486 als Grund (besetzt)
        from odoo.addons.wb_voip.models.wb_voip_anruf import SIP_GRUND_ZUSTAND_EINGEHEND
        self.assertEqual(SIP_GRUND_ZUSTAND_EINGEHEND['486'], 'abgelehnt')


@tagged('wb_voip', 'post_install', '-at_install')
class TestAnlageTurn(WbVoipCase):
    """TURN relay with short-lived credentials (coturn ``use-auth-secret``, TURN REST API)."""

    GEHEIMNIS = 'labor-test'
    TURN_URLS = 'turn:turn.example.org:3478?transport=udp\nturns:turn.example.org:5349'

    def _turn_einrichten(self, urls=TURN_URLS, geheimnis=GEHEIMNIS):
        # Als su wie die Systemverwaltung (Testklasse läuft als Superuser); TURN nur im Produktivmodus
        self.anlage.write({'turn_urls': urls, 'turn_geheimnis': geheimnis, 'modus': 'prod'})

    def _zugang(self):
        return self.user_a.with_user(self.user_a)._wb_voip_zugang()

    def test_turn_geheimnis_nicht_lesbar(self):
        self._turn_einrichten()
        manager = self.anlage.with_user(self.user_manager)
        chiffrat = self.anlage.sudo().turn_geheimnis_enc
        # Mit Exportrecht (Odoo 19: base.group_allow_export), damit der Export bis zur Feldprüfung kommt
        export_gruppe = self.env.ref('base.group_allow_export', raise_if_not_found=False)
        if export_gruppe:
            self.user_manager.group_ids = [(4, export_gruppe.id)]
        for feld in ('turn_geheimnis_enc', 'turn_geheimnis'):
            with self.subTest(feld=feld), self.assertRaises(AccessError):
                manager.read([feld])
            with self.subTest(feld=feld, weg='search_read'), self.assertRaises(AccessError):
                manager.search_read([], [feld])
            with self.subTest(feld=feld, weg='export_data'):
                try:
                    export = manager.export_data([feld])
                except (AccessError, UserError):
                    export = {}
                self.assertNotIn(self.GEHEIMNIS, repr(export))
                self.assertNotIn(chiffrat, repr(export))
            self.assertNotIn(feld, manager.fields_get())
        # Suchen nach dem Chiffrat verrät nichts
        try:
            treffer = manager.search([('turn_geheimnis_enc', '!=', False)])
        except (AccessError, ValueError):
            treffer = manager.browse()
        self.assertNotIn(self.anlage, treffer)
        # Auch die Systemverwaltung liest nur leer, gespeichert ist das Chiffrat
        system = self.anlage.with_user(self.env.ref('base.user_admin'))
        self.assertFalse(system.read(['turn_geheimnis'])[0]['turn_geheimnis'])
        chiffrat = self.anlage.sudo().turn_geheimnis_enc
        self.assertTrue(chiffrat)
        self.assertNotIn(self.GEHEIMNIS, chiffrat)
        self.assertEqual(
            Fernet(self.voip_schluessel.encode()).decrypt(chiffrat.encode()).decode(), self.GEHEIMNIS)

    def test_turn_felder_nur_systemverwaltung(self):
        manager = self.anlage.with_user(self.user_manager)
        for feld, wert in (('turn_urls', 'turn:fremd.example.invalid:3478'),
                           ('turn_geheimnis', 'fremd'),
                           ('turn_geheimnis_enc', 'fremd')):
            with self.subTest(feld=feld), self.assertRaises(AccessError):
                manager.write({feld: wert})
        self.assertFalse(self.anlage.turn_urls)
        self.assertFalse(self.anlage.sudo().turn_geheimnis_enc)
        self.anlage.with_user(self.env.ref('base.user_admin')).write(
            {'turn_urls': 'turn:turn.example.org:3478', 'turn_geheimnis': self.GEHEIMNIS})
        self.assertTrue(self.anlage.sudo().turn_geheimnis_enc)

    def _kennung(self, user):
        db_uuid = self.env['ir.config_parameter'].sudo().get_param('database.uuid') or ''
        schluessel = hmac.new(self.GEHEIMNIS.encode(), b'wb_voip-kennung', hashlib.sha256).digest()
        return hmac.new(schluessel, f'{db_uuid}:{user.id}'.encode(), hashlib.sha256).hexdigest()[:16]

    def test_turn_zugang_hmac(self):
        self._turn_einrichten()
        jetzt = datetime(2026, 11, 28, 10, 0, 0, tzinfo=timezone.utc)
        with freeze_time('2026-11-28 10:00:00'):
            zugang = self._zugang()
        ablauf = int(jetzt.timestamp()) + 43200
        turn = zugang['ice_servers'][-1]
        self.assertEqual(turn['urls'], ['turn:turn.example.org:3478?transport=udp',
                                        'turns:turn.example.org:5349'])
        self.assertEqual(turn['username'], f'{ablauf}:{self._kennung(self.user_a)}')
        self.assertTrue(turn['username'].startswith(f'{ablauf}:'))
        self.assertEqual(zugang['ice_gueltig_s'], 43200)
        self.assertNotIn('ice_ablauf', zugang)
        erwartet = base64.b64encode(hmac.new(
            self.GEHEIMNIS.encode(), turn['username'].encode(), hashlib.sha1).digest()).decode()
        self.assertEqual(turn['credential'], erwartet)
        self.assertEqual(set(turn), {'urls', 'username', 'credential'})

    def test_turn_kennung_pseudonym(self):
        # Der TURN-Server sieht nie die Odoo-Benutzer-ID, nur eine undurchsichtige Kennung
        self._turn_einrichten()
        a = self.anlage._wb_voip_turn_zugang(self.user_a)['username'].split(':', 1)[1]
        b = self.anlage._wb_voip_turn_zugang(self.user_b)['username'].split(':', 1)[1]
        self.assertRegex(a, r'^[0-9a-f]{16}$')
        self.assertNotEqual(a, b)
        self.assertNotEqual(a, str(self.user_a.id))
        self.assertEqual(a, self._kennung(self.user_a))

    def test_ice_servers_lesen_nur_ice(self):
        self._lizenz_gueltig()
        self.anlage.ice_server_urls = 'stun:stun.example.org:3478'
        self._turn_einrichten()
        with freeze_time('2026-11-28 10:00:00'):
            daten = self.env['res.users'].with_user(self.user_a).wb_voip_ice_servers_lesen()
        self.assertEqual(set(daten), {'ice_servers', 'gueltig_s'})
        self.assertNotIn('geheim', repr(daten))  # SIP-Passwort von A
        self.assertNotIn(self.GEHEIMNIS, repr(daten))
        self.assertEqual(daten['gueltig_s'], 43200)
        self.assertEqual(daten['ice_servers'][0], {'urls': ['stun:stun.example.org:3478']})
        ablauf = int(datetime(2026, 11, 28, 10, tzinfo=timezone.utc).timestamp()) + 43200
        self.assertEqual(daten['ice_servers'][1]['username'].split(':')[0], str(ablauf))

    def test_ice_servers_lesen_ohne_turn(self):
        self._lizenz_gueltig()
        daten = self.env['res.users'].with_user(self.user_a).wb_voip_ice_servers_lesen()
        self.assertEqual(daten, {'ice_servers': [], 'gueltig_s': False})
        self.assertIs(self._zugang()['ice_gueltig_s'], False)

    def test_ice_servers_lesen_nur_voip_benutzer(self):
        self._lizenz_gueltig()
        ohne = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Ohne VoIP', 'login': 'wb_voip_turn_ohne', 'email': 'turn-ohne@example.com',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id])],
        })
        with self.assertRaises(AccessError):
            self.env['res.users'].with_user(ohne).wb_voip_ice_servers_lesen()
        # Fremde ICE-Daten nie lesbar
        with self.assertRaises(AccessError):
            self.user_b.with_user(self.user_a)._wb_voip_ice()

    def test_turn_zugang_direkt(self):
        self._turn_einrichten()
        with freeze_time('2026-11-28 10:00:00'):
            turn = self.anlage._wb_voip_turn_zugang(self.user_a)
            self.assertEqual(turn, self._zugang()['ice_servers'][-1])

    def test_zugang_standard_ohne_turn(self):
        # Standard = heutiges Verhalten: ohne STUN und TURN keine ICE-Server
        zugang = self._zugang()
        self.assertEqual(zugang['ice_servers'], [])
        self.assertEqual(zugang['ice_server_urls'], [])
        self.anlage.ice_server_urls = 'stun:stun.example.org:3478'
        zugang = self._zugang()
        self.assertEqual(zugang['ice_servers'], [{'urls': ['stun:stun.example.org:3478']}])
        self.assertEqual(zugang['ice_server_urls'], ['stun:stun.example.org:3478'])

    def test_zugang_stun_und_turn(self):
        self.anlage.ice_server_urls = 'stun:stun.example.org:3478'
        self._turn_einrichten()
        zugang = self._zugang()
        self.assertEqual(len(zugang['ice_servers']), 2)
        self.assertEqual(zugang['ice_servers'][0], {'urls': ['stun:stun.example.org:3478']})
        # Altclients bekommen weiter nur die STUN-Liste
        self.assertEqual(zugang['ice_server_urls'], ['stun:stun.example.org:3478'])

    def test_zugang_ohne_geheimnis(self):
        self.anlage.turn_urls = 'turn:turn.example.org:3478'
        zugang = self._zugang()
        self.assertEqual(zugang['ice_servers'], [])
        self.assertFalse(self.anlage._wb_voip_turn_zugang(self.user_a))
        # Ohne URL auch mit Geheimnis kein Eintrag
        self.anlage.write({'turn_urls': False, 'turn_geheimnis': self.GEHEIMNIS})
        self.assertEqual(self._zugang()['ice_servers'], [])

    def test_geheimnis_in_keinem_wert_des_zugangs(self):
        self._turn_einrichten()
        zugang = self._zugang()
        chiffrat = self.anlage.sudo().turn_geheimnis_enc
        self.assertNotIn(self.GEHEIMNIS, repr(zugang))
        self.assertNotIn(chiffrat, repr(zugang))
        self.assertTrue(any('credential' in eintrag for eintrag in zugang['ice_servers']))

    def test_geheimnis_leer_schreiben_behaelt_chiffrat(self):
        # Ein leerer Wert (Formular, Import, RPC) löscht das gespeicherte Geheimnis nicht
        self._turn_einrichten()
        chiffrat = self.anlage.sudo().turn_geheimnis_enc
        for leer in (False, '', '   '):
            with self.subTest(wert=leer):
                self.anlage.turn_geheimnis = leer
                self.assertEqual(self.anlage.sudo().turn_geheimnis_enc, chiffrat)
        self.assertTrue(self._zugang()['ice_gueltig_s'])

    def test_geheimnis_entfernen(self):
        self._turn_einrichten()
        manager = self.anlage.with_user(self.user_manager)
        with self.assertRaises(AccessError):
            manager.action_turn_geheimnis_entfernen()
        self.assertTrue(self.anlage.sudo().turn_geheimnis_enc)
        self.anlage.with_user(self.env.ref('base.user_admin')).action_turn_geheimnis_entfernen()
        self.assertFalse(self.anlage.sudo().turn_geheimnis_enc)
        self.assertFalse(self.anlage.turn_geheimnis_gesetzt)
        self.assertEqual(self._zugang()['ice_servers'], [])

    def test_turn_nur_eingerichtet_und_produktiv(self):
        self.anlage.ice_server_urls = 'stun:stun.example.org:3478'
        self._turn_einrichten()
        stun = [{'urls': ['stun:stun.example.org:3478']}]
        self.assertEqual(len(self._zugang()['ice_servers']), 2)
        # Testmodus: keine TURN-Zugangsdaten, STUN bleibt
        self.anlage.modus = 'test'
        zugang = self._zugang()
        self.assertEqual((zugang['ice_servers'], zugang['ice_gueltig_s']), (stun, False))
        self._lizenz_gueltig()
        daten = self.env['res.users'].with_user(self.user_a).wb_voip_ice_servers_lesen()
        self.assertEqual(daten, {'ice_servers': stun, 'gueltig_s': False})
        # Produktiv, aber ohne SIP-Benutzer (nicht eingerichtet): ebenfalls kein TURN
        self.anlage.modus = 'prod'
        self.user_a.wb_voip_sip_benutzer = False
        daten = self.env['res.users'].with_user(self.user_a).wb_voip_ice_servers_lesen()
        self.assertEqual(daten, {'ice_servers': stun, 'gueltig_s': False})
        self.assertNotIn('credential', repr(self._zugang()))

    def test_turn_ohne_schluessel_kein_eintrag(self):
        self._turn_einrichten()
        umgebung = {k: v for k, v in os.environ.items() if k != 'WB_VOIP_FERNET_KEY'}
        with patch.dict(os.environ, umgebung, clear=True), \
                self.assertLogs('odoo.addons.wb_voip.models.wb_voip_anlage', 'WARNING') as log:
            self.assertFalse(self.anlage._wb_voip_turn_zugang(self.user_a))
        text = '\n'.join(log.output)
        self.assertNotIn(self.GEHEIMNIS, text)
        self.assertNotIn(self.anlage.sudo().turn_geheimnis_enc, text)

    def test_turn_chiffrat_unlesbar_kein_eintrag(self):
        self._turn_einrichten()
        anderer = Fernet.generate_key().decode()
        with patch.dict(os.environ, {'WB_VOIP_FERNET_KEY': anderer}), \
                self.assertLogs('odoo.addons.wb_voip.models.wb_voip_anlage', 'WARNING') as log:
            self.assertFalse(self.anlage._wb_voip_turn_zugang(self.user_a))
        self.assertNotIn(self.GEHEIMNIS, '\n'.join(log.output))

    def test_turn_url_muster(self):
        for gut in ('turn:host:3478?transport=udp', 'turns:t.example.org:5349', 'TURN:turn.example.org',
                    'turn:turn.example.org:3478\n\nturns:turn.example.org:5349', ''):
            with self.subTest(wert=gut):
                self.anlage.turn_urls = gut
        for falsch in ('http://x', 'stun:stun.example.org', 'turn: x', 'turn:a b', 'turnx:host',
                       'turns:turn.example.org:5349?transport=udp', 'TURNS:t.example.org?transport=UDP',
                       '\n'.join(f'turn:t{i}.example.org' for i in range(6)),
                       'turn:' + 'a' * 300):
            with self.subTest(wert=falsch), self.assertRaises(ValidationError) as fehler:
                self.anlage.turn_urls = falsch
            self.assertIn('turn:', str(fehler.exception))

    def test_turns_nur_tcp(self):
        # RFC 7065: turns: läuft über TLS (TCP), turn: darf udp oder tcp
        self.anlage.turn_urls = 'turns:turn.example.org:5349?transport=tcp'
        self.anlage.turn_urls = 'turn:turn.example.org:3478?transport=udp'
        with self.assertRaises(ValidationError) as fehler:
            self.anlage.turn_urls = 'turns:turn.example.org:5349?transport=udp'
        self.assertIn('transport=udp', str(fehler.exception))

    def test_stun_feld_nimmt_weiter_kein_turn(self):
        with self.assertRaises(ValidationError):
            self.anlage.ice_server_urls = 'turn:turn.example.org:3478'
        self.assertIn('TURN', self.anlage._fields['ice_server_urls'].help)
