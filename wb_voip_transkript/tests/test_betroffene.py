import csv
import io
import zipfile
from datetime import timedelta
from unittest.mock import patch

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tools import SQL, mute_logger

from odoo.addons.wb_voip_transkript.models import NACHWEIS_JAHRE

from .fake_adapter import CODE_ZUSAMMENFASSER
from .test_ablauf import AUFTRAG, LOGGER, AblaufBasis

PROTOKOLL = 'wb.voip.protokoll'
EINWILLIGUNG = 'wb.voip.transkript.einwilligung'
BUS_STATUS = 'wb_voip_transkript/status'


@tagged('wb_voip_transkript', 'post_install', '-at_install')
class TestBetroffene(AblaufBasis):
    """Data subject rights and retention (spec 13): export, erasure per contact, refusal stops
    running recordings, retention of transcripts and of consent records."""

    def setUp(self):
        super().setUp()
        # Notizen am Kontakt und Ändern der Einwilligung verlangen Schreibrecht am Kontakt
        partner_manager = self.env.ref('base.group_partner_manager')
        (self.user_t | self.user_tm).write({'group_ids': [(4, partner_manager.id)]})
        zusammenfasser = self.env['wb.voip.transkript.anbieter'].create({
            'name': 'Test Zusammenfasser', 'art': 'zusammenfassung', 'company_id': self.firma.id,
            'code': CODE_ZUSAMMENFASSER})
        self.firma.wb_voip_transkript_zusammenfasser_id = zusammenfasser
        self.protokoll = self._protokoll(self.anruf, self.kunde)
        # zweiter Kontakt mit eigenem Gespräch: darf von Export und Löschung nie berührt werden
        self.andere = self.env['res.partner'].create({'name': 'Andere Kundin', 'phone': '+49 170 7654321'})

    def _protokoll(self, anruf, partner):
        protokoll = self.env[PROTOKOLL].sudo().create({
            'anruf_id': anruf.id, 'user_id': self.user_t.id, 'partner_id': partner.id,
            'richtung': 'ausgehend', 'beschreibung': '<p>Notiz vom Benutzer</p>'})
        anruf.sudo().protokoll_id = protokoll
        return protokoll

    def _angewendet(self, partner=None):
        """Record, transcribe and apply one call with ``partner`` (default: ``kunde``)."""
        if partner and partner != self.kunde:
            self.anruf = self._anruf(self.user_t, partner=partner)
            self.protokoll = self._protokoll(self.anruf, partner)
        auftrag = self._aufnehmen()
        self._crons()
        self.Auftrag._cron_anbieter_loeschen()
        self.assertEqual(auftrag.zustand, 'angewendet')
        self.assertTrue(auftrag.transkript_attachment_id)
        return auftrag

    def _zurueck(self, auftrag, **zeit):
        """Move the creation date of ``auftrag`` into the past by ``zeit`` (relativedelta)."""
        alt = fields.Datetime.now() - relativedelta(**zeit)
        self.env.cr.execute(SQL("UPDATE wb_voip_transkript_auftrag SET create_date = %s WHERE id = %s",
                                alt, auftrag.id))
        auftrag.invalidate_recordset()

    def _texte(self, datensatz):
        return ' '.join(str(nachricht.body) for nachricht in datensatz.message_ids)

    def _inhalt_weg(self, auftrag, protokoll):
        auftrag.invalidate_recordset()
        self.assertFalse(auftrag.transkript_attachment_id)
        self.assertFalse(auftrag.zusammenfassung)
        self.assertFalse(auftrag.aufgaben_json)
        self.assertFalse(auftrag.ergebnis_roh)
        self.assertTrue(auftrag.inhalt_geloescht_am)
        self.assertNotIn('wb_voip_transkript_%d' % auftrag.id, str(protokoll.beschreibung or ''))
        for datensatz in (protokoll, self.kunde, auftrag):
            self.assertNotIn('Kurz besprochen', self._texte(datensatz), datensatz._name)

    # --- Löschung je Kontakt (Art. 17) ---

    def test_loeschen_je_kontakt(self):
        auftrag = self._angewendet()
        anhang = auftrag.transkript_attachment_id
        nachweis = auftrag.einwilligung_id
        self.assertIn('Kurz besprochen', str(self.protokoll.beschreibung))
        self.assertIn('Kurz besprochen', self._texte(self.protokoll))
        protokoll_kunde = self.protokoll
        fremd = self._angewendet(self.andere)
        fremd_protokoll = self.protokoll
        # Benutzer ohne Manager-Rolle dürfen nicht löschen
        with self.assertRaises(AccessError):
            self.kunde.with_user(self.user_t).action_wb_voip_transkript_loeschen()
        self.kunde.with_user(self.user_tm).action_wb_voip_transkript_loeschen()
        # Anhang, Block, Zusammenfassung und Notizen mit Inhalt weg; Text des Benutzers bleibt
        self.assertFalse(anhang.exists())
        self._inhalt_weg(auftrag, protokoll_kunde)
        self.assertIn('Notiz vom Benutzer', str(protokoll_kunde.beschreibung))
        # der Block kommt beim Speichern eines alten Formularstands nicht wieder
        protokoll_kunde.with_user(self.user_t).write({'beschreibung': '<p>Notiz vom Benutzer</p><p>neu</p>'})
        self.assertNotIn('Kurz besprochen', str(protokoll_kunde.beschreibung))
        # Nachweis bleibt (Art. 17 Abs. 3 lit. e), Frist ab der letzten Nutzung (dem Löschen)
        self.assertTrue(nachweis.exists())
        self.assertGreaterEqual(nachweis.loeschen_ab,
                                fields.Date.today() + relativedelta(years=NACHWEIS_JAHRE))
        # der andere Kontakt ist unberührt
        self.assertTrue(fremd.transkript_attachment_id)
        self.assertIn('Kurz besprochen', str(fremd_protokoll.beschreibung))
        self.assertFalse(fremd.inhalt_geloescht_am)
        # zweiter Aufruf harmlos
        self.kunde.with_user(self.user_tm).action_wb_voip_transkript_loeschen()
        self.assertTrue(nachweis.exists())

    def test_loeschen_stoppt_laufende_verarbeitung(self):
        auftrag = self._aufnehmen()
        self.Auftrag._cron_senden()
        self.assertEqual(auftrag.zustand, 'gesendet')
        self.kunde.with_user(self.user_tm).action_wb_voip_transkript_loeschen()
        self.assertEqual(auftrag.zustand, 'widerrufen')
        self.assertFalse(self._stuecke(auftrag))
        self.assertTrue(auftrag.inhalt_geloescht_am)
        # Löschung ist kein Widerruf: der Nachweis bleibt unverändert gültig
        self.assertFalse(auftrag.einwilligung_id.widerrufen_am)
        # beim Anbieter gelöscht, danach entsteht nichts mehr
        self.Auftrag._cron_anbieter_loeschen()
        self.assertEqual(self.fake.aufrufe['loeschen'], ['fake-%d' % auftrag.id])
        self._crons()
        self.assertEqual(auftrag.zustand, 'widerrufen')
        self.assertFalse(auftrag.transkript_attachment_id)

    def test_loeschen_ohne_protokoll(self):
        """Without call log the result sits at the job (block in its chatter): deleted as well."""
        self.anruf.sudo().protokoll_id = False
        self.protokoll.sudo().unlink()
        auftrag = self._aufnehmen()
        self._crons()
        self.assertEqual(auftrag.zustand, 'angewendet')
        self.assertIn('Kurz besprochen', self._texte(auftrag))
        self.kunde.with_user(self.user_tm).action_wb_voip_transkript_loeschen()
        self.assertNotIn('Kurz besprochen', self._texte(auftrag))
        self.assertFalse(auftrag.transkript_attachment_id)

    # --- Auskunft (Art. 15) ---

    def test_export_nur_manager(self):
        auftrag = self._angewendet()
        fremd = self._angewendet(self.andere)
        with self.assertRaises(AccessError):
            self.kunde.with_user(self.user_t).action_wb_voip_transkript_export()
        with self.assertRaises(AccessError):
            self.kunde.with_user(self.user_t)._wb_voip_transkript_export_daten()
        aktion = self.kunde.with_user(self.user_tm).action_wb_voip_transkript_export()
        self.assertEqual(aktion['type'], 'ir.actions.act_url')
        self.assertEqual(aktion['url'], '/wb_voip_transkript/export/%d' % self.kunde.id)
        name, daten = self.kunde.with_user(self.user_tm)._wb_voip_transkript_export_daten()
        # Dateiname ohne Namen des Kontakts, nur Kennung und Datum
        self.assertRegex(name, r'^transkripte-kontakt-%d-\d{4}-\d{2}-\d{2}\.zip$' % self.kunde.id)
        archiv = zipfile.ZipFile(io.BytesIO(daten))
        namen = archiv.namelist()
        self.assertIn('transkripte.csv', namen)
        self.assertIn('einwilligungen.csv', namen)
        transkript = 'transkripte/%s' % auftrag.transkript_attachment_id.name
        self.assertIn(transkript, namen)
        self.assertIn('Guten Tag', archiv.read(transkript).decode())
        self.assertNotIn('transkripte/%s' % fremd.transkript_attachment_id.name, namen)
        zeilen = list(csv.DictReader(io.StringIO(archiv.read('transkripte.csv').decode('utf-8-sig'))))
        self.assertEqual([zeile['id'] for zeile in zeilen], [str(auftrag.id)])
        self.assertIn('Kurz besprochen', zeilen[0]['summary'])
        self.assertEqual(zeilen[0]['transcript_file'], transkript)
        nachweise = list(csv.DictReader(io.StringIO(archiv.read('einwilligungen.csv').decode('utf-8-sig'))))
        self.assertEqual([zeile['id'] for zeile in nachweise], [str(auftrag.einwilligung_id.id)])
        self.assertNotIn('1234567', archiv.read('einwilligungen.csv').decode())

    # --- Ablehnung am Kontakt ---

    def test_ablehnen_stoppt_laufende(self):
        # laufende Aufnahme eines anderen Kontakts (zweiter Anruf): bleibt unberührt
        anruf_andere = self._anruf(self.user_t, partner=self.andere)
        start_andere = anruf_andere.with_user(self.user_t).wb_voip_transkript_starten('zugestimmt')
        andere = self.Auftrag.browse(start_andere['auftrag_id'])
        self.assertEqual(self.Auftrag.with_user(self.user_t)._stueck_annehmen(
            andere.id, start_andere['token'], 0, '0', b'ton'), 200)
        start = self.anruf.with_user(self.user_t).wb_voip_transkript_starten('zugestimmt')
        auftrag = self.Auftrag.browse(start['auftrag_id'])
        self.assertEqual(self.Auftrag.with_user(self.user_t)._stueck_annehmen(
            auftrag.id, start['token'], 0, '0', b'ton'), 200)
        with patch.object(type(self.env['res.users']), '_bus_send', autospec=True) as senden:
            self.kunde.with_user(self.user_tm).write({'wb_voip_aufnahme_einwilligung': 'abgelehnt'})
        self.assertEqual(auftrag.zustand, 'widerrufen')
        self.assertFalse(self._stuecke(auftrag))
        self.assertTrue(auftrag.einwilligung_id.widerrufen_am)
        # Telefon-Tab des Besitzers: nur Kennungen und Zustand, kein Inhalt
        status = [aufruf.args for aufruf in senden.call_args_list if aufruf.args[1] == BUS_STATUS]
        self.assertEqual(status, [(self.user_t, BUS_STATUS, {
            'anruf_id': self.anruf.id, 'auftrag_id': auftrag.id, 'zustand': 'widerrufen'})])
        # weitere Stücke verwirft der Server
        self.assertEqual(self.Auftrag.with_user(self.user_t)._stueck_annehmen(
            auftrag.id, start['token'], 1, '0', b'ton'), 409)
        self.assertFalse(self._stuecke(auftrag))
        # die Aufnahme des anderen Kontakts läuft weiter und nimmt Stücke an
        self.assertEqual(andere.zustand, 'aufnahme')
        self.assertFalse(andere.einwilligung_id.widerrufen_am)
        self.assertEqual(self.Auftrag.with_user(self.user_t)._stueck_annehmen(
            andere.id, start_andere['token'], 1, '0', b'ton'), 200)
        self.assertEqual(len(self._stuecke(andere)), 2)
        # lehnt auch er ab, stoppt seine
        self.andere.with_user(self.user_tm).write({'wb_voip_aufnahme_einwilligung': 'abgelehnt'})
        self.assertEqual(andere.zustand, 'widerrufen')
        self.assertFalse(self._stuecke(andere))

    def test_ablehnen_laesst_fertige(self):
        auftrag = self._angewendet()
        self.kunde.with_user(self.user_tm).write({'wb_voip_aufnahme_einwilligung': 'abgelehnt'})
        self.assertEqual(auftrag.zustand, 'angewendet')
        self.assertTrue(auftrag.transkript_attachment_id)

    # --- Ablehnung im Gespräch: Frage nach dem Löschen (Entscheidung 06.12.2026) ---

    def _ablehnen_im_gespraech(self, user):
        """Refuse for good in the consent dialog of a new call of ``user`` with ``kunde``."""
        anruf = self._anruf(user, partner=self.kunde)
        return anruf, anruf.with_user(user).wb_voip_transkript_starten('abgelehnt', dauerhaft_ablehnen=True)

    def test_ablehnung_fragt_nur_bei_vorhandenen_aufnahmen(self):
        anruf, antwort = self._ablehnen_im_gespraech(self.user_t)
        self.assertEqual(antwort, {'abgelehnt': True, 'loeschen_fragen': False, 'manager': False})
        self.kunde.with_user(self.user_tm).write({'wb_voip_aufnahme_einwilligung': 'nachfragen'})
        self._angewendet()
        anruf, antwort = self._ablehnen_im_gespraech(self.user_t)
        self.assertEqual(antwort, {'abgelehnt': True, 'loeschen_fragen': True, 'manager': False})
        # nur für diesen Anruf abgelehnt: keine Frage
        self.kunde.with_user(self.user_tm).write({'wb_voip_aufnahme_einwilligung': 'nachfragen'})
        einmal = self._anruf(self.user_t, partner=self.kunde).with_user(self.user_t).wb_voip_transkript_starten(
            'abgelehnt')
        self.assertFalse(einmal['loeschen_fragen'])
        self.assertEqual(self.kunde.wb_voip_aufnahme_einwilligung, 'nachfragen')
        # Formular des Managers: Hinweis nur bei Ablehnung mit Inhalten
        self.assertTrue(self.kunde.with_user(self.user_tm).wb_voip_transkript_inhalte_vorhanden)
        self.assertFalse(self.andere.with_user(self.user_tm).wb_voip_transkript_inhalte_vorhanden)

    def test_ablehnung_manager_loescht_sofort(self):
        auftrag = self._angewendet()
        protokoll = self.protokoll
        nachweis = auftrag.einwilligung_id
        anruf, antwort = self._ablehnen_im_gespraech(self.user_tm)
        self.assertEqual(antwort, {'abgelehnt': True, 'loeschen_fragen': True, 'manager': True})
        ergebnis = anruf.with_user(self.user_tm).wb_voip_transkript_ablehnung_loeschen()
        self.assertEqual(ergebnis, {'geloescht': 1})
        self._inhalt_weg(auftrag, protokoll)
        # Nachweise bleiben (Art. 17 Abs. 3 lit. e), auch der der Ablehnung
        self.assertTrue(nachweis.exists())
        self.assertFalse(self.kunde.with_user(self.user_tm).wb_voip_transkript_inhalte_vorhanden)

    def test_ablehnung_benutzer_bittet_manager(self):
        auftrag = self._angewendet()
        anruf, antwort = self._ablehnen_im_gespraech(self.user_t)
        self.assertTrue(antwort['loeschen_fragen'])
        # Benutzer ohne Manager-Rolle löscht nicht selbst, auch nicht direkt per RPC
        with self.assertRaises(AccessError):
            self.kunde.with_user(self.user_t)._wb_voip_transkript_inhalte_loeschen()
        self.assertEqual(anruf.with_user(self.user_t).wb_voip_transkript_ablehnung_loeschen(), {'gemeldet': True})
        self.assertTrue(auftrag.transkript_attachment_id)
        aufgaben = self.env['mail.activity'].search([
            ('res_model', '=', 'res.partner'), ('res_id', '=', self.kunde.id),
            ('summary', '=', 'Delete call recordings of a refusing contact')])
        # je Transkript-Manager der Firma eine Aufgabe, nie für den bittenden Benutzer
        self.assertIn(self.user_tm, aufgaben.user_id)
        self.assertNotIn(self.user_t, aufgaben.user_id)
        self.assertEqual(len(aufgaben), len(aufgaben.user_id))
        # kein Inhalt und keine Nummer in der Aufgabe
        for aufgabe in aufgaben:
            for verboten in ('Kurz besprochen', '1234567'):
                self.assertNotIn(verboten, '%s %s' % (aufgabe.summary, aufgabe.note))
        # zweite Bitte: keine zweite Aufgabe
        anruf.with_user(self.user_t).wb_voip_transkript_ablehnung_loeschen()
        self.assertEqual(self.env['mail.activity'].search([
            ('res_model', '=', 'res.partner'), ('res_id', '=', self.kunde.id),
            ('summary', '=', 'Delete call recordings of a refusing contact')]), aufgaben)
        # der Manager löscht am Kontakt: Aufgabe erledigt
        self.kunde.with_user(self.user_tm).action_wb_voip_transkript_loeschen()
        self.assertFalse(auftrag.transkript_attachment_id)
        self.assertFalse(aufgaben.exists().filtered('active'))

    def test_ablehnung_loeschen_nur_eigener_anruf_mit_ablehnung(self):
        self._angewendet()
        anruf = self._anruf(self.user_t, partner=self.kunde)
        # Kontakt hat nicht abgelehnt
        with self.assertRaises(UserError):
            anruf.with_user(self.user_t).wb_voip_transkript_ablehnung_loeschen()
        # VoIP-Benutzer ohne Transkript-Rolle: keine Aufgaben an Manager
        anruf_voip = self._anruf(self.user_a, partner=self.kunde)
        self.kunde.with_user(self.user_tm).write({'wb_voip_aufnahme_einwilligung': 'abgelehnt'})
        with self.assertRaises(AccessError):
            anruf_voip.with_user(self.user_a).wb_voip_transkript_ablehnung_loeschen()
        anruf_tm, _antwort = self._ablehnen_im_gespraech(self.user_tm)
        # fremder Anruf
        with self.assertRaises(AccessError):
            anruf_tm.with_user(self.user_t).wb_voip_transkript_ablehnung_loeschen()

    def test_ablehnung_onchange_fragt_manager(self):
        self._angewendet()
        formular = self.kunde.with_user(self.user_tm).new(origin=self.kunde.with_user(self.user_tm))
        formular.wb_voip_aufnahme_einwilligung = 'abgelehnt'
        warnung = formular._onchange_wb_voip_transkript_ablehnung()
        self.assertEqual(warnung['warning']['title'], 'Delete existing recordings too?')
        formular = self.andere.with_user(self.user_tm).new(origin=self.andere.with_user(self.user_tm))
        formular.wb_voip_aufnahme_einwilligung = 'abgelehnt'
        self.assertIsNone(formular._onchange_wb_voip_transkript_ablehnung())

    # --- Fristen ---

    def test_aufbewahrung_frist(self):
        alt = self._angewendet()
        neu = self._angewendet(self.andere)
        protokoll_alt = alt.protokoll_id
        self.firma.wb_voip_transkript_aufbewahrung_monate = 6
        self._zurueck(alt, months=7)
        self._zurueck(neu, months=5)
        with mute_logger(LOGGER):
            self.Auftrag._cron_aufbewahrung()
        self._inhalt_weg(alt, protokoll_alt)
        self.assertTrue(alt.einwilligung_id.exists())
        self.assertTrue(neu.transkript_attachment_id)
        self.assertFalse(neu.inhalt_geloescht_am)
        # 0 = nie löschen
        self.firma.wb_voip_transkript_aufbewahrung_monate = 0
        self._zurueck(neu, months=120)
        self.Auftrag._cron_aufbewahrung()
        self.assertTrue(neu.transkript_attachment_id)

    def test_aufbewahrung_diktat_unbestaetigt(self):
        """A dictation never confirmed keeps its encrypted result; the retention cron discards it."""
        self.fake.ergebnis = {
            'sprache': 'de', 'text': 'Kunde will ein Angebot',
            'segmente': [{'spur': 'm', 'start': 0.0, 'ende': 3.0, 'text': 'Kunde will ein Angebot'}]}
        start = self.protokoll.with_user(self.user_t).wb_voip_transkript_diktat_starten()
        self.assertEqual(self.Auftrag.with_user(self.user_t)._stueck_annehmen(
            start['auftrag_id'], start['token'], 0, 'm', b'ton-m-0'), 200)
        self.env['wb.voip.anruf'].with_user(self.user_t).wb_voip_transkript_ende(start['auftrag_id'], 'stopp')
        self._crons()
        diktat = self.Auftrag.browse(start['auftrag_id'])
        self.assertEqual(diktat.zustand, 'zusammengefasst')
        self.assertTrue(diktat.ergebnis_roh)
        self.firma.wb_voip_transkript_aufbewahrung_monate = 6
        self._zurueck(diktat, months=5)
        self.Auftrag._cron_aufbewahrung()
        self.assertEqual(diktat.zustand, 'zusammengefasst')
        self._zurueck(diktat, months=7)
        self.Auftrag._cron_aufbewahrung()
        diktat.invalidate_recordset()
        self.assertEqual(diktat.zustand, 'widerrufen')
        self.assertFalse(diktat.ergebnis_roh)
        self.assertFalse(diktat.zusammenfassung)
        self.assertNotIn('Kunde will', str(self.protokoll.beschreibung))

    def test_nachweis_frist(self):
        Einwilligung = self.env[EINWILLIGUNG].sudo()
        abgelaufen = self._angewendet()
        mit_inhalt = self._angewendet(self.andere)
        frisch = self._angewendet(self.kunde.copy({'name': 'Dritter Kunde'}))
        # Inhalt des ersten gelöscht (Frist), Nachweisfrist dann abgelaufen
        abgelaufen.sudo()._inhalt_loeschen()
        gestern = fields.Date.today() - timedelta(days=1)
        (abgelaufen.einwilligung_id | mit_inhalt.einwilligung_id).sudo().write({'loeschen_ab': gestern})
        nachweise = {auftrag: auftrag.einwilligung_id for auftrag in (abgelaufen, mit_inhalt, frisch)}
        self.Auftrag._cron_aufbewahrung()
        # abgelaufen und ohne Inhalt: Nachweis und (leerer) Auftrag weg
        self.assertFalse(nachweise[abgelaufen].exists())
        self.assertFalse(abgelaufen.exists())
        # Transkript besteht noch: der Nachweis bleibt, solange es Daten dazu gibt
        self.assertTrue(nachweise[mit_inhalt].exists())
        # Frist noch nicht erreicht
        self.assertTrue(nachweise[frisch].exists())
        self.assertGreater(nachweise[frisch].loeschen_ab, fields.Date.today())
        self.assertEqual(Einwilligung.search_count([('id', '=', nachweise[abgelaufen].id)]), 0)
        self.assertTrue(self.env[AUFTRAG].search_count([('id', '=', mit_inhalt.id)]))

    # --- Aktivitäten aus Aufgabenvorschlägen ---

    def _mit_aktivitaeten(self):
        """Apply a job with two task activities created automatically, plus one unrelated activity
        at the contact; return ``(auftrag, erste, zweite, fremd)`` (activities as sudo)."""
        self.firma.wb_voip_transkript_aufgaben_automatisch = True
        self.fake.zusammenfassung = dict(self.fake.zusammenfassung, aufgaben=[
            {'titel': 'Angebot senden', 'notiz': '', 'faellig_in_tagen': 3, 'fuer': 'ich'},
            {'titel': 'Rückruf Montag', 'notiz': '', 'faellig_in_tagen': 5, 'fuer': 'ich'}])
        fremd = self.kunde.sudo().activity_schedule(
            'mail.mail_activity_data_todo', summary='Eigene Aufgabe', user_id=self.user_t.id)
        auftrag = self._angewendet()
        Aktivitaet = self.env['mail.activity'].sudo().with_context(active_test=False)
        erste = Aktivitaet.search([('summary', '=', 'Angebot senden')])
        zweite = Aktivitaet.search([('summary', '=', 'Rückruf Montag')])
        self.assertEqual(len(erste), 1)
        self.assertEqual(len(zweite), 1)
        self.assertEqual(auftrag.sudo().with_context(active_test=False).aufgaben_activity_ids, erste | zweite)
        # erste erledigt: Odoo 19 archiviert sie nur, der Text bleibt
        # erste erledigt: Odoo 19 archiviert sie nur und postet eine Nachricht mit ihrem Titel
        nachrichten, _neu = erste._action_done()
        self.assertTrue(erste.exists())
        self.assertFalse(erste.active)
        self.assertEqual(erste.wb_voip_transkript_erledigt_message_id, nachrichten)
        self.assertIn('Angebot senden', str(nachrichten.body) + str(nachrichten.preview))
        # fremde Aktivität erledigt: ihre Nachricht wird nie vermerkt
        fremd_nachricht, _neu = fremd._action_done()
        self.assertTrue(fremd_nachricht)
        self.assertFalse(fremd.wb_voip_transkript_erledigt_message_id)
        return auftrag, erste, zweite, fremd

    def test_loeschen_entfernt_aktivitaeten(self):
        auftrag, erste, zweite, fremd = self._mit_aktivitaeten()
        erledigt = erste.wb_voip_transkript_erledigt_message_id
        fremd_nachrichten = self.kunde.message_ids.filtered(lambda m: m.mail_activity_type_id) - erledigt
        self.assertTrue(fremd_nachrichten)
        self.kunde.with_user(self.user_tm).action_wb_voip_transkript_loeschen()
        # offene und erledigte (archivierte) Aktivitäten aus dem Auftrag samt Erledigt-Nachricht weg
        self.assertFalse(erste.exists())
        self.assertFalse(zweite.exists())
        self.assertFalse(erledigt.exists())
        # fremde Aktivität und ihre Nachricht bleiben
        self.assertTrue(fremd.exists())
        self.assertEqual(fremd_nachrichten.exists(), fremd_nachrichten)
        self.assertTrue(auftrag.inhalt_geloescht_am)

    def test_aufbewahrung_aktivitaeten(self):
        auftrag, erste, zweite, fremd = self._mit_aktivitaeten()
        erledigt = erste.wb_voip_transkript_erledigt_message_id
        fremd_nachrichten = self.kunde.message_ids.filtered(lambda m: m.mail_activity_type_id) - erledigt
        self.firma.wb_voip_transkript_aufbewahrung_monate = 6
        self._zurueck(auftrag, months=7)
        self.Auftrag._cron_aufbewahrung()
        self.assertTrue(auftrag.inhalt_geloescht_am)
        # erledigte samt Nachricht weg, offene bleibt (noch in Arbeit) und am Auftrag vermerkt
        self.assertFalse(erste.exists())
        self.assertFalse(erledigt.exists())
        self.assertTrue(zweite.exists())
        self.assertTrue(zweite.active)
        self.assertEqual(auftrag.sudo().with_context(active_test=False).aufgaben_activity_ids, zweite)
        self.assertTrue(fremd.exists())
        self.assertEqual(fremd_nachrichten.exists(), fremd_nachrichten)

    def test_nachweis_frist_loescht_offene_aktivitaeten(self):
        """Upper bound: once the consent record is due, suggestion activities go even if open, with
        their done messages, then the job, then the consent record."""
        auftrag, erste, zweite, fremd = self._mit_aktivitaeten()
        erledigt = erste.wb_voip_transkript_erledigt_message_id
        auftrag.sudo()._inhalt_loeschen()
        self.assertTrue(erste.exists())
        self.assertTrue(zweite.exists())
        nachweis = auftrag.einwilligung_id
        nachweis.sudo().write({'loeschen_ab': fields.Date.today() - timedelta(days=1)})
        self.Auftrag._cron_aufbewahrung()
        self.assertFalse(zweite.exists())
        self.assertFalse(erste.exists())
        self.assertFalse(erledigt.exists())
        self.assertFalse(auftrag.exists())
        self.assertFalse(nachweis.exists())
        self.assertTrue(fremd.exists())
