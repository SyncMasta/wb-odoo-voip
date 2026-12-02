from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import AsteriskTastenCase

HANDY = '004915228817386'


@tagged('wb_voip_asterisk', 'post_install', '-at_install')
class TestTasten(AsteriskTastenCase):
    """Core API of the quick keys (``wb_voip_tasten_zustand``, ``wb_voip_taste_schalten``) over this adapter."""

    def test_zustand_liest_astdb(self):
        zustand = self.zustand()
        self.assertTrue(zustand['verfuegbar'])
        self.assertFalse(zustand['fehler'])
        self.assertEqual(self.aktiv(zustand), {'→ Handy': False, 'Nicht stören': False})
        self.fake.astdb[('CF', '1001')] = HANDY
        self.fake.astdb[('DND', '1001')] = 'YES'
        zustand = self.zustand()
        self.assertEqual(self.aktiv(zustand), {'→ Handy': True, 'Nicht stören': True})
        self.assertTrue(zustand['umgeleitet'])
        # fremde Weiterleitung (z. B. per *72 am Tischtelefon)
        self.fake.astdb[('CF', '1001')] = '1002'
        zustand = self.zustand()
        self.assertEqual(zustand['fremde_weiterleitung'], '1002')

    def test_taste_schalten_weiterleitung_und_ausschluss(self):
        zustand = self.schalten(self.taste_dnd)
        self.assertFalse(zustand['fehler'])
        self.assertEqual(self.fake.astdb[('DND', '1001')], 'YES')
        self.assertTrue(self.aktiv(zustand)['Nicht stören'])
        # Weiterleitung an: Nicht stören geht aus (_wb_voip_andere_aus des Kerns)
        zustand = self.schalten(self.taste_handy)
        self.assertFalse(zustand['fehler'])
        self.assertNotIn(('DND', '1001'), self.fake.astdb)
        self.assertEqual(self.fake.astdb[('CF', '1001')], HANDY)
        self.assertEqual(self.aktiv(zustand), {'→ Handy': True, 'Nicht stören': False})
        # umgekehrt: Nicht stören an schaltet die Weiterleitung aus
        zustand = self.schalten(self.taste_dnd, an=True)
        self.assertNotIn(('CF', '1001'), self.fake.astdb)
        self.assertEqual(self.fake.astdb[('DND', '1001')], 'YES')
        # aus
        zustand = self.schalten(self.taste_dnd, an=False)
        self.assertEqual(self.fake.astdb, {})
        self.assertEqual(self.aktiv(zustand), {'→ Handy': False, 'Nicht stören': False})

    def test_gebuehrenschutz_vor_ami(self):
        # Vor der Regel gespeichert (am ORM vorbei): der Kern lehnt ab, bevor die Anlage gefragt wird
        self.env.cr.execute("UPDATE wb_voip_taste SET ziel = '0900 1234567' WHERE id = %s", [self.taste_handy.id])
        self.taste_handy.invalidate_recordset(['ziel'])
        self.api._endpunkte(self.anlage)  # Endpunkte im Zwischenspeicher
        with self.fake.sperre:
            self.fake.aufrufe.clear()
        with self.assertRaises(UserError) as fehler:
            self.als()._wb_voip_tasten_schalten(self.taste_handy.id)
        self.assertIn('premium-rate', str(fehler.exception))
        self.assertEqual(self.aktionen(), [])
        # über die öffentliche Methode: Fehler im Zustand, nichts geschrieben
        zustand = self.schalten(self.taste_handy)
        self.assertIn('premium-rate', zustand['fehler'])
        self.assertNotIn('DBPut', self.aktionen())
        self.assertNotIn(('CF', '1001'), self.fake.astdb)

    def test_nicht_erreichbar_grau(self):
        self.fake.stoerungen.add('login_falsch')
        zustand = self.zustand()
        self.assertEqual(zustand['fehler'], 'Asterisk rejects the AMI login.')
        self.assertTrue(all(aktiv is None for aktiv in self.aktiv(zustand).values()))
