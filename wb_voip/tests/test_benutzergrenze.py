from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged

from ..tools import lizenz
from .common import WbVoipCase

ZAEHLEN = 'odoo.addons.wb_voip.tools.lizenz.benutzer_zaehlen'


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

    def _zugang(self):
        return self.env['res.users'].with_user(self.user_a).wb_voip_zugang_lesen()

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

    def test_echte_zaehlung_an_der_grenze(self):
        self._lizenz_paket(self.basis)
        self.assertTrue(self._zugang())
        # Portal-Benutzer und archivierte Benutzer belegen keinen Platz
        self._neu('wb_voip_portal', self.portal)
        self._neu('wb_voip_archiviert', active=False)
        self.assertTrue(self._zugang())
        neu = self._neu('wb_voip_einer_zu_viel')
        with self.assertRaisesRegex(
                UserError, f'allows {self.basis} users, this database has {self.basis + 1} active'):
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

    # --- Status für den Client ---

    def test_status_paket_zu_klein(self):
        self._lizenz_paket(5)
        self._anzahl(6)
        status = self.env['res.users'].with_user(self.user_a).wb_voip_status()
        self.assertFalse(status['lizenz_gueltig'])
        self.assertTrue(status['paket_zu_klein'])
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
