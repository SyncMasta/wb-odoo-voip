from unittest.mock import patch

from odoo.tests import tagged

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
        """Removing the adapter module empties ``adapter_typ`` (``ondelete``), the PBX stays usable."""
        feld = self.env['wb.voip.anlage']._fields['adapter_typ']
        self.assertEqual(feld.ondelete, {TEST_TYP: 'set null'})
        self.assertIn(TEST_TYP, dict(feld._description_selection(self.env)))

    def test_auswahl_ohne_adaptermodul_leer(self):
        """The base module offers no value itself: only adapter modules fill the selection."""
        werte = dict(self.env['wb.voip.anlage']._fields['adapter_typ']._description_selection(self.env))
        self.assertEqual(set(werte) - {TEST_TYP}, set())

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
