from datetime import datetime

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import mute_logger
from odoo.tests import tagged

from .common import AnsitelCase

# Veraltete Namen (bis 19.0.2.x) -> neue Felder in wb_voip_anlagen: (Modell, alt, neu)
WEITERLEITUNGEN = [
    ('res.users', 'wb_voip_ansitel_nebenstelle', 'wb_voip_nebenstelle'),
    ('res.users', 'wb_voip_ansitel_tastenleiste', 'wb_voip_tastenleiste'),
    ('wb.voip.anlage', 'ansitel_aktiv', 'adapter_aktiv'),
    ('wb.voip.anlage', 'ansitel_cdr_stand', 'abgleich_stand'),
    ('wb.voip.anlage', 'ansitel_cdr_ab', 'abgleich_ab'),
    ('wb.voip.anlage', 'ansitel_geraet_ids', 'geraet_ids'),
    ('wb.voip.anlage', 'ansitel_interne_ziele', 'interne_ziele'),
    ('wb.voip.anruf', 'wb_voip_cdr_linkedid', 'wb_voip_abgleich_gruppe'),
]


@tagged('wb_voip_ansitel', 'post_install', '-at_install')
class TestWeiterleitungsfelder(AnsitelCase):
    """Deprecated field names of 19.0.2.x forward to the fields of wb_voip_anlagen, with the same rights."""

    def _verwalter(self):
        verwalter = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Benutzerverwaltung', 'login': 'wb_voip_ansitel_weiterleitung_verwalter',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id, self.env.ref('base.group_erp_manager').id,
                                  self.env.ref('wb_voip.group_wb_voip_manager').id])]})
        self.assertFalse(verwalter._is_system())
        return verwalter

    def test_gleiche_rechte(self):
        for modell, alt, neu in WEITERLEITUNGEN:
            felder = self.env[modell]._fields
            with self.subTest(feld=alt):
                self.assertEqual(felder[alt].related, neu)
                self.assertEqual(felder[alt].groups, felder[neu].groups)
                self.assertFalse(felder[alt].store)
                self.assertFalse(felder[alt].readonly)
                # mit den Rechten des Aufrufers, nicht als sudo (related rechnet sonst als sudo)
                self.assertFalse(felder[alt].compute_sudo)
        # Stand der Rechte aus dem Audit (nie lockern)
        felder = self.env['res.users']._fields
        self.assertEqual(felder['wb_voip_nebenstelle'].groups, 'wb_voip.group_wb_voip_manager')
        self.assertEqual(felder['wb_voip_tastenleiste'].groups, 'base.group_system')
        self.assertEqual(felder['wb_voip_handy'].groups, 'base.group_system')

    def test_weiterleitungsfelder_schreiben_lesen(self):
        # Nebenstelle: alter Name schreibt den neuen, beide lesen dasselbe
        self.user_a.write({'wb_voip_ansitel_nebenstelle': ' 100 '})
        self.assertEqual(self.user_a.wb_voip_nebenstelle, '100')
        self.assertEqual(self.user_a.wb_voip_ansitel_nebenstelle, '100')
        self.assertEqual(self.user_a.with_user(self.user_manager).wb_voip_ansitel_nebenstelle, '100')
        # gleiche Prüfungen: Systemrecht zum Setzen, eindeutig je Anlage, kein Lesen für Benutzer
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.user_a.with_user(self._verwalter()).write({'wb_voip_ansitel_nebenstelle': '102'})
        with self.assertRaises(AccessError):
            self.user_a.with_user(self.user_a).read(['wb_voip_ansitel_nebenstelle'])
        self.user_b.write({'wb_voip_anlage_id': self.anlage.id})
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.user_b.write({'wb_voip_ansitel_nebenstelle': '100'})
        with self.assertRaises(AccessError):
            self.env['res.users'].with_user(self._verwalter()).with_context(no_reset_password=True).create({
                'name': 'Neu', 'login': 'wb_voip_ansitel_weiterleitung_neu',
                'wb_voip_anlage_id': self.anlage.id, 'wb_voip_ansitel_nebenstelle': '103'})

        # Tastenleiste: der Benutzer selbst, nie ein anderer
        self.user_a.with_user(self.user_a).write({'wb_voip_ansitel_tastenleiste': 'beide'})
        self.assertEqual(self.user_a.wb_voip_tastenleiste, 'beide')
        self.assertEqual(self.user_a.with_user(self.user_a).read(
            ['wb_voip_ansitel_tastenleiste'])[0]['wb_voip_ansitel_tastenleiste'], 'beide')
        with self.assertRaises(AccessError):
            self.user_b.with_user(self.user_a).write({'wb_voip_ansitel_tastenleiste': 'rand'})
        with self.assertRaises(AccessError):
            self.user_b.with_user(self.user_a).read(['wb_voip_ansitel_tastenleiste'])

        # Anlage: Einschalten unter altem Namen setzt auch die Schnittstelle Ansitel
        anlage = self.env['wb.voip.anlage'].create({
            'name': 'Alt', 'ws_url': 'wss://alt.test/ws', 'sip_domain': 'alt.test',
            'ansitel_api_url': 'https://pbx.example.invalid/awi/api/rest'})
        self.assertFalse(anlage.adapter_typ)
        anlage.write({'ansitel_aktiv': True})
        self.assertTrue(anlage.adapter_aktiv)
        self.assertTrue(anlage.ansitel_aktiv)
        self.assertEqual(anlage.adapter_typ, 'ansitel')
        manager = anlage.with_user(self.user_manager)
        with self.assertRaises(AccessError):
            manager.read(['ansitel_aktiv'])
        with self.assertRaises(AccessError):
            manager.write({'ansitel_aktiv': False})
        self.assertTrue(anlage.adapter_aktiv)

        anlage.write({'ansitel_interne_ziele': '600'})
        self.assertEqual(anlage.interne_ziele, '600')
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            anlage.write({'ansitel_interne_ziele': '0900'})
        with self.assertRaises(AccessError):
            manager.read(['ansitel_interne_ziele'])

        # Stand: alte Methode und alter Feldname schreiben per SQL den neuen Stand
        stand = datetime(2026, 11, 30, 10, 0, 0)
        anlage._wb_voip_ansitel_sql_setzen('ansitel_cdr_stand', stand)
        self.assertEqual(anlage.abgleich_stand, stand)
        self.assertEqual(anlage.ansitel_cdr_stand, stand)
        with self.assertRaises(ValueError):
            anlage._wb_voip_ansitel_sql_setzen('name', 'x')
        with self.assertRaises(AccessError):
            manager.read(['ansitel_cdr_stand'])

        # Anruf: alter Name liest den neuen; schreiben darf ihn nur der Server
        anruf = self.env['wb.voip.anruf'].create({
            'user_id': self.user_a.id, 'richtung': 'eingehend', 'nummer': '+4930123456',
            'wb_voip_abgleich_gruppe': 'L1'})
        self.assertEqual(anruf.wb_voip_cdr_linkedid, 'L1')
        with self.assertRaises(UserError):
            anruf.with_user(self.user_a).write({'wb_voip_cdr_linkedid': 'L2'})
        self.assertEqual(anruf.wb_voip_abgleich_gruppe, 'L1')

    def test_kernpruefungen_bleiben(self):
        """The fields and checks of wb_voip_anlagen do not replace those of the core (same names)."""
        Users = self.env['res.users']
        namen = {methode.__name__ for methode in Users._constraint_methods}
        self.assertTrue({'_check_wb_voip_nebenstelle', '_check_wb_voip_anlagen_nebenstelle'} <= namen)
        self.assertIn('res_users_wb_voip_nebenstelle_eindeutig', Users._table_objects)
        self.assertIn('res_users_wb_voip_nebenstelle_je_anlage', Users._table_objects)

    @mute_logger('odoo.models')
    def test_geraete_nur_mit_leserecht(self):
        """A VoIP user may read the PBX but not its devices; the old name shows them neither."""
        self.env['wb.voip.geraet'].create({'name': 'Tel 51', 'peer_name': 'Tel51', 'anlage_id': self.anlage.id})
        als_benutzer = self.anlage.with_user(self.user_a)
        als_benutzer.read(['name'])
        self.env.invalidate_all()
        for feld in ('geraet_ids', 'ansitel_geraet_ids'):
            with self.subTest(feld=feld), self.assertRaises(AccessError):
                als_benutzer.read([feld])
            self.env.invalidate_all()
        self.assertTrue(self.anlage.with_user(self.user_manager).ansitel_geraet_ids)
