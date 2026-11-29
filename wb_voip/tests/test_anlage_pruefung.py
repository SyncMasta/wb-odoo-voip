from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import WbVoipCase


@tagged('wb_voip', 'post_install', '-at_install')
class TestAnlagePruefung(WbVoipCase):
    """Self-test "Check PBX": results are stored only by managers with an extension at the PBX."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.anlage_b = cls.env['wb.voip.anlage'].create({
            'name': 'Anlage B', 'modus': 'test',
            'ws_url': 'wss://b.test/ws', 'sip_domain': 'b.test',
        })
        # Manager mit eigener Nebenstelle an der Testanlage (A)
        cls.user_manager.write({
            'wb_voip_anlage_id': cls.anlage.id,
            'wb_voip_sip_benutzer': '200',
        })

    def _speichern(self, anlage, user, ergebnis):
        return anlage.with_user(user).wb_voip_pruefung_speichern(ergebnis)

    def test_speichern_nur_manager(self):
        with self.assertRaises(AccessError):
            self._speichern(self.anlage, self.user_a, {'registriert': True})
        self.assertFalse(self.env['wb.voip.anlage.pruefung'].search([('anlage_id', '=', self.anlage.id)]))

    def test_speichern_fremde_anlage(self):
        with self.assertRaises(AccessError):
            self._speichern(self.anlage_b, self.user_manager, {'registriert': True})
        self.assertFalse(self.env['wb.voip.anlage.pruefung'].search([('anlage_id', '=', self.anlage_b.id)]))

    def test_speichern_manager_ohne_nebenstelle(self):
        self.user_manager.write({'wb_voip_sip_benutzer': False})
        with self.assertRaises(AccessError):
            self._speichern(self.anlage, self.user_manager, {'registriert': True})

    def test_speichern_filtert_schluessel(self):
        pruef_id = self._speichern(self.anlage, self.user_manager,
                                   {'registriert': True, 'ton': 'ja', 'sudo': 1})
        self.assertIsInstance(pruef_id, int)
        pruefung = self.env['wb.voip.anlage.pruefung'].browse(pruef_id)
        self.assertEqual(pruefung.anlage_id, self.anlage)
        self.assertEqual(pruefung.user_id, self.user_manager)
        self.assertTrue(pruefung.datum)
        self.assertTrue(pruefung.registriert)
        self.assertFalse(pruefung.ton)
        self.assertFalse(pruefung.anruf)
        self.assertFalse(pruefung.dtmf)

    def test_speichern_bool_streng(self):
        pruefung = self.env['wb.voip.anlage.pruefung'].browse(self._speichern(
            self.anlage, self.user_manager,
            {'registriert': 1, 'anruf': 'true', 'ton': [True], 'dtmf': True}))
        self.assertFalse(pruefung.registriert)
        self.assertFalse(pruefung.anruf)
        self.assertFalse(pruefung.ton)
        self.assertTrue(pruefung.dtmf)

    def test_speichern_benutzer_und_datum_nicht_vom_client(self):
        pruefung = self.env['wb.voip.anlage.pruefung'].browse(self._speichern(
            self.anlage, self.user_manager,
            {'user_id': self.user_a.id, 'datum': '2000-01-01 00:00:00', 'anlage_id': self.anlage_b.id}))
        self.assertEqual(pruefung.user_id, self.user_manager)
        self.assertEqual(pruefung.anlage_id, self.anlage)
        self.assertNotEqual(str(pruefung.datum)[:4], '2000')

    def test_texte_gekuerzt_und_bereinigt(self):
        pruefung = self.env['wb.voip.anlage.pruefung'].browse(self._speichern(
            self.anlage, self.user_manager,
            {'meldung': 'a\x00b\u202e' + 'x' * 600, 'browser': 'Mozilla\n' + 'y' * 300}))
        self.assertEqual(len(pruefung.meldung), 500)
        self.assertTrue(pruefung.meldung.startswith('abx'))
        self.assertEqual(len(pruefung.browser), 200)
        self.assertTrue(pruefung.browser.startswith('Mozillay'))

    def test_texte_kein_text(self):
        pruefung = self.env['wb.voip.anlage.pruefung'].browse(self._speichern(
            self.anlage, self.user_manager, {'meldung': 42, 'browser': None}))
        self.assertFalse(pruefung.meldung)
        self.assertFalse(pruefung.browser)

    def test_ergebnis_kein_dict(self):
        with self.assertRaises(UserError):
            self._speichern(self.anlage, self.user_manager, ['registriert'])

    def test_direktes_anlegen_gesperrt(self):
        Pruefung = self.env['wb.voip.anlage.pruefung'].with_user(self.user_manager)
        with self.assertRaises(AccessError):
            Pruefung.create({'anlage_id': self.anlage_b.id, 'registriert': True,
                             'user_id': self.user_a.id})

    def test_rechte_lesen_aendern_loeschen(self):
        pruef_id = self._speichern(self.anlage, self.user_manager, {'registriert': True})
        pruefung = self.env['wb.voip.anlage.pruefung'].browse(pruef_id)
        # normaler VoIP-Benutzer sieht nichts
        with self.assertRaises(AccessError):
            pruefung.with_user(self.user_a).read(['registriert'])
        # Manager liest, ändert und löscht nicht
        self.assertTrue(pruefung.with_user(self.user_manager).registriert)
        with self.assertRaises(AccessError):
            pruefung.with_user(self.user_manager).write({'registriert': False})
        with self.assertRaises(AccessError):
            pruefung.with_user(self.user_manager).unlink()
        # Systemverwaltung löscht
        pruefung.with_user(self.env.ref('base.user_admin')).unlink()
        self.assertFalse(pruefung.exists())

    def test_reiter_an_der_anlage(self):
        self._speichern(self.anlage, self.user_manager, {'anruf': True})
        self.assertEqual(len(self.anlage.with_user(self.user_manager).pruefung_ids), 1)

    def test_pruefen_moeglich(self):
        self.assertTrue(self.anlage.with_user(self.user_manager).pruefen_moeglich)
        self.assertFalse(self.anlage_b.with_user(self.user_manager).pruefen_moeglich)
        self.assertFalse(self.anlage.with_user(self.user_a).pruefen_moeglich)

    def test_pruef_nummer(self):
        self.assertFalse(self.anlage.pruef_nummer)
        manager = self.anlage.with_user(self.user_manager)
        manager.write({'pruef_nummer': '600'})
        self.assertEqual(self.anlage.pruef_nummer, '600')
        manager.write({'pruef_nummer': '*43#'})
        manager.write({'pruef_nummer': '#9'})
        manager.write({'pruef_nummer': '1' * 16})
        # Nur interne Nummern: der Prüfanruf umgeht Zielprüfung und Protokoll
        for falsch in ('600 1', '+49600', 'x', '1' * 17, '6\n0', '0', '0600', '00491701234567',
                       '+600', ''.join(['0', '*', '1'])):
            with self.subTest(wert=falsch), self.assertRaises(ValidationError):
                manager.write({'pruef_nummer': falsch})
        manager.write({'pruef_nummer': False})
        self.assertFalse(self.anlage.pruef_nummer)
