from odoo.tests import tagged

from odoo.addons.wb_voip.tests.test_favorit import FavoritCase


@tagged('wb_voip_project', 'post_install', '-at_install')
class TestProjekt(FavoritCase):
    """Dynamic favourite groups with the customers of projects (bridge wb_voip_project)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user_a.write({'group_ids': [(4, cls.env.ref('project.group_project_user').id)]})
        Partner = cls.env['res.partner']
        cls.kunde_projekt = Partner.create({'name': 'Projektkunde', 'phone': '+49 30 23125 122'})
        cls.kunde_aufgabe = Partner.create({'name': 'Aufgabenkunde', 'phone': '+49 30 23125 123'})
        cls.kunde_geheim = Partner.create({'name': 'Geheimkunde', 'phone': '+49 30 23125 124'})
        cls.projekt = cls.env['project.project'].create({
            'name': 'Favoriten Projekt', 'partner_id': cls.kunde_projekt.id,
            'privacy_visibility': 'employees'})
        Aufgabe = cls.env['project.task']
        Aufgabe.create([
            {'name': 'Aufgabe 1', 'project_id': cls.projekt.id, 'partner_id': cls.kunde_aufgabe.id},
            {'name': 'Aufgabe 2', 'project_id': cls.projekt.id, 'partner_id': cls.kunde_projekt.id},
            {'name': 'Aufgabe ohne Kunde', 'project_id': cls.projekt.id},
        ])
        cls.geheime_aufgabe = Aufgabe.create({
            'name': 'Geheime Aufgabe', 'project_id': cls.projekt.id, 'partner_id': cls.kunde_geheim.id})
        # Globale Regel: die geheime Aufgabe ist für alle (außer Superuser) unlesbar
        cls.env['ir.rule'].create({
            'name': 'Test: geheime Aufgabe', 'model_id': cls.env.ref('project.model_project_task').id,
            'domain_force': f"[('id', '!=', {cls.geheime_aufgabe.id})]"})
        # Projekt nur für Follower: weder sein Kunde noch die Kunden seiner Aufgaben zählen
        cls.kunde_verborgen = Partner.create({'name': 'Verborgener Kunde', 'phone': '+49 30 23125 125'})
        cls.verborgen = cls.env['project.project'].create({
            'name': 'Favoriten Verborgen', 'partner_id': cls.kunde_verborgen.id,
            'privacy_visibility': 'followers'})
        Aufgabe.create({'name': 'Verborgen 1', 'project_id': cls.verborgen.id,
                        'partner_id': cls.kunde_geheim.id})
        # Als Superuser angelegt: der Manager selbst darf das verborgene Projekt nicht verknüpfen
        cls.Gruppe.create({
            'name': 'Projektkunden', 'global_': True, 'art': 'dynamisch', 'quelle': 'projekt',
            'projekt_ids': [(6, 0, (cls.projekt | cls.verborgen).ids)]})

    def test_projekt_kontakte(self):
        selection = dict(self.Gruppe.fields_get(['quelle'])['quelle']['selection'])
        self.assertIn('projekt', selection)
        eintraege = self._gruppe(self._favoriten(self.user_a), 'Projektkunden')['eintraege']
        self.assertEqual([(e['id'], e['art'], e['name'], e['partner_id'], e['ziel']) for e in eintraege], [
            (False, 'kontakt', 'Aufgabenkunde', self.kunde_aufgabe.id, '+49 30 23125 123'),
            (False, 'kontakt', 'Projektkunde', self.kunde_projekt.id, '+49 30 23125 122'),
        ])

    def test_ohne_projektrecht_leer(self):
        """A user without any project access sees the group without members and without error."""
        ohne = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Ohne Projekte', 'login': 'wb_voip_prj_ohne',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id,
                                  self.env.ref('wb_voip.group_wb_voip_user').id])]})
        if self.env['project.project'].with_user(ohne).has_access('read'):
            self.skipTest("Internal users can read projects in this database")
        self.assertEqual(self._gruppe(self._favoriten(ohne), 'Projektkunden')['eintraege'], [])
