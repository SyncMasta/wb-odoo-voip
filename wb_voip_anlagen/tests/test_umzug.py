from psycopg2.extras import Json

from odoo.addons.base.models.ir_model import field_xmlid, selection_xmlid
from odoo.tests import TransactionCase, tagged
from odoo.tools import sql

from odoo.addons.wb_voip_anlagen import hooks

ALT, NEU = 'wb_voip_ansitel', 'wb_voip_anlagen'


def _name(volle_id):
    return volle_id.split('.', 1)[1]


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestUmzug(TransactionCase):
    """``pre_init_hook``/``post_init_hook``: data of wb_voip_ansitel 19.0.2.x move to wb_voip_anlagen.

    The old state is rebuilt by SQL inside the test transaction (rolled back afterwards).
    """

    def setUp(self):
        super().setUp()
        # DDL an res_users: lieber scheitern als auf einen fremden Prozess warten
        self.cr.execute("SET LOCAL lock_timeout = '20s'")
        self.addCleanup(self.registry.clear_cache)
        self.addCleanup(self.env.invalidate_all)
        self.env.flush_all()

    # --- Hilfen ---

    def _sql(self, query, params=None):
        self.cr.execute(query, params or [])
        return self.cr.fetchall() if self.cr.description else None

    def _xmlid_da(self, modul, name):
        return bool(self._sql("SELECT 1 FROM ir_model_data WHERE module = %s AND name = %s", [modul, name]))

    def _ziel_frei(self, modul, name):
        self._sql("DELETE FROM ir_model_data WHERE module = %s AND name = %s", [modul, name])

    def _zurueck(self, imd_id, name):
        """Move one XML id back to wb_voip_ansitel under its old name."""
        self._ziel_frei(ALT, name)
        self._sql("UPDATE ir_model_data SET module = %s, name = %s WHERE id = %s", [ALT, name, imd_id])

    def _alter_stand(self):
        """Rebuild the state of wb_voip_ansitel 19.0.2.x: old columns, fields, XML ids, parameter."""
        neu_nach_alt = {(modell, neu): alt for modell, alt, neu in hooks.FELDER}
        # Weiterleitungsfelder (wb_voip_ansitel 19.0.3) gab es damals nicht: Platz für die alten Namen
        for modell, alt, neu in hooks.FELDER:
            if alt == neu:
                continue
            for (feld_id,) in self._sql("SELECT id FROM ir_model_fields WHERE model = %s AND name = %s",
                                        [modell, alt]):
                self._sql("DELETE FROM ir_model_data WHERE model = 'ir.model.fields.selection' AND res_id IN "
                          "(SELECT id FROM ir_model_fields_selection WHERE field_id = %s)", [feld_id])
                self._sql("DELETE FROM ir_model_fields_selection WHERE field_id = %s", [feld_id])
                self._sql("DELETE FROM ir_model_data WHERE model = 'ir.model.fields' AND res_id = %s", [feld_id])
                self._sql("DELETE FROM ir_model_fields WHERE id = %s", [feld_id])
        # XML-IDs zurück (vor dem Umbenennen der Felder: Namen aus den neuen Feldnamen)
        for imd_id, modell, feld in self._sql("""
                SELECT d.id, f.model, f.name FROM ir_model_data d JOIN ir_model_fields f ON f.id = d.res_id
                 WHERE d.module = %s AND d.model = 'ir.model.fields'""", [NEU]):
            if modell in hooks.MODELLE or (modell, feld) in neu_nach_alt:
                alt = neu_nach_alt.get((modell, feld), feld)
                self._zurueck(imd_id, _name(field_xmlid(ALT, modell, alt)))
        for imd_id, modell, feld, wert in self._sql("""
                SELECT d.id, f.model, f.name, s.value FROM ir_model_data d
                  JOIN ir_model_fields_selection s ON s.id = d.res_id JOIN ir_model_fields f ON f.id = s.field_id
                 WHERE d.module = %s AND d.model = 'ir.model.fields.selection'""", [NEU]):
            if modell in hooks.MODELLE or (modell, feld) in neu_nach_alt:
                alt = neu_nach_alt.get((modell, feld), feld)
                self._zurueck(imd_id, _name(selection_xmlid(ALT, modell, alt, wert)))
        for imd_id, name in self._sql("""
                SELECT d.id, d.name FROM ir_model_data d JOIN ir_model m ON m.id = d.res_id
                 WHERE d.module = %s AND d.model = 'ir.model' AND m.model IN %s""", [NEU, hooks.MODELLE]):
            self._zurueck(imd_id, name)
        for imd_id, name in self._sql("""
                SELECT d.id, d.name FROM ir_model_data d JOIN ir_model_access a ON a.id = d.res_id
                  JOIN ir_model m ON m.id = a.model_id
                 WHERE d.module = %s AND d.model = 'ir.model.access' AND m.model IN %s""", [NEU, hooks.MODELLE]):
            self._zurueck(imd_id, name)
        for alt, neu in hooks.XMLIDS.items():
            for (imd_id,) in self._sql("SELECT id FROM ir_model_data WHERE module = %s AND name = %s", [NEU, neu]):
                self._zurueck(imd_id, alt)
        # Constraints: Namen, Besitz, XML-IDs
        alt_modul = self._sql("SELECT id FROM ir_module_module WHERE name = %s", [ALT])
        neu_modul = self._sql("SELECT id FROM ir_module_module WHERE name = %s", [NEU])[0][0]
        for art, tabelle, alt, neu in hooks.DB_OBJEKTE:
            if art == 'constraint':
                self._sql(f'ALTER TABLE "{tabelle}" RENAME CONSTRAINT "{neu}" TO "{alt}"')
            else:
                self._sql(f'ALTER INDEX IF EXISTS "{neu}" RENAME TO "{alt}"')
            for imd_id, in self._sql("""
                    SELECT d.id FROM ir_model_data d JOIN ir_model_constraint c ON c.id = d.res_id
                     WHERE d.module = %s AND d.model = 'ir.model.constraint' AND c.name = %s""", [NEU, neu]):
                self._zurueck(imd_id, f'constraint_{alt}')
            self._sql("UPDATE ir_model_constraint SET name = %s WHERE name = %s", [alt, neu])
        for imd_id, name in self._sql("""
                SELECT d.id, c.name FROM ir_model_data d JOIN ir_model_constraint c ON c.id = d.res_id
                 WHERE d.module = %s AND d.model = 'ir.model.constraint'
                   AND c.model IN (SELECT id FROM ir_model WHERE model IN %s)""", [NEU, hooks.MODELLE]):
            self._zurueck(imd_id, f'constraint_{name}')
        if alt_modul:
            self._sql("""
                UPDATE ir_model_constraint SET module = %s WHERE module = %s
                   AND (model IN (SELECT id FROM ir_model WHERE model IN %s)
                        OR name IN ('res_users_wb_voip_ansitel_nebenstelle_eindeutig',
                                    'wb_voip_anruf_wb_voip_cdr_linkedid_je_benutzer'))
            """, [alt_modul[0][0], neu_modul, hooks.MODELLE])
        # Spalten und Felder zurück
        for modell, alt, neu in hooks.FELDER:
            if alt == neu:
                continue
            tabelle = modell.replace('.', '_')
            if sql.column_exists(self.cr, tabelle, neu):
                sql.rename_column(self.cr, tabelle, neu, alt)
            self._sql("UPDATE ir_model_fields SET name = %s WHERE model = %s AND name = %s", [alt, modell, neu])
        # Parameter
        self._sql("DELETE FROM ir_config_parameter WHERE key IN %s",
                  [('wb_voip_anlagen.ausland_erlaubt', 'wb_voip_ansitel.ausland_erlaubt')])
        self._sql("INSERT INTO ir_config_parameter (key, value) VALUES ('wb_voip_ansitel.ausland_erlaubt', '1')")
        # Die Schnittstelle kannte nur „Ansitel aktiv“
        self._sql("UPDATE wb_voip_anlage SET adapter_typ = NULL")

    def _anlage(self, name, aktiv):
        anlage = self.env['wb.voip.anlage'].create({
            'name': name, 'ws_url': f'wss://{name}.test/ws', 'sip_domain': f'{name}.test'})
        self.env.flush_all()
        self._sql("UPDATE wb_voip_anlage SET adapter_aktiv = %s WHERE id = %s", [aktiv, anlage.id])
        return anlage

    # --- Tests ---

    def test_umzug(self):
        anlage = self._anlage('umzug', True)
        ohne = self._anlage('ohne', False)
        geraet = self.env['wb.voip.geraet'].create({'name': 'Tel 51', 'peer_name': 'Tel51', 'anlage_id': anlage.id})
        benutzer = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Umzug', 'login': 'wb_voip_anlagen_umzug', 'wb_voip_anlage_id': anlage.id,
            'wb_voip_nebenstelle': '100', 'wb_voip_tastenleiste': 'beide'})
        ab = self.env.ref('wb_voip_anlagen.taste_ab')
        cron = self.env.ref('wb_voip_anlagen.ir_cron_abgleich')
        self.env.flush_all()
        self._sql("UPDATE wb_voip_anlage SET abgleich_stand = '2026-11-30 10:00:00', interne_ziele = '600' "
                  "WHERE id = %s", [anlage.id])
        self._alter_stand()
        # Vom Kunden geändert (darf die Erstinstallation nicht überschreiben)
        self._sql("UPDATE wb_voip_taste SET name = %s, sequence = 99 WHERE id = %s",
                  [Json({'en_US': 'Mailbox', 'de_DE': 'Sprachbox'}), ab.id])
        self._sql("UPDATE ir_cron SET interval_number = 10, active = FALSE WHERE id = %s", [cron.id])
        self.assertTrue(sql.column_exists(self.cr, 'res_users', 'wb_voip_ansitel_nebenstelle'))
        self.assertTrue(self._xmlid_da(ALT, 'ir_cron_ansitel_abgleich'))

        hooks.pre_init_hook(self.env)
        # Erstinstallation lädt die Daten im Installationsmodus über das ORM (noch nicht geschrieben):
        # ausgelieferte Werte, die der Hook nicht später vom Flush überschreiben lassen darf
        self.env.invalidate_all()
        ab.write({'name': 'VM', 'sequence': 10})
        cron.write({'interval_number': 5, 'active': True})
        hooks.post_init_hook(self.env)
        self.env.flush_all()

        # Spalten
        for tabelle, alt, neu in (
                ('res_users', 'wb_voip_ansitel_nebenstelle', 'wb_voip_nebenstelle'),
                ('res_users', 'wb_voip_ansitel_tastenleiste', 'wb_voip_tastenleiste'),
                ('wb_voip_anlage', 'ansitel_aktiv', 'adapter_aktiv'),
                ('wb_voip_anlage', 'ansitel_cdr_stand', 'abgleich_stand'),
                ('wb_voip_anlage', 'ansitel_cdr_ab', 'abgleich_ab'),
                ('wb_voip_anlage', 'ansitel_interne_ziele', 'interne_ziele'),
                ('wb_voip_anruf', 'wb_voip_cdr_linkedid', 'wb_voip_abgleich_gruppe')):
            with self.subTest(spalte=neu):
                self.assertFalse(sql.column_exists(self.cr, tabelle, alt))
                self.assertTrue(sql.column_exists(self.cr, tabelle, neu))
        # Werte unter den neuen Namen
        self.assertEqual(self._sql("SELECT wb_voip_nebenstelle, wb_voip_tastenleiste FROM res_users WHERE id = %s",
                                   [benutzer.id]), [('100', 'beide')])
        self.assertEqual(self._sql("SELECT interne_ziele, abgleich_stand IS NOT NULL, adapter_typ FROM wb_voip_anlage "
                                   "WHERE id = %s", [anlage.id]), [('600', True, 'ansitel')])
        self.assertEqual(self._sql("SELECT adapter_typ FROM wb_voip_anlage WHERE id = %s", [ohne.id]), [(None,)])
        self.assertEqual(self._sql("SELECT anlage_id FROM wb_voip_geraet WHERE id = %s", [geraet.id]),
                         [(anlage.id,)])
        # Felder
        for modell, name in (('res.users', 'wb_voip_nebenstelle'), ('wb.voip.anlage', 'geraet_ids'),
                             ('wb.voip.anruf', 'wb_voip_abgleich_gruppe')):
            with self.subTest(feld=name):
                self.assertTrue(self._sql("SELECT 1 FROM ir_model_fields WHERE model = %s AND name = %s",
                                          [modell, name]))
        self.assertFalse(self._sql("SELECT 1 FROM ir_model_fields WHERE name IN %s", [(
            'wb_voip_ansitel_nebenstelle', 'wb_voip_ansitel_tastenleiste', 'ansitel_aktiv', 'ansitel_geraet_ids',
            'ansitel_cdr_stand', 'ansitel_cdr_ab', 'ansitel_interne_ziele', 'wb_voip_cdr_linkedid')]))
        # XML-IDs
        for name in ('model_wb_voip_taste', 'model_wb_voip_geraet', 'field_wb_voip_taste__ziel',
                     'field_wb_voip_geraet__peer_name', 'field_res_users__wb_voip_nebenstelle',
                     'field_res_users__wb_voip_tastenleiste', 'field_res_users__wb_voip_handy',
                     'field_wb_voip_anlage__adapter_aktiv', 'field_wb_voip_anlage__geraet_ids',
                     'field_wb_voip_anruf__wb_voip_abgleich_gruppe', 'field_wb_voip_anruf__wb_voip_herkunft',
                     'selection__res_users__wb_voip_tastenleiste__beide', 'selection__wb_voip_taste__art__anrufschutz',
                     'selection__wb_voip_anruf__wb_voip_herkunft__anlage',
                     'constraint_wb_voip_geraet_peer_je_anlage',
                     'constraint_res_users_wb_voip_nebenstelle_je_anlage',
                     'constraint_wb_voip_anruf_wb_voip_abgleich_gruppe_je_benutzer',
                     'wb_voip_taste_user', 'wb_voip_geraet_system', 'taste_ab', 'taste_handy', 'taste_dnd',
                     'ir_cron_abgleich', 'ir_cron_abgleich_ir_actions_server', 'wb_voip_menu_taste',
                     'wb_voip_geraet_action'):
            with self.subTest(xmlid=name):
                self.assertTrue(self._xmlid_da(NEU, name))
        for name in ('model_wb_voip_taste', 'field_res_users__wb_voip_ansitel_nebenstelle',
                     'selection__res_users__wb_voip_ansitel_tastenleiste__beide',
                     'constraint_res_users_wb_voip_ansitel_nebenstelle_eindeutig', 'taste_ab',
                     'ir_cron_ansitel_abgleich', 'ir_cron_ansitel_abgleich_ir_actions_server'):
            with self.subTest(alt=name):
                self.assertFalse(self._xmlid_da(ALT, name))
        self.assertEqual(self._sql("SELECT res_id FROM ir_model_data WHERE module = %s AND name = 'taste_ab'",
                                   [NEU]), [(ab.id,)])
        # Constraints und Index
        for name in ('res_users_wb_voip_nebenstelle_je_anlage', 'wb_voip_anruf__wb_voip_abgleich_gruppe_index'):
            self.assertTrue(self._sql("SELECT 1 FROM pg_class WHERE relname = %s", [name]), name)
        self.assertTrue(self._sql("SELECT 1 FROM pg_constraint WHERE conname = "
                                  "'wb_voip_anruf_wb_voip_abgleich_gruppe_je_benutzer'"))
        self.assertEqual(self._sql("""
            SELECT DISTINCT m.name FROM ir_model_constraint c JOIN ir_module_module m ON m.id = c.module
             WHERE c.model IN (SELECT id FROM ir_model WHERE model IN ('wb.voip.taste', 'wb.voip.geraet'))
                OR c.name = 'res_users_wb_voip_nebenstelle_je_anlage'"""), [(NEU,)])
        # Parameter
        self.assertEqual(self._sql("SELECT key, value FROM ir_config_parameter WHERE key LIKE %s",
                                   ['%.ausland_erlaubt']), [('wb_voip_anlagen.ausland_erlaubt', '1')])
        # Eigene Werte bleiben, der Cron ruft die neue Methode
        self.assertEqual(self._sql("SELECT name, sequence FROM wb_voip_taste WHERE id = %s", [ab.id]),
                         [({'en_US': 'Mailbox', 'de_DE': 'Sprachbox'}, 99)])
        self.assertEqual(self._sql("SELECT interval_number, active FROM ir_cron WHERE id = %s", [cron.id]),
                         [(10, False)])
        self.env.invalidate_all()
        self.assertIn('_wb_voip_abgleich_alle', cron.code)

        # Zweiter Lauf: kein alter Stand mehr, nichts passiert
        vorher = self._sql("SELECT module, name, res_id FROM ir_model_data WHERE module IN %s ORDER BY 1, 2",
                           [(ALT, NEU)])
        hooks.pre_init_hook(self.env)
        hooks.post_init_hook(self.env)
        self.assertEqual(self._sql("SELECT module, name, res_id FROM ir_model_data WHERE module IN %s ORDER BY 1, 2",
                                   [(ALT, NEU)]), vorher)

    def test_alte_und_neue_spalte_bricht_ab(self):
        """Old and new column side by side: the hook stops before it changes anything (no silent data loss)."""
        self._alter_stand()
        self._sql("ALTER TABLE res_users ADD COLUMN wb_voip_nebenstelle varchar")
        abfragen = ("SELECT module, name FROM ir_model_data WHERE module IN ('wb_voip_ansitel', 'wb_voip_anlagen') "
                    "ORDER BY id",
                    "SELECT model, name FROM ir_model_fields ORDER BY id",
                    "SELECT id, name FROM ir_act_server ORDER BY id")
        vorher = [self._sql(abfrage) for abfrage in abfragen]
        with self.assertRaises(hooks.UmzugFehler) as fehler:
            hooks.pre_init_hook(self.env)
        self.assertIn('res_users.wb_voip_ansitel_nebenstelle/wb_voip_nebenstelle', str(fehler.exception))
        self.assertTrue(sql.column_exists(self.cr, 'res_users', 'wb_voip_ansitel_nebenstelle'))
        self.assertTrue(sql.column_exists(self.cr, 'wb_voip_anlage', 'ansitel_aktiv'))
        self.assertEqual([self._sql(abfrage) for abfrage in abfragen], vorher)
        self.assertNotIn(self.cr.dbname, hooks._SICHERUNG)

    def test_neuinstallation(self):
        """Without the old columns the hooks change nothing."""
        self.assertFalse(sql.column_exists(self.cr, 'res_users', 'wb_voip_ansitel_nebenstelle'))
        abfragen = (
            "SELECT module, name, model, res_id FROM ir_model_data ORDER BY id",
            "SELECT model, name FROM ir_model_fields ORDER BY id",
            "SELECT key, value FROM ir_config_parameter ORDER BY id",
            "SELECT name, module FROM ir_model_constraint ORDER BY id",
            "SELECT id, adapter_typ FROM wb_voip_anlage ORDER BY id",
            "SELECT id, name, sequence FROM wb_voip_taste ORDER BY id",
            "SELECT id, interval_number, active FROM ir_cron ORDER BY id",
        )
        vorher = [self._sql(abfrage) for abfrage in abfragen]
        with self.assertLogs('odoo.addons.wb_voip_anlagen.hooks', 'INFO') as logs:
            hooks.pre_init_hook(self.env)
        hooks.post_init_hook(self.env)
        self.assertEqual([self._sql(abfrage) for abfrage in abfragen], vorher)
        self.assertIn('nichts zu tun', ' '.join(logs.output))
