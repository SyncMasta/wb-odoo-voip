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
