from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from ..tools.adapter import AdapterNichtErreichbar
from .common import TEST_MODELL, FakeAdapterCase


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestGeraeteLaden(FakeAdapterCase):
    """Shared device loading of ``wb.voip.anlage`` (used by every adapter module)."""

    def setUp(self):
        super().setUp()
        self.env['wb.voip.geraet'].with_context(active_test=False).search(
            [('anlage_id', '=', self.anlage.id)]).unlink()
        # A über den SIP-Benutzer, B über die Nebenstelle; „Lager“ gehört niemandem
        self.user_a.write({'wb_voip_sip_benutzer': 'Tel100'})
        self.user_b.write({'wb_voip_anlage_id': self.anlage.id, 'wb_voip_sip_benutzer': 'b-sip',
                           'wb_voip_sip_passwort': 'geheim', 'wb_voip_nebenstelle': '101'})
        self.fake.peers = [(7, 'Tel100', '100'), (8, 'Tel101', '101'), (9, 'Lager', '199'), (10, 'Fax', False)]

    def geraete(self):
        return self.env['wb.voip.geraet'].with_context(active_test=False).search(
            [('anlage_id', '=', self.anlage.id)])

    def test_anlegen_und_zuordnen(self):
        ergebnis = self.anlage.action_wb_voip_geraete_laden()
        params = ergebnis['params']
        self.assertEqual((ergebnis['tag'], params['type'], params['title'], params['message']),
                         ('display_notification', 'success', 'Devices', '4 new devices created.'))
        nach_peer = {g.peer_name: g for g in self.geraete()}
        self.assertEqual(sorted(nach_peer), ['Fax', 'Lager', 'Tel100', 'Tel101'])
        self.assertEqual(nach_peer['Tel100'].user_id, self.user_a)
        self.assertEqual(nach_peer['Tel101'].user_id, self.user_b)
        self.assertEqual(nach_peer['Tel101'].nebenstelle, '101')
        self.assertFalse(nach_peer['Lager'].user_id)
        self.assertFalse(nach_peer['Fax'].nebenstelle)
        self.assertEqual(self.fake.anzahl('_geraete'), 1)

    def test_zweiter_lauf_legt_nichts_an(self):
        self.anlage.action_wb_voip_geraete_laden()
        # auch ein archiviertes Gerät bleibt archiviert und wird nicht neu angelegt
        self.geraete().filtered(lambda g: g.peer_name == 'Lager').active = False
        ergebnis = self.anlage.action_wb_voip_geraete_laden()
        self.assertEqual(ergebnis['params']['message'], '0 new devices created.')
        self.assertEqual(len(self.geraete()), 4)
        self.assertFalse(self.geraete().filtered(lambda g: g.peer_name == 'Lager').active)

    def test_nur_systemverwaltung(self):
        for benutzer in (self.user_manager, self.user_a):
            with self.subTest(benutzer=benutzer.login), self.assertRaises(AccessError):
                self.anlage.with_user(benutzer).action_wb_voip_geraete_laden()
        self.assertEqual(self.fake.anzahl('_geraete'), 0)
        self.assertFalse(self.geraete())

    def test_ohne_faehigkeit_oder_adapter(self):
        self.fake.faehigkeiten.discard('geraete')
        with self.assertRaises(UserError):
            self.anlage.action_wb_voip_geraete_laden()
        self.assertEqual(self.fake.anzahl('_geraete'), 0)
        self.anlage.write({'adapter_typ': False})
        with self.assertRaises(UserError):
            self.anlage.action_wb_voip_geraete_laden()
        self.assertFalse(self.geraete())

    def test_adapterfehler_fester_text(self):
        self.fake.fehler = AdapterNichtErreichbar('The PBX is unreachable.')
        with self.assertRaises(UserError) as fehler:
            self.anlage.action_wb_voip_geraete_laden()
        self.assertEqual(str(fehler.exception), 'The PBX is unreachable.')
        self.assertIsNone(fehler.exception.__cause__)
        self.assertFalse(self.geraete())

    def test_adapter_vorgegeben(self):
        """Adapter modules pass their adapter and title (their own button); no capability check then."""
        self.fake.faehigkeiten.discard('geraete')
        ergebnis = self.anlage._wb_voip_geraete_laden(self.env[TEST_MODELL], 'Test PBX')
        self.assertEqual((ergebnis['params']['title'], ergebnis['params']['message']),
                         ('Test PBX', '4 new devices created.'))
        with self.assertRaises(AccessError):
            self.anlage.with_user(self.user_manager)._wb_voip_geraete_laden(self.env[TEST_MODELL], 'Test PBX')
