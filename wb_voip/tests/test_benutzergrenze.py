from types import SimpleNamespace
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged

from ..tools import lizenz
from .common import WbVoipCase

ZAEHLEN = 'odoo.addons.wb_voip.tools.lizenz.benutzer_zaehlen'
ALLGEMEIN = 'Your WB VoIP licence package is too small. Please inform your administrator.'


@tagged('wb_voip', 'post_install', '-at_install')
class TestBenutzergrenze(WbVoipCase):
    """Every active internal Odoo user needs a licence; with more users WB VoIP is blocked."""

    def setUp(self):
        super().setUp()
        self.intern = self.env.ref('base.group_user')
        self.portal = self.env.ref('base.group_portal')
        self.basis = lizenz.benutzer_zaehlen(self.env)

    def _neu(self, login, gruppe=None, **extra):
        return self.env['res.users'].with_context(no_reset_password=True).create({
            'name': login, 'login': login, 'email': f'{login}@example.com',
            'group_ids': [(6, 0, [(gruppe or self.intern).id])], **extra})

    def _anzahl(self, wert):
        """Pretend the database has ``wert`` active internal users."""
        patcher = patch(ZAEHLEN, return_value=wert)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _admin(self):
        self.user_a.group_ids = [(4, self.env.ref('base.group_system').id)]

    def _zugang(self):
        return self.env['res.users'].with_user(self.user_a).wb_voip_zugang_lesen()

    def _abgewiesen(self, call_id):
        return self.env['wb.voip.anruf'].with_user(self.user_a).wb_voip_abgewiesen_melden(
            '+49 170 1112223', call_id)

    def _beginnen(self, call_id):
        return self.env['wb.voip.anruf'].with_user(self.user_a).wb_voip_beginnen(
            'ausgehend', '+49 170 1112223', call_id, False, False)

    # --- Zählung ---

    def test_zaehlung_nur_aktive_interne(self):
        self._neu('wb_voip_portal', self.portal)
        self._neu('wb_voip_archiviert', active=False)
        self.assertEqual(lizenz.benutzer_zaehlen(self.env), self.basis)
        intern = self._neu('wb_voip_intern')
        self.assertEqual(lizenz.benutzer_zaehlen(self.env), self.basis + 1)
        # Ohne VoIP-Gruppe und ohne Nebenstelle zählt er trotzdem
        self.assertFalse(intern.has_group('wb_voip.group_wb_voip_user'))
        intern.active = False
        self.assertEqual(lizenz.benutzer_zaehlen(self.env), self.basis)

    def test_zaehlung_ohne_superuser(self):
        root = self.env.ref('base.user_root')
        self.assertFalse(root.active)  # __system__ / OdooBot ist im Standard archiviert
        # Auch wenn jemand ihn reaktiviert, belegt er keinen Platz
        self.env.cr.execute("UPDATE res_users SET active = TRUE WHERE id = %s", [root.id])
        self.env.invalidate_all()
        self.assertEqual(lizenz.benutzer_zaehlen(self.env), self.basis)

    def test_zaehlung_ignoriert_kontext(self):
        self._neu('wb_voip_archiviert', active=False)
        env = self.env(context=dict(self.env.context, active_test=False))
        self.assertEqual(lizenz.benutzer_zaehlen(env), self.basis)

    def test_zaehlung_immer_frisch(self):
        # Kein Zwischenspeicher: auch nach dem Rücksetzen eines Savepoints stimmt die Zahl
        with self.assertRaises(RuntimeError), self.env.cr.savepoint():
            self._neu('wb_voip_zurueckgerollt')
            self.assertEqual(lizenz.benutzer_zaehlen(self.env), self.basis + 1)
            raise RuntimeError('zurück')
        self.assertEqual(lizenz.benutzer_zaehlen(self.env), self.basis)
        # Neue, geänderte oder gelöschte Benutzer zählen sofort
        neu = self._neu('wb_voip_gezaehlt')
        self.assertEqual(lizenz.benutzer_zaehlen(self.env), self.basis + 1)
        neu.group_ids = [(6, 0, [self.portal.id])]
        self.assertEqual(lizenz.benutzer_zaehlen(self.env), self.basis)
        neu.group_ids = [(6, 0, [self.intern.id])]
        self.assertEqual(lizenz.benutzer_zaehlen(self.env), self.basis + 1)
        neu.unlink()
        self.assertEqual(lizenz.benutzer_zaehlen(self.env), self.basis)

    def test_lizenz_nur_einmal_abgefragt(self):
        info = SimpleNamespace(is_valid=True, max_users=5, user_message='')
        self._anzahl(5)
        with patch.object(type(self.env['wb.license.client']), 'check_license',
                          return_value=info) as abfrage:
            self._zugang()
        self.assertEqual(abfrage.call_count, 1)

    # --- Sperre ---

    def test_fuenf_von_fuenf_frei(self):
        self._lizenz_paket(5)
        self._anzahl(5)
        self.assertTrue(self._zugang())

    def test_sechs_von_fuenf_gesperrt(self):
        self._lizenz_paket(5)
        self._anzahl(6)
        with self.assertRaises(UserError) as fehler:
            self._zugang()
        # Zahlen nur für Administratoren
        self.assertEqual(str(fehler.exception), ALLGEMEIN)

    def test_sechs_von_fuenf_admin_sieht_zahlen(self):
        self._admin()
        self._lizenz_paket(5)
        self._anzahl(6)
        with self.assertRaises(UserError) as fehler:
            self._zugang()
        self.assertEqual(
            str(fehler.exception),
            'Your package “WB VoIP” allows 5 users, this database has 6 active users. '
            'Please upgrade your licence.')

    def test_unbegrenzt(self):
        self._lizenz_paket(0)
        self._anzahl(100000)
        self.assertTrue(self._zugang())

    def test_ohne_lizenz_eigene_meldung(self):
        self._lizenz_fehlt()
        with self.assertRaises(UserError) as fehler:
            self._zugang()
        self.assertEqual(str(fehler.exception), 'Lizenz fehlt oder abgelaufen')

    def test_lizenzpruefung_kaputt_sperrt(self):
        with patch.object(type(self.env['wb.license.client']), 'check_license',
                          side_effect=RuntimeError('kaputt')), \
                self.assertLogs('odoo.addons.wb_voip.tools.lizenz', level='ERROR'), \
                self.assertRaises(UserError) as fehler:
            self._zugang()
        self.assertEqual(str(fehler.exception), 'The license could not be checked.')
        self._lizenz_paket(5)
        with patch(ZAEHLEN, side_effect=RuntimeError('kaputt')), \
                self.assertLogs('odoo.addons.wb_voip.tools.lizenz', level='ERROR'), \
                self.assertRaisesRegex(UserError, 'could not be checked'):
            self._zugang()

    def test_zahlen_nicht_wegen_sudo(self):
        # Eine Methode, die intern sudo nutzt, zeigt einem Nicht-Administrator keine Zahlen
        self._lizenz_paket(5)
        self._anzahl(6)
        self.assertEqual(lizenz.paket_meldung(self.env(user=self.user_a, su=True), 'VOIP'), ALLGEMEIN)
        self.assertIn('allows 5 users', lizenz.paket_meldung(self.env, 'VOIP'))

    def test_echte_zaehlung_an_der_grenze(self):
        self._admin()
        basis = lizenz.benutzer_zaehlen(self.env)
        self._lizenz_paket(basis)
        self.assertTrue(self._zugang())
        # Portal-Benutzer und archivierte Benutzer belegen keinen Platz
        self._neu('wb_voip_portal', self.portal)
        self._neu('wb_voip_archiviert', active=False)
        self.assertTrue(self._zugang())
        neu = self._neu('wb_voip_einer_zu_viel')
        with self.assertRaisesRegex(
                UserError, f'allows {basis} users, this database has {basis + 1} active'):
            self._zugang()
        # Archivieren gibt den Platz wieder frei
        neu.active = False
        self.assertTrue(self._zugang())

    def test_benutzerpflege_nicht_gesperrt(self):
        # Die Grenze sperrt nur WB VoIP, nie das Anlegen von Benutzern oder Nebenstellen
        self._lizenz_paket(1)
        gruppe = self.env.ref('wb_voip.group_wb_voip_user')
        neu = self._neu('wb_voip_ueber', wb_voip_sip_benutzer='900')
        neu.write({'group_ids': [(4, gruppe.id)]})
        gruppe.write({'user_ids': [(4, self._neu('wb_voip_ueber2').id)]})
        self.assertTrue(neu.has_group('wb_voip.group_wb_voip_user'))

    # --- Begonnenes beenden ---

    def test_begonnenes_erlaubt_neues_gesperrt(self):
        self._lizenz_paket(5)
        self._anzahl(6)
        # Neuer Anruf gesperrt, Meldung eines abgewiesenen Anrufs (Begonnenes) erlaubt
        with self.assertRaisesRegex(UserError, 'too small'):
            self._beginnen('neu-1')
        self.assertTrue(self._abgewiesen('abgewiesen-1')['id'])
        # Fehlt die Lizenz ganz, ist auch Begonnenes gesperrt
        self._lizenz_fehlt()
        with self.assertRaises(UserError):
            self._abgewiesen('abgewiesen-2')

    # --- Status für den Client ---

    def test_status_paket_zu_klein(self):
        self._lizenz_paket(5)
        self._anzahl(6)
        status = self.env['res.users'].with_user(self.user_a).wb_voip_status()
        self.assertFalse(status['lizenz_gueltig'])
        self.assertTrue(status['paket_zu_klein'])
        self.assertEqual(status['meldung'], ALLGEMEIN)
        self._admin()
        status = self.env['res.users'].with_user(self.user_a).wb_voip_status()
        self.assertIn('allows 5 users, this database has 6 active users', status['meldung'])

    def test_status_paket_passt(self):
        self._lizenz_paket(5)
        self._anzahl(5)
        status = self.env['res.users'].with_user(self.user_a).wb_voip_status()
        self.assertTrue(status['lizenz_gueltig'])
        self.assertFalse(status['paket_zu_klein'])
        self.assertEqual(status['meldung'], '')

    def test_status_zaehlung_kaputt(self):
        self._lizenz_paket(5)
        with patch(ZAEHLEN, side_effect=RuntimeError('kaputt')), \
                self.assertLogs('odoo.addons.wb_voip.models.res_users', level='ERROR'):
            status = self.env['res.users'].with_user(self.user_a).wb_voip_status()
        self.assertFalse(status['lizenz_gueltig'])
        self.assertFalse(status['paket_zu_klein'])

    # --- Hinweis beim Anlegen und Reaktivieren ---

    def _gespeichert(self, grenzen, state='active'):
        """Stored licence status (wb.license.info) for all WB VoIP products; the hint reads only this.

        ``grenzen``: {code: max_users}, other products unlimited.
        """
        Info = self.env['wb.license.info'].sudo()
        for code in lizenz.MODULE:
            werte = {'state': state, 'max_users': grenzen.get(code, 0), 'last_server_check': False}
            info = Info.search([('product_code', '=', code), ('company_id', '=', self.env.company.id)])
            if info:
                info.write(werte)
            else:
                Info.create({'product_code': code, 'company_id': self.env.company.id, **werte})

    def _hinweise(self):
        patcher = patch.object(type(self.env['res.users']), '_bus_send')
        bus = patcher.start()
        self.addCleanup(patcher.stop)
        return bus

    def _hinweis_texte(self, bus):
        return [aufruf.args[1]['message'] for aufruf in bus.call_args_list
                if aufruf.args[0] == 'simple_notification']

    def test_hinweis_beim_anlegen_ueber_der_grenze(self):
        self._gespeichert({'VOIP': self.basis + 1})
        bus = self._hinweise()
        with patch.object(type(self.env['wb.license.client']), 'check_license') as abfrage:
            self._neu('wb_voip_h1')  # genau an der Grenze: kein Hinweis
            self.assertEqual(self._hinweis_texte(bus), [])
            self._neu('wb_voip_h_portal', self.portal)  # Portal zählt nicht
            self.assertEqual(self._hinweis_texte(bus), [])
            self._neu('wb_voip_h2')  # einer zu viel: Hinweis, Benutzer trotzdem angelegt
        # nur der gespeicherte Lizenzstand: keine Lizenzabfrage (kein Ping an den Server)
        abfrage.assert_not_called()
        texte = self._hinweis_texte(bus)
        self.assertEqual(len(texte), 1)
        self.assertIn('“WB VoIP” allows', texte[0])
        self.assertTrue(self.env['res.users'].search([('login', '=', 'wb_voip_h2')]))

    def test_hinweis_beim_reaktivieren_und_portal_zu_intern(self):
        archiviert = self._neu('wb_voip_h_arch', active=False)
        portal = self._neu('wb_voip_h_port', self.portal)
        self._gespeichert({'VOIP': self.basis})
        bus = self._hinweise()
        self.user_b.name = 'Umbenannt'  # keine Änderung der Zahl: kein Hinweis
        self.user_b.write({'group_ids': [(4, self.env.ref('base.group_partner_manager').id)]})
        self.assertEqual(self._hinweis_texte(bus), [])
        archiviert.active = True
        self.assertEqual(len(self._hinweis_texte(bus)), 1)
        portal.write({'group_ids': [(6, 0, [self.intern.id])]})
        self.assertEqual(len(self._hinweis_texte(bus)), 2)

    def test_hinweis_gruppenformular(self):
        # Portal → intern über die Gruppen statt über das Benutzerformular
        portal = self._neu('wb_voip_h_gruppe', self.portal)
        self._gespeichert({'VOIP': self.basis})
        bus = self._hinweise()
        self.portal.write({'user_ids': [(3, portal.id)]})
        self.assertEqual(self._hinweis_texte(bus), [])
        self.intern.write({'user_ids': [(4, portal.id)]})
        self.assertFalse(portal.share)
        self.assertEqual(len(self._hinweis_texte(bus)), 1)

    def test_hinweis_zaehlt_neuen_benutzer_nach_frueherer_zaehlung(self):
        # Vorher gezählt (früher: Zwischenspeicher je Cursor), der neue Benutzer zählt trotzdem
        self.assertEqual(lizenz.benutzer_zaehlen(self.env), self.basis)
        self._gespeichert({'VOIP': self.basis})
        bus = self._hinweise()
        self._neu('wb_voip_h_nach_zaehlung')
        self.assertEqual(len(self._hinweis_texte(bus)), 1)

    def test_hinweis_db_fehler_bricht_anlegen_nicht_ab(self):
        self._gespeichert({'VOIP': 1})

        def kaputt(env):
            # bricht die Transaktion ohne Savepoint ab (ohne ERROR-Log von sql_db)
            env.cr.execute("SELECT 1 / 0", log_exceptions=False)
        with patch(ZAEHLEN, side_effect=kaputt), \
                self.assertLogs('odoo.addons.wb_voip.tools.lizenz', level='WARNING'):
            self._neu('wb_voip_h_dbfehler')
        # Transaktion intakt: weiter lesen und schreiben geht
        neu = self.env['res.users'].search([('login', '=', 'wb_voip_h_dbfehler')])
        self.assertTrue(neu)
        neu.name = 'Weiter nutzbar'
        self.env.flush_all()

    def test_hinweis_unbegrenzt_und_ohne_lizenz_still(self):
        bus = self._hinweise()
        self._gespeichert({})
        self._neu('wb_voip_h_frei')
        self._gespeichert({'VOIP': 1}, state='expired')
        self._neu('wb_voip_h_ohne')
        self.assertEqual(self._hinweis_texte(bus), [])

    def test_hinweis_fehler_stoert_nicht(self):
        self._gespeichert({'VOIP': 1})
        Users = type(self.env['res.users'])
        original = Users._bus_send

        def bus_kaputt(benutzer, art, *args, **kwargs):
            # nur der Hinweis scheitert, andere Bus-Meldungen (z. B. Discuss beim Anlegen) laufen normal
            if art == 'simple_notification':
                raise RuntimeError('bus')
            return original(benutzer, art, *args, **kwargs)
        with patch.object(Users, '_bus_send', bus_kaputt), \
                self.assertLogs('odoo.addons.wb_voip.models.res_users', level='WARNING'):
            self._neu('wb_voip_h_fehler')
        self.assertTrue(self.env['res.users'].search([('login', '=', 'wb_voip_h_fehler')]))

    # --- Einstellungen ---

    def test_einstellungen_anzeige(self):
        einstellung = self.env['res.config.settings'].create({})
        self._lizenz_paket(5)
        self._anzahl(4)
        self.assertEqual(einstellung.wb_voip_benutzer_info, 'Active users: 4 of 5')
        self._anzahl(6)
        einstellung.invalidate_recordset()
        self.assertEqual(einstellung.wb_voip_benutzer_info,
                         'Active users: 6 of 5 – package too small, WB VoIP is blocked')
        self._lizenz_paket(0)
        einstellung.invalidate_recordset()
        self.assertEqual(einstellung.wb_voip_benutzer_info, 'Active users: 6 (unlimited)')
        self._lizenz_fehlt()
        einstellung.invalidate_recordset()
        self.assertEqual(einstellung.wb_voip_benutzer_info, 'Active users: 6 (no valid licence)')

    def test_deutsch(self):
        self.env['res.lang']._activate_lang('de_DE')
        self.env['ir.module.module']._load_module_terms(['wb_voip'], ['de_DE'], overwrite=True)
        self._lizenz_paket(5)
        self._anzahl(6)
        de = self.env(context=dict(self.env.context, lang='de_DE'))
        self.assertEqual(
            lizenz.paket_meldung(de, 'VOIP'),
            'Ihr Paket „WB VoIP“ erlaubt 5 Benutzer, diese Datenbank hat 6 aktive Benutzer. '
            'Bitte Lizenz erweitern.')
        self.assertEqual(
            lizenz.paket_meldung(de(user=self.user_a), 'VOIP'),
            'Ihr WB-VoIP-Lizenzpaket ist zu klein. Bitte informieren Sie Ihren Administrator.')
