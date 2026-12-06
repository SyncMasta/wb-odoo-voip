from unittest.mock import patch

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.wb_voip_transkript.models import MAX_DAUER_MIN_STANDARD, STUECK_S

from .fake_adapter import CODE_ZUSAMMENFASSER
from .test_ablauf import LOGGER, AblaufBasis

PROTOKOLL = 'wb.voip.protokoll'
TITEL = 'AI summary (generated automatically, please review)'


@tagged('wb_voip_transkript', 'post_install', '-at_install')
class TestDiktat(AblaufBasis):
    """Dictation at the call log: own voice only, no consent, applied after confirmation (spec 9
    "Diktat", 11)."""

    def setUp(self):
        super().setUp()
        # Notizen und Aktivitäten am Kontakt verlangen Schreibrecht am Kontakt
        self.user_t.group_ids = [(4, self.env.ref('base.group_partner_manager').id)]
        self.protokoll = self.env[PROTOKOLL].sudo().create({
            'user_id': self.user_t.id, 'partner_id': self.kunde.id, 'richtung': 'ausgehend',
            'beschreibung': '<p>Notiz vom Benutzer</p>'})
        # Diktat: eine gemischte Spur „m“ mit der eigenen Stimme
        self.fake.ergebnis = {
            'sprache': 'de',
            'segmente': [{'spur': 'm', 'start': 0.0, 'ende': 3.0, 'text': 'Kunde will ein Angebot'}],
            'text': 'Kunde will ein Angebot',
        }
        zusammenfasser = self.env['wb.voip.transkript.anbieter'].create({
            'name': 'Test Zusammenfasser', 'art': 'zusammenfassung', 'company_id': self.firma.id,
            'code': CODE_ZUSAMMENFASSER})
        self.firma.wb_voip_transkript_zusammenfasser_id = zusammenfasser

    def _starten(self, protokoll=None, user=None):
        return (protokoll or self.protokoll).with_user(user or self.user_t).wb_voip_transkript_diktat_starten()

    def _diktate(self, protokoll=None):
        return self.Auftrag.search([('protokoll_id', '=', (protokoll or self.protokoll).id),
                                    ('art', '=', 'diktat')])

    def _diktieren(self):
        """Start a dictation as ``user_t``, upload one chunk, stop it and run the crons."""
        ergebnis = self._starten()
        status = self.Auftrag.with_user(self.user_t)._stueck_annehmen(
            ergebnis['auftrag_id'], ergebnis['token'], 0, 'm', b'ton-m-0')
        self.assertEqual(status, 200)
        self.env['wb.voip.anruf'].with_user(self.user_t).wb_voip_transkript_ende(ergebnis['auftrag_id'], 'stopp')
        auftrag = self.Auftrag.browse(ergebnis['auftrag_id'])
        self.assertEqual(auftrag.zustand, 'hochgeladen')
        self._crons()
        return auftrag

    def _ansicht(self, user=None):
        return self.protokoll.with_user(user or self.user_t).wb_voip_transkript_ergebnisse()

    def _uebernehmen(self, auftrag, user=None):
        return auftrag.with_user(user or self.user_t).wb_voip_transkript_diktat_uebernehmen()

    # --- Start ---

    def test_diktat_ohne_einwilligung_moeglich(self):
        # Kontakt hat Gesprächsaufnahmen abgelehnt: das Diktat nimmt nur die eigene Stimme auf
        self.kunde.wb_voip_aufnahme_einwilligung = 'abgelehnt'
        nachweise = self.env['wb.voip.transkript.einwilligung'].search_count([])
        ergebnis = self._starten()
        self.assertEqual(set(ergebnis), {'auftrag_id', 'token', 'format', 'stueck_s', 'max_dauer_s'})
        self.assertEqual(ergebnis['format'], 'mix')
        self.assertEqual(ergebnis['stueck_s'], STUECK_S)
        self.assertEqual(ergebnis['max_dauer_s'], MAX_DAUER_MIN_STANDARD * 60)
        auftrag = self._diktate()
        self.assertEqual(auftrag.id, ergebnis['auftrag_id'])
        self.assertEqual((auftrag.art, auftrag.format, auftrag.kanaele, auftrag.zustand),
                         ('diktat', 'mix', 1, 'aufnahme'))
        self.assertEqual((auftrag.user_id, auftrag.partner_id, auftrag.anbieter_id),
                         (self.user_t, self.kunde, self.anbieter))
        self.assertFalse(auftrag.einwilligung_id)
        self.assertFalse(auftrag.anruf_id)
        self.assertEqual(self.env['wb.voip.transkript.einwilligung'].search_count([]), nachweise)
        # nur die gemischte Spur „m“ wird angenommen
        Auftrag = self.Auftrag.with_user(self.user_t)
        self.assertEqual(Auftrag._stueck_annehmen(auftrag.id, ergebnis['token'], 0, '0', b'x'), 400)
        self.assertEqual(Auftrag._stueck_annehmen(auftrag.id, ergebnis['token'], 0, 'm', b'x'), 200)

    def test_diktat_zweimal_selber_auftrag(self):
        erst = self._starten()
        zweit = self._starten()
        self.assertEqual(erst['auftrag_id'], zweit['auftrag_id'])
        self.assertNotEqual(erst['token'], zweit['token'])
        self.assertEqual(len(self._diktate()), 1)
        # nach dem Ende entsteht ein neues Diktat
        self.env['wb.voip.anruf'].with_user(self.user_t).wb_voip_transkript_ende(zweit['auftrag_id'], 'stopp')
        self.assertNotEqual(self._starten()['auftrag_id'], erst['auftrag_id'])

    def test_diktat_fremdes_protokoll(self):
        fremd = self.env[PROTOKOLL].sudo().create({'user_id': self.user_a.id, 'richtung': 'eingehend'})
        with self.assertRaises(AccessError):
            self._starten(protokoll=fremd)
        self.assertFalse(self._diktate(fremd))

    def test_diktat_ohne_vtrs(self):
        self._lizenz_vtrs(gueltig=False)
        with self.assertRaises(UserError):
            self._starten()
        self.assertFalse(self._diktate())

    def test_diktat_ohne_transkript_gruppe(self):
        protokoll = self.env[PROTOKOLL].sudo().create({'user_id': self.user_a.id, 'richtung': 'eingehend'})
        with self.assertRaises(AccessError):
            self._starten(protokoll=protokoll, user=self.user_a)
        self.assertFalse(self._diktate(protokoll))

    def test_diktat_bedingungen(self):
        # ohne Freigabe (AI Act Art. 4), ohne Pflichtangaben der Firma, ohne Anbieter: abgewiesen
        self.user_t.wb_voip_transkript_freigabe = False
        with self.assertRaises(UserError):
            self._starten()
        self.user_t.wb_voip_transkript_freigabe = True
        self.firma.wb_voip_transkript_datenschutz_url = False
        with self.assertRaises(UserError):
            self._starten()
        self.firma.wb_voip_transkript_datenschutz_url = 'https://firma.example/datenschutz'
        self.anbieter.api_key = False
        with self.assertRaises(UserError):
            self._starten()
        self.assertFalse(self._diktate())

    # --- Ergebnis erst nach Bestätigung ---

    def test_diktat_ergebnis_erst_nach_bestaetigung(self):
        self.firma.wb_voip_transkript_aufgaben_automatisch = True
        auftrag = self._diktieren()
        # ausgewertet, aber nicht übernommen: Beschreibung, Anhänge, Notizen und Aufgaben unberührt
        self.assertEqual(auftrag.zustand, 'zusammengefasst')
        self.assertNotIn(TITEL, str(self.protokoll.beschreibung))
        self.assertFalse(auftrag.transkript_attachment_id)
        self.assertFalse(self.env['mail.activity'].search([('summary', '=', 'Angebot senden')]))
        nachrichten = len(self.protokoll.message_ids)
        # der Cron übernimmt das Diktat auch später nicht von selbst
        self.Auftrag._cron_anwenden()
        self.assertEqual(auftrag.zustand, 'zusammengefasst')
        # Ergebnisansicht: Vorschau nur für den Diktierenden
        ansicht, = self._ansicht()
        self.assertEqual((ansicht['id'], ansicht['art'], ansicht['darf_uebernehmen']), (auftrag.id, 'diktat', True))
        self.assertIn('Kurz besprochen', ansicht['vorschau']['zusammenfassung'])
        self.assertEqual(ansicht['vorschau']['anfang'], ['[00:00] Transkript Benutzer: Kunde will ein Angebot'])
        self.assertFalse(ansicht['darf_anlegen'])
        # Übernehmen: Block in der Beschreibung, Anhang, Notiz; automatische Aufgabe erst jetzt
        self.assertEqual(self._uebernehmen(auftrag), {'zustand': 'angewendet'})
        self.assertEqual(auftrag.zustand, 'angewendet')
        self.assertTrue(auftrag.bestaetigt_am)
        beschreibung = str(self.protokoll.beschreibung)
        self.assertIn('Notiz vom Benutzer', beschreibung)
        self.assertIn(TITEL, beschreibung)
        self.assertIn('Kurz besprochen', beschreibung)
        self.assertIn('[00:00] Transkript Benutzer: Kunde will ein Angebot', auftrag.transkript_attachment_id.raw.decode())
        self.assertGreater(len(self.protokoll.message_ids), nachrichten)
        self.assertEqual(len(self.env['mail.activity'].search([('summary', '=', 'Angebot senden')])), 1)
        self.assertFalse(auftrag.ergebnis_roh)
        # danach keine Vorschau mehr; nochmal übernehmen ändert nichts
        ansicht, = self._ansicht()
        self.assertFalse(ansicht['darf_uebernehmen'])
        self.assertFalse(ansicht.get('vorschau'))
        self.assertEqual(self._uebernehmen(auftrag), {'zustand': 'angewendet'})
        self.assertEqual(str(self.protokoll.beschreibung).count('id="wb_voip_transkript_%d"' % auftrag.id), 1)

    def test_diktat_uebernehmen_ohne_lizenz(self):
        # Entscheidung 06.12.2026: ein fertiges Diktat lässt sich auch nach Ablauf der VTRS-Lizenz
        # bestätigen; ein neues Diktat bleibt gesperrt
        auftrag = self._diktieren()
        self._lizenz_vtrs(gueltig=False)
        ansicht, = self._ansicht()
        self.assertTrue(ansicht['darf_uebernehmen'])
        self.assertEqual(self._uebernehmen(auftrag), {'zustand': 'angewendet'})
        self.assertIn(TITEL, str(self.protokoll.beschreibung))
        self.assertEqual(auftrag.with_user(self.user_t).wb_voip_transkript_aufgaben_anlegen([0]), 1)
        with self.assertRaises(UserError):
            self._starten()

    def test_diktat_aufgaben_als_vorschlag(self):
        auftrag = self._diktieren()
        self._uebernehmen(auftrag)
        # ohne Firmenoption bleiben Aufgaben Vorschläge (Task 11): erst die Auswahl legt sie an
        self.assertFalse(self.env['mail.activity'].search([('summary', '=', 'Angebot senden')]))
        self.assertEqual(auftrag.with_user(self.user_t).wb_voip_transkript_aufgaben_anlegen([0]), 1)
        self.assertEqual(len(self.env['mail.activity'].search([('summary', '=', 'Angebot senden')])), 1)

    def test_diktat_uebernehmen_nur_besitzer(self):
        auftrag = self._diktieren()
        # Transkript-Manager sieht den Auftrag, bekommt aber weder Vorschau noch Übernahme
        self.assertTrue(auftrag.with_user(self.user_tm).has_access('read'))
        ansicht = auftrag.with_user(self.user_tm)._fuer_ansicht()
        self.assertFalse(ansicht['darf_uebernehmen'])
        self.assertFalse(ansicht.get('vorschau'))
        with self.assertRaises(AccessError):
            self._uebernehmen(auftrag, user=self.user_tm)
        with self.assertRaises(AccessError):
            self._uebernehmen(auftrag, user=self.user_a)
        self.assertEqual(auftrag.zustand, 'zusammengefasst')
        self.assertFalse(auftrag.bestaetigt_am)

    def test_diktat_uebernehmen_braucht_schreibrecht(self):
        auftrag = self._diktieren()
        # Protokoll gehört inzwischen einem anderen Benutzer: kein Schreibrecht mehr
        self.protokoll.sudo().write({'user_id': self.user_a.id})
        with self.assertRaises(AccessError):
            self._uebernehmen(auftrag)
        self.assertEqual(auftrag.zustand, 'zusammengefasst')

    def test_diktat_uebernehmen_nur_fertiges_diktat(self):
        ergebnis = self._starten()
        auftrag = self.Auftrag.browse(ergebnis['auftrag_id'])
        with self.assertRaises(UserError):
            self._uebernehmen(auftrag)
        # ein Gesprächsauftrag lässt sich so nicht übernehmen
        gespraech = self._aufnehmen()
        with self.assertRaises(UserError):
            self._uebernehmen(gespraech)

    # --- Verwerfen ---

    def _verwerfen(self, auftrag, user=None):
        return auftrag.with_user(user or self.user_t).wb_voip_transkript_diktat_verwerfen()

    def _diktat_reste(self, auftrag):
        """Return the stored contents of ``auftrag`` that discarding must delete."""
        auftrag.invalidate_recordset()
        anhaenge = self.env['ir.attachment'].search([('res_model', '=', 'wb.voip.transkript.auftrag'),
                                                     ('res_id', '=', auftrag.id)])
        return {
            'ergebnis_roh': auftrag.ergebnis_roh, 'zusammenfassung': auftrag.zusammenfassung,
            'aufgaben_json': auftrag.aufgaben_json, 'transkript': auftrag.transkript_attachment_id,
            'anhaenge': anhaenge,
        }

    def test_diktat_verwerfen_besitzer(self):
        auftrag = self._diktieren()
        self.assertTrue(auftrag.ergebnis_roh)
        self.assertTrue(auftrag.aufgaben_json)
        ansicht, = self._ansicht()
        self.assertTrue(ansicht['darf_verwerfen'])
        self.assertEqual(self._verwerfen(auftrag), {'zustand': 'widerrufen'})
        self.assertEqual(auftrag.zustand, 'widerrufen')
        self.assertFalse(any(self._diktat_reste(auftrag).values()), self._diktat_reste(auftrag))
        self.assertTrue(auftrag.ton_geloescht_am)
        # Protokoll unberührt, Cron wendet nichts mehr an, Übernahme nicht mehr möglich
        self.assertNotIn(TITEL, str(self.protokoll.beschreibung))
        self.Auftrag._cron_anwenden()
        self.assertEqual(auftrag.zustand, 'widerrufen')
        with self.assertRaises(UserError):
            self._uebernehmen(auftrag)
        # zweiter Aufruf harmlos
        self.assertEqual(self._verwerfen(auftrag), {'zustand': 'widerrufen'})
        ansicht, = self._ansicht()
        self.assertFalse(ansicht['darf_verwerfen'])

    def test_diktat_verwerfen_fremd_und_manager(self):
        auftrag = self._diktieren()
        with self.assertRaises(AccessError):
            self._verwerfen(auftrag, user=self.user_a)
        self.assertEqual(auftrag.zustand, 'zusammengefasst')
        self.assertTrue(auftrag.ergebnis_roh)
        # Transkript-Manager der Firma darf verwerfen
        self.assertEqual(self._verwerfen(auftrag, user=self.user_tm), {'zustand': 'widerrufen'})
        self.assertFalse(auftrag.ergebnis_roh)

    def test_diktat_verwerfen_ohne_protokoll(self):
        auftrag = self._diktieren()
        self.protokoll.unlink()
        self.assertFalse(auftrag.protokoll_id)
        self.assertEqual(self._verwerfen(auftrag), {'zustand': 'widerrufen'})
        self.assertFalse(any(self._diktat_reste(auftrag).values()))

    def test_diktat_verwerfen_nicht_nach_uebernahme_und_nur_diktat(self):
        auftrag = self._diktieren()
        self._uebernehmen(auftrag)
        with self.assertRaises(UserError):
            self._verwerfen(auftrag)
        self.assertEqual(auftrag.zustand, 'angewendet')
        gespraech = self._aufnehmen()
        with self.assertRaises(UserError):
            self._verwerfen(gespraech)

    def test_diktat_zweite_bestaetigung_im_backoff(self):
        auftrag = self._diktieren()
        # Anwenden scheitert vorübergehend: bestätigt, Zustand bleibt, Cron wiederholt
        with patch.object(type(self.Auftrag), '_anwenden', side_effect=RuntimeError('kaputt')), \
                mute_logger(LOGGER):
            self.assertEqual(self._uebernehmen(auftrag), {'zustand': 'zusammengefasst'})
        self.assertTrue(auftrag.bestaetigt_am)
        self.assertTrue(auftrag.naechster_versuch)
        # zweite Bestätigung meldet nur den Zustand
        self.assertEqual(self._uebernehmen(auftrag), {'zustand': 'zusammengefasst'})
