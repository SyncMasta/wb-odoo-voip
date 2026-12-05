from odoo.addons.wb_voip_skript.tests.common import SkriptCase


class KampagneCase(SkriptCase):
    """Base class for call list tests: two agents, two sellers, a manager and a lead helper."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env['res.users'].with_context(no_reset_password=True, lang='en_US')
        basis = cls.env.ref('base.group_user')
        agent = cls.env.ref('wb_voip_kampagne.group_agent')

        def benutzer(login, gruppen):
            return Users.create({
                'name': f'Kampagne {login}', 'login': f'wb_voip_kampagne_{login}', 'lang': 'en_US',
                'email': f'wb_voip_kampagne_{login}@example.com',
                'group_ids': [(6, 0, [g.id for g in gruppen])],
            })

        cls.agent1 = benutzer('agent1', [basis, agent])
        cls.agent2 = benutzer('agent2', [basis, agent])
        # Verkäufer: bekommen Leads zugeordnet, sind aber keine Agenten
        verkauf = cls.env.ref('sales_team.group_sale_salesman')
        cls.vk1 = benutzer('vk1', [basis, verkauf])
        cls.vk2 = benutzer('vk2', [basis, verkauf])
        cls.manager = benutzer('manager', [basis, cls.env.ref('wb_voip_kampagne.group_manager')])

    def _lead(self, nummer, einwilligung='ausdruecklich', **vals):
        """Create an opportunity with the given phone number and consent."""
        werte = {'name': f'Kampagne Lead {nummer}', 'type': 'opportunity', 'phone': nummer,
                 'wb_voip_einwilligung': einwilligung}
        werte.update(vals)
        return self.env['crm.lead'].create(werte)
