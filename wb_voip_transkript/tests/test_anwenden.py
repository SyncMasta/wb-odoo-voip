import base64
import json
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.wb_voip_transkript.models.auftrag_anwenden import (
    BLOCK_ENTFERNEN, BUS_FERTIG, MAX_TRANSKRIPT_BYTES, MAX_ZUSAMMENFASSUNG_ZEICHEN)

from .fake_adapter import CODE_ZUSAMMENFASSER
from .test_ablauf import AUFTRAG, LOGGER, AblaufBasis

TITEL = 'AI summary (generated automatically, please review)'
PROTOKOLL = 'wb.voip.protokoll'


@tagged('wb_voip_transkript', 'post_install', '-at_install')
class TestAnwenden(AblaufBasis):
    """Applying the result at the call log, task suggestions (spec 9 steps 7–8, 12, 14.3, 14.8)."""

    def setUp(self):
        super().setUp()
        # Aktivitäten und Notizen am Kontakt verlangen Schreibrecht am Kontakt
        self.user_t.group_ids = [(4, self.env.ref('base.group_partner_manager').id)]
        self.protokoll = self.env[PROTOKOLL].sudo().create({
            'anruf_id': self.anruf.id, 'user_id': self.user_t.id, 'partner_id': self.kunde.id,
            'richtung': 'ausgehend', 'beschreibung': '<p>Notiz vom Benutzer</p>'})
        self.anruf.sudo().protokoll_id = self.protokoll

    def _mit_zusammenfasser(self):
        zusammenfasser = self.env['wb.voip.transkript.anbieter'].create({
            'name': 'Test Zusammenfasser', 'art': 'zusammenfassung', 'company_id': self.firma.id,
            'code': CODE_ZUSAMMENFASSER})
        self.firma.wb_voip_transkript_zusammenfasser_id = zusammenfasser
        return zusammenfasser

    def _block_anzahl(self, auftrag, protokoll=None):
        return str((protokoll or self.protokoll).beschreibung or '').count(
            'id="wb_voip_transkript_%d"' % auftrag.id)

    def _anhaenge(self, res_model, res_id):
        return self.env['ir.attachment'].search([
            ('res_model', '=', res_model), ('res_id', '=', res_id), ('res_field', '=', False)])

    def _aufgaben_aktivitaeten(self, titel='Angebot senden'):
        return self.env['mail.activity'].search([('summary', '=', titel)])

    def _texte(self, datensatz):
        return [str(nachricht.body) for nachricht in datensatz.message_ids]

    # --- Ergebnis am Protokoll ---

    def test_anwenden_haengt_an(self):
        self._mit_zusammenfasser()
        auftrag = self._aufnehmen()
        with patch.object(type(self.env['res.users']), '_bus_send', autospec=True) as senden:
            self._crons()
        self.assertEqual(auftrag.zustand, 'angewendet')
        self.assertEqual(auftrag.protokoll_id, self.protokoll)
        beschreibung = str(self.protokoll.beschreibung)
        # vorhandene Beschreibung bleibt, Block steht darunter, genau einmal
        self.assertIn('Notiz vom Benutzer', beschreibung)
        self.assertLess(beschreibung.index('Notiz vom Benutzer'), beschreibung.index(TITEL))
        self.assertEqual(self._block_anzahl(auftrag), 1)
        self.assertIn('Kurz besprochen', beschreibung)
        # Transkript als Klartext-Anhang am Protokoll, Sprecher mit Namen und Zeitstempel
        anhang, = self._anhaenge(PROTOKOLL, self.protokoll.id)
        self.assertEqual(auftrag.transkript_attachment_id, anhang)
        datum = fields.Datetime.context_timestamp(auftrag.with_context(tz=self.user_t.tz), auftrag.create_date).date()
        self.assertEqual(anhang.name, 'transkript-%s-%d.txt' % (datum.isoformat(), auftrag.id))
        self.assertEqual(anhang.mimetype, 'text/plain')
        text = anhang.raw.decode()
        self.assertIn('[00:00] Transkript Benutzer: Guten Tag', text)
        self.assertIn('[00:02] Kunde Muster: Hallo', text)
        # verschlüsseltes Rohergebnis nach dem Anwenden gelöscht (Datensparsamkeit)
        self.assertFalse(auftrag.ergebnis_roh)
        # Bus an den Besitzer nur mit Kennungen, ohne Inhalt
        fertig = [aufruf.args for aufruf in senden.call_args_list if aufruf.args[1] == BUS_FERTIG]
        self.assertEqual(len(fertig), 1)
        benutzer, _kanal, nutzlast = fertig[0]
        self.assertEqual(benutzer, self.user_t)
        self.assertEqual(nutzlast, {'auftrag_id': auftrag.id, 'protokoll_id': self.protokoll.id})
        # zweites Anwenden: weiterhin ein Block, ein Anhang, keine neuen Notizen
        nachrichten = len(self.protokoll.message_ids)
        auftrag._anwenden()
        self.assertEqual(self._block_anzahl(auftrag), 1)
        self.assertEqual(len(self._anhaenge(PROTOKOLL, self.protokoll.id)), 1)
        self.assertEqual(len(self.protokoll.message_ids), nachrichten)
        # Text des Benutzers nach dem Block bleibt beim erneuten Anwenden stehen
        self.protokoll.beschreibung = str(self.protokoll.beschreibung) + '<p>Nachtrag</p>'
        auftrag._anwenden()
        self.assertIn('Nachtrag', str(self.protokoll.beschreibung))
        self.assertEqual(self._block_anzahl(auftrag), 1)

    def test_anwenden_doppelt_idempotent(self):
        """Spec 14.3: apply twice (cron again, webhook race, state reset) → one attachment, one
        summary block, no duplicate activities or notes."""
        self._mit_zusammenfasser()
        self.firma.wb_voip_transkript_aufgaben_automatisch = True
        auftrag = self._aufnehmen()
        self._crons()
        self.assertEqual(auftrag.zustand, 'angewendet')
        nachrichten = {datensatz: len(datensatz.message_ids) for datensatz in (self.protokoll, self.kunde)}
        self.assertEqual(len(self._aufgaben_aktivitaeten()), 1)
        # Cron nochmal, Webhook nach dem Cron und Zustand zurück (zweiter Durchlauf)
        self.Auftrag._cron_anwenden()
        auftrag._webhook_eingang(auftrag.extern_id)
        auftrag.write({'zustand': 'zusammengefasst', 'naechster_versuch': False})
        self.Auftrag._cron_anwenden()
        self.assertEqual(auftrag.zustand, 'angewendet')
        self.assertEqual(self._block_anzahl(auftrag), 1)
        self.assertEqual(len(self._anhaenge(PROTOKOLL, self.protokoll.id)), 1)
        self.assertEqual(len(self._aufgaben_aktivitaeten()), 1)
        for datensatz, anzahl in nachrichten.items():
            self.assertEqual(len(datensatz.message_ids), anzahl, datensatz._name)
        # der Inhalt des Transkripts bleibt auch nach dem Löschen des Rohergebnisses im Block
        self.assertIn('Guten Tag', str(self.protokoll.beschreibung))

    def test_ergebnis_wird_bereinigt(self):
        """Review focus 3: script removed from the summary, transcript escaped in HTML and
        verbatim in the attachment, sizes capped with a notice."""
        self._mit_zusammenfasser()
        self.fake.zusammenfassung = dict(self.fake.zusammenfassung, zusammenfassung_html=(
            '<p>Gut</p><script>alert(1)</script><img src="x" onerror="alert(2)">'))
        self.fake.ergebnis['segmente'] = [
            {'spur': '1', 'start': 0.0, 'ende': 2.0, 'text': 'Preis <b>fett</b> & <script>x</script>'}]
        self.fake.ergebnis['text'] = 'Preis <b>fett</b> & <script>x</script>'
        auftrag = self._aufnehmen()
        self._crons()
        beschreibung = str(self.protokoll.beschreibung)
        self.assertIn('Gut', beschreibung)
        self.assertNotIn('<script', beschreibung)
        self.assertNotIn('onerror', beschreibung)
        self.assertNotIn('<b>fett</b>', beschreibung)
        self.assertIn('&lt;b&gt;fett&lt;/b&gt;', beschreibung)
        text = auftrag.transkript_attachment_id.raw.decode()
        self.assertIn('Kunde Muster: Preis <b>fett</b> & <script>x</script>', text)
        # Chatter-Notizen escaped
        for body in self._texte(self.protokoll):
            self.assertNotIn('<b>fett</b>', body)
            self.assertNotIn('<script', body)

        # 3 MB Transkript → höchstens 2 MB mit Hinweis; Zusammenfassung über 50 000 Zeichen gekürzt
        zweiter = self.env['wb.voip.transkript.auftrag'].sudo().create({
            'anruf_id': self.anruf.id, 'user_id': self.user_t.id, 'partner_id': self.kunde.id,
            'company_id': self.firma.id, 'art': 'gespraech', 'anbieter_id': self.anbieter.id,
            'zustand': 'zusammengefasst', 'zusammenfassung': '<p>%s</p>' % ('q' * 60000)})
        zweiter._ergebnis_speichern({
            'sprache': 'de', 'text': '',
            'segmente': [{'spur': '0', 'start': float(i), 'ende': i + 1.0, 'text': 'ä' * 500}
                         for i in range(3000)]})
        self.Auftrag._cron_anwenden()
        self.assertEqual(zweiter.zustand, 'angewendet')
        roh = zweiter.transkript_attachment_id.raw
        self.assertLessEqual(len(roh), MAX_TRANSKRIPT_BYTES)
        self.assertGreater(len(roh), MAX_TRANSKRIPT_BYTES - 10000)
        self.assertIn('Transcript shortened', roh.decode())
        beschreibung = str(self.protokoll.beschreibung)
        self.assertIn('Summary shortened', beschreibung)
        self.assertLess(beschreibung.count('q'), MAX_ZUSAMMENFASSUNG_ZEICHEN + 1)
        self.assertGreater(beschreibung.count('q'), MAX_ZUSAMMENFASSUNG_ZEICHEN - 100)
        self.assertLessEqual(len(zweiter.zusammenfassung), MAX_ZUSAMMENFASSUNG_ZEICHEN + 500)

    def test_ki_kennzeichnung_fest(self):
        # ohne Zusammenfasser: nur das Transkript, Kennzeichnung trotzdem im Block
        auftrag = self._aufnehmen()
        self._crons()
        self.assertEqual(auftrag.zustand, 'angewendet')
        self.assertFalse(auftrag.zusammenfassung)
        beschreibung = str(self.protokoll.beschreibung)
        self.assertEqual(self._block_anzahl(auftrag), 1)
        self.assertIn(TITEL, beschreibung)
        self.assertIn('Summary not available', beschreibung)
        self.assertTrue(auftrag.transkript_attachment_id)

    def test_keine_sprache(self):
        self._mit_zusammenfasser()
        self.fake.ergebnis['segmente'] = [{'spur': '0', 'start': 0.0, 'ende': 1.0, 'text': '  '}]
        self.fake.ergebnis['text'] = ''
        auftrag = self._aufnehmen()
        self._crons()
        self.assertEqual(auftrag.zustand, 'angewendet')
        self.assertFalse(self.fake.aufrufe['zusammenfassen'])
        beschreibung = str(self.protokoll.beschreibung)
        self.assertIn(TITEL, beschreibung)
        self.assertIn('No speech detected', beschreibung)
        self.assertNotIn('Summary not available', beschreibung)
        self.assertFalse(auftrag.transkript_attachment_id)
        # auch eine Zusammenfassung des Anbieters wird ohne Sprache nicht übernommen
        zweiter = self._aufnehmen()
        self.Auftrag._cron_senden()
        self.Auftrag._cron_abholen()
        zweiter.write({'zustand': 'zusammengefasst', 'zusammenfassung': '<p>Erfunden</p>',
                       'aufgaben_json': json.dumps([{'titel': 'Erfunden', 'notiz': '',
                                                     'faellig_in_tagen': 0, 'fuer': 'ich'}])})
        self.firma.wb_voip_transkript_aufgaben_automatisch = True
        self.Auftrag._cron_anwenden()
        self.assertEqual(zweiter.zustand, 'angewendet')
        self.assertNotIn('Erfunden', str(self.protokoll.beschreibung))
        self.assertFalse(self._aufgaben_aktivitaeten('Erfunden'))

    def test_protokoll_geloescht(self):
        self._mit_zusammenfasser()
        auftrag = self._aufnehmen()
        self.protokoll.unlink()
        with mute_logger(LOGGER):
            self._crons()
        self.assertEqual(auftrag.zustand, 'angewendet')
        self.assertFalse(auftrag.protokoll_id)
        # Transkript am Anruf, Zusammenfassung als Notiz am Auftrag
        anhang, = self._anhaenge('wb.voip.anruf', self.anruf.id)
        self.assertEqual(auftrag.transkript_attachment_id, anhang)
        self.assertTrue(any(TITEL in body and 'Kurz besprochen' in body for body in self._texte(auftrag)))
        # nochmal: kein zweiter Anhang, keine zweite Notiz
        notizen = len(auftrag.message_ids)
        auftrag._anwenden()
        self.assertEqual(len(self._anhaenge('wb.voip.anruf', self.anruf.id)), 1)
        self.assertEqual(len(auftrag.message_ids), notizen)

    def test_chatter_kontakt_ohne_inhalt(self):
        self._mit_zusammenfasser()
        auftrag = self._aufnehmen()
        vorher = len(self.kunde.message_ids)
        self._crons()
        self.assertEqual(auftrag.zustand, 'angewendet')
        neu = self.kunde.message_ids[:len(self.kunde.message_ids) - vorher]
        self.assertEqual(len(neu), 1)
        self.assertNotIn('Kurz besprochen', str(neu.body))
        self.assertNotIn('Guten Tag', str(neu.body))
        self.assertIn('data-oe-model="%s"' % PROTOKOLL, str(neu.body).replace("'", '"'))
        # am Protokoll: gekürzte Zusammenfassung mit Verweis auf den Anhang, feste KI-Kennzeichnung
        # wie im Block (Review M2)
        notiz, = [body for body in self._texte(self.protokoll) if 'Kurz besprochen' in body]
        self.assertIn(TITEL, notiz)

    def test_block_bleibt_beim_speichern(self):
        """Review I1: a form opened before the result arrived saves a description without the
        section; the server keeps the section (once) and the user's edit. Only the context flag
        removes it."""
        self._mit_zusammenfasser()
        auftrag = self._aufnehmen()
        self._crons()
        self.assertEqual(self._block_anzahl(auftrag), 1)
        als_t = self.protokoll.with_user(self.user_t)
        als_t.write({'beschreibung': '<p>Notiz vom Benutzer, ergänzt</p>'})
        beschreibung = str(self.protokoll.beschreibung)
        self.assertIn('ergänzt', beschreibung)
        self.assertEqual(self._block_anzahl(auftrag), 1)
        self.assertIn('Kurz besprochen', beschreibung)
        self.assertLess(beschreibung.index('ergänzt'), beschreibung.index(TITEL))
        # leere Beschreibung: Block bleibt
        als_t.write({'beschreibung': False})
        self.assertEqual(self._block_anzahl(auftrag), 1)
        # Block mitgeschickt (normales Speichern): unverändert genau einmal
        als_t.write({'beschreibung': str(self.protokoll.beschreibung) + '<p>Nachtrag</p>'})
        self.assertEqual(self._block_anzahl(auftrag), 1)
        self.assertIn('Nachtrag', str(self.protokoll.beschreibung))
        # mehrere Protokolle zugleich: nur das mit Block bekommt ihn zurück
        anderes = self.env[PROTOKOLL].sudo().create({
            'anruf_id': self._anruf(self.user_t).id, 'user_id': self.user_t.id, 'richtung': 'ausgehend'})
        (self.protokoll | anderes).write({'beschreibung': '<p>Sammel</p>'})
        self.assertEqual(self._block_anzahl(auftrag), 1)
        self.assertEqual(self._block_anzahl(auftrag, anderes), 0)
        self.assertIn('Sammel', str(anderes.beschreibung))
        # mit dem Schalter (Löschen, Ersetzen beim Anwenden): Block entfernt
        als_t.with_context(**{BLOCK_ENTFERNEN: True}).write({'beschreibung': '<p>Ohne</p>'})
        self.assertEqual(self._block_anzahl(auftrag), 0)
        self.assertNotIn(TITEL, str(self.protokoll.beschreibung))

    def test_notiz_nur_mit_recht_zum_posten(self):
        """Review M1: notes at the record of the call and the contact only if the owner may post
        there (Odoo's ``_mail_post_access``, default write); read access is not enough."""
        self._mit_zusammenfasser()
        self.user_t.group_ids = [(3, self.env.ref('base.group_partner_manager').id)]
        firma_kontakt = self.env['res.partner'].create({'name': 'Firma Muster', 'is_company': True})
        self.protokoll.write({'res_model': 'res.partner', 'res_id': firma_kontakt.id})
        for partner in (self.kunde, firma_kontakt):
            self.assertTrue(partner.with_user(self.user_t).has_access('read'))
            self.assertFalse(partner.with_user(self.user_t).has_access('write'))
        vorher = {partner: len(partner.message_ids) for partner in (self.kunde, firma_kontakt)}
        auftrag = self._aufnehmen()
        self._crons()
        self.assertEqual(auftrag.zustand, 'angewendet')
        for partner, anzahl in vorher.items():
            self.assertEqual(len(partner.message_ids), anzahl, partner.name)
        # am Protokoll steht die Notiz trotzdem
        self.assertTrue(any(TITEL in body for body in self._texte(self.protokoll)))

    def test_chatter_notiz_gekuerzt(self):
        self._mit_zusammenfasser()
        self.fake.zusammenfassung = dict(self.fake.zusammenfassung,
                                         zusammenfassung_html='<p>%s</p>' % ('z' * 2000))
        self._aufnehmen()
        self._crons()
        notiz = [body for body in self._texte(self.protokoll) if 'zzz' in body]
        self.assertEqual(len(notiz), 1)
        self.assertLessEqual(notiz[0].count('z'), 500)

    # --- Aufgaben ---

    def test_aufgaben_nur_vorschlag(self):
        self._mit_zusammenfasser()
        auftrag = self._aufnehmen()
        self._crons()
        # Standard: nur Vorschlag
        self.assertFalse(self._aufgaben_aktivitaeten())
        als_t = auftrag.with_user(self.user_t)
        self.assertEqual(als_t.wb_voip_transkript_aufgaben_anlegen([0]), 1)
        aktivitaet, = self._aufgaben_aktivitaeten()
        # Ziel ohne zugeordneten Datensatz: der Kontakt; Fälligkeit ab dem Anruf
        self.assertEqual((aktivitaet.res_model, aktivitaet.res_id), ('res.partner', self.kunde.id))
        self.assertEqual(aktivitaet.user_id, self.user_t)
        datum = fields.Datetime.context_timestamp(auftrag.with_context(tz=self.user_t.tz), auftrag.create_date).date()
        self.assertEqual(aktivitaet.date_deadline, datum + timedelta(days=3))
        aufgabe, = json.loads(auftrag.aufgaben_json)
        self.assertEqual(aufgabe['kennung'], '%d:0' % auftrag.id)
        # nochmal: keine zweite Aktivität
        self.assertEqual(als_t.wb_voip_transkript_aufgaben_anlegen([0]), 0)
        self.assertEqual(len(self._aufgaben_aktivitaeten()), 1)
        # Eingaben prüfen
        for falsch in ([5], [-1], ['0'], [True], 0, None):
            with self.subTest(falsch=falsch), self.assertRaises(UserError):
                als_t.wb_voip_transkript_aufgaben_anlegen(falsch)
        # fremder Benutzer: kein Zugriff; Manager darf
        fremd = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Transkript Benutzer 3', 'login': 'wb_voip_transkript_t3',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id,
                                  self.env.ref('wb_voip_transkript.group_wb_voip_transkript_user').id])]})
        with self.assertRaises(AccessError):
            auftrag.with_user(fremd).wb_voip_transkript_aufgaben_anlegen([0])
        self.assertEqual(auftrag.with_user(self.user_tm).wb_voip_transkript_aufgaben_anlegen([0]), 0)

    # --- Teilaufnahme (I-4, Spec 9.5, 12) ---

    def _anhang_text(self, auftrag):
        return auftrag.transkript_attachment_id.raw.decode()

    def test_teilaufnahme_nach_abbruch_gekennzeichnet(self):
        self._mit_zusammenfasser()
        auftrag = self._aufnehmen(ende=False)
        # Tab geschlossen: 5 min ohne Stück, der Server beendet die Aufnahme
        auftrag.letztes_stueck_am = fields.Datetime.now() - timedelta(minutes=6)
        self.Auftrag._cron_abbruch()
        self.assertEqual(auftrag.ende_grund, 'abbruch')
        self._crons()
        self.assertEqual(auftrag.zustand, 'angewendet')
        hinweis = 'Partial recording (no audio received for several minutes (browser closed?))'
        self.assertIn(hinweis, self._anhang_text(auftrag).partition('\n\n')[0])
        self.assertIn(hinweis, str(self.protokoll.beschreibung))

    def test_teilaufnahme_gruende(self):
        Anruf = self.env['wb.voip.anruf'].with_user(self.user_t)
        for grund, teil in (('aufgelegt', False), ('stopp', False), ('max_dauer', True),
                            ('upload_fehler', True), ('konferenz', True)):
            with self.subTest(grund=grund):
                auftrag = self._aufnehmen(ende=False)
                Anruf.wb_voip_transkript_ende(auftrag.id, grund)
                self.assertEqual(auftrag.ende_grund, grund)
                self._crons()
                self.assertEqual(auftrag.zustand, 'angewendet')
                kopf = self._anhang_text(auftrag).partition('\n\n')[0]
                block = str(self.protokoll.beschreibung).split('id="wb_voip_transkript_%d"' % auftrag.id)[1]
                self.assertEqual('Partial recording' in kopf, teil)
                self.assertEqual('Partial recording' in block.split('</div>')[0], teil)
        # ende_grund schreibt nur der Server
        with self.assertRaises(AccessError):
            auftrag.with_user(self.user_t).write({'ende_grund': 'aufgelegt'})

    def test_luecken_im_ergebnis(self):
        auftrag = self._aufnehmen((('0', 0), ('0', 2), ('1', 0)))
        self.assertEqual(auftrag.luecken, '1')
        self._crons()
        self.assertIn('Parts of the recording are missing.', self._anhang_text(auftrag))
        self.assertIn('Parts of the recording are missing.', str(self.protokoll.beschreibung))
        self.assertNotIn('Partial recording', self._anhang_text(auftrag))

    def test_aufgaben_ohne_lizenz_erlaubt(self):
        # Entscheidung 06.12.2026: Begonnenes läuft ohne gültige VTRS-Lizenz zu Ende (Ergebnisansicht,
        # Vorschläge übernehmen); neue Aufnahmen bleiben gesperrt
        self._mit_zusammenfasser()
        auftrag = self._aufnehmen()
        self._crons()
        self._lizenz_vtrs(False)
        ergebnisse = self.protokoll.with_user(self.user_t).wb_voip_transkript_ergebnisse()
        self.assertEqual([ergebnis['id'] for ergebnis in ergebnisse], [auftrag.id])
        self.assertEqual(auftrag.with_user(self.user_t).wb_voip_transkript_aufgaben_anlegen([0]), 1)
        self.assertEqual(len(self._aufgaben_aktivitaeten()), 1)
        with self.assertRaises(UserError):
            self.anruf.with_user(self.user_t).wb_voip_transkript_starten('zugestimmt')

    def test_aufgaben_erst_nach_anwenden(self):
        self._mit_zusammenfasser()
        auftrag = self._aufnehmen()
        self.Auftrag._cron_senden()
        self.Auftrag._cron_abholen()
        self.Auftrag._cron_zusammenfassen()
        self.assertEqual(auftrag.zustand, 'zusammengefasst')
        with self.assertRaises(UserError):
            auftrag.with_user(self.user_t).wb_voip_transkript_aufgaben_anlegen([0])

    def test_aufgaben_automatisch(self):
        self._mit_zusammenfasser()
        self.firma.wb_voip_transkript_aufgaben_automatisch = True
        self.fake.zusammenfassung = dict(self.fake.zusammenfassung, aufgaben=[
            {'titel': 'Angebot senden', 'notiz': 'bis <b>Freitag</b>', 'faellig_in_tagen': 3, 'fuer': 'ich'},
            {'titel': 'Rückruf Technik', 'notiz': '', 'faellig_in_tagen': 0, 'fuer': 'kollege'},
        ])
        auftrag = self._aufnehmen()
        self._crons()
        angebot, = self._aufgaben_aktivitaeten()
        rueckruf, = self._aufgaben_aktivitaeten('Rückruf Technik')
        self.assertNotIn('<b>', str(angebot.note))
        self.assertIn('colleague', str(rueckruf.note))
        self.assertEqual({a['kennung'] for a in json.loads(auftrag.aufgaben_json)},
                         {'%d:0' % auftrag.id, '%d:1' % auftrag.id})
        # zweiter Lauf: keine Doppel
        auftrag._anwenden()
        self.assertEqual(auftrag.with_user(self.user_t).wb_voip_transkript_aufgaben_anlegen([0, 1]), 0)
        self.assertEqual(len(self._aufgaben_aktivitaeten()), 1)
        self.assertEqual(len(self._aufgaben_aktivitaeten('Rückruf Technik')), 1)

    def test_aufgaben_ziel_datensatz(self):
        """The record of the call log is the target if the owner may schedule activities there
        (``crm.lead`` through ``wb_voip_transkript_crm``); else the contact."""
        self._mit_zusammenfasser()
        firma_kontakt = self.env['res.partner'].create({'name': 'Firma Muster', 'is_company': True})
        self.protokoll.write({'res_model': 'res.partner', 'res_id': firma_kontakt.id})
        auftrag = self._aufnehmen()
        self._crons()
        self.assertEqual(auftrag._ziel_fuer_aufgaben(), firma_kontakt)
        # ohne Zugriff des Besitzers auf den Datensatz: der Kontakt
        with patch.object(type(auftrag), '_darf_aktivitaet', autospec=True,
                          side_effect=lambda selbst, ziel: ziel == self.kunde):
            self.assertEqual(auftrag._ziel_fuer_aufgaben(), self.kunde)
        # weder Datensatz noch Kontakt: das Protokoll
        with patch.object(type(auftrag), '_darf_aktivitaet', autospec=True, return_value=False):
            self.assertEqual(auftrag._ziel_fuer_aufgaben(), self.protokoll)

    # --- Ergebnisansicht ---

    def test_ergebnisse_fuer_ansicht(self):
        self._mit_zusammenfasser()
        auftrag = self._aufnehmen()
        als_t = self.protokoll.with_user(self.user_t)
        # vor dem Anwenden: Auftrag sichtbar, keine Aufgaben
        eintrag, = als_t.wb_voip_transkript_ergebnisse()
        self.assertEqual((eintrag['id'], eintrag['zustand'], eintrag['aufgaben']), (auftrag.id, 'hochgeladen', []))
        self.assertFalse(eintrag['darf_anlegen'])
        self._crons()
        eintrag, = als_t.wb_voip_transkript_ergebnisse()
        self.assertTrue(eintrag['darf_anlegen'])
        self.assertEqual(eintrag['aufgaben'], [{'index': 0, 'titel': 'Angebot senden', 'notiz': '',
                                                'faellig_in_tagen': 3, 'fuer': 'ich', 'angelegt': False}])
        auftrag.with_user(self.user_t).wb_voip_transkript_aufgaben_anlegen([0])
        eintrag, = als_t.wb_voip_transkript_ergebnisse()
        self.assertTrue(eintrag['aufgaben'][0]['angelegt'])
        # ohne Transkript-Rolle: nichts (kein Fehler)
        self.protokoll.sudo().user_id = self.user_a
        self.assertEqual(self.protokoll.with_user(self.user_a).wb_voip_transkript_ergebnisse(), [])
        # Inhalte des Transkripts liefert die Ansicht nie aus
        self.assertNotIn('Guten Tag', str(als_t.sudo().wb_voip_transkript_ergebnisse()))

    def test_ergebnis_widget_in_formularen(self):
        for xmlid in ('wb_voip.wb_voip_protokoll_view_form', 'wb_voip.wb_voip_protokoll_view_form_popup'):
            with self.subTest(xmlid=xmlid):
                arch = self.env[PROTOKOLL].get_view(self.env.ref(xmlid).id, 'form')['arch']
                self.assertIn('wb_voip_transkript_ergebnis', arch)

    def test_anhang_base64_lesbar_fuer_besitzer(self):
        self._mit_zusammenfasser()
        auftrag = self._aufnehmen()
        self._crons()
        anhang = auftrag.transkript_attachment_id.with_user(self.user_t)
        self.assertIn('Guten Tag', base64.b64decode(anhang.datas).decode())
