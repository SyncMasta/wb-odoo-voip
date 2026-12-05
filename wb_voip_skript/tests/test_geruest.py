import importlib.util

from odoo.tools import file_path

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

    def _deutsch_setzen(self, gruppe, name):
        """Set only the German name in the database, like an older version left it."""
        gruppe.flush_recordset(['name'])
        self.env.cr.execute(
            "UPDATE res_groups SET name = jsonb_set(name, '{de_DE}', to_jsonb(%s::text)) WHERE id = %s",
            [name, gruppe.id])
        gruppe.invalidate_recordset(['name'])

    def test_migration_deutsche_gruppennamen(self):
        """Update: the old shipped German names become the short ones, custom names stay."""
        self.env['res.lang']._activate_lang('de_DE')
        pfad = file_path('wb_voip_skript/migrations/19.0.1.2.1/post-migration.py')
        spec = importlib.util.spec_from_file_location('wb_voip_skript_migration_gruppen', pfad)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        gruppen = [(self.env.ref(xmlid), alt, neu) for xmlid, alt, neu in migration.NAMEN]
        englisch = {gruppe.id: gruppe.with_context(lang='en_US').name for gruppe, _alt, _neu in gruppen}
        for gruppe, alt, _neu in gruppen:
            self._deutsch_setzen(gruppe, alt)
        eigene = gruppen[0][0]
        self._deutsch_setzen(eigene, 'Eigener Name')
        migration.migrate(self.env.cr, '19.0.1.2.0')
        self.assertEqual(eigene.with_context(lang='de_DE').name, 'Eigener Name')
        for gruppe, _alt, neu in gruppen[1:]:
            self.assertEqual(gruppe.with_context(lang='de_DE').name, neu)
        self._deutsch_setzen(eigene, gruppen[0][1])
        migration.migrate(self.env.cr, '19.0.1.2.0')
        self.assertEqual(eigene.with_context(lang='de_DE').name, gruppen[0][2])
        # der englische Quellname bleibt unberührt
        for gruppe, _alt, _neu in gruppen:
            self.assertEqual(gruppe.with_context(lang='en_US').name, englisch[gruppe.id])
