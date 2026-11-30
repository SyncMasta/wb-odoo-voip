from odoo import fields, models
from odoo.orm import model_classes
from odoo.tests import TransactionCase

TEST_TYP = 'test'
TEST_MODELL = 'wb.voip.adapter.test'


class WbVoipAdapterTest(models.AbstractModel):
    """Test adapter: reports the capabilities set on the class, everything else stays unimplemented.

    ``_register = False`` keeps the class out of the module's model list: it never reaches a registry on
    its own, only ``AdapterCase`` adds it, and only while a test class runs.
    """

    _register = False
    _module = 'wb_voip_anlagen'
    _name = TEST_MODELL
    _inherit = ['wb.voip.adapter']
    _description = 'PBX adapter (test)'

    FAEHIGKEITEN = frozenset()

    def _faehigkeiten(self, anlage):
        return set(type(self).FAEHIGKEITEN)


class WbVoipAnlageTest(models.Model):
    """Announces the test adapter in ``adapter_typ``, as a real adapter module does."""

    _register = False
    _module = 'wb_voip_anlagen'
    _inherit = ['wb.voip.anlage']
    _name = 'wb.voip.anlage'

    adapter_typ = fields.Selection(selection_add=[(TEST_TYP, 'Test')], ondelete={TEST_TYP: 'set null'})

    def _wb_voip_adapter_modell(self):
        return {**super()._wb_voip_adapter_modell(), TEST_TYP: TEST_MODELL}


class AdapterCase(TransactionCase):
    """Registers the test adapter and the selection value for the test class, and removes both afterwards.

    The classes are not part of the module (see ``_register``), so a production database never
    contains the test adapter.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        registry = cls.registry
        anlage_cls = registry['wb.voip.anlage']
        alte_basen = anlage_cls._base_classes__
        adapter_cls = registry['wb.voip.adapter']

        def zurueck():
            # sicher auch bei halb durchgeführtem Aufbau: nur zurücknehmen, was da ist
            registry.models.pop(TEST_MODELL, None)
            adapter_cls._inherit_children.discard(TEST_MODELL)
            anlage_cls._base_classes__ = alte_basen
            anlage_cls._setup_done__ = False
            registry._setup_models__(cls.cr, ['wb.voip.anlage'])
        # zuerst anmelden: schlägt der Aufbau unten fehl, räumt Odoo trotzdem auf
        cls.addClassCleanup(zurueck)
        model_classes.add_to_registry(registry, WbVoipAdapterTest)
        model_classes.add_to_registry(registry, WbVoipAnlageTest)
        registry._setup_models__(cls.cr, [TEST_MODELL, 'wb.voip.anlage'])
        cls.anlage = cls.env['wb.voip.anlage'].create({
            'name': 'Adapter PBX', 'sip_domain': 'adapter.example.test', 'ws_url': 'wss://adapter.example.test/ws'})
