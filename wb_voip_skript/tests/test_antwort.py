from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import SQL

from odoo.addons.wb_voip_skript.models.lauf import LAUF_HOECHSTDAUER

from .test_lauf import LaufCase


class AntwortCase(LaufCase):
    """A published script whose start step maps answers to fields and asks a special category."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env['res.users'].with_context(no_reset_password=True)
        voip = cls.env.ref('wb_voip.group_wb_voip_user')
        # Agent ohne Schreibrecht an Kontakten (nur interner Benutzer + VoIP)
        cls.user_c = Users.create({
            'name': 'VoIP Benutzer C', 'login': 'wb_voip_skript_c', 'lang': 'en_US',
            'email': 'wb_voip_skript_c@example.com',
            'group_ids': [(6, 0, [cls.env.ref('base.group_user').id, voip.id])],
        })
        # Verkäufer des Vorgangs: Vertrieb (eigene Vorgänge), ohne VoIP
        cls.verkaeufer = Users.create({
            'name': 'Verkäufer', 'login': 'wb_voip_skript_verkaeufer', 'lang': 'en_US',
            'email': 'wb_voip_skript_verkaeufer@example.com',
            'group_ids': [(6, 0, [cls.env.ref('base.group_user').id,
                                  cls.env.ref('sales_team.group_sale_salesman').id])],
        })
        cls.lead.user_id = cls.verkaeufer
        # Agent B liest alle Vorgänge (normale Antworten sichtbar, Art. 9 nicht)
        cls.user_b.group_ids = [(4, cls.env.ref('sales_team.group_sale_salesman_all_leads').id)]

    def setUp(self):
        super().setUp()
        self.skript_a, fassung = self._skript('Antworten')
        ende = self._schritt(fassung, 'Ende', ist_ende=True)
        start = self._schritt(fassung, 'Start', standard_nachfolger_id=ende.id)
        self.f_beruf = self._frage(start, 'beruf', sequence=1, ziel_modell='res.partner',
                                   ziel_feld='function')
        self.f_gesundheit = self._frage(start, 'gesundheit', sequence=2, besondere_kategorie=True)
        self.f_kinder = self._frage(start, 'kinder', typ='zahl', sequence=3)
        self.f_themen = self._frage(start, 'themen', typ='mehrfach', sequence=4,
                                    optionen=['kfz', 'haus'])
        self.f_rueckruf = self._frage(start, 'rueckruf', typ='datum', sequence=5)
        self.f_kunde = self._frage(start, 'kunde', typ='janein', sequence=6)
        fassung.start_schritt_id = start
        fassung.with_user(self.editor).action_veroeffentlichen()
        self.fassung_a, self.start_a, self.ende_a = fassung, start, ende
        self.Antwort = self.env['wb.voip.skript.antwort']

    def _lauf(self, benutzer=None, lead=None, partner=None, anruf=True):
        benutzer = benutzer or self.user_a
        Lauf = self.env['wb.voip.skript.lauf'].with_user(benutzer)
        anruf_id = self._anruf(benutzer).id if anruf else False
        lead = self.lead if lead is None else lead
        zustand = Lauf.wb_voip_skript_starten(
            self.fassung_a.id, anruf_id, lead.id if lead else False,
            partner.id if partner else False)
        return Lauf.browse(zustand['lauf_id'])

    def _alle(self, lauf):
        return self.Antwort.sudo().search([('lauf_id', '=', lauf.id)])


class TestAntwort(AntwortCase):

    def test_antwort_gespeichert_je_fassung(self):
        lauf = self._lauf()
        lauf.wb_voip_skript_weiter({
            'beruf': 'Bäcker', 'gesundheit': 'Allergie', 'kinder': 2, 'themen': ['haus', 'kfz'],
            'rueckruf': '2026-12-24', 'kunde': False}, False)
        antworten = self._alle(lauf)
        self.assertEqual(len(antworten), 6)
        nach_key = {a.key: a for a in antworten}
        beruf = nach_key['beruf']
        self.assertEqual(beruf.fassung_id, self.fassung_a)
        self.assertEqual(beruf.frage_id, self.f_beruf)
        self.assertEqual(beruf.lead_id, self.lead)
        self.assertEqual(beruf.partner_id, self.kontakt)
        self.assertEqual(beruf.user_id, self.user_a)
        self.assertEqual(beruf.anruf_id, lauf.anruf_id)
        self.assertTrue(beruf.datum)
        self.assertEqual(beruf.wert_text, 'Bäcker')
        self.assertEqual(nach_key['kinder'].wert_zahl, 2)
        self.assertEqual(nach_key['rueckruf'].wert_datum, fields.Date.to_date('2026-12-24'))
        self.assertEqual(nach_key['themen'].wert_json, ['haus', 'kfz'])
        self.assertIs(nach_key['kunde'].wert_json, False)
        self.assertTrue(nach_key['gesundheit'].besondere_kategorie)
        self.assertFalse(beruf.besondere_kategorie)
        self.assertEqual(lauf._antworten(), {
            'beruf': 'Bäcker', 'gesundheit': 'Allergie', 'kinder': 2, 'themen': ['haus', 'kfz'],
            'rueckruf': '2026-12-24', 'kunde': False})
        self.assertNotIn('antworten_speicher', self.env['wb.voip.skript.lauf']._fields)
        # Anzeige am Vorgang
        self.assertEqual(nach_key['themen'].wert_anzeige, 'haus, kfz')
        self.assertIn(nach_key['beruf'], self.lead.wb_voip_skript_antwort_ids)
        self.assertIn(nach_key['beruf'], self.kontakt.wb_voip_skript_antwort_ids)

    def test_antwort_leeren_loescht(self):
        lauf = self._lauf()
        lauf.wb_voip_skript_weiter({'beruf': 'Bäcker', 'kinder': 2}, False)
        lauf.wb_voip_skript_zurueck(True)
        lauf.wb_voip_skript_weiter({'beruf': 'Bäcker', 'kinder': None}, False)
        self.assertEqual(self._alle(lauf).mapped('key'), ['beruf'])

    def test_zwei_tabs_eine_antwort(self):
        lauf = self._lauf()
        lauf.wb_voip_skript_weiter({'beruf': 'Bäcker'}, False)
        lauf.wb_voip_skript_zurueck(True)
        lauf.wb_voip_skript_weiter({'beruf': 'Konditor'}, False)
        beruf = self._alle(lauf).filtered(lambda a: a.key == 'beruf')
        self.assertEqual(len(beruf), 1)
        self.assertEqual(beruf.wert_text, 'Konditor')
        self.assertEqual(self.kontakt.function, 'Konditor')

    def test_feld_geschrieben_mit_rechten(self):
        lauf = self._lauf()
        lauf.wb_voip_skript_weiter({'beruf': 'Bäcker'}, False)
        beruf = self._alle(lauf)
        self.assertEqual(self.kontakt.function, 'Bäcker')
        self.assertTrue(beruf.feld_geschrieben)
        self.assertFalse(beruf.feld_hinweis)
        self.assertEqual(self.kontakt.write_uid, self.user_a)

    def test_feldzuordnung_ohne_schreibrecht(self):
        self.assertFalse(self.kontakt.with_user(self.user_c).has_access('write'))
        self.kontakt.function = 'Vorher'
        # Ohne Vorgang verlangt der Lauf Schreibrecht am Kontakt; mit Vorgang (schreibbar) hängt
        # der Kontakt des Vorgangs am Lauf, das Feld scheitert an den Rechten des Agenten
        with self.assertRaises(AccessError):
            self._lauf(self.user_c, lead=False, partner=self.kontakt)
        self.user_c.group_ids = [(4, self.env.ref('sales_team.group_sale_salesman_all_leads').id)]
        # Vertrieb darf Kontakte ändern; diesen einen Kontakt sperrt eine Testregel
        self.env['ir.rule'].create({
            'name': 'Test: Kontakt nur lesen', 'model_id': self.env['ir.model']._get_id('res.partner'),
            'domain_force': repr([('id', '!=', self.kontakt.id)]),
            'perm_read': False, 'perm_write': True, 'perm_create': False, 'perm_unlink': False})
        self.assertFalse(self.kontakt.with_user(self.user_c).has_access('write'))
        lauf = self._lauf(self.user_c)
        self.assertEqual(lauf.partner_id, self.kontakt)
        lauf.wb_voip_skript_weiter({'beruf': 'Bäcker'}, False)
        beruf = self._alle(lauf)
        self.assertEqual(beruf.wert_text, 'Bäcker')
        self.assertFalse(beruf.feld_geschrieben)
        self.assertTrue(beruf.feld_hinweis)
        self.assertEqual(self.kontakt.function, 'Vorher')

    def test_feldzuordnung_ohne_ziel(self):
        lauf = self._lauf(lead=False, anruf=False)
        lauf.wb_voip_skript_weiter({'beruf': 'Bäcker'}, False)
        beruf = self._alle(lauf)
        self.assertFalse(beruf.feld_geschrieben)
        self.assertTrue(beruf.feld_hinweis)

    def test_steuerzeichen_abgelehnt(self):
        lauf = self._lauf()
        for wert in ('a\x00b', 'a\x1bb', 'a\x7fb', 'a\x85b', 'a\u2028b', 'a\u2029b',
                     'a\u202eb', 'a\u2066b', 'a\u2069b'):
            with self.assertRaises(UserError):
                lauf.wb_voip_skript_weiter({'beruf': wert}, False)
        lauf.wb_voip_skript_weiter({'beruf': 'Bäcker\tund\r\nKonditor'}, False)
        self.assertEqual(self._alle(lauf).wert_text, 'Bäcker\tund\r\nKonditor')

    def test_antwort_nicht_direkt_schreibbar(self):
        lauf = self._lauf()
        lauf.wb_voip_skript_weiter({'beruf': 'Bäcker'}, False)
        antwort = self._alle(lauf).with_user(self.user_a)
        with self.assertRaises(AccessError):
            antwort.write({'wert_text': 'Anders'})
        with self.assertRaises(AccessError):
            antwort.unlink()
        with self.assertRaises(AccessError):
            self.Antwort.with_user(self.user_a).create({
                'fassung_id': self.fassung_a.id, 'frage_id': self.f_beruf.id})

    def test_loeschen_folgt_vorgang(self):
        lauf = self._lauf()
        lauf.wb_voip_skript_weiter({'beruf': 'Bäcker', 'gesundheit': 'x'}, False)
        antworten = self._alle(lauf)
        self.assertEqual(len(antworten), 2)
        self.lead.unlink()
        self.assertFalse(antworten.exists())

    def test_loeschen_folgt_kontakt(self):
        kontakt = self.env['res.partner'].create({'name': 'Wegwerf'})
        lauf = self._lauf(lead=False, partner=kontakt)
        lauf.wb_voip_skript_weiter({'kinder': 1}, False)
        antworten = self._alle(lauf)
        self.assertTrue(antworten)
        kontakt.unlink()
        self.assertFalse(antworten.exists())

    def test_antworten_bleiben_ohne_lauf_und_benutzer(self):
        lauf = self._lauf()
        lauf.wb_voip_skript_weiter({'beruf': 'Bäcker'}, False)
        antwort = self._alle(lauf)
        # Lauf und Agent werden gelöscht (z. B. Aufräumen); die Gesprächsdaten am Vorgang bleiben
        lauf.sudo().unlink()
        self.assertTrue(antwort.exists())
        self.assertFalse(antwort.lauf_id)
        self.assertEqual(antwort.lead_id, self.lead)


class TestArt9(AntwortCase):

    def _mit_art9(self, **werte):
        lauf = self._lauf(**werte)
        lauf.wb_voip_skript_weiter({'beruf': 'Bäcker', 'gesundheit': 'Diabetes'}, False)
        return lauf

    def _sichtbar(self, benutzer):
        return self.Antwort.with_user(benutzer).search([('lead_id', '=', self.lead.id)])

    def test_art9_unsichtbar_fuer_anderen_agenten(self):
        lauf = self._mit_art9()
        sichtbar = self._sichtbar(self.user_b)
        self.assertEqual(sichtbar.mapped('key'), ['beruf'])
        self.assertEqual(self.Antwort.with_user(self.user_b).search_count(
            [('besondere_kategorie', '=', True)]), 0)
        gesundheit = self._alle(lauf).filtered('besondere_kategorie')
        with self.assertRaises(AccessError):
            gesundheit.with_user(self.user_b).read(['wert_text'])
        # Auch nicht über den Reiter am Vorgang
        self.assertEqual(
            self.lead.with_user(self.user_b).wb_voip_skript_antwort_ids.mapped('key'), ['beruf'])
        # Gruppierte Auswertung zählt sie ebenfalls nicht
        gruppen = self.Antwort.with_user(self.user_b)._read_group(
            [], groupby=['key'], aggregates=['__count'])
        self.assertEqual({key for key, _anzahl in gruppen}, {'beruf'})

    def test_art9_sichtbar_fuer_verkaeufer(self):
        anruf_lauf = self._mit_art9()
        anruf_lauf.anruf_id.sudo().write({'zustand': 'beendet'})
        self.assertTrue(anruf_lauf.beendet)
        sichtbar = self._sichtbar(self.verkaeufer)
        self.assertEqual(set(sichtbar.mapped('key')), {'beruf', 'gesundheit'})
        self.assertEqual(sichtbar.filtered('besondere_kategorie').wert_text, 'Diabetes')

    def test_art9_sichtbar_fuer_editor(self):
        self.editor.group_ids = [(4, self.env.ref('sales_team.group_sale_salesman_all_leads').id)]
        lauf = self._mit_art9()
        lauf.anruf_id.sudo().write({'zustand': 'beendet'})
        self.assertEqual(set(self._sichtbar(self.editor).mapped('key')), {'beruf', 'gesundheit'})

    def test_art9_nicht_fuer_admin_ohne_rolle(self):
        admin = self.env.ref('base.user_admin')
        admin.group_ids = [(3, self.env.ref('wb_voip_skript.group_editor').id)]
        lauf = self._mit_art9()
        lauf.anruf_id.sudo().write({'zustand': 'beendet'})
        self.assertEqual(self._sichtbar(admin).mapped('key'), ['beruf'])

    def test_art9_nach_lauf_ende_unsichtbar_fuer_agent(self):
        lauf = self._mit_art9()
        lauf.wb_voip_skript_zurueck(True)
        # Während des Gesprächs sieht der Agent seine Antwort (auch im Zustand)
        self.assertEqual(set(self._sichtbar(self.user_a).mapped('key')), {'beruf', 'gesundheit'})
        zustand = lauf._zustand()
        werte = {f['key']: f['wert'] for f in zustand['schritt']['fragen']}
        self.assertEqual(werte['gesundheit'], 'Diabetes')
        lauf.anruf_id.sudo().write({'zustand': 'beendet'})
        self.assertEqual(self._sichtbar(self.user_a).mapped('key'), ['beruf'])
        werte = {f['key']: f['wert'] for f in lauf._zustand()['schritt']['fragen']}
        self.assertIsNone(werte['gesundheit'])
        self.assertEqual(werte['beruf'], 'Bäcker')

    def _alt_machen(self, lauf):
        alt = fields.Datetime.now() - LAUF_HOECHSTDAUER - timedelta(minutes=1)
        self.env.flush_all()
        self.env.cr.execute(SQL('UPDATE wb_voip_skript_lauf SET create_date = %s WHERE id = %s',
                                alt, lauf.id))
        lauf.invalidate_recordset()

    def test_art9_cron_beendet_alten_lauf(self):
        lauf = self._mit_art9(anruf=False)
        lauf.wb_voip_skript_zurueck(True)
        # Ohne Anruf nähme ein zweiter Start für denselben Vorgang den offenen Lauf wieder auf
        zweiter = self.env['crm.lead'].create({
            'name': 'Zweiter Vorgang', 'type': 'opportunity', 'partner_id': self.kontakt.id})
        frisch = self._mit_art9(anruf=False, lead=zweiter)
        self.assertNotEqual(frisch, lauf)
        frisch.wb_voip_skript_zurueck(True)
        self._alt_machen(lauf)
        self.env['wb.voip.skript.lauf']._cron_laeufe_beenden()
        self.assertTrue(lauf.beendet)
        self.assertFalse(frisch.beendet)
        werte = {f['key']: f['wert'] for f in lauf._zustand()['schritt']['fragen']}
        self.assertIsNone(werte['gesundheit'])
        self.assertEqual(werte['beruf'], 'Bäcker')
        with self.assertRaises(UserError):
            lauf.wb_voip_skript_zurueck(True)
        with self.assertRaises(UserError):
            lauf.wb_voip_skript_weiter({'gesundheit': 'x'}, False)
        gesundheit = self._alle(lauf).filtered('besondere_kategorie')
        with self.assertRaises(AccessError):
            gesundheit.with_user(self.user_a).read(['wert_text'])
        # Der frische Lauf zeigt seine Antwort weiter
        werte = {f['key']: f['wert'] for f in frisch._zustand()['schritt']['fragen']}
        self.assertEqual(werte['gesundheit'], 'Diabetes')

    def test_unlesbare_antwort_nicht_geloescht(self):
        lauf = self._mit_art9()
        lauf.wb_voip_skript_zurueck(True)
        # Agent verliert das Leserecht am Vorgang: er sieht keine Werte mehr
        self.user_a.group_ids = [
            (3, self.env.ref('sales_team.group_sale_salesman_all_leads').id),
            (3, self.env.ref('sales_team.group_sale_salesman').id)]
        werte = {f['key']: f['wert'] for f in lauf._zustand()['schritt']['fragen']}
        self.assertIsNone(werte['gesundheit'])
        lauf.wb_voip_skript_weiter({'beruf': None, 'gesundheit': None}, False)
        nach_key = {a.key: a for a in self._alle(lauf)}
        self.assertEqual(nach_key['gesundheit'].wert_text, 'Diabetes')
        self.assertEqual(nach_key['beruf'].wert_text, 'Bäcker')

    def test_orakel_ueber_vorgang_und_kontakt(self):
        lauf = self._mit_art9()
        lauf.anruf_id.sudo().write({'zustand': 'beendet'})
        suche = [('wb_voip_skript_antwort_ids.wert_text', 'ilike', 'Diabetes')]
        self.assertFalse(self.env['crm.lead'].with_user(self.user_b).search(suche))
        self.assertFalse(self.env['res.partner'].with_user(self.user_b).search(suche))
        self.assertEqual(self.env['crm.lead'].with_user(self.verkaeufer).search(suche), self.lead)
        # Normale Antworten bleiben durchsuchbar
        self.assertEqual(self.env['crm.lead'].with_user(self.user_b).search(
            [('wb_voip_skript_antwort_ids.wert_text', 'ilike', 'Bäcker')]), self.lead)

    def test_auswertung_name_search_export_ohne_fremde_art9(self):
        lauf = self._mit_art9()
        lauf.anruf_id.sudo().write({'zustand': 'beendet'})
        self.user_b.group_ids = [(4, self.env.ref('base.group_allow_export').id)]
        Antwort = self.Antwort.with_user(self.user_b)
        gruppen = Antwort.formatted_read_group([], ['key'], ['__count'])
        self.assertEqual({g['key'] for g in gruppen}, {'beruf'})
        self.assertFalse(Antwort.name_search('gesundheit'))
        export = Antwort.search([]).export_data(['key', 'wert_text'])['datas']
        self.assertEqual(export, [['beruf', 'Bäcker']])
        gesundheit = self._alle(lauf).filtered('besondere_kategorie')
        with self.assertRaises(AccessError):
            gesundheit.with_user(self.user_b).export_data(['wert_text'])

    def test_zusammenfuehren_behaelt_antworten(self):
        lauf = self._mit_art9()
        antworten = self._alle(lauf)
        kopf = self.env['crm.lead'].create({
            'name': 'Kopf', 'type': 'opportunity', 'partner_id': self.kontakt.id,
            'probability': 90})
        ergebnis = (kopf | self.lead)._merge_opportunity(auto_unlink=True)
        self.assertEqual(ergebnis, kopf)
        self.assertFalse(self.lead.exists())
        self.assertEqual(len(antworten.exists()), 2)
        self.assertEqual(antworten.lead_id, kopf)
        self.assertEqual(lauf.sudo().lead_id, kopf)

    def test_art9_nicht_im_chatter(self):
        lauf = self._mit_art9()
        lauf.anruf_id.sudo().write({'zustand': 'beendet'})
        Message = self.env['mail.message'].sudo()
        self.assertFalse(Message.search([('body', 'ilike', 'Diabetes')]))
        tracking = self.env['mail.tracking.value'].sudo().search([
            '|', ('old_value_char', 'ilike', 'Diabetes'), ('new_value_char', 'ilike', 'Diabetes')])
        self.assertFalse(tracking)
        # Antworten haben keinen Chatter (kein mail.thread, also auch kein Tracking)
        self.assertFalse(hasattr(self.Antwort, 'message_post'))


class TestAntwortNachbesserung(AntwortCase):
    """Review points of task 5: hidden unreadable answers, own messages of the field mapping."""

    def _fassung(self, name, fragen):
        """Publish a one-step script whose start step asks ``fragen`` (``[(key, werte)]``)."""
        _skript, fassung = self._skript(name)
        ende = self._schritt(fassung, 'Ende', ist_ende=True)
        start = self._schritt(fassung, 'Start', standard_nachfolger_id=ende.id)
        for nummer, (key, werte) in enumerate(fragen, 1):
            self._frage(start, key, sequence=nummer, **werte)
        fassung.start_schritt_id = start
        fassung.with_user(self.editor).action_veroeffentlichen()
        return fassung

    def _starten_auf(self, fassung):
        Lauf = self.env['wb.voip.skript.lauf'].with_user(self.user_a)
        zustand = Lauf.wb_voip_skript_starten(
            fassung.id, self._anruf().id, self.lead.id, False)
        return Lauf.browse(zustand['lauf_id'])

    def test_unlesbare_ausgeblendete_antwort_geloescht(self):
        fassung = self._fassung('Ausblenden', [
            ('kunde', {'typ': 'janein'}),
            ('gesundheit', {'besondere_kategorie': True,
                            'sichtbar_wenn': {'frage': 'kunde', 'op': 'gleich', 'wert': True}}),
        ])
        lauf = self._starten_auf(fassung)
        lauf.wb_voip_skript_weiter({'kunde': True, 'gesundheit': 'Diabetes'}, False)
        lauf.wb_voip_skript_zurueck(True)
        # Agent verliert das Leserecht am Vorgang: die Art.-9-Antwort kommt als leer zurück
        self.user_a.group_ids = [
            (3, self.env.ref('sales_team.group_sale_salesman_all_leads').id),
            (3, self.env.ref('sales_team.group_sale_salesman').id)]
        werte = {f['key']: f['wert'] for f in lauf._zustand()['schritt']['fragen']}
        self.assertIsNone(werte['gesundheit'])
        # Frage jetzt ausgeblendet: die Antwort verfällt (Datensparsamkeit), auch ohne Leserecht
        lauf.wb_voip_skript_weiter({'kunde': False, 'gesundheit': None}, False)
        self.assertEqual(self._alle(lauf).mapped('key'), ['kunde'])

    def test_eigene_meldung_der_feldzuordnung_bleibt(self):
        fassung = self._fassung('Farbe', [
            ('farbe', {'typ': 'zahl', 'ziel_modell': 'res.partner', 'ziel_feld': 'color'}),
        ])
        lauf = self._starten_auf(fassung)
        lauf.wb_voip_skript_weiter({'farbe': 2.5}, False)
        antwort = self._alle(lauf)
        self.assertFalse(antwort.feld_geschrieben)
        # wertfreie Meldung der Umwandlung: bleibt genau so stehen
        self.assertEqual(antwort.feld_hinweis, "Only whole numbers fit this field.")

    def test_fremde_meldung_der_feldzuordnung_allgemein(self):
        fassung = self._fassung('Beruf', [
            ('beruf', {'ziel_modell': 'res.partner', 'ziel_feld': 'function'}),
        ])
        lauf = self._starten_auf(fassung)
        Partner = type(self.env['res.partner'])
        with patch.object(Partner, 'write', autospec=True,
                          side_effect=ValidationError("Geheim: Bäcker")):
            lauf.wb_voip_skript_weiter({'beruf': 'Bäcker'}, False)
        antwort = self._alle(lauf)
        self.assertFalse(antwort.feld_geschrieben)
        self.assertEqual(antwort.feld_hinweis, "The value does not fit the field.")
