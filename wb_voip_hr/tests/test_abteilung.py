from odoo.tests import tagged

from odoo.addons.wb_voip.tests.test_favorit import FavoritCase


@tagged('wb_voip_hr', 'post_install', '-at_install')
class TestAbteilung(FavoritCase):
    """Dynamic favourite groups by department (bridge wb_voip_hr)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env['res.users'].with_context(no_reset_password=True)
        cls.ohne_voip = Users.create({
            'name': 'Abteilung Ohne VoIP', 'login': 'wb_voip_hr_ohne',
            'group_ids': [(6, 0, cls.env.ref('base.group_user').ids)]})
        cls.vertrieb = cls.env['hr.department'].create({'name': 'Favoriten Vertrieb'})
        cls.technik = cls.env['hr.department'].create({'name': 'Favoriten Technik'})
        Mitarbeitende = cls.env['hr.employee']
        Mitarbeitende.create([
            {'name': 'B', 'user_id': cls.user_b.id, 'department_id': cls.vertrieb.id},
            {'name': 'A', 'user_id': cls.user_a.id, 'department_id': cls.vertrieb.id},
            {'name': 'Ohne VoIP', 'user_id': cls.ohne_voip.id, 'department_id': cls.vertrieb.id},
            {'name': 'Ohne Benutzer', 'department_id': cls.vertrieb.id},
            {'name': 'Manager', 'user_id': cls.user_manager.id, 'department_id': cls.technik.id},
        ])

    def test_abteilung_mit_hr(self):
        selection = dict(self.Gruppe.fields_get(['quelle'])['quelle']['selection'])
        self.assertIn('abteilung', selection)
        self.assertIn('department_ids', self.Gruppe._fields)
        self.Gruppe.with_user(self.user_manager).create({
            'name': 'Vertrieb', 'global_': True, 'art': 'dynamisch', 'quelle': 'abteilung',
            'department_ids': [(6, 0, self.vertrieb.ids)]})
        eintraege = self._gruppe(self._favoriten(self.user_a), 'Vertrieb')['eintraege']
        # Nur VoIP-Kollegen mit Nebenstelle derselben Anlage, nicht man selbst
        self.assertEqual([(e['id'], e['art'], e['kollege_user_id'], e['ziel'], e['gueltig']) for e in eintraege],
                         [(False, 'kollege', self.user_b.id, '101', True)])

    def test_abteilung_ohne_abteilungen_leer(self):
        self.Gruppe.with_user(self.user_manager).create({
            'name': 'Leer', 'global_': True, 'art': 'dynamisch', 'quelle': 'abteilung'})
        self.assertEqual(self._gruppe(self._favoriten(self.user_a), 'Leer')['eintraege'], [])

    def test_quelle_entfernt_archiviert(self):
        from ..models.wb_voip_favorit_gruppe import _quelle_entfernt
        gruppe = self.Gruppe.with_user(self.user_manager).create({
            'name': 'Vertrieb', 'global_': True, 'art': 'dynamisch', 'quelle': 'abteilung',
            'department_ids': [(6, 0, self.vertrieb.ids)]})
        _quelle_entfernt(gruppe.sudo())
        self.assertEqual((gruppe.quelle, gruppe.active), (False, False))
