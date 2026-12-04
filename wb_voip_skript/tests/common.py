from odoo.addons.wb_voip.tests.common import WbVoipCase


class SkriptCase(WbVoipCase):
    """Base class for WB VoIP call script tests: an editor and an opportunity with a contact."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.editor = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Skript Editor', 'login': 'wb_voip_skript_editor',
            'email': 'wb_voip_skript_editor@example.com',
            'group_ids': [(6, 0, [cls.env.ref('base.group_user').id,
                                  cls.env.ref('wb_voip_skript.group_editor').id])],
        })
        cls.kontakt = cls.env['res.partner'].create({
            'name': 'Skript Kontakt', 'phone': '+49 170 1234567'})
        cls.lead = cls.env['crm.lead'].create({
            'name': 'Skript Vorgang', 'type': 'opportunity', 'partner_id': cls.kontakt.id})

    def setUp(self):
        super().setUp()
        self._lizenz_gueltig()
