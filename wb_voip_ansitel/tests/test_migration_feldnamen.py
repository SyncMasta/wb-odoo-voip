import importlib.util
import logging

from odoo.tests import TransactionCase, tagged
from odoo.tools import file_path


def _migration():
    """Load the pre-migration of 19.0.4.0.0 (the folder name is no valid module name)."""
    pfad = file_path('wb_voip_ansitel/migrations/19.0.4.0.0/pre-migration.py')
    spec = importlib.util.spec_from_file_location('wb_voip_ansitel_migration_19_0_4_0_0', pfad)
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


ALTE_NAMEN = (
    ('res.users', 'wb_voip_ansitel_nebenstelle'), ('res.users', 'wb_voip_ansitel_tastenleiste'),
    ('wb.voip.anlage', 'ansitel_aktiv'), ('wb.voip.anlage', 'ansitel_cdr_stand'), ('wb.voip.anlage', 'ansitel_cdr_ab'),
    ('wb.voip.anlage', 'ansitel_geraet_ids'), ('wb.voip.anlage', 'ansitel_interne_ziele'),
    ('wb.voip.anruf', 'wb_voip_cdr_linkedid'),
)


@tagged('wb_voip_ansitel', 'post_install', '-at_install')
class TestMigrationFeldnamen(TransactionCase):
    """Migration 19.0.4.0.0: saved references move to the new names, foreign names and code stay."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.migration = _migration()

    def _migrieren(self):
        self.env.flush_all()
        self.migration.migrate(self.env.cr, '19.0.3.0.0')
        self.env.invalidate_all()

    def test_alte_felder_gibt_es_nicht_mehr(self):
        for modell, feld in ALTE_NAMEN:
            with self.subTest(modell=modell, feld=feld):
                self.assertNotIn(feld, self.env[modell]._fields)
                self.env.cr.execute(
                    "SELECT 1 FROM ir_model_fields WHERE model = %s AND name = %s", [modell, feld])
                self.assertFalse(self.env.cr.fetchone())

    def test_filter(self):
        Filter = self.env['ir.filters']
        anlage = Filter.create({
            'name': 'wb_voip_ansitel Test Anlage', 'model_id': 'wb.voip.anlage', 'user_ids': False,
            'domain': "[('ansitel_aktiv', '=', True), ('x_ansitel_aktiv_neu', '=', 1), "
                      "('geraet_ids.ansitel_aktiv', '=', 1)]",
            'context': "{'group_by': ['ansitel_cdr_stand:month']}",
            'sort': '["ansitel_interne_ziele desc"]'})
        benutzer = Filter.create({
            'name': 'wb_voip_ansitel Test Benutzer', 'model_id': 'res.users', 'user_ids': False,
            'domain': "[('wb_voip_anlage_id.ansitel_aktiv', '=', True), ('wb_voip_ansitel_nebenstelle', '!=', False)]",
            'context': "{'group_by': ['wb_voip_ansitel_tastenleiste']}", 'sort': '["wb_voip_ansitel_nebenstelle asc"]'})
        anruf = Filter.create({
            'name': 'wb_voip_ansitel Test Anruf', 'model_id': 'wb.voip.anruf', 'user_ids': False,
            'domain': "[('wb_voip_cdr_linkedid', '!=', False), ('user_id.wb_voip_ansitel_nebenstelle', '=', '100')]",
            'context': "{'group_by': ['wb_voip_cdr_linkedid']}", 'sort': '["wb_voip_cdr_linkedid"]'})
        self._migrieren()
        # Name nur im richtigen Modell und nur ganz: das fremde Feld bleibt
        self.assertEqual(
            anlage.domain, "[('adapter_aktiv', '=', True), ('x_ansitel_aktiv_neu', '=', 1), "
                           "('geraet_ids.ansitel_aktiv', '=', 1)]")
        self.assertEqual(anlage.context, "{'group_by': ['abgleich_stand:month']}")
        self.assertEqual(anlage.sort, '["interne_ziele desc"]')
        self.assertEqual(
            benutzer.domain, "[('wb_voip_anlage_id.adapter_aktiv', '=', True), ('wb_voip_nebenstelle', '!=', False)]")
        self.assertEqual(benutzer.context, "{'group_by': ['wb_voip_tastenleiste']}")
        self.assertEqual(benutzer.sort, '["wb_voip_nebenstelle asc"]')
        self.assertEqual(
            anruf.domain, "[('wb_voip_abgleich_gruppe', '!=', False), ('user_id.wb_voip_nebenstelle', '=', '100')]")
        self.assertEqual(anruf.context, "{'group_by': ['wb_voip_abgleich_gruppe']}")
        self.assertEqual(anruf.sort, '["wb_voip_abgleich_gruppe"]')

    def test_filter_fremdes_modell_bleibt(self):
        """A field of the same name on another model is not ours."""
        fremd = self.env['ir.filters'].create({
            'name': 'wb_voip_ansitel Test fremd', 'model_id': 'res.partner', 'user_ids': False,
            'domain': "[('ansitel_aktiv', '=', True)]", 'context': '{}', 'sort': '[]'})
        self._migrieren()
        self.assertEqual(fremd.domain, "[('ansitel_aktiv', '=', True)]")

    def test_export_mit_pfad(self):
        export = self.env['ir.exports'].create({'name': 'wb_voip_ansitel Test', 'resource': 'res.users'})
        namen = ['wb_voip_ansitel_nebenstelle', 'wb_voip_anlage_id/ansitel_aktiv',
                 'wb_voip_anlage_id/ansitel_geraet_ids/peer_name', 'wb_voip_anlage_id/name',
                 'wb_voip_anlage_id/x_ansitel_aktiv_neu', 'login']
        zeilen = self.env['ir.exports.line'].create([{'export_id': export.id, 'name': name} for name in namen])
        anruf = self.env['ir.exports'].create({'name': 'wb_voip_ansitel Test Anruf', 'resource': 'wb.voip.anruf'})
        anruf_zeile = self.env['ir.exports.line'].create([
            {'export_id': anruf.id, 'name': 'wb_voip_cdr_linkedid'},
            {'export_id': anruf.id, 'name': 'user_id/wb_voip_ansitel_tastenleiste'}])
        self._migrieren()
        self.assertEqual(zeilen.mapped('name'), [
            'wb_voip_nebenstelle', 'wb_voip_anlage_id/adapter_aktiv', 'wb_voip_anlage_id/geraet_ids/peer_name',
            'wb_voip_anlage_id/name', 'wb_voip_anlage_id/x_ansitel_aktiv_neu', 'login'])
        self.assertEqual(anruf_zeile.mapped('name'), ['wb_voip_abgleich_gruppe', 'user_id/wb_voip_tastenleiste'])

    def test_fensteraktion(self):
        aktion = self.env['ir.actions.act_window'].create({
            'name': 'wb_voip_ansitel Test', 'res_model': 'wb.voip.anlage',
            'domain': "[('ansitel_aktiv', '=', True)]",
            'context': "{'search_default_group_ansitel_cdr_ab': 1, 'group_by': 'ansitel_cdr_ab'}"})
        fremd = self.env['ir.actions.act_window'].create({
            'name': 'wb_voip_ansitel Test fremd', 'res_model': 'res.partner', 'domain': "[('ansitel_aktiv', '=', 1)]"})
        self._migrieren()
        self.assertEqual(aktion.domain, "[('adapter_aktiv', '=', True)]")
        self.assertEqual(
            aktion.context, "{'search_default_group_ansitel_cdr_ab': 1, 'group_by': 'abgleich_ab'}")
        self.assertEqual(fremd.domain, "[('ansitel_aktiv', '=', 1)]")

    def test_datensatzregel(self):
        regel = self.env['ir.rule'].create({
            'name': 'wb_voip_ansitel Test', 'model_id': self.env['ir.model']._get('wb.voip.anlage').id,
            'domain_force': "[('adapter_aktiv', '=', True)]"})
        # Odoo prüft die Domain beim Anlegen; der alte Stand wird deshalb direkt gesetzt
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE ir_rule SET domain_force = %s WHERE id = %s", ["[('ansitel_aktiv', '=', True)]", regel.id])
        self._migrieren()
        self.assertEqual(regel.domain_force, "[('adapter_aktiv', '=', True)]")

    def test_serveraktion_nur_gemeldet(self):
        code = "records.write({'ansitel_aktiv': True})"
        aktion = self.env['ir.actions.server'].create({
            'name': 'wb_voip_ansitel Test', 'model_id': self.env['ir.model']._get('wb.voip.anlage').id,
            'state': 'code', 'code': code})
        sauber = self.env['ir.actions.server'].create({
            'name': 'wb_voip_ansitel Test sauber', 'model_id': self.env['ir.model']._get('wb.voip.anlage').id,
            'state': 'code', 'code': "records.write({'x_ansitel_aktiv_neu': True})"})
        with self.assertLogs(self.migration._logger.name, level=logging.WARNING) as protokoll:
            self._migrieren()
        self.assertEqual(aktion.code, code)
        self.assertEqual(sauber.code, "records.write({'x_ansitel_aktiv_neu': True})")
        meldung = '\n'.join(protokoll.output)
        self.assertIn(str(aktion.id), meldung)
        self.assertNotIn(str(sauber.id) + ']', meldung)

    def test_regel_mit_user_wurzel(self):
        regel = self.env['ir.rule'].create({
            'name': 'wb_voip_ansitel Test user', 'model_id': self.env['ir.model']._get('wb.voip.anlage').id,
            'domain_force': "[('id', '=', user.wb_voip_nebenstelle)]"})
        self.env.flush_all()
        alt = "[('id', '=', user.wb_voip_ansitel_nebenstelle), ('id', '!=', user.x_wb_voip_ansitel_nebenstelle)]"
        self.env.cr.execute("UPDATE ir_rule SET domain_force = %s WHERE id = %s", [alt, regel.id])
        self._migrieren()
        self.assertEqual(
            regel.domain_force,
            "[('id', '=', user.wb_voip_nebenstelle), ('id', '!=', user.x_wb_voip_ansitel_nebenstelle)]")

    def test_default_schluessel(self):
        aktion = self.env['ir.actions.act_window'].create({
            'name': 'wb_voip_ansitel Test default', 'res_model': 'wb.voip.anlage',
            'context': "{'default_ansitel_aktiv': True, 'default_x_ansitel_aktiv': 1, 'search_default_ansitel_aktiv': 1}"})
        fremd = self.env['ir.actions.act_window'].create({
            'name': 'wb_voip_ansitel Test default fremd', 'res_model': 'res.partner',
            'context': "{'default_ansitel_aktiv': True}"})
        self._migrieren()
        self.assertEqual(
            aktion.context,
            "{'default_adapter_aktiv': True, 'default_x_ansitel_aktiv': 1, 'search_default_ansitel_aktiv': 1}")
        self.assertEqual(fremd.context, "{'default_ansitel_aktiv': True}")

    def test_kundenansicht(self):
        eltern = self.env.ref('base.view_users_form')
        arch = """<data><xpath expr="//field[@name='login']" position="after">
            <field name="wb_voip_nebenstelle" invisible="wb_voip_tastenleiste == 'rand'"/>
            <label for="wb_voip_nebenstelle"/>
        </xpath></data>"""
        ansicht = self.env['ir.ui.view'].create({
            'name': 'wb_voip_ansitel Test Ansicht', 'model': 'res.users', 'inherit_id': eltern.id, 'arch': arch})
        # ohne Modell: das Modell kommt vom Elternteil
        ohne_modell = self.env['ir.ui.view'].create({
            'name': 'wb_voip_ansitel Test Ansicht 2', 'model': 'res.users', 'inherit_id': eltern.id,
            'arch': "<data><xpath expr=\"//field[@name='login']\" position=\"after\">"
                    "<field name=\"wb_voip_tastenleiste\"/></xpath></data>"})
        self.env.flush_all()
        for datensatz, text in ((ansicht, arch), (ohne_modell, ohne_modell.arch_db)):
            alt = text.replace('wb_voip_nebenstelle', 'wb_voip_ansitel_nebenstelle').replace(
                'wb_voip_tastenleiste', 'wb_voip_ansitel_tastenleiste').replace(
                "'rand'", "'rand' or x_ansitel_aktiv_neu")
            self.env.cr.execute(
                "UPDATE ir_ui_view SET arch_db = jsonb_build_object('en_US', %s::text) WHERE id = %s",
                [alt, datensatz.id])
        self.env.cr.execute("UPDATE ir_ui_view SET model = NULL WHERE id = %s", [ohne_modell.id])
        self._migrieren()
        self.env.cr.execute("SELECT arch_db->>'en_US' FROM ir_ui_view WHERE id = %s", [ansicht.id])
        neu = self.env.cr.fetchone()[0]
        self.assertIn('<field name="wb_voip_nebenstelle"', neu)
        self.assertIn('<label for="wb_voip_nebenstelle"', neu)
        self.assertIn("invisible=\"wb_voip_tastenleiste == 'rand' or x_ansitel_aktiv_neu\"", neu)
        self.assertNotIn('wb_voip_ansitel_', neu)
        self.env.cr.execute("SELECT arch_db->>'en_US' FROM ir_ui_view WHERE id = %s", [ohne_modell.id])
        self.assertIn('name="wb_voip_tastenleiste"', self.env.cr.fetchone()[0])

    def test_ansicht_fremdes_modell_nur_genannt(self):
        ansicht = self.env['ir.ui.view'].create({
            'name': 'wb_voip_ansitel Test Partner', 'model': 'res.partner', 'type': 'form',
            'arch': '<form><field name="name"/></form>'})
        self.env.flush_all()
        alt = '<form><field name="name" invisible="ansitel_aktiv"/></form>'
        self.env.cr.execute(
            "UPDATE ir_ui_view SET arch_db = jsonb_build_object('en_US', %s::text) WHERE id = %s", [alt, ansicht.id])
        with self.assertLogs(self.migration._logger.name, level=logging.WARNING) as protokoll:
            self._migrieren()
        self.env.cr.execute("SELECT arch_db->>'en_US' FROM ir_ui_view WHERE id = %s", [ansicht.id])
        self.assertEqual(self.env.cr.fetchone()[0], alt)
        self.assertIn(str(ansicht.id), '\n'.join(protokoll.output))

    def test_zweimal_gleich(self):
        """Running the migration twice changes nothing more."""
        filter_ = self.env['ir.filters'].create({
            'name': 'wb_voip_ansitel Test', 'model_id': 'wb.voip.anlage', 'user_ids': False,
            'domain': "[('ansitel_aktiv', '=', True)]", 'context': '{}', 'sort': '[]'})
        self._migrieren()
        self._migrieren()
        self.assertEqual(filter_.domain, "[('adapter_aktiv', '=', True)]")
