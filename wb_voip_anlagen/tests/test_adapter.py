from unittest.mock import patch

from psycopg2.extras import Json

from odoo.addons.base.models.ir_model import MODULE_UNINSTALL_FLAG
from odoo.tests import TransactionCase, tagged

from .common import TEST_MODELL, TEST_TYP, AdapterCase, WbVoipAdapterTest

# Methode -> Argumente (nach ``anlage``), mit denen die Basis aufgerufen wird
VERTRAG = {
    '_faehigkeiten': (),
    '_verbindung_testen': (),
    '_nebenstelle_kennung': ('100',),
    '_interne_nummer': ('k',),
    '_ist_intern': ('100',),
    '_weiterleitung_lesen': ('k',),
    '_weiterleitung_setzen': ('k', None),
    '_anrufschutz_lesen': ('k',),
    '_anrufschutz_setzen': ('k', True),
    '_ab_lesen': (None,),
    '_ab_setzen': (None, True, 'dauer', 20),
    '_geraete': (),
    '_anrufgruppen': (None, None),
}


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestAdapter(AdapterCase):
    """Adapter contract, selection of the adapter per PBX."""

    def test_ohne_adapter(self):
        self.assertFalse(self.anlage.adapter_typ)
        self.assertIsNone(self.anlage._wb_voip_adapter())

    def test_unbekannter_typ_ohne_modell(self):
        """A type without a model in the mapping gives no adapter (no error)."""
        self.anlage.adapter_typ = TEST_TYP
        with patch.object(type(self.anlage), '_wb_voip_adapter_modell', lambda self: {}):
            self.assertIsNone(self.anlage._wb_voip_adapter())

    def test_test_adapter(self):
        self.anlage.adapter_typ = TEST_TYP
        adapter = self.anlage._wb_voip_adapter()
        self.assertEqual(adapter._name, TEST_MODELL)
        with patch.object(WbVoipAdapterTest, 'FAEHIGKEITEN', frozenset({'weiterleitung', 'anrufliste'})):
            self.assertEqual(adapter._faehigkeiten(self.anlage), {'weiterleitung', 'anrufliste'})

    def test_selection_ondelete(self):
        """Removing the selection row (as on module uninstall) empties ``adapter_typ``."""
        feld = self.env['wb.voip.anlage']._fields['adapter_typ']
        # jeder Adapter (auch installierte wie wb_voip_ansitel) gibt beim Entfernen die Anlage frei
        self.assertEqual(feld.ondelete.get(TEST_TYP), 'set null')
        self.assertEqual(set(feld.ondelete.values()), {'set null'})
        feld_db = self.env['ir.model.fields']._get('wb.voip.anlage', 'adapter_typ')
        # Zeile wie beim Laden eines Moduls anlegen (Basisfelder lassen ``create`` nicht zu)
        self.env.cr.execute(
            "INSERT INTO ir_model_fields_selection (field_id, value, name, sequence) "
            "VALUES (%s, %s, %s, 1000) RETURNING id",
            [feld_db.id, TEST_TYP, Json({'en_US': 'Test'})])
        zeile = self.env['ir.model.fields.selection'].browse(self.env.cr.fetchone()[0])
        self.anlage.adapter_typ = TEST_TYP
        self.anlage.flush_recordset()
        zeile.with_context(**{MODULE_UNINSTALL_FLAG: True}).unlink()
        self.anlage.invalidate_recordset()
        self.assertFalse(self.anlage.adapter_typ)
        self.assertTrue(self.anlage.exists())

    def test_auswahl_ohne_adaptermodul_nur_kennziffern(self):
        """The base module offers only its built-in adapter "feature codes"; adapter modules add the rest."""
        Anlage = self.env['wb.voip.anlage']
        herkunft = Anlage._fields['adapter_typ']._selection_modules(Anlage)
        # Werte mit Schnittstelle kommen nur aus Adaptermodulen (z. B. wb_voip_ansitel)
        self.assertEqual([wert for wert, module in herkunft.items()
                          if wert != TEST_TYP and 'wb_voip_anlagen' in module], ['kennziffern'])
        self.assertEqual(Anlage._wb_voip_adapter_modell().get('kennziffern'), 'wb.voip.adapter.kennziffern')

    def test_vertrag_methoden(self):
        basis = self.env['wb.voip.adapter']
        for name, args in VERTRAG.items():
            with self.subTest(methode=name), self.assertRaises(NotImplementedError):
                getattr(basis, name)(self.anlage, *args)
        with self.assertRaises(NotImplementedError):
            basis._ab_zugang(self.env.user)

    def test_test_adapter_nur_faehigkeiten(self):
        """The test adapter implements only ``_faehigkeiten``; the rest stays the contract."""
        self.anlage.adapter_typ = TEST_TYP
        with self.assertRaises(NotImplementedError):
            self.anlage._wb_voip_adapter()._weiterleitung_lesen(self.anlage, 'k')


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestKeinTestAdapterImBetrieb(TransactionCase):
    """Guard: the test adapter never stays in the registry after ``AdapterCase`` classes ran."""

    def test_adapter_nicht_registriert(self):
        self.assertNotIn(TEST_MODELL, self.registry.models)
        self.assertNotIn(TEST_MODELL, self.env)

    def test_auswahl_ohne_testwert(self):
        werte = dict(self.env['wb.voip.anlage']._fields['adapter_typ']._description_selection(self.env))
        self.assertNotIn(TEST_TYP, werte)
