from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged

from .common import TranskriptCase


# nach allen Modulen: installierte Anlagen-Erweiterungen (Pflichtfelder) sind dann geladen
@tagged('wb_voip_transkript', 'post_install', '-at_install')
class TestRechte(TranskriptCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user_t2 = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Transkript Benutzer 2', 'login': 'wb_voip_transkript_t2',
            'email': 'wb_voip_transkript_t2@example.com',
            'group_ids': [(6, 0, [cls.env.ref('base.group_user').id,
                                  cls.env.ref('wb_voip_transkript.group_wb_voip_transkript_user').id])],
        })
        cls.firma_b = cls.env['res.company'].create({'name': 'Transkript Firma B'})

    def _auftrag(self, user, **werte):
        """Create a job of ``user`` (server fields, hence sudo)."""
        return self.env['wb.voip.transkript.auftrag'].sudo().create(dict({
            'user_id': user.id, 'art': 'gespraech', 'company_id': user.company_id.id}, **werte))

    def test_auftrag_nur_server(self):
        auftrag = self._auftrag(self.user_t)
        als_t = auftrag.with_user(self.user_t)
        for werte in ({'zustand': 'angewendet'}, {'user_id': self.user_t2.id},
                      {'extern_id': 'X'}, {'fehler_text': 'x'}):
            with self.assertRaises(AccessError):
                als_t.write(werte)
        als_t.write({'zusammenfassung': '<p>Kurz</p>'})
        self.assertIn('Kurz', auftrag.zusammenfassung)
        # Anlegen nur über Servermethoden
        with self.assertRaises(AccessError):
            self.env['wb.voip.transkript.auftrag'].with_user(self.user_t).create({
                'user_id': self.user_t.id, 'art': 'gespraech'})
        # auch ein Manager setzt keine Serverfelder
        with self.assertRaises(AccessError):
            auftrag.with_user(self.user_tm).write({'zustand': 'angewendet'})

    def test_auftrag_sichtbarkeit(self):
        eigen = self._auftrag(self.user_t)
        fremd = self._auftrag(self.user_t2)
        andere_firma = self._auftrag(self.user_t, company_id=self.firma_b.id)
        alle = eigen | fremd | andere_firma
        Auftrag = self.env['wb.voip.transkript.auftrag']
        self.assertEqual(Auftrag.with_user(self.user_t).search([('id', 'in', alle.ids)]), eigen)
        self.assertEqual(Auftrag.with_user(self.user_tm).search([('id', 'in', alle.ids)]), eigen | fremd)
        with self.assertRaises(AccessError):
            fremd.with_user(self.user_t).read(['zustand'])

    def test_nachweis_nur_manager(self):
        nachweis = self.env['wb.voip.transkript.einwilligung'].sudo().create({
            'user_id': self.user_t.id, 'art': 'muendlich_je_anruf'})
        with self.assertRaises(AccessError):
            nachweis.with_user(self.user_t).read(['art'])
        with self.assertRaises(AccessError):
            self.env['wb.voip.transkript.einwilligung'].with_user(self.user_t).search([])
        self.assertEqual(nachweis.with_user(self.user_tm).art, 'muendlich_je_anruf')
        with self.assertRaises(AccessError):
            self.env['wb.voip.transkript.einwilligung'].with_user(self.user_tm).create({
                'user_id': self.user_tm.id, 'art': 'muendlich_je_anruf'})
        with self.assertRaises(AccessError):
            nachweis.with_user(self.user_tm).unlink()

    def test_anbieter_nur_manager(self):
        anbieter = self.env['wb.voip.transkript.anbieter'].create({
            'name': 'Test', 'art': 'transkription'})
        with self.assertRaises(AccessError):
            anbieter.with_user(self.user_t).write({'name': 'Anders'})
        with self.assertRaises(AccessError):
            anbieter.with_user(self.user_t).read(['name'])
        anbieter.with_user(self.user_tm).write({'name': 'Anders'})
        self.assertEqual(anbieter.name, 'Anders')
        self.assertEqual(anbieter.sprache, 'de')

    def test_freigabe_nur_manager(self):
        with self.assertRaises(AccessError):
            self.user_t.with_user(self.user_t).write({'wb_voip_transkript_freigabe': False})
        with self.assertRaises(AccessError):
            self.user_t2.with_user(self.user_t2).write({'wb_voip_transkript_freigabe': True})
        with self.assertRaises(ValidationError):
            self.user_t2.write({'wb_voip_transkript_freigabe': True})
        self.user_t2.write({'wb_voip_transkript_einweisung_am': '2026-12-01',
                            'wb_voip_transkript_freigabe': True})
        self.assertTrue(self.user_t2.wb_voip_transkript_freigabe)

    def test_kontakt_einwilligung_nur_manager(self):
        kontakt = self.env['res.partner'].create({'name': 'Status Kontakt'})
        self.assertEqual(kontakt.wb_voip_aufnahme_einwilligung, 'nachfragen')
        partner_gruppe = self.env.ref('base.group_partner_manager')
        (self.user_t | self.user_tm).write({'group_ids': [(4, partner_gruppe.id)]})
        # Benutzer sehen den Status, ändern ihn aber nicht
        self.assertEqual(kontakt.with_user(self.user_t).wb_voip_aufnahme_einwilligung, 'nachfragen')
        kontakt.with_user(self.user_t).write({'comment': 'ok'})
        with self.assertRaises(AccessError):
            kontakt.with_user(self.user_t).write({'wb_voip_aufnahme_einwilligung': 'schriftlich'})
        with self.assertRaises(AccessError):
            self.env['res.partner'].with_user(self.user_t).create({
                'name': 'Neu', 'wb_voip_aufnahme_einwilligung': 'schriftlich'})
        # auch nicht über einen default_-Schlüssel im Kontext (RPC)
        neu = self.env['res.partner'].with_user(self.user_t).with_context(
            default_wb_voip_aufnahme_einwilligung='schriftlich').create({'name': 'Neu'})
        self.assertEqual(neu.wb_voip_aufnahme_einwilligung, 'nachfragen')
        # Standardwerte (Anlegen, Duplizieren, Benutzer über _inherits) bleiben für alle erlaubt
        kontakt.with_user(self.user_t).copy()
        self.env['res.partner'].with_user(self.user_t).create({
            'name': 'Standard', 'wb_voip_aufnahme_einwilligung': 'nachfragen'})
        verwaltung = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Benutzerverwaltung', 'login': 'wb_voip_transkript_erp',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id,
                                  self.env.ref('base.group_erp_manager').id, partner_gruppe.id])]})
        self.env['res.users'].with_user(verwaltung).with_context(no_reset_password=True).create({
            'name': 'Neu', 'login': 'wb_voip_transkript_neu'})
        kontakt.with_user(self.user_tm).write({'wb_voip_aufnahme_einwilligung': 'abgelehnt'})
        self.assertEqual(kontakt.wb_voip_aufnahme_einwilligung, 'abgelehnt')
