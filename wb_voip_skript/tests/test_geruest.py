from .common import SkriptCase


class TestGeruest(SkriptCase):

    def test_gruppe_impliziert_voip_benutzer(self):
        self.assertIn(self.env.ref('wb_voip.group_wb_voip_user'),
                      self.env.ref('wb_voip_skript.group_editor').implied_ids)

    def test_editor_und_vorgang(self):
        self.assertTrue(self.editor.has_group('wb_voip.group_wb_voip_user'))
        self.assertEqual(self.lead.partner_id, self.kontakt)

    def test_produktcode(self):
        from odoo.addons.wb_voip_skript.models import PRODUKT_CODE
        self.assertEqual(PRODUKT_CODE, 'VOIPSKRIPT')
