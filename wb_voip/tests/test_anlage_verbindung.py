from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged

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
