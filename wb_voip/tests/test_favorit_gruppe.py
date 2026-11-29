from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged

from ..models.wb_voip_favorit import QUELLEN_KERN
from .test_favorit import FavoritCase


@tagged('wb_voip', 'post_install', '-at_install')
class TestFavoritGruppe(FavoritCase):
    """Favourite groups: own and global, visibility, dynamic members with the reader's rights."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env['res.users'].with_context(no_reset_password=True)
        gruppen = [cls.env.ref('base.group_user').id, cls.env.ref('wb_voip.group_wb_voip_user').id]
        cls.firma2 = cls.env['res.company'].create({'name': 'Favoriten Zweitfirma'})
        # C: andere Firma, gleiche Anlage
        cls.user_c = Users.create({
            'name': 'Kollege Andere Firma', 'login': 'wb_voip_fg_c', 'group_ids': [(6, 0, gruppen)],
            'company_id': cls.firma2.id, 'company_ids': [(6, 0, cls.firma2.ids)],
            'wb_voip_anlage_id': cls.anlage.id, 'wb_voip_sip_benutzer': '102'})
        # D: andere Anlage, gleiche Firma
        cls.anlage2 = cls.env['wb.voip.anlage'].create({
            'name': 'Zweitanlage', 'modus': 'test', 'ws_url': 'wss://zwei.test/ws', 'sip_domain': 'zwei.test'})
        cls.user_d = Users.create({
            'name': 'Kollege Andere Anlage', 'login': 'wb_voip_fg_d', 'group_ids': [(6, 0, gruppen)],
            'wb_voip_anlage_id': cls.anlage2.id, 'wb_voip_sip_benutzer': '103'})
        cls.manager = cls.Gruppe.with_user(cls.user_manager)

    def test_globale_gruppe_nur_fuer_gruppe(self):
        sondergruppe = self.env['res.groups'].create({'name': 'Favoriten Vertrieb'})
        self.user_a.write({'group_ids': [(4, sondergruppe.id)]})
        nur_vertrieb = self.manager.create({
            'name': 'Vertrieb', 'global_': True, 'group_ids': [(6, 0, sondergruppe.ids)]})
        fuer_alle = self.manager.create({'name': 'Alle', 'global_': True})
        self.assertEqual(self.Gruppe.with_user(self.user_a).search([]), nur_vertrieb | fuer_alle)
        self.assertEqual(self.Gruppe.with_user(self.user_b).search([]), fuer_alle)
        self.assertEqual([g['name'] for g in self._favoriten(self.user_b)['gruppen']], ['Alle'])
        with self.assertRaises(AccessError):
            fuer_alle.with_user(self.user_a).write({'name': 'Umbenannt'})

    def test_eigene_gruppe_unsichtbar_fuer_andere(self):
        eigene = self.Gruppe.with_user(self.user_a).create({'name': 'Privat'})
        self.assertEqual(eigene.user_id, self.user_a)
        self.assertFalse(self.Gruppe.with_user(self.user_b).search([('id', '=', eigene.id)]))
        self.assertFalse(self.manager.search([('id', '=', eigene.id)]))
        with self.assertRaises(AccessError):
            eigene.with_user(self.user_manager).unlink()
        with self.assertRaises(AccessError):
            self.Gruppe.with_user(self.user_a).create({'name': 'Global?', 'global_': True})

    def test_eigene_gruppe_nicht_dynamisch(self):
        with self.assertRaises(ValidationError):
            self.Gruppe.with_user(self.user_a).create({
                'name': 'Dynamisch', 'art': 'dynamisch', 'quelle': 'kontakt_tags'})
        eigene = self.Gruppe.with_user(self.user_a).create({'name': 'Manuell'})
        with self.assertRaises(ValidationError):
            eigene.write({'art': 'dynamisch', 'quelle': 'kollegen'})

    def test_name_farbe_hoechstens(self):
        for werte in ({'name': 'x' * 41}, {'name': 'Farbe', 'farbe': 12},
                      {'name': 'Null', 'global_': True, 'art': 'dynamisch', 'quelle': 'kollegen', 'hoechstens': 0},
                      {'name': 'Viel', 'global_': True, 'art': 'dynamisch', 'quelle': 'kollegen',
                       'hoechstens': 201},
                      {'name': 'Ohne Quelle', 'global_': True, 'art': 'dynamisch'}):
            with self.subTest(werte=werte), self.assertRaises(ValidationError):
                self.manager.create(werte)
        self.manager.create({'name': 'x' * 40})

    def test_dynamisch_kollegen(self):
        self.manager.create({'name': 'Team', 'global_': True, 'art': 'dynamisch', 'quelle': 'kollegen'})
        gruppe = self._gruppe(self._favoriten(self.user_a), 'Team')
        self.assertTrue(gruppe['dynamisch'])
        self.assertEqual([(e['id'], e['art'], e['name'], e['ziel'], e['kollege_user_id'], e['gueltig'])
                          for e in gruppe['eintraege']],
                         [(False, 'kollege', 'VoIP Benutzer B', '101', self.user_b.id, True)])

    def test_dynamisch_tags_rechte(self):
        tag = self.env['res.partner.category'].create({'name': 'Favoriten Hausbank'})
        sichtbar = self.env['res.partner'].create({
            'name': 'Bank Sichtbar', 'phone': '+49 30 23125 115', 'category_id': [(6, 0, tag.ids)]})
        self.env['res.partner'].create({
            'name': 'Bank Geheim', 'phone': '+49 30 23125 116', 'category_id': [(6, 0, tag.ids)],
            'company_id': self.firma2.id})
        self.env['res.partner'].create({'name': 'Bank Ohne Nummer', 'category_id': [(6, 0, tag.ids)]})
        self.manager.create({
            'name': 'Banken', 'global_': True, 'art': 'dynamisch', 'quelle': 'kontakt_tags',
            'kategorie_ids': [(6, 0, tag.ids)], 'farbe': 4})
        eintraege = self._gruppe(self._favoriten(self.user_a), 'Banken')['eintraege']
        self.assertEqual([(e['id'], e['art'], e['name'], e['ziel'], e['partner_id'], e['farbe'], e['gueltig'])
                          for e in eintraege],
                         [(False, 'kontakt', 'Bank Sichtbar', '+49 30 23125 115', sichtbar.id, 4, True)])

    def test_dynamisch_filter_nur_manager(self):
        eigene = self.Gruppe.with_user(self.user_a).create({'name': 'Eigene'})
        with self.assertRaises(AccessError):
            eigene.write({'filter_domain': "[('name', 'ilike', 'Bank')]"})
        with self.assertRaises(AccessError):
            self.Gruppe.with_user(self.user_a).create({
                'name': 'Filter', 'art': 'dynamisch', 'quelle': 'filter', 'filter_modell': 'res.partner',
                'filter_domain': '[]'})
        for domain in ("[('name', 'ilike'", "[('gibt_es_nicht', '=', 1)]", "__import__('os')",
                       "[('name', '=', uid)]", "{'a': 1}", None):
            with self.subTest(domain=domain), self.assertRaises(ValidationError):
                self.manager.create({
                    'name': 'Filter', 'global_': True, 'art': 'dynamisch', 'quelle': 'filter',
                    'filter_modell': 'res.partner', 'filter_domain': domain})
        # Gültig: wird mit den Rechten des Lesenden ausgeführt
        self.env['res.partner'].create({'name': 'Filtertreffer Eins', 'phone': '+49 30 23125 117'})
        self.env['res.partner'].create({
            'name': 'Filtertreffer Geheim', 'phone': '+49 30 23125 118', 'company_id': self.firma2.id})
        self.manager.create({
            'name': 'Filter', 'global_': True, 'art': 'dynamisch', 'quelle': 'filter',
            'filter_modell': 'res.partner', 'filter_domain': "[('name', 'ilike', 'Filtertreffer')]"})
        self.assertEqual([e['name'] for e in self._gruppe(self._favoriten(self.user_a), 'Filter')['eintraege']],
                         ['Filtertreffer Eins'])

    def test_dynamisch_filter_benutzer(self):
        self.manager.create({
            'name': 'Benutzerfilter', 'global_': True, 'art': 'dynamisch', 'quelle': 'filter',
            'filter_modell': 'res.users', 'filter_domain': "[('login', 'like', 'wb_voip_')]"})
        eintraege = self._gruppe(self._favoriten(self.user_a), 'Benutzerfilter')['eintraege']
        # Nur VoIP-Kollegen derselben Anlage mit Nebenstelle, nicht man selbst
        self.assertEqual([e['kollege_user_id'] for e in eintraege], [self.user_b.id])

    def test_dynamisch_fehler_beim_laden(self):
        """A filter that fails for the reader yields one invalid entry, never an exception."""
        gruppe = self.manager.create({
            'name': 'Kaputt', 'global_': True, 'art': 'dynamisch', 'quelle': 'filter',
            'filter_modell': 'res.users', 'filter_domain': "[('login', '!=', False)]"})
        # Gespeicherte Domain nachträglich unbrauchbar (z. B. Feld nach Deinstallation weg)
        self.env.cr.execute("UPDATE wb_voip_favorit_gruppe SET filter_domain = %s WHERE id = %s",
                            ("[('gibt_es_nicht', '=', 1)]", gruppe.id))
        gruppe.invalidate_recordset()
        eintraege = self._gruppe(self._favoriten(self.user_a), 'Kaputt')['eintraege']
        self.assertEqual(len(eintraege), 1)
        self.assertFalse(eintraege[0]['gueltig'])
        self.assertTrue(eintraege[0]['hinweis'])

    def test_dynamisch_hoechstens(self):
        tag = self.env['res.partner.category'].create({'name': 'Favoriten Viele'})
        self.env['res.partner'].create([
            {'name': f'Viele {buchstabe}', 'phone': f'+49 30 23125 8{i:02d}', 'category_id': [(6, 0, tag.ids)]}
            for i, buchstabe in enumerate('EDCBA')])
        self.manager.create({
            'name': 'Viele', 'global_': True, 'art': 'dynamisch', 'quelle': 'kontakt_tags',
            'kategorie_ids': [(6, 0, tag.ids)], 'hoechstens': 3})
        self.assertEqual([e['name'] for e in self._gruppe(self._favoriten(self.user_a), 'Viele')['eintraege']],
                         ['Viele A', 'Viele B', 'Viele C'])

    def test_abteilung_ohne_hr(self):
        """The core offers no department source; it only comes with the bridge wb_voip_hr."""
        self.assertNotIn('abteilung', dict(QUELLEN_KERN))
        if 'wb_voip_hr' not in self.env.registry._init_modules:
            selection = dict(self.Gruppe.fields_get(['quelle'])['quelle']['selection'])
            self.assertNotIn('abteilung', selection)
            self.assertNotIn('department_ids', self.Gruppe._fields)
        self.manager.create({'name': 'Team', 'global_': True, 'art': 'dynamisch', 'quelle': 'kollegen'})
        self.assertTrue(self._favoriten(self.user_a)['gruppen'])

    def test_projekt_ohne_project(self):
        """The core offers no project source; it only comes with the bridge wb_voip_project."""
        self.assertNotIn('projekt', dict(QUELLEN_KERN))
        if 'wb_voip_project' not in self.env.registry._init_modules:
            selection = dict(self.Gruppe.fields_get(['quelle'])['quelle']['selection'])
            self.assertNotIn('projekt', selection)
            self.assertNotIn('projekt_ids', self.Gruppe._fields)
        self.assertEqual(self._favoriten(self.user_a), {'gruppen': []})

    def test_grenzen(self):
        Gruppe = self.Gruppe.with_user(self.user_a)
        Gruppe.create([{'name': f'Gruppe {i}'} for i in range(20)])
        with self.assertRaises(ValidationError):
            Gruppe.create({'name': 'Gruppe 21'})
        # Globale Gruppen zählen nicht mit
        self.manager.create({'name': 'Global 21', 'global_': True})

    def test_reihenfolge_in_der_gruppe(self):
        gruppe = self.Gruppe.with_user(self.user_a).create({'name': 'Sortiert'})
        Favorit = self.Favorit.with_user(self.user_a)
        Favorit.create([
            {'art': 'nummer', 'nummer': '+49 30 23125 119', 'name': 'Zweiter', 'sequence': 2,
             'gruppe_ids': [(6, 0, gruppe.ids)]},
            {'art': 'nummer', 'nummer': '+49 30 23125 120', 'name': 'Erster', 'sequence': 1,
             'gruppe_ids': [(6, 0, gruppe.ids)]},
        ])
        self.assertEqual([e['name'] for e in self._gruppe(self._favoriten(self.user_a), 'Sortiert')['eintraege']],
                         ['Erster', 'Zweiter'])
