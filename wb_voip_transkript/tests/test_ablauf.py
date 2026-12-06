import time
from datetime import timedelta
from unittest.mock import patch

from cryptography.fernet import Fernet

from odoo import api, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

from odoo.addons.wb_voip_transkript.models import MAX_ABBRUECHE, MAX_FEHLERZEIT_H
from odoo.addons.wb_voip_transkript.models.adapter import TranskriptFehler
from odoo.addons.wb_voip_transkript.models.auftrag_ablauf import cron_zeitgrenze_s

from .common import TranskriptCase
from .fake_adapter import CODE, CODE_ZUSAMMENFASSER, FakeTranskriptAdapter, dauerhaft, voruebergehend

AUFTRAG = 'wb.voip.transkript.auftrag'
LOGGER = 'odoo.addons.wb_voip_transkript.models.auftrag_ablauf'
ABLAUF = LOGGER


class AblaufBasis(TranskriptCase):

    def setUp(self):
        super().setUp()
        self._lizenz_vtrs()
        self.firma = self.env.company
        self.fake = FakeTranskriptAdapter().starten(self)
        self.anbieter = self._bereit(self.firma)
        self.anbieter.code = CODE
        self.kunde = self.env['res.partner'].create({'name': 'Kunde Muster', 'phone': '+49 170 1234567'})
        self.anruf = self._anruf(self.user_t, partner=self.kunde)
        self.Auftrag = self.env[AUFTRAG]

    def _aufnehmen(self, stuecke=(('0', 0), ('1', 0)), ende=True):
        """Start a recording as ``user_t``, upload ``stuecke`` (track, number) and end it."""
        ergebnis = self.anruf.with_user(self.user_t).wb_voip_transkript_starten('zugestimmt')
        for spur, folge in stuecke:
            status = self.Auftrag.with_user(self.user_t)._stueck_annehmen(
                ergebnis['auftrag_id'], ergebnis['token'], folge, spur, b'ton-%s-%d' % (spur.encode(), folge))
            self.assertEqual(status, 200)
        if ende:
            self.env['wb.voip.anruf'].with_user(self.user_t).wb_voip_transkript_ende(
                ergebnis['auftrag_id'], 'aufgelegt')
        return self.Auftrag.browse(ergebnis['auftrag_id'])

    def _stuecke(self, auftrag):
        return self.env['ir.attachment'].search([
            ('res_model', '=', AUFTRAG), ('res_id', '=', auftrag.id), ('res_field', '=', 'ton_stueck')])

    def _crons(self):
        self.Auftrag._cron_senden()
        self.Auftrag._cron_abholen()
        self.Auftrag._cron_zusammenfassen()
        self.Auftrag._cron_anwenden()

    def _zurueckdatieren(self, auftrag, stunden):
        """Move all times of ``auftrag`` ``stunden`` hours into the past (the job then is due)."""
        alt = fields.Datetime.now() - timedelta(hours=stunden)
        auftrag.write({'zustand_seit': alt, 'letztes_stueck_am': alt, 'naechster_versuch': alt})

    def _aktivitaeten(self, auftrag, user):
        return self.env['mail.activity'].search([
            ('res_model', '=', AUFTRAG), ('res_id', '=', auftrag.id), ('user_id', '=', user.id)])


@tagged('wb_voip_transkript', 'post_install', '-at_install')
class TestAblauf(AblaufBasis):
    """Job flow through the crons with the fake provider (spec 7, 9 steps 5–9, 12, 14.5)."""

    def test_ablauf_bis_transkribiert(self):
        auftrag = self._aufnehmen((('0', 0), ('1', 0), ('0', 1), ('0', 2)))
        self.assertEqual(auftrag.zustand, 'hochgeladen')
        # Dauer aus den Stücken: drei Stücke à 10 s, das letzte angebrochen
        self.assertTrue(20 <= auftrag.dauer_sek <= 30, auftrag.dauer_sek)
        self.Auftrag._cron_senden()
        self.assertEqual(auftrag.zustand, 'gesendet')
        self.assertEqual(auftrag.extern_id, 'fake-%d' % auftrag.id)
        (auftrag_id, spuren, mimetype), = self.fake.aufrufe['senden']
        self.assertEqual(auftrag_id, auftrag.id)
        # Stücke je Spur entschlüsselt und nach Folge aneinandergehängt
        self.assertEqual(spuren, [('0', b'ton-0-0ton-0-1ton-0-2'), ('1', b'ton-1-0')])
        self.assertEqual(mimetype, 'audio/webm')
        self.Auftrag._cron_abholen()
        self.assertEqual(auftrag.zustand, 'transkribiert')
        self.assertEqual(auftrag.extern_id, 'fake-%d' % auftrag.id)
        self.assertFalse(self._stuecke(auftrag))
        self.assertTrue(auftrag.ton_geloescht_am)
        self.assertEqual(auftrag._ergebnis_lesen()['text'], 'Guten Tag Hallo')
        # Ergebnis nur verschlüsselt gespeichert
        self.assertNotIn('Guten Tag', auftrag.ergebnis_roh)
        # Anbieter kann löschen: Daten dort werden nach dem Ergebnis entfernt
        self.assertTrue(auftrag.anbieter_loeschen_ab)
        self.Auftrag._cron_anbieter_loeschen()
        self.assertEqual(self.fake.aufrufe['loeschen'], ['fake-%d' % auftrag.id])
        self.assertFalse(auftrag.anbieter_loeschen_ab)
        # nochmal: nichts passiert doppelt
        self.Auftrag._cron_senden()
        self.Auftrag._cron_abholen()
        self.Auftrag._cron_anbieter_loeschen()
        self.assertEqual(len(self.fake.aufrufe['senden']), 1)
        self.assertEqual(len(self.fake.aufrufe['ergebnis']), 1)
        self.assertEqual(len(self.fake.aufrufe['loeschen']), 1)

    def test_status_wartet(self):
        auftrag = self._aufnehmen()
        self.fake.status_folge = ['wartet']
        self.Auftrag._cron_senden()
        self.Auftrag._cron_abholen()
        self.assertEqual(auftrag.zustand, 'gesendet')
        self.assertTrue(auftrag.naechster_versuch > fields.Datetime.now())
        self.assertFalse(auftrag.fehler_text)
        self.assertTrue(self._stuecke(auftrag))
        # erst fällig, dann fertig
        auftrag.naechster_versuch = fields.Datetime.now() - timedelta(seconds=1)
        self.Auftrag._cron_abholen()
        self.assertEqual(auftrag.zustand, 'transkribiert')

    def test_ablauf_bis_angewendet_mit_zusammenfasser(self):
        zusammenfasser = self.env['wb.voip.transkript.anbieter'].create({
            'name': 'Test Zusammenfasser', 'art': 'zusammenfassung', 'company_id': self.firma.id,
            'code': CODE_ZUSAMMENFASSER})
        self.firma.wb_voip_transkript_zusammenfasser_id = zusammenfasser
        auftrag = self._aufnehmen()
        self.assertEqual(auftrag.zusammenfasser_id, zusammenfasser)
        self._crons()
        self.assertEqual(auftrag.zustand, 'angewendet')
        self.assertTrue(auftrag.angewendet_am)
        self.assertIn('Kurz besprochen', auftrag.zusammenfassung)
        self.assertIn('Angebot senden', auftrag.aufgaben_json)
        (text, kontext), = self.fake.aufrufe['zusammenfassen']
        # Sprecher aus der Spur: Mitarbeiter neutral (Datensparsamkeit), Kontakt mit Namen (Spec 8.3)
        self.assertIn('Employee: Guten Tag', text)
        self.assertIn('Kunde Muster: Hallo', text)
        self.assertNotIn('Transkript Benutzer', text)
        # Datensparsamkeit: nur vier Angaben, keine Nummer
        self.assertEqual(set(kontext), {'firma', 'kontakt', 'richtung', 'datum'})
        self.assertNotIn('1234567', str(kontext))

    def test_zusammenfasser_ungueltig_nur_transkript(self):
        zusammenfasser = self.env['wb.voip.transkript.anbieter'].create({
            'name': 'Test Zusammenfasser', 'art': 'zusammenfassung', 'company_id': self.firma.id,
            'code': CODE_ZUSAMMENFASSER})
        self.firma.wb_voip_transkript_zusammenfasser_id = zusammenfasser
        self.fake.zusammenfassung = {'zusammenfassung_html': 5}
        auftrag = self._aufnehmen()
        with mute_logger(LOGGER):
            self._crons()
        self.assertEqual(auftrag.zustand, 'angewendet')
        self.assertFalse(auftrag.zusammenfassung)
        self.assertIn('Summary not available', ' '.join(auftrag.message_ids.mapped('body')))

    def test_zusammenfassung_vom_transkriptionsanbieter(self):
        zusammenfasser = self.env['wb.voip.transkript.anbieter'].create({
            'name': 'Test Zusammenfasser', 'art': 'zusammenfassung', 'company_id': self.firma.id,
            'code': CODE_ZUSAMMENFASSER})
        self.firma.wb_voip_transkript_zusammenfasser_id = zusammenfasser
        self.fake.faehigkeiten.add('zusammenfassung')
        self.fake.ergebnis['zusammenfassung_html'] = '<p>Vom Anbieter</p><script>alert(1)</script>'
        self.fake.ergebnis['aufgaben'] = []
        auftrag = self._aufnehmen()
        self._crons()
        self.assertEqual(auftrag.zustand, 'angewendet')
        self.assertFalse(self.fake.aufrufe['zusammenfassen'])
        self.assertIn('Vom Anbieter', auftrag.zusammenfassung)
        self.assertNotIn('<script', auftrag.zusammenfassung)

    def test_backoff_folge(self):
        auftrag = self._aufnehmen()
        self.fake.senden_folge = [voruebergehend(), voruebergehend(), voruebergehend()]
        for minuten in (1, 5, 15):
            with self.subTest(minuten=minuten):
                vorher = fields.Datetime.now()
                with mute_logger(LOGGER):
                    self.Auftrag._cron_senden()
                self.assertEqual(auftrag.zustand, 'hochgeladen')
                self.assertEqual(auftrag.fehler_text, 'HTTP 503')
                abstand = auftrag.naechster_versuch - vorher
                self.assertAlmostEqual(abstand.total_seconds(), minuten * 60, delta=5)
                # vor der Zeit passiert nichts
                self.Auftrag._cron_senden()
                self.assertEqual(len(self.fake.aufrufe['senden']), [1, 5, 15].index(minuten) + 1)
                auftrag.naechster_versuch = fields.Datetime.now() - timedelta(seconds=1)
        self.assertEqual(auftrag.versuche, 3)
        self.Auftrag._cron_senden()
        self.assertEqual(auftrag.zustand, 'gesendet')
        self.assertFalse(auftrag.fehler_text)
        self.assertEqual(auftrag.versuche, 0)

    def test_tonfrist_auch_bei_fehler(self):
        auftrag = self._aufnehmen()
        self.fake.senden_folge = [voruebergehend()] * 10
        with mute_logger(LOGGER):
            self.Auftrag._cron_senden()
        self.assertEqual(auftrag.zustand, 'hochgeladen')
        # Anbieter bleibt weg; 25 h später
        self._zurueckdatieren(auftrag, MAX_FEHLERZEIT_H + 1)
        with mute_logger(LOGGER):
            self.Auftrag._cron_senden()
            self.Auftrag._cron_ton_frist()
        self.assertEqual(auftrag.zustand, 'fehler')
        self.assertFalse(auftrag.naechster_versuch)
        self.assertFalse(self._stuecke(auftrag))
        self.assertTrue(auftrag.ton_geloescht_am)

    def test_tonfrist_loescht_auch_unversendeten_ton(self):
        auftrag = self._aufnehmen()
        self.fake.senden_folge = [voruebergehend()]
        with mute_logger(LOGGER):
            self.Auftrag._cron_senden()
        auftrag.letztes_stueck_am = fields.Datetime.now() - timedelta(hours=25)
        with mute_logger(LOGGER):
            self.Auftrag._cron_ton_frist()
        self.assertFalse(self._stuecke(auftrag))
        # ohne Ton gibt es nichts mehr zu senden
        self.assertEqual(auftrag.zustand, 'fehler')

    def test_dauerhaft_meldet_manager(self):
        auftrag = self._aufnehmen()
        self.fake.senden_folge = [dauerhaft()]
        with mute_logger(LOGGER):
            self.Auftrag._cron_senden()
        self.assertEqual(auftrag.zustand, 'fehler')
        self.assertEqual(auftrag.fehler_text, 'HTTP 401')
        aktivitaet = self._aktivitaeten(auftrag, self.user_tm)
        self.assertEqual(len(aktivitaet), 1)
        self.assertEqual(aktivitaet.summary, 'Transcription failed')
        text = '%s %s' % (aktivitaet.summary, aktivitaet.note)
        for verboten in ('+49', '1234567', 'Kunde Muster'):
            self.assertNotIn(verboten, text)
        # der Aufnehmende ist kein Manager und bekommt keine Aufgabe
        self.assertFalse(self._aktivitaeten(auftrag, self.user_t))

    def test_abbruch_ohne_stueck(self):
        auftrag = self._aufnehmen(ende=False)
        self.assertEqual(auftrag.zustand, 'aufnahme')
        # noch nicht lange genug ohne Stück
        auftrag.letztes_stueck_am = fields.Datetime.now() - timedelta(minutes=4)
        self.Auftrag._cron_abbruch()
        self.assertEqual(auftrag.zustand, 'aufnahme')
        auftrag.letztes_stueck_am = fields.Datetime.now() - timedelta(minutes=6)
        self.Auftrag._cron_abbruch()
        self.assertEqual(auftrag.zustand, 'hochgeladen')
        self.assertIn('Partial recording', ' '.join(auftrag.message_ids.mapped('body')))
        self.assertEqual(auftrag.ende_grund, 'abbruch')
        self.assertTrue(auftrag.dauer_sek)

    def test_abbruch_ohne_jedes_stueck(self):
        auftrag = self._aufnehmen(stuecke=(), ende=False)
        # ohne Stück zählt die Zeit ab dem Start (create_date ist ein Protokollfeld, daher per SQL)
        self.env.cr.execute(
            "UPDATE wb_voip_transkript_auftrag SET create_date = %s WHERE id = %s",
            (fields.Datetime.now() - timedelta(minutes=6), auftrag.id))
        auftrag.invalidate_recordset()
        self.Auftrag._cron_abbruch()
        self.assertEqual(auftrag.zustand, 'abgebrochen')

    def test_widerruf_vor_senden_wird_nie_gesendet(self):
        auftrag = self._aufnehmen(ende=False)
        auftrag.letztes_stueck_am = fields.Datetime.now() - timedelta(minutes=6)
        self.Auftrag._cron_abbruch()
        self.assertEqual(auftrag.zustand, 'hochgeladen')
        self.env['wb.voip.anruf'].with_user(self.user_t).wb_voip_transkript_widerruf(auftrag.id)
        self._crons()
        self.assertEqual(auftrag.zustand, 'widerrufen')
        self.assertFalse(self.fake.aufrufe['senden'])

    def test_ohne_lizenz_weiter(self):
        auftrag = self._aufnehmen()
        self.assertEqual(auftrag.zustand, 'hochgeladen')
        self._lizenz_vtrs(gueltig=False)
        self.Auftrag._cron_senden()
        self.Auftrag._cron_abholen()
        self.assertEqual(auftrag.zustand, 'transkribiert')

    def test_schluessel_unlesbar_im_cron(self):
        auftrag = self._aufnehmen()
        fremd = Fernet(Fernet.generate_key()).encrypt(b'fremder-schluessel').decode()
        self.env['ir.config_parameter'].set_param(self.anbieter._api_key_parameter(), fremd)
        with mute_logger(LOGGER):
            self.Auftrag._cron_senden()
        self.assertEqual(auftrag.zustand, 'fehler')
        self.assertIn('API key unreadable', auftrag.fehler_text)
        self.assertFalse(self.fake.aufrufe['senden'])
        self.assertTrue(self._stuecke(auftrag))
        auftrag.letztes_stueck_am = fields.Datetime.now() - timedelta(hours=25)
        self.Auftrag._cron_ton_frist()
        self.assertFalse(self._stuecke(auftrag))
        self.assertTrue(auftrag.ton_geloescht_am)

    def test_schluessel_fehlt(self):
        auftrag = self._aufnehmen()
        self.anbieter.api_key = False
        with mute_logger(LOGGER):
            self.Auftrag._cron_senden()
        self.assertEqual(auftrag.zustand, 'fehler')
        self.assertEqual(auftrag.fehler_text, 'API key missing')

    def test_erneut_nur_mit_ton(self):
        auftrag = self._aufnehmen()
        self.fake.senden_folge = [dauerhaft()]
        with mute_logger(LOGGER):
            self.Auftrag._cron_senden()
        self.assertEqual(auftrag.zustand, 'fehler')
        with self.assertRaises(AccessError):
            auftrag.with_user(self.user_t).action_erneut()
        auftrag.with_user(self.user_tm).action_erneut()
        self.assertEqual(auftrag.zustand, 'hochgeladen')
        self.assertFalse(auftrag.fehler_text)
        self.assertEqual(auftrag.versuche, 0)
        self.Auftrag._cron_senden()
        self.assertEqual(auftrag.zustand, 'gesendet')
        # ohne Ton: nicht mehr möglich
        auftrag.sudo().write({'zustand': 'fehler'})
        auftrag._ton_loeschen()
        with self.assertRaisesRegex(UserError, 'Audio already deleted'):
            auftrag.with_user(self.user_tm).action_erneut()
        # nur aus „fehler“
        auftrag.sudo().write({'zustand': 'transkribiert'})
        with self.assertRaises(UserError):
            auftrag.with_user(self.user_tm).action_erneut()

    def test_erneut_ohne_lizenz(self):
        # Entscheidung 06.12.2026: „Erneut senden“ für schon aufgenommene Aufträge auch ohne gültige
        # VTRS-Lizenz; neue Aufnahmen bleiben gesperrt
        auftrag = self._aufnehmen()
        self.fake.senden_folge = [dauerhaft()]
        with mute_logger(LOGGER):
            self.Auftrag._cron_senden()
        self.assertEqual(auftrag.zustand, 'fehler')
        self._lizenz_vtrs(gueltig=False)
        auftrag.with_user(self.user_tm).action_erneut()
        self.assertEqual(auftrag.zustand, 'hochgeladen')
        self.Auftrag._cron_senden()
        self.assertEqual(auftrag.zustand, 'gesendet')
        with self.assertRaises(UserError):
            self.anruf.with_user(self.user_t).wb_voip_transkript_starten('zugestimmt')

    def test_erneut_loescht_alten_stand_beim_anbieter(self):
        auftrag = self._aufnehmen()
        self.fake.status_folge = [dauerhaft('HTTP 400')]
        self.Auftrag._cron_senden()
        with mute_logger(LOGGER):
            self.Auftrag._cron_abholen()
        self.assertEqual(auftrag.zustand, 'fehler')
        alt = auftrag.extern_id
        auftrag.with_user(self.user_tm).action_erneut()
        self.assertEqual(self.fake.aufrufe['loeschen'], [alt])
        self.assertFalse(auftrag.extern_id)

    def test_kosten_minuten(self):
        auftrag = self._aufnehmen()
        auftrag.write({'dauer_sek': 61})
        self.assertEqual(auftrag.kanaele, 2)
        self.Auftrag._cron_senden()
        self.Auftrag._cron_abholen()
        self.assertEqual(auftrag.zustand, 'transkribiert')
        self.assertEqual(auftrag.kosten_minuten, 4)

    def test_widerruf_nach_gesendet_loescht_beim_anbieter(self):
        auftrag = self._aufnehmen()
        self.fake.status_folge = ['wartet']
        self.Auftrag._cron_senden()
        self.Auftrag._cron_abholen()
        self.assertEqual(auftrag.zustand, 'gesendet')
        self.env['wb.voip.anruf'].with_user(self.user_t).wb_voip_transkript_widerruf(auftrag.id)
        self.assertEqual(auftrag.zustand, 'widerrufen')
        self.assertTrue(auftrag.anbieter_loeschen_ab)
        self.Auftrag._cron_anbieter_loeschen()
        self.assertEqual(self.fake.aufrufe['loeschen'], ['fake-%d' % auftrag.id])
        self.assertFalse(auftrag.anbieter_loeschen_ab)
        # nach dem Widerruf wird nichts mehr abgeholt
        self.Auftrag._cron_abholen()
        self.assertFalse(self.fake.aufrufe['ergebnis'])

    def test_widerruf_nach_gesendet_ohne_loeschen_hinweis(self):
        self.fake.faehigkeiten.discard('loeschen')
        auftrag = self._aufnehmen()
        self.fake.status_folge = ['wartet']
        self.Auftrag._cron_senden()
        self.Auftrag._cron_abholen()
        self.env['wb.voip.anruf'].with_user(self.user_t).wb_voip_transkript_widerruf(auftrag.id)
        self.assertEqual(auftrag.zustand, 'widerrufen')
        self.assertFalse(auftrag.anbieter_loeschen_ab)
        self.assertFalse(self.fake.aufrufe['loeschen'])
        aktivitaet = self._aktivitaeten(auftrag, self.user_tm)
        self.assertEqual(len(aktivitaet), 1)
        self.assertEqual(aktivitaet.summary, 'Delete data at the provider')
        self.assertIn('fake-%d' % auftrag.id, aktivitaet.note)
        for verboten in ('+49', '1234567', 'Kunde Muster'):
            self.assertNotIn(verboten, '%s %s' % (aktivitaet.summary, aktivitaet.note))

    def test_anbieter_loeschen_fehler_hinweis(self):
        auftrag = self._aufnehmen()
        self.fake.loeschen_fehler = dauerhaft('HTTP 404')
        self.Auftrag._cron_senden()
        self.Auftrag._cron_abholen()
        with mute_logger(LOGGER):
            self.Auftrag._cron_anbieter_loeschen()
        self.assertFalse(auftrag.anbieter_loeschen_ab)
        self.assertEqual(self._aktivitaeten(auftrag, self.user_tm).summary, 'Delete data at the provider')

    def test_zusammenfassung_schema(self):
        Zusammenfasser = self.env['wb.voip.zusammenfassung.adapter']
        gut = {'zusammenfassung_html': '<p>x</p>', 'themen': ['a'],
               'aufgaben': [{'titel': 'T', 'notiz': 'N', 'faellig_in_tagen': 2, 'fuer': 'kollege'}]}
        self.assertEqual(Zusammenfasser._antwort_pruefen(gut), gut)
        schlecht = [
            None, [], {}, {'zusammenfassung_html': 1, 'aufgaben': [], 'themen': []},
            dict(gut, aufgaben=[{'titel': 'T', 'notiz': '', 'faellig_in_tagen': 2, 'fuer': 'chef'}]),
            dict(gut, aufgaben=[{'titel': 'T', 'notiz': '', 'faellig_in_tagen': -1, 'fuer': 'ich'}]),
            dict(gut, aufgaben=[{'titel': '', 'notiz': '', 'faellig_in_tagen': 1, 'fuer': 'ich'}]),
            dict(gut, themen='a'), dict(gut, extra=1),
        ]
        for daten in schlecht:
            with self.subTest(daten=daten), self.assertRaises(TranskriptFehler) as fehler:
                Zusammenfasser._antwort_pruefen(daten)
            self.assertEqual(fehler.exception.art, 'dauerhaft')

    def test_tonfrist_ein_fehler_haelt_nicht_auf(self):
        erster = self._aufnehmen()
        zweiter = self._aufnehmen()
        alt = fields.Datetime.now() - timedelta(hours=25)
        (erster | zweiter).write({'letztes_stueck_am': alt})
        Auftrag = type(self.Auftrag)
        original = Auftrag._manager_melden

        def melden(auftrag, titel, text):
            if auftrag.id == erster.id:
                raise RuntimeError('Aktivität nicht möglich')
            return original(auftrag, titel, text)

        with patch.object(Auftrag, '_manager_melden', melden), mute_logger(LOGGER):
            self.Auftrag._cron_ton_frist()
        for auftrag in (erster, zweiter):
            with self.subTest(auftrag=auftrag.id):
                self.assertFalse(self._stuecke(auftrag))
                self.assertTrue(auftrag.ton_geloescht_am)
        self.assertEqual(zweiter.zustand, 'fehler')

    def test_schritt_fehler_haelt_cron_nicht_auf(self):
        erster = self._aufnehmen()
        zweiter = self._aufnehmen()
        Auftrag = type(self.Auftrag)
        original = Auftrag._schritt_senden

        def senden(auftrag):
            if auftrag.id == erster.id:
                auftrag.fehler_text = 'halb geschrieben'
                raise RuntimeError('unerwartet')
            return original(auftrag)

        with patch.object(Auftrag, '_schritt_senden', senden), mute_logger(LOGGER):
            self.Auftrag._cron_senden()
        # der fehlerhafte Schritt ist zurückgerollt, der nächste Auftrag lief durch
        self.assertEqual(erster.zustand, 'hochgeladen')
        self.assertFalse(erster.fehler_text)
        self.assertEqual(zweiter.zustand, 'gesendet')

    def test_ergebnis_unlesbar_endgueltig(self):
        auftrag = self._aufnehmen()
        self.Auftrag._cron_senden()
        self.Auftrag._cron_abholen()
        self.assertEqual(auftrag.zustand, 'transkribiert')
        auftrag.write({'ergebnis_roh': 'kein-chiffrat'})
        with mute_logger(LOGGER):
            self.Auftrag._cron_zusammenfassen()
        self.assertEqual(auftrag.zustand, 'fehler')
        self.assertEqual(auftrag.fehler_text, 'Result unreadable')

    def test_ergebnis_zu_gross(self):
        for name, ergebnis in (
                ('text', dict(self.fake.ergebnis, text='x' * (2 * 1024 * 1024 + 1))),
                ('segmente', dict(self.fake.ergebnis, segmente=[
                    {'spur': '0', 'start': 0, 'ende': 1, 'text': ''}] * 20001))):
            with self.subTest(name=name):
                self.fake.ergebnis = ergebnis
                auftrag = self._aufnehmen()
                self.Auftrag._cron_senden()
                with mute_logger(LOGGER):
                    self.Auftrag._cron_abholen()
                self.assertEqual(auftrag.zustand, 'fehler')
                self.assertEqual(auftrag.fehler_text, 'Result too large')
                self.assertFalse(auftrag.ergebnis_roh)

    def test_webhook_eingang_ohne_warten(self):
        auftrag = self._aufnehmen()
        self.fake.status_folge = ['wartet']
        self.Auftrag._cron_senden()
        self.Auftrag._cron_abholen()
        self.assertTrue(auftrag.naechster_versuch)
        Auftrag = type(self.Auftrag)
        # der Abhol-Cron hält die Zeile: kein Warten, nur der Auslöser
        with patch.object(Auftrag, '_holen', lambda model, auftrag_id, zustaende: model.browse()), \
                patch.object(type(self.env['ir.cron']), '_trigger', autospec=True) as ausloeser:
            self.assertTrue(auftrag._webhook_eingang(auftrag.extern_id))
        self.assertEqual(ausloeser.call_count, 1)
        self.assertTrue(auftrag.naechster_versuch)
        # frei: Termin zurückgesetzt
        self.assertTrue(auftrag._webhook_eingang(auftrag.extern_id))
        self.assertFalse(auftrag.naechster_versuch)

    def test_lebenszeichen_haelt_aufnahme(self):
        ergebnis = self.anruf.with_user(self.user_t).wb_voip_transkript_starten('zugestimmt')
        auftrag = self.Auftrag.browse(ergebnis['auftrag_id'])
        Anruf = self.env['wb.voip.anruf']
        self.assertEqual(self.Auftrag.with_user(self.user_t)._stueck_annehmen(
            auftrag.id, ergebnis['token'], 0, '0', b'ton'), 200)
        # Halten: 6 min kein Stück, aber Lebenszeichen
        auftrag.letztes_stueck_am = fields.Datetime.now() - timedelta(minutes=6)
        self.assertEqual(Anruf.with_user(self.user_t).wb_voip_transkript_lebenszeichen(
            auftrag.id, ergebnis['token']), {'zustand': 'aufnahme'})
        self.Auftrag._cron_abbruch()
        self.assertEqual(auftrag.zustand, 'aufnahme')
        # falsches Token oder fremder Benutzer: abgewiesen
        with self.assertRaises(AccessError):
            Anruf.with_user(self.user_t).wb_voip_transkript_lebenszeichen(auftrag.id, 'falsch')
        with self.assertRaises(AccessError):
            Anruf.with_user(self.user_tm).wb_voip_transkript_lebenszeichen(auftrag.id, ergebnis['token'])
        # auch das Lebenszeichen bleibt aus: beendet
        auftrag.letztes_lebenszeichen_am = fields.Datetime.now() - timedelta(minutes=6)
        self.Auftrag._cron_abbruch()
        self.assertEqual(auftrag.zustand, 'hochgeladen')

    def test_max_dauer_vom_adapter(self):
        Adapter = type(self.env['wb.voip.transkript.adapter'])
        self.firma.wb_voip_transkript_max_dauer_min = 60
        with patch.object(Adapter, '_max_dauer_min', lambda adapter, anbieter: 30):
            ergebnis = self.anruf.with_user(self.user_t).wb_voip_transkript_starten('zugestimmt')
        self.assertEqual(ergebnis['max_dauer_s'], 30 * 60)
        # ohne eigene Grenze des Anbieters gilt die Firmeneinstellung
        self.assertEqual(self.Auftrag._max_dauer_min_fuer(self.anbieter), 60)

    # --- Zeitlimit des Crons (I-2) ---

    def test_versuch_vor_dem_aufruf_festgeschrieben(self):
        auftrag = self._aufnehmen()
        reihenfolge = []
        Cron = type(self.env['ir.cron'])
        Adapter = type(self.env['wb.voip.transkript.adapter'])

        def festschreiben(cron, processed=0, **_kw):
            auftrag.invalidate_recordset()
            reihenfolge.append(('festschreiben', bool(auftrag.versuch_seit)))
            return float('inf')

        def senden(adapter, auftrag_, spuren, mimetype):
            reihenfolge.append(('senden', bool(auftrag_.versuch_seit)))
            return 'fake-%d' % auftrag_.id

        with patch.object(Cron, '_commit_progress', festschreiben), patch.object(Adapter, '_senden', senden), \
                patch(ABLAUF + '.cron_zeitgrenze_s', return_value=None):
            self.Auftrag.with_context(ir_cron_progress_id=1)._cron_senden()
        # erst der festgeschriebene Versuch, dann der Aufruf beim Anbieter
        self.assertEqual(reihenfolge[:2], [('festschreiben', True), ('senden', True)])
        self.assertEqual(auftrag.zustand, 'gesendet')
        self.assertFalse(auftrag.versuch_seit)
        self.assertEqual(auftrag.abbrueche, 0)

    def test_abgebrochener_lauf_zaehlt_und_endet(self):
        # Simulation: der Cron stirbt im Aufruf (limit_time_real_cron). Alles außer dem vorher
        # festgeschriebenen Versuch rollt zurück; der Versuch zählt trotzdem.
        auftrag = self._aufnehmen()
        Adapter = type(self.env['wb.voip.transkript.adapter'])

        class Abgebrochen(BaseException):
            pass

        aufrufe = []

        def senden(adapter, auftrag_, spuren, mimetype):
            aufrufe.append(bool(auftrag_.versuch_seit))
            raise Abgebrochen()

        with patch.object(Adapter, '_senden', senden), mute_logger(LOGGER):
            for runde in range(1, MAX_ABBRUECHE + 1):
                with self.subTest(runde=runde):
                    # nicht assertRaises: Odoo rollt dort per Savepoint zurück, der Cron-Commit aber bliebe
                    abgebrochen = False
                    try:
                        self.Auftrag._cron_senden()
                    except Abgebrochen:
                        abgebrochen = True
                    self.assertTrue(abgebrochen)
                    auftrag.invalidate_recordset()
                    self.assertEqual(len(aufrufe), runde)
                    self.assertTrue(auftrag.versuch_seit)
                    self.assertEqual(auftrag.abbrueche, runde - 1)
                    self.assertEqual(auftrag.zustand, 'hochgeladen')
                    # Wartezeit statt jede Minute: vor der Zeit kein neuer bezahlter Aufruf
                    self.assertGreater(auftrag.naechster_versuch, fields.Datetime.now())
                    self.Auftrag._cron_senden()
                    self.assertEqual(len(aufrufe), runde)
                    auftrag.naechster_versuch = fields.Datetime.now() - timedelta(seconds=1)
            # Höchstzahl erreicht: endgültig „fehler“, kein weiterer Aufruf
            self.Auftrag._cron_senden()
        self.assertEqual(aufrufe, [True] * MAX_ABBRUECHE)
        self.assertEqual(auftrag.zustand, 'fehler')
        self.assertIn('interrupted', auftrag.fehler_text)
        self.assertFalse(auftrag.versuch_seit)
        auftrag.naechster_versuch = fields.Datetime.now() - timedelta(seconds=1)
        self.Auftrag._cron_senden()
        self.assertEqual(len(aufrufe), MAX_ABBRUECHE)

    def test_abgebrochene_zusammenfassung_nur_transkript(self):
        zusammenfasser = self.env['wb.voip.transkript.anbieter'].create({
            'name': 'Test Zusammenfasser', 'art': 'zusammenfassung', 'company_id': self.firma.id,
            'code': CODE_ZUSAMMENFASSER})
        self.firma.wb_voip_transkript_zusammenfasser_id = zusammenfasser
        auftrag = self._aufnehmen()
        self.Auftrag._cron_senden()
        self.Auftrag._cron_abholen()
        self.assertEqual(auftrag.zustand, 'transkribiert')
        # der Lauf ist dreimal im Zusammenfassen gestorben
        auftrag.write({'versuch_seit': fields.Datetime.now(), 'abbrueche': MAX_ABBRUECHE - 1})
        with mute_logger(LOGGER):
            self.Auftrag._cron_zusammenfassen()
        self.assertFalse(self.fake.aufrufe['zusammenfassen'])
        self.assertEqual(auftrag.zustand, 'zusammengefasst')
        self.assertFalse(auftrag.zusammenfassung)
        self.assertEqual(auftrag.abbrueche, 0)

    def test_unerwarteter_fehler_zaehlt_und_endet(self):
        # Ein unerwarteter Fehler (kein TranskriptFehler) nach dem womöglich bezahlten Aufruf setzte den
        # Zähler bisher zurück: der Auftrag lief jede Minute ohne Ende. Jetzt zählt er wie ein Abbruch.
        auftrag = self._aufnehmen()
        self.fake.senden_folge = [RuntimeError('kaputt nach dem Aufruf')] * (MAX_ABBRUECHE + 1)
        with mute_logger(LOGGER):
            for runde in range(1, MAX_ABBRUECHE):
                with self.subTest(runde=runde):
                    self.Auftrag._cron_senden()
                    self.assertEqual(len(self.fake.aufrufe['senden']), runde)
                    self.assertEqual(auftrag.zustand, 'hochgeladen')
                    self.assertEqual(auftrag.abbrueche, runde)
                    self.assertFalse(auftrag.versuch_seit)
                    # Wartezeit nach BACKOFF_MIN: vor der Zeit kein neuer bezahlter Aufruf
                    self.assertGreater(auftrag.naechster_versuch, fields.Datetime.now() + timedelta(minutes=4))
                    self.Auftrag._cron_senden()
                    self.assertEqual(len(self.fake.aufrufe['senden']), runde)
                    auftrag.naechster_versuch = fields.Datetime.now() - timedelta(seconds=1)
            # dritter Fehler in Folge: endgültig „fehler“, kein weiterer Aufruf
            self.Auftrag._cron_senden()
        self.assertEqual(len(self.fake.aufrufe['senden']), MAX_ABBRUECHE)
        self.assertEqual(auftrag.zustand, 'fehler')
        self.assertIn('unexpected error', auftrag.fehler_text)
        self.assertNotIn('kaputt', auftrag.fehler_text)
        self.assertFalse(auftrag.naechster_versuch)
        self.Auftrag._cron_senden()
        self.assertEqual(len(self.fake.aufrufe['senden']), MAX_ABBRUECHE)

    def test_unerwarteter_fehler_ausserhalb_des_aufrufs_zaehlt(self):
        # auch ein Fehler, der am Schritt vorbei nach oben geht, setzt den Zähler nicht zurück
        auftrag = self._aufnehmen()
        Auftrag = type(self.Auftrag)

        def senden(auftrag_):
            auftrag_.fehler_text = 'halb geschrieben'
            raise RuntimeError('unerwartet')

        with patch.object(Auftrag, '_schritt_senden', senden), mute_logger(LOGGER):
            for _runde in range(MAX_ABBRUECHE):
                auftrag.naechster_versuch = fields.Datetime.now() - timedelta(seconds=1)
                self.Auftrag._cron_senden()
        self.assertEqual(auftrag.zustand, 'fehler')
        self.assertIn('unexpected error', auftrag.fehler_text)

    def test_unerwarteter_fehler_zusammenfassung_nur_transkript(self):
        zusammenfasser = self.env['wb.voip.transkript.anbieter'].create({
            'name': 'Test Zusammenfasser', 'art': 'zusammenfassung', 'company_id': self.firma.id,
            'code': CODE_ZUSAMMENFASSER})
        self.firma.wb_voip_transkript_zusammenfasser_id = zusammenfasser
        auftrag = self._aufnehmen()
        self.Auftrag._cron_senden()
        self.Auftrag._cron_abholen()
        self.assertEqual(auftrag.zustand, 'transkribiert')
        self.fake.zusammenfassung = KeyError('antwort')
        with mute_logger(LOGGER):
            for runde in range(1, MAX_ABBRUECHE + 1):
                auftrag.naechster_versuch = fields.Datetime.now() - timedelta(seconds=1)
                self.Auftrag._cron_zusammenfassen()
                self.assertEqual(len(self.fake.aufrufe['zusammenfassen']), runde)
        # nach MAX_ABBRUECHE ohne Zusammenfassung weiter (Spec 12), kein weiterer Aufruf
        self.assertEqual(auftrag.zustand, 'zusammengefasst')
        self.assertFalse(auftrag.zusammenfassung)
        self.Auftrag._cron_zusammenfassen()
        self.assertEqual(len(self.fake.aufrufe['zusammenfassen']), MAX_ABBRUECHE)

    def test_unerwarteter_fehler_ausserhalb_des_crons(self):
        # direkter Aufruf des Schritts (ohne _verarbeiten): wie bisher vorübergehender Fehler mit Wartezeit
        auftrag = self._aufnehmen()
        self.fake.senden_folge = [RuntimeError('kaputt')]
        with mute_logger(LOGGER):
            auftrag.sudo()._schritt_senden()
        self.assertEqual(auftrag.zustand, 'hochgeladen')
        self.assertEqual(auftrag.versuche, 1)
        self.assertEqual(auftrag.fehler_text, 'Unexpected error (RuntimeError)')

    def test_zeitlimit_reicht_nicht(self):
        auftrag = self._aufnehmen()
        Adapter = type(self.env['wb.voip.transkript.adapter'])
        Cron = type(self.env['ir.cron'])
        # Rest des Laufs zu kurz, ein neuer Lauf reicht: nicht rufen, der nächste Lauf versucht es
        gesperrt = self.Auftrag._holen(auftrag.id, ('hochgeladen',))
        with patch(ABLAUF + '.cron_zeitgrenze_s', return_value=100):
            self.assertFalse(gesperrt._versuch_beginnen(('hochgeladen',), '_schritt_senden', True,
                                                        time.monotonic() - 50))
            self.assertTrue(gesperrt._zeit_reicht('_schritt_senden', time.monotonic()))
        self.assertFalse(self.fake.aufrufe['senden'])
        self.assertEqual(auftrag.zustand, 'hochgeladen')
        self.assertFalse(auftrag.versuch_seit)
        self.assertFalse(self._aktivitaeten(auftrag, self.user_tm))
        # Limit grundsätzlich zu kurz: Aufruf trotzdem (höchstens MAX_ABBRUECHE Wiederholungen),
        # die Manager bekommen eine Aufgabe ohne Inhalt
        with patch(ABLAUF + '.cron_zeitgrenze_s', return_value=100), \
                patch.object(Adapter, '_laufzeit_s', lambda adapter, auftrag_, schritt: 600), \
                patch.object(Cron, '_commit_progress', return_value=float('inf')), mute_logger(LOGGER):
            self.Auftrag.with_context(ir_cron_progress_id=1)._cron_senden()
        self.assertEqual(len(self.fake.aufrufe['senden']), 1)
        self.assertEqual(auftrag.zustand, 'gesendet')
        aufgabe, = self._aktivitaeten(auftrag, self.user_tm)
        self.assertEqual(aufgabe.summary, 'Cron time limit too short')
        self.assertIn('limit_time_real_cron', str(aufgabe.note))

    def test_cron_zeitgrenze(self):
        for werte, erwartet in (
                ({'workers': 2, 'limit_time_real_cron': -1, 'limit_time_real': 120}, 120),
                ({'workers': 2, 'limit_time_real_cron': 0, 'limit_time_real': 120}, None),
                ({'workers': 2, 'limit_time_real_cron': 1800, 'limit_time_real': 120}, 1800),
                ({'workers': 0, 'limit_time_real_cron': -1, 'limit_time_real': 120}, 120),
                ({'workers': 0, 'limit_time_real_cron': 900, 'limit_time_real': 120}, 900),
                ({'workers': 0, 'limit_time_real_cron': 0, 'limit_time_real': 0}, None)):
            with self.subTest(werte=werte), patch(ABLAUF + '.config', werte):
                self.assertEqual(cron_zeitgrenze_s(), erwartet)
        # Schätzung je Adapter: Voxtral und Whisper je Spur mit dem langen Lese-Timeout
        auftrag = self._aufnehmen()
        self.assertEqual(self.env['wb.voip.transkript.adapter.voxtral']._laufzeit_s(auftrag, 'abholen'), 2 * 605)
        self.assertEqual(self.env['wb.voip.transkript.adapter.whisper']._laufzeit_s(auftrag, 'abholen'), 2 * 305)
        self.assertEqual(self.env['wb.voip.zusammenfassung.adapter']._laufzeit_s(self.anbieter), 2 * 125)

    def test_transkript_fehler_art(self):
        with self.assertRaises(ValueError):
            TranskriptFehler('irgendwas', 'x')
        fehler = TranskriptFehler('voruebergehend', 'HTTP 429')
        self.assertEqual((fehler.art, fehler.text), ('voruebergehend', 'HTTP 429'))


@tagged('wb_voip_transkript', 'post_install', '-at_install')
class TestAblaufParallel(TransactionCase):
    """Two crons (cursors) see the same job: exactly one processes it (``SKIP LOCKED``).

    The job lives in a committed transaction (other cursors do not see the test transaction) and is
    removed again in the cleanup; the test database is shared.
    """

    NAME = 'wb_voip_transkript parallel'

    def _cursor(self):
        cr = self.registry.cursor()
        # Nie endlos auf Sperren der Testtransaktion warten
        cr.execute("SET LOCAL lock_timeout = '10s'")
        return cr

    def _aufraeumen(self):
        with self._cursor() as cr:
            env = api.Environment(cr, api.SUPERUSER_ID, {})
            env[AUFTRAG].search([('res_model', '=', self.NAME)]).unlink()
            cr.commit()

    def _anlegen(self):
        self._aufraeumen()
        self.addCleanup(self._aufraeumen)
        with self._cursor() as cr:
            env = api.Environment(cr, api.SUPERUSER_ID, {})
            auftrag = env[AUFTRAG].create({
                'user_id': env.ref('base.user_admin').id, 'company_id': env.ref('base.main_company').id,
                'art': 'gespraech', 'zustand': 'hochgeladen', 'res_model': self.NAME})
            cr.commit()
            return auftrag.id

    def test_parallel_zwei_cursor(self):
        auftrag_id = self._anlegen()
        verarbeitet = []

        def schritt(auftrag):
            if auftrag.id == auftrag_id:
                verarbeitet.append(auftrag.env.cr)

        Auftrag = type(self.env[AUFTRAG])
        with patch.object(Auftrag, '_schritt_senden', schritt), \
                self._cursor() as cr_a, self._cursor() as cr_b:
            try:
                api.Environment(cr_a, api.SUPERUSER_ID, {})[AUFTRAG]._cron_senden()
                # A hält die Sperre bis zum Ende seiner Transaktion
                api.Environment(cr_b, api.SUPERUSER_ID, {})[AUFTRAG]._cron_senden()
            finally:
                cr_a.rollback()
                cr_b.rollback()
        self.assertEqual(verarbeitet, [cr_a])
