import psycopg2

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.wb_voip.tools import lizenz

from .common import TranskriptCase


# nach allen Modulen: installierte Anlagen-Erweiterungen (Pflichtfelder) sind dann geladen
@tagged('wb_voip_transkript', 'post_install', '-at_install')
class TestModelle(TranskriptCase):

    def test_vtrs_paket(self):
        self.assertEqual(lizenz.PAKETE['VTRS'], 'WB VoIP Transcripts')
        self.assertEqual(lizenz.MODULE['VTRS'], 'wb_voip_transkript')
        from odoo.addons.wb_voip_transkript.models import PRODUKT_CODE
        self.assertEqual(PRODUKT_CODE, 'VTRS')

    def test_gruppen(self):
        benutzer = self.env.ref('wb_voip_transkript.group_wb_voip_transkript_user')
        manager = self.env.ref('wb_voip_transkript.group_wb_voip_transkript_manager')
        self.assertIn(self.env.ref('wb_voip.group_wb_voip_user'), benutzer.implied_ids)
        self.assertIn(benutzer, manager.implied_ids)
        self.assertTrue(self.user_tm.has_group('wb_voip_transkript.group_wb_voip_transkript_user'))

    def test_zustaende(self):
        zustaende = [z for z, _ in self.env['wb.voip.transkript.auftrag']._fields['zustand'].selection]
        self.assertEqual(zustaende, [
            'einwilligung', 'aufnahme', 'hochgeladen', 'gesendet', 'transkribiert',
            'zusammengefasst', 'angewendet', 'abgebrochen', 'widerrufen', 'fehler'])
        auftrag = self.env['wb.voip.transkript.auftrag'].sudo().create({
            'user_id': self.user_t.id, 'art': 'gespraech'})
        self.assertEqual(auftrag.zustand, 'einwilligung')
        self.assertEqual(auftrag.quelle, 'browser')

    def test_extern_id_eindeutig(self):
        anbieter = self.env['wb.voip.transkript.anbieter'].create({
            'name': 'Test', 'art': 'transkription'})
        Auftrag = self.env['wb.voip.transkript.auftrag'].sudo()
        werte = {'user_id': self.user_t.id, 'art': 'gespraech',
                 'anbieter_id': anbieter.id, 'extern_id': 'X-1'}
        Auftrag.create(werte)
        # ohne extern_id beliebig viele
        Auftrag.create(dict(werte, extern_id=False))
        Auftrag.create(dict(werte, extern_id=False))
        with mute_logger('odoo.sql_db'), self.assertRaises(psycopg2.IntegrityError), \
                self.env.cr.savepoint():
            Auftrag.create(werte)
            self.env.flush_all()

    def test_einwilligung_schreibgeschuetzt(self):
        kontakt = self.env['res.partner'].create({'name': 'Einwilligung Kontakt'})
        nachweis = self.env['wb.voip.transkript.einwilligung'].sudo().create({
            'anruf_id': self._anruf(self.user_t, partner=kontakt).id,
            'partner_id': kontakt.id, 'user_id': self.user_t.id,
            'art': 'muendlich_je_anruf', 'ansage_fassung': '1'})
        for benutzer in (self.user_t, self.user_tm):
            with self.assertRaises(AccessError):
                nachweis.with_user(benutzer).write({'art': 'schriftlich_dauerhaft'})
            with self.assertRaises(AccessError):
                nachweis.with_user(benutzer).write({'widerrufen_am': '2026-12-05 10:00:00'})
        # auch der Server ändert nach Anlage nur Widerruf und Löschfrist
        with self.assertRaises(AccessError):
            nachweis.write({'art': 'schriftlich_dauerhaft'})
        with self.assertRaises(AccessError):
            nachweis.write({'partner_id': False})
        nachweis.sudo().write({'widerrufen_am': '2026-12-05 10:00:00', 'loeschen_ab': '2029-12-05'})
        self.assertTrue(nachweis.widerrufen_am)
        self.assertEqual(nachweis.art, 'muendlich_je_anruf')

    def test_anbieter_ein_standard(self):
        Anbieter = self.env['wb.voip.transkript.anbieter']
        Anbieter.create({'name': 'A', 'art': 'transkription', 'standard': True})
        # andere Art oder andere Firma: eigener Standard erlaubt
        Anbieter.create({'name': 'B', 'art': 'zusammenfassung', 'standard': True})
        firma_b = self.env['res.company'].create({'name': 'Standard Firma B'})
        Anbieter.create({'name': 'C', 'art': 'transkription', 'standard': True, 'company_id': firma_b.id})
        with self.assertRaises(ValidationError):
            Anbieter.create({'name': 'D', 'art': 'transkription', 'standard': True})
        d = Anbieter.create({'name': 'D', 'art': 'transkription'})
        with self.assertRaises(ValidationError):
            d.write({'standard': True})
