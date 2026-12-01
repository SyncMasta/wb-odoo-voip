from datetime import timedelta
from unittest.mock import patch

from odoo.tests import freeze_time, tagged

from odoo.addons.wb_voip_asterisk.models.asterisk_adapter import AsteriskZuVieleAnrufe

from .common import CDR_PASSWORT, AsteriskCase
from .test_anrufgruppen import BASIS, JETZT, cdr, nummer


@tagged('wb_voip_asterisk', 'post_install', '-at_install')
class TestAbgleich(AsteriskCase):
    """Core reconciliation (``wb_voip_anlagen``) with this adapter; ``_cdr_lesen`` is patched.

    User A has softphone and extension 1001, user B 1002. The core's own tests cover every rule
    against the test adapter; here the Asterisk rows must reach it in the right form.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # PostgreSQL: der Treiber ist im Odoo-Image immer vorhanden (PyMySQL nicht unbedingt)
        cls.anlage.write({'asterisk_cdr_typ': 'postgresql', 'asterisk_cdr_port': 5432,
                          'asterisk_cdr_passwort': CDR_PASSWORT})
        cls.user_a.write({'wb_voip_sip_benutzer': '1001', 'wb_voip_nebenstelle': '1001'})
        cls.user_b.write({'wb_voip_anlage_id': cls.anlage.id, 'wb_voip_sip_benutzer': '1002',
                          'wb_voip_sip_passwort': 'geheim', 'wb_voip_nebenstelle': '1002'})
        cls.Anruf = cls.env['wb.voip.anruf']

    def setUp(self):
        super().setUp()
        self._lizenz_gueltig()
        uhr = freeze_time(JETZT)
        uhr.start()
        self.addCleanup(uhr.stop)
        self.zeilen = []
        self.fenster = []
        self.fehler = []

        def lesen(_modell, _anlage, von, bis):
            self.fenster.append((von, bis))
            if self.fehler:
                raise self.fehler.pop(0)
            return [dict(z) for z in self.zeilen if von <= z['zeit_utc'] <= bis]

        patcher = patch.object(type(self.api), '_cdr_lesen', lesen)
        patcher.start()
        self.addCleanup(patcher.stop)

    def lauf(self):
        self.env['wb.voip.anlage']._wb_voip_abgleich_alle()
        self.env.flush_all()
        self.env.invalidate_all()

    def von_gruppe(self, lid, user):
        return self.Anruf.sudo().search([('wb_voip_abgleich_gruppe', '=', lid), ('user_id', '=', user.id)])

    def test_abgleich_verpasst_und_anderswo(self):
        self.assertIn('anrufliste', self.api._faehigkeiten(self.anlage))
        self.zeilen[:] = [
            # Rufgruppe: A klingelt, B nimmt an
            cdr('L1', BASIS, '1001', 'PJSIP/amt1-01', 'PJSIP/1001-02', 'NO ANSWER', nummer(1)),
            cdr('L1', BASIS, '1002', 'PJSIP/amt1-01', 'PJSIP/1002-03', 'ANSWERED', nummer(1), billsec=240),
            # Niemand nimmt an
            cdr('L2', BASIS + timedelta(minutes=1), '1001', 'PJSIP/amt1-04', 'PJSIP/1001-05', 'NO ANSWER',
                nummer(2)),
            cdr('L2', BASIS + timedelta(minutes=1), '1002', 'PJSIP/amt1-04', 'PJSIP/1002-06', 'NO ANSWER',
                nummer(2)),
            # Ausgehend: gleicht der Kern nicht ab
            cdr('L3', BASIS, nummer(3), 'PJSIP/1001-07', 'PJSIP/amt1-08', 'ANSWERED', '1001', billsec=20),
        ]
        self.lauf()
        anruf_a = self.von_gruppe('L1', self.user_a)
        self.assertEqual((len(anruf_a), anruf_a.zustand, anruf_a.wb_voip_geraet, anruf_a.dauer_sek),
                         (1, 'anderswo', '1002', 240))
        self.assertEqual(anruf_a.angenommen_anruf_id, self.von_gruppe('L1', self.user_b))
        for user in (self.user_a, self.user_b):
            with self.subTest(user=user.login):
                anruf = self.von_gruppe('L2', user)
                self.assertEqual((len(anruf), anruf.zustand, anruf.beginn, anruf.nummer),
                                 (1, 'verpasst', BASIS + timedelta(minutes=1), nummer(2)))
        self.assertFalse(self.Anruf.sudo().search([('wb_voip_abgleich_gruppe', '=', 'L3')]))
        self.assertEqual(self.fenster, [(JETZT - timedelta(minutes=30), JETZT - timedelta(seconds=60))])
        self.assertEqual(self.anlage.sudo().abgleich_stand, JETZT - timedelta(seconds=60))

    def test_abgleich_ohne_amtsleitungen(self):
        self.anlage.write({'asterisk_amtsleitungen': False})
        self.assertNotIn('anrufliste', self.api._faehigkeiten(self.anlage))
        self.lauf()
        self.assertEqual(self.fenster, [])
        self.assertFalse(self.anlage.sudo().abgleich_stand)

    def test_zu_viele_fenster_halbiert(self):
        self.fehler.append(AsteriskZuVieleAnrufe("too many"))
        self.zeilen[:] = [cdr('L5', BASIS - timedelta(minutes=5), '1001', 'PJSIP/amt1-01', 'PJSIP/1001-02',
                              'NO ANSWER', nummer(5))]
        self.lauf()
        von = JETZT - timedelta(minutes=30)
        bis = von + (JETZT - timedelta(seconds=60) - von) / 2
        self.assertEqual(self.fenster, [(von, JETZT - timedelta(seconds=60)), (von, bis)])
        self.assertEqual(self.anlage.sudo().abgleich_stand, bis)
        self.assertEqual(self.von_gruppe('L5', self.user_a).zustand, 'verpasst')
