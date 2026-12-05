from odoo.exceptions import AccessError
from odoo.tests import tagged

from .common import WbVoipCase

VORLIEBEN = (
    'wb_voip_fenster_ecke', 'wb_voip_fenster_x', 'wb_voip_favoriten_offen', 'wb_voip_favoriten_andock',
    'wb_voip_favorit_uebergabe', 'wb_voip_uebergabe_wartezeit', 'wb_voip_tasten')


@tagged('wb_voip', 'post_install', '-at_install')
class TestFeldrechte(WbVoipCase):
    """Field groups on the user: extension only for VoIP users, preferences only for oneself (N-3)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user_ohne = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Internal without VoIP', 'login': 'wb_voip_ohne', 'email': 'wb_voip_ohne@example.com',
            'group_ids': [(6, 0, [cls.env.ref('base.group_user').id])],
        })

    def test_favoriten_uebergabe_standard_rueckfrage(self):
        # Neue Benutzer übergeben per Favorit mit Rückfrage; die Sitzung meldet denselben Wert an das Softphone.
        self.assertEqual(self.user_ohne.wb_voip_favorit_uebergabe, 'rueckfrage')
        info = self.env['ir.http'].with_user(self.user_a).session_info()
        self.assertEqual(info.get('wb_voip_favorit_uebergabe'), self.user_a.sudo().wb_voip_favorit_uebergabe)

    def test_systemadmin_ohne_voip_liest_nebenstelle_fremder(self):
        # R4: Einstellungen-Administrator ohne VoIP-Gruppe sieht Nebenstelle/PBX (Feldgruppe system).
        # Schreiben bleibt wie bisher dem VoIP-Administrator vorbehalten (_wb_voip_write, nicht die Feldgruppe).
        admin = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Settings admin', 'login': 'wb_voip_sysadmin', 'email': 'wb_voip_sysadmin@example.com',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id, self.env.ref('base.group_system').id])]})
        self.assertFalse(admin.has_group('wb_voip.group_wb_voip_user'))
        a = self.user_a.with_user(admin)
        werte = a.read(['wb_voip_sip_benutzer', 'wb_voip_anlage_id'])[0]
        self.assertEqual((werte['wb_voip_sip_benutzer'], werte['wb_voip_anlage_id'][0]), ('100', self.anlage.id))
        with self.assertRaisesRegex(AccessError, 'VoIP administrators'):
            a.write({'wb_voip_sip_benutzer': '102'})
        # Unveränderter Wert (Formular) bleibt erlaubt
        a.write({'wb_voip_sip_benutzer': '100'})
        # Als VoIP-Administrator zusätzlich: Schreiben möglich
        admin.write({'group_ids': [(4, self.env.ref('wb_voip.group_wb_voip_manager').id)]})
        a.write({'wb_voip_sip_benutzer': '102'})
        self.assertEqual(a.wb_voip_sip_benutzer, '102')

    def test_intern_ohne_voip_liest_fremde_nebenstelle_nicht(self):
        for feld in ('wb_voip_sip_benutzer', 'wb_voip_anlage_id'):
            with self.subTest(feld=feld), self.assertRaises(AccessError):
                self.user_a.with_user(self.user_ohne).read([feld])

    def test_intern_ohne_voip_liest_eigene_nebenstelle(self):
        # Eigene Werte bleiben über SELF_READABLE_FIELDS lesbar
        self.assertEqual(self.user_ohne.with_user(self.user_ohne).read(['wb_voip_sip_benutzer'])[0]['wb_voip_sip_benutzer'], False)

    def test_voip_benutzer_liest_fremde_nebenstelle(self):
        self.assertEqual(self.user_a.with_user(self.user_b).wb_voip_sip_benutzer, '100')

    def test_voip_benutzer_liest_fremde_vorlieben_nicht(self):
        for feld in VORLIEBEN:
            with self.subTest(feld=feld), self.assertRaises(AccessError):
                self.user_a.with_user(self.user_b).read([feld])

    def test_voip_benutzer_liest_eigene_vorlieben(self):
        werte = self.user_a.with_user(self.user_a).read(list(VORLIEBEN))[0]
        self.assertEqual(werte['wb_voip_fenster_ecke'], 'unten_rechts')

    def test_voip_benutzer_schreibt_eigene_vorlieben(self):
        a = self.user_a.with_user(self.user_a)
        a.write({
            'wb_voip_fenster_ecke': 'oben_links', 'wb_voip_favoriten_offen': True,
            'wb_voip_favorit_uebergabe': 'rueckfrage', 'wb_voip_uebergabe_wartezeit': 30,
            'wb_voip_tasten': {'halten': 'Ctrl+Shift+H'}})
        self.assertEqual(a.read(['wb_voip_fenster_ecke', 'wb_voip_uebergabe_wartezeit'])[0] | {'id': 0},
                         {'id': 0, 'wb_voip_fenster_ecke': 'oben_links', 'wb_voip_uebergabe_wartezeit': 30})

    def test_fremde_vorlieben_nicht_schreibbar(self):
        with self.assertRaises(AccessError):
            self.user_a.with_user(self.user_b).write({'wb_voip_favorit_uebergabe': 'blind'})

    def test_admin_liest_vorlieben_fremder(self):
        self.assertEqual(self.user_a.with_user(self.env.ref('base.user_admin')).wb_voip_fenster_ecke, 'unten_rechts')

    def test_team_und_favoriten_zeigen_nebenstelle_weiter(self):
        # Kollegen-Favorit liefert die Nebenstelle auch ohne Leserecht auf das Feld nach Prüfung
        self.user_b.write({'wb_voip_anlage_id': self.anlage.id, 'wb_voip_sip_benutzer': '101'})
        favorit = self.env['wb.voip.favorit'].with_user(self.user_b).create(
            {'art': 'kollege', 'kollege_user_id': self.user_a.id})
        eintrag = favorit._wb_voip_eintraege()[0]
        self.assertEqual(eintrag['nebenstelle'], '100')
        self.assertTrue(eintrag['gueltig'])
        # Die Team-Übersicht bleibt unverändert (Name, Nebenstelle, Status)
        mitglieder = self.user_b.with_user(self.user_b)._wb_voip_team_mitglieder(self.env.company)
        self.assertEqual(mitglieder.mapped('wb_voip_sip_benutzer'), ['100'])
