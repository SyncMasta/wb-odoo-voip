import importlib.util

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged
from odoo.tools import file_path

from ..tools import eingaben


@tagged('wb_voip', 'post_install', '-at_install')
class TestDeutsch(TransactionCase):
    """German comes from i18n/de.po at runtime (source language is English)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['res.lang']._activate_lang('de_DE')
        cls.env['ir.module.module']._load_module_terms(['wb_voip'], ['de_DE'], overwrite=True)
        cls.de = cls.env(context=dict(cls.env.context, lang='de_DE'))

    def test_feldbezeichnung(self):
        felder = self.de['wb.voip.protokoll'].fields_get(['ergebnis', 'beschreibung'])
        self.assertEqual(felder['ergebnis']['string'], 'Ergebnis')
        self.assertEqual(felder['beschreibung']['string'], 'Beschreibung')
        self.assertEqual(self.env['wb.voip.protokoll'].fields_get(['ergebnis'])['ergebnis']['string'],
                         'Result')

    def test_auswahl(self):
        ergebnis = dict(self.de['wb.voip.protokoll'].fields_get(['ergebnis'])['ergebnis']['selection'])
        self.assertEqual(ergebnis['mailbox'], 'Mailbox')
        self.assertEqual(ergebnis['nicht_erreicht'], 'Nicht erreicht')
        self.assertEqual(ergebnis['falsche_nummer'], 'Falsche Nummer')
        zustand = dict(self.de['wb.voip.anruf'].fields_get(['zustand'])['zustand']['selection'])
        self.assertEqual(zustand['verpasst'], 'Verpasst')

    def test_fehlermeldung(self):
        with self.assertRaises(UserError) as fehler:
            eingaben.limit_pruefen(self.de, 0)
        self.assertEqual(str(fehler.exception), 'Ungültige Angabe: Anzahl.')
        with self.assertRaises(UserError) as fehler:
            eingaben.limit_pruefen(self.env, 0)
        self.assertEqual(str(fehler.exception), 'Invalid value: Count.')

    def test_recht_im_benutzerformular(self):
        recht = self.env.ref('wb_voip.res_groups_privilege_wb_voip').with_context(lang='de_DE')
        self.assertEqual(recht.name, 'WB VoIP')
        self.assertEqual(self.env.ref('wb_voip.group_wb_voip_user').with_context(lang='de_DE').name,
                         'Benutzer')
        self.assertEqual(self.env.ref('wb_voip.group_wb_voip_manager').with_context(lang='de_DE').name,
                         'Administrator')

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
        pfad = file_path('wb_voip/migrations/19.0.10.2.0/post-migration.py')
        spec = importlib.util.spec_from_file_location('wb_voip_migration_gruppen', pfad)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        gruppen = [(self.env.ref(xmlid), alt, neu) for xmlid, alt, neu in migration.NAMEN]
        englisch = {gruppe.id: gruppe.with_context(lang='en_US').name for gruppe, _alt, _neu in gruppen}
        for gruppe, alt, _neu in gruppen:
            self._deutsch_setzen(gruppe, alt)
        eigene = gruppen[0][0]
        self._deutsch_setzen(eigene, 'Eigener Name')
        migration.migrate(self.env.cr, '19.0.10.1.0')
        self.assertEqual(eigene.with_context(lang='de_DE').name, 'Eigener Name')
        for gruppe, _alt, neu in gruppen[1:]:
            self.assertEqual(gruppe.with_context(lang='de_DE').name, neu)
        self._deutsch_setzen(eigene, gruppen[0][1])
        migration.migrate(self.env.cr, '19.0.10.1.0')
        self.assertEqual(eigene.with_context(lang='de_DE').name, gruppen[0][2])
        # der englische Quellname bleibt unberührt
        for gruppe, _alt, _neu in gruppen:
            self.assertEqual(gruppe.with_context(lang='en_US').name, englisch[gruppe.id])

    def test_ansicht_menue_gruppe(self):
        ansicht = self.env.ref('wb_voip.wb_voip_res_users_view_form').with_context(lang='de_DE')
        self.assertIn('string="Telefonie"', ansicht.arch_db)
        self.assertIn('string="Telephony"', ansicht.with_context(lang='en_US').arch_db)
        self.assertEqual(self.env.ref('wb_voip.wb_voip_menu_anlage').with_context(lang='de_DE').name,
                         'Telefonanlagen')
        self.assertEqual(self.env.ref('wb_voip.group_wb_voip_user').with_context(lang='de_DE').name,
                         'Benutzer')

    def test_auslieferungsdaten(self):
        typ = self.env.ref('wb_voip.wb_voip_activity_type_rueckruf')
        self.assertEqual(typ.with_context(lang='de_DE').name, 'Rückruf')
        self.assertEqual(typ.with_context(lang='en_US').name, 'Callback')
        button = self.env.ref('wb_voip.wb_voip_aktion_neuer_kontakt')
        self.assertEqual(button.with_context(lang='de_DE').name, 'Neuer Kontakt')
