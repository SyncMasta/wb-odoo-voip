from .common import SkriptCase


class TestGeruest(SkriptCase):

    def test_gruppe_impliziert_voip_benutzer(self):
        self.assertIn(self.env.ref('wb_voip.group_wb_voip_user'),
                      self.env.ref('wb_voip_skript.group_editor').implied_ids)

    def test_recht_im_benutzerformular(self):
        """The editor group is the selection "WB VoIP Scripts" in the category Productivity."""
        recht = self.env.ref('wb_voip_skript.res_groups_privilege_skript')
        self.assertEqual(recht.category_id, self.env.ref('base.module_category_productivity'))
        self.assertEqual(self.env.ref('wb_voip_skript.group_editor').privilege_id, recht)
        self.assertEqual(self.env.ref('wb_voip_skript.group_editor').full_name, 'WB VoIP Scripts / Editor')

    def test_editor_und_vorgang(self):
        self.assertTrue(self.editor.has_group('wb_voip.group_wb_voip_user'))
        self.assertEqual(self.lead.partner_id, self.kontakt)

    def test_produktcode(self):
        from odoo.addons.wb_voip_skript.models import PRODUKT_CODE
        self.assertEqual(PRODUKT_CODE, 'VSKR')
