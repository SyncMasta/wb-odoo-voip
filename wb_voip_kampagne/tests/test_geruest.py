import importlib.util

from odoo.tools import file_path

from .common import KampagneCase


class TestGeruest(KampagneCase):

    def test_gruppen_kette(self):
        manager = self.env.ref('wb_voip_kampagne.group_manager')
        agent = self.env.ref('wb_voip_kampagne.group_agent')
        self.assertIn(agent, manager.implied_ids)
        self.assertIn(self.env.ref('wb_voip.group_wb_voip_user'), agent.implied_ids)
        self.assertIn(self.env.ref('sales_team.group_sale_salesman'), agent.implied_ids)
        self.assertIn(self.env.ref('wb_voip_skript.group_editor'), manager.implied_ids)
        self.assertTrue(self.manager.has_group('wb_voip_kampagne.group_agent'))
        self.assertTrue(self.manager.has_group('wb_voip.group_wb_voip_user'))
        self.assertTrue(self.agent1.has_group('wb_voip.group_wb_voip_user'))
        self.assertFalse(self.agent1.has_group('wb_voip_kampagne.group_manager'))
        self.assertFalse(self.vk1.has_group('wb_voip_kampagne.group_agent'))

    def test_recht_im_benutzerformular(self):
        """Agent and manager form one selection "WB VoIP Campaigns" in the category Productivity."""
        recht = self.env.ref('wb_voip_kampagne.res_groups_privilege_kampagne')
        agent = self.env.ref('wb_voip_kampagne.group_agent')
        manager = self.env.ref('wb_voip_kampagne.group_manager')
        self.assertEqual(recht.category_id, self.env.ref('base.module_category_productivity'))
        self.assertEqual((agent | manager).privilege_id, recht)
        hierarchie = self.env['res.groups']._get_view_group_hierarchy()
        self.assertEqual(hierarchie['privileges'][recht.id]['group_ids'], [agent.id, manager.id])

    def test_produktcode(self):
        from odoo.addons.wb_voip_kampagne.models import PRODUKT_CODE
        self.assertEqual(PRODUKT_CODE, 'VKMP')

    def test_agent_auswertung_standard_aus(self):
        self.assertFalse(self.env.company.wb_voip_kampagne_agent_auswertung)

    def test_lead_helfer(self):
        lead = self._lead('+49 170 7654321')
        self.assertEqual(lead.type, 'opportunity')
        self.assertEqual(lead.phone, '+49 170 7654321')
        self.assertEqual(lead.wb_voip_einwilligung, 'ausdruecklich')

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
        pfad = file_path('wb_voip_kampagne/migrations/19.0.1.1.1/post-migration.py')
        spec = importlib.util.spec_from_file_location('wb_voip_kampagne_migration_gruppen', pfad)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        gruppen = [(self.env.ref(xmlid), alt, neu) for xmlid, alt, neu in migration.NAMEN]
        englisch = {gruppe.id: gruppe.with_context(lang='en_US').name for gruppe, _alt, _neu in gruppen}
        for gruppe, alt, _neu in gruppen:
            self._deutsch_setzen(gruppe, alt)
        eigene = gruppen[0][0]
        self._deutsch_setzen(eigene, 'Eigener Name')
        migration.migrate(self.env.cr, '19.0.1.1.0')
        self.assertEqual(eigene.with_context(lang='de_DE').name, 'Eigener Name')
        for gruppe, _alt, neu in gruppen[1:]:
            self.assertEqual(gruppe.with_context(lang='de_DE').name, neu)
        self._deutsch_setzen(eigene, gruppen[0][1])
        migration.migrate(self.env.cr, '19.0.1.1.0')
        self.assertEqual(eigene.with_context(lang='de_DE').name, gruppen[0][2])
        # der englische Quellname bleibt unberührt
        for gruppe, _alt, _neu in gruppen:
            self.assertEqual(gruppe.with_context(lang='en_US').name, englisch[gruppe.id])
