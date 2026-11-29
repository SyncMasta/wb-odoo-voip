import importlib.util
from unittest.mock import patch

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import file_path

from .common import WbVoipCase


def _migration():
    """Load the post-migration of 19.0.7.0.0 (the folder name is no valid module name)."""
    pfad = file_path('wb_voip/migrations/19.0.7.0.0/post-migration.py')
    spec = importlib.util.spec_from_file_location('wb_voip_migration_19_0_7_0_0', pfad)
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


@tagged('wb_voip', 'post_install', '-at_install')
class TestKontaktkarte(WbVoipCase):
    """Contact card: ``res.partner.wb_voip_kontaktkarte`` and the place ``kontaktkarte``."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Layout = cls.env['wb.voip.layout']
        cls.Block = cls.env['wb.voip.layout.block']
        # Nach einem Update auf einer bestehenden Datenbank legt die Migration die Blöcke an
        cls.std = cls.env.ref('wb_voip.wb_voip_layout_kontaktkarte_standard')
        cls.Layout._wb_voip_standard_bloecke_sicherstellen()
        cls.firma = cls.env['res.partner'].create({'name': 'Firma K', 'is_company': True})
        cls.kontakt = cls.env['res.partner'].create({
            'name': 'Karla Karte', 'parent_id': cls.firma.id, 'phone': '+49 30 23125 101',
            'email': 'karla@example.com', 'ref': 'K-1'})
        cls.fremdfirma = cls.env['res.company'].create({'name': 'Fremdfirma K'})
        cls.fremder_kontakt = cls.env['res.partner'].create({
            'name': 'Geheim K', 'company_id': cls.fremdfirma.id, 'phone': '+49 30 23125 121'})

    def setUp(self):
        super().setUp()
        self._lizenz_gueltig()

    def _karte(self, partner_id=..., benutzer=None):
        Partner = self.env['res.partner'].with_user(benutzer or self.user_a)
        return Partner.wb_voip_kontaktkarte(self.kontakt.id if partner_id is ... else partner_id)

    def _eigenes_layout(self, bloecke, **werte):
        layout = self.Layout.create({'name': 'Karte', 'ort': 'kontaktkarte', 'sequence': 1, **werte})
        for nr, block in enumerate(bloecke, start=1):
            self.Block.create({'layout_id': layout.id, 'sequence': nr, **block})
        return layout

    def _feld(self, name):
        return self.env['ir.model.fields']._get('res.partner', name)

    # --- Standard-Layout ---

    def test_ort_und_standard(self):
        self.assertIn('kontaktkarte', dict(self.Layout._fields['ort'].selection))
        self.assertTrue(self.std.ist_standard)
        self.assertEqual(self.std.ort, 'kontaktkarte')
        self.assertEqual(
            [(b.art, b.anzahl if b.art in ('protokolle', 'aufgaben') else None)
             for b in self.std.block_ids.sorted(lambda b: (b.sequence, b.id))],
            [('kontaktkopf', None), ('felder', None), ('protokolle', 5), ('aufgaben', 10),
             ('buttons', None)])
        felder = self.std.block_ids.filtered(lambda b: b.art == 'felder').feld_ids.mapped('name')
        self.assertEqual(set(felder), {'phone', 'email', 'parent_id'})

    def test_erlaubte_arten(self):
        arten = self.Layout._wb_voip_erlaubte_arten()['kontaktkarte']
        # die sechs Arten des Kerns, Brückenmodule (z. B. wb_voip_crm) dürfen weitere ergänzen
        self.assertEqual(arten[:6], ('kontaktkopf', 'felder', 'protokolle', 'aufgaben', 'buttons', 'text'))
        self.assertNotIn('notiz', arten)
        # eine Notiz gibt es ohne laufendes Gespräch nicht
        with self.assertRaises(ValidationError):
            self._eigenes_layout([{'art': 'notiz'}])

    def test_standard_layout_nach_update(self):
        # Update auf einer bestehenden Datenbank: Layout da, Blöcke noch nicht
        self.std.block_ids.unlink()
        self.assertFalse(self.std.block_ids)
        _migration().migrate(self.env.cr, '19.0.6.0.0')
        self.assertEqual([b.art for b in self.std.block_ids.sorted(lambda b: (b.sequence, b.id))],
                         ['kontaktkopf', 'felder', 'protokolle', 'aufgaben', 'buttons'])
        # erneut: nichts doppelt
        _migration().migrate(self.env.cr, '19.0.6.0.0')
        self.assertEqual(len(self.std.block_ids), 5)

    def test_standard_zuruecksetzen(self):
        self.std.block_ids.unlink()
        self.std.with_user(self.user_manager).action_auf_standard_zuruecksetzen()
        self.assertEqual(len(self.std.block_ids), 5)

    def test_standard_fehlt_ersatz(self):
        self.env.flush_all()
        self.env.cr.execute("DELETE FROM wb_voip_layout WHERE ort = 'kontaktkarte'")
        self.env.invalidate_all()
        daten = self._karte()
        self.assertFalse(daten['layout']['id'])
        self.assertEqual([b['art'] for b in daten['layout']['bloecke']],
                         ['kontaktkopf', 'felder', 'protokolle', 'aufgaben', 'buttons'])
        werte = {f['name'] for b in daten['layout']['bloecke'] for f in b['felder']}
        self.assertEqual(werte, {'phone', 'email', 'parent_id'})

    # --- Daten ---

    def test_karte_aufbau(self):
        self.env['wb.voip.protokoll'].sudo().create({
            'user_id': self.user_a.id, 'partner_id': self.kontakt.id, 'richtung': 'ausgehend',
            'ergebnis': 'erreicht', 'dauer_sek': 12})
        self.env['wb.voip.protokoll'].sudo().create({
            'user_id': self.user_b.id, 'partner_id': self.kontakt.id, 'richtung': 'ausgehend',
            'ergebnis': 'erreicht', 'dauer_sek': 99})
        self.env['mail.activity'].sudo().create({
            'res_model_id': self.env['ir.model']._get_id('res.partner'), 'res_id': self.kontakt.id,
            'user_id': self.user_a.id, 'summary': 'Karte prüfen',
            'activity_type_id': self.env.ref('mail.mail_activity_data_todo').id})
        daten = self._karte()
        self.assertEqual(set(daten), {'layout', 'kontakt', 'protokolle', 'aufgaben', 'nummern'})
        self.assertEqual(daten['layout']['id'], self.std.id)
        self.assertEqual(daten['kontakt']['id'], self.kontakt.id)
        self.assertEqual(daten['kontakt']['name'], 'Karla Karte')
        # nur die eigenen Protokolle und Aufgaben
        self.assertEqual([p['dauer_sek'] for p in daten['protokolle']], [12])
        self.assertEqual([a['titel'] for a in daten['aufgaben']], ['Karte prüfen'])
        werte = {f['name']: f['wert'] for b in daten['layout']['bloecke'] for f in b['felder']}
        self.assertEqual(werte, {'phone': '+49 30 23125 101', 'email': 'karla@example.com',
                                 'parent_id': 'Firma K'})
        self.assertEqual(daten['nummern'], [{'name': 'phone', 'label': 'Phone',
                                             'nummer': '+49 30 23125 101'}])
        self.assertTrue(all(isinstance(w, str) for w in werte.values()))

    def test_karte_ohne_lesen(self):
        self.assertFalse(self.fremder_kontakt.with_user(self.user_a).has_access('read'))
        with self.assertRaises(AccessError):
            self._karte(self.fremder_kontakt.id)
        # ein Benutzer ohne VoIP-Gruppe darf die Methode gar nicht aufrufen
        ohne = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Ohne VoIP K', 'login': 'wb_voip_k_ohne',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id])]})
        with self.assertRaises(AccessError):
            self._karte(benutzer=ohne)

    def test_karte_falsche_id(self):
        geloescht = self.env['res.partner'].create({'name': 'Weg K'})
        geloescht_id = geloescht.id
        geloescht.unlink()
        for falsch in ('1', -1, 0, None, False, True, 1.5, [self.kontakt.id], geloescht_id, 10 ** 12):
            with self.subTest(partner_id=falsch):
                with self.assertRaises(UserError):
                    self._karte(falsch)

    def test_karte_felder_rechte(self):
        felder = type(self.env['res.partner'])._fields
        with patch.object(felder['email'], 'groups', 'wb_voip.group_wb_voip_manager'):
            daten = self._karte()
        werte = {f['name'] for b in daten['layout']['bloecke'] for f in b['felder']}
        self.assertNotIn('email', werte)
        self.assertIn('phone', werte)
        # ohne Leserecht am Telefonfeld fehlt auch die Nummer zum Anrufen
        with patch.object(felder['phone'], 'groups', 'wb_voip.group_wb_voip_manager'):
            daten = self._karte()
        self.assertEqual(daten['nummern'], [])

    def test_karte_layout_gruppe(self):
        gruppe = self.env['res.groups'].create({'name': 'Karten-Gruppe'})
        eigenes = self._eigenes_layout(
            [{'art': 'felder', 'titel': 'Daten', 'feld_ids': [(6, 0, [self._feld('ref').id])]}],
            group_ids=[(6, 0, [gruppe.id])], breite='breit')
        self.assertEqual(self._karte()['layout']['id'], self.std.id)
        self.user_a.write({'group_ids': [(4, gruppe.id)]})
        daten = self._karte()
        self.assertEqual(daten['layout']['id'], eigenes.id)
        self.assertEqual(daten['layout']['breite'], 'breit')
        self.assertEqual(daten['layout']['bloecke'][0]['felder'][0]['wert'], 'K-1')
        # B ist nicht in der Gruppe
        self.assertEqual(self._karte(benutzer=self.user_b)['layout']['id'], self.std.id)
        # ohne Telefonfeld im Layout keine Nummer zum Anrufen
        self.assertEqual(daten['nummern'], [])

    def test_karte_anzahl_aus_layout(self):
        self._eigenes_layout([{'art': 'protokolle', 'anzahl': 2}])
        for _ in range(4):
            self.env['wb.voip.protokoll'].sudo().create({
                'user_id': self.user_a.id, 'partner_id': self.kontakt.id, 'richtung': 'eingehend',
                'ergebnis': 'erreicht'})
        daten = self._karte()
        self.assertEqual(len(daten['protokolle']), 2)
        self.assertEqual(daten['aufgaben'], [])

    # --- Designer ---

    def test_designer_ort_kontaktkarte(self):
        manager = self.env['wb.voip.layout'].with_user(self.user_manager)
        daten = manager.wb_voip_designer_laden(self.std.id)
        self.assertEqual(daten['layout']['ort'], 'kontaktkarte')
        self.assertIn(('kontaktkarte', 'Contact card'), [tuple(o) for o in daten['orte']])
        self.assertEqual([a['art'] for a in daten['arten']['kontaktkarte']][:6],
                         ['kontaktkopf', 'felder', 'protokolle', 'aufgaben', 'buttons', 'text'])
        # speichern: Blockart der Karte ja, Notiz nein
        bloecke = daten['layout']['bloecke']
        gespeichert = manager.wb_voip_designer_speichern(self.std.id, {
            'name': daten['layout']['name'], 'ort': 'kontaktkarte', 'breite': 'breit', 'group_ids': [],
            'bloecke': [{**b, 'spalte': '1'} for b in bloecke] + [
                {'art': 'text', 'text': 'Hinweis', 'feld_ids': []}]})
        self.assertEqual(gespeichert['layout']['breite'], 'breit')
        self.assertEqual(gespeichert['layout']['bloecke'][-1]['art'], 'text')
        with self.assertRaises(UserError):
            manager.wb_voip_designer_speichern(self.std.id, {
                'name': 'X', 'ort': 'kontaktkarte', 'breite': 'normal', 'group_ids': [],
                'bloecke': [{'art': 'notiz', 'feld_ids': []}]})
        # Vorschau mit dem Beispielkontakt
        vorschau = manager.wb_voip_designer_vorschau(self.std.id, self.user_manager.partner_id.id)
        self.assertEqual(vorschau['kontakt']['id'], self.user_manager.partner_id.id)
