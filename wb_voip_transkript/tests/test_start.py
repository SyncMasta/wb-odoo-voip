import hashlib
from unittest.mock import patch

from dateutil.relativedelta import relativedelta
from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.wb_voip_transkript.models import MAX_DAUER_MIN_STANDARD, NACHWEIS_JAHRE, STUECK_S
from odoo.addons.wb_voip_transkript.models.einwilligung import nummer_hash

from .common import TranskriptCase


@tagged('wb_voip_transkript', 'post_install', '-at_install')
class TestStart(TranskriptCase):
    """Consent, start, end and revocation of a call recording (spec 6, 9 steps 1–5)."""

    def setUp(self):
        super().setUp()
        self._lizenz_vtrs()
        self.firma = self.env.company
        self.anbieter = self._bereit(self.firma)
        self.kunde = self.env['res.partner'].create({'name': 'Kunde Muster', 'phone': '+49 170 1234567'})
        self.anruf = self._anruf(self.user_t, partner=self.kunde)
        self.Auftrag = self.env['wb.voip.transkript.auftrag']
        self.Nachweis = self.env['wb.voip.transkript.einwilligung']

    def _starten(self, art='zugestimmt', anruf=None, user=None, **kwargs):
        return (anruf or self.anruf).with_user(user or self.user_t).wb_voip_transkript_starten(art, **kwargs)

    def _auftraege(self, anruf=None):
        return self.Auftrag.search([('anruf_id', '=', (anruf or self.anruf).id)])

    def _nachweise(self, anruf=None):
        return self.Nachweis.search([('anruf_id', '=', (anruf or self.anruf).id)])

    def _stueck(self, ergebnis, folge=0, spur='0', user=None):
        return self.Auftrag.with_user(user or self.user_t)._stueck_annehmen(
            ergebnis['auftrag_id'], ergebnis['token'], folge, spur, b'OggS-ton-%d' % folge)

    def _abgewiesen(self, ausnahme=UserError, **kwargs):
        with self.assertRaises(ausnahme):
            self._starten(**kwargs)
        self.assertFalse(self._auftraege(kwargs.get('anruf')))
        self.assertFalse(self._nachweise(kwargs.get('anruf')))

    # --- Bedingungen ---

    def test_start_ohne_freigabe(self):
        self.user_t.wb_voip_transkript_freigabe = False
        self._abgewiesen()

    def test_start_nicht_bereit(self):
        self.firma.wb_voip_transkript_datenschutz_url = False
        self._abgewiesen()

    def test_start_kontakt_abgelehnt(self):
        self.kunde.wb_voip_aufnahme_einwilligung = 'abgelehnt'
        self._abgewiesen()

    def test_start_schriftlich_nur_bei_schriftlicher_einwilligung(self):
        self._abgewiesen(art='schriftlich')
        self.kunde.wb_voip_aufnahme_einwilligung = 'schriftlich'
        ergebnis = self._starten('schriftlich')
        self.assertEqual(self._nachweise().art, 'schriftlich_dauerhaft')
        self.assertTrue(ergebnis['token'])

    def test_start_fremder_anruf(self):
        fremd = self._anruf(self.user_a)
        # AccessError ist eine Unterklasse von UserError (Datensatzregel oder Besitzprüfung)
        self._abgewiesen(ausnahme=UserError, anruf=fremd)
        # auch der Transkript-Manager startet nicht für fremde Anrufe
        self._abgewiesen(ausnahme=UserError, anruf=self.anruf, user=self.user_tm)

    def test_start_anruf_beendet(self):
        beendet = self._anruf(self.user_t, zustand='beendet', partner=self.kunde)
        self._abgewiesen(anruf=beendet)

    def test_start_ohne_vtrs(self):
        self._lizenz_vtrs(gueltig=False)
        self._abgewiesen()

    def test_start_ohne_transkript_gruppe(self):
        # VoIP-Benutzer ohne Transkript-Rolle, eigener Anruf
        anruf = self._anruf(self.user_a)
        self._abgewiesen(ausnahme=AccessError, anruf=anruf, user=self.user_a)

    def test_start_ungueltige_art(self):
        self._abgewiesen(art='einfach_so')

    def test_start_anbieter_fehlt_oder_fremde_firma(self):
        self.anbieter.api_key = False
        self._abgewiesen()
        self.anbieter.api_key = 'test-schluessel'
        # Manager könnte per RPC einen Anbieter einer anderen Firma eintragen (an der Prüfung vorbei)
        firma_b = self.env['res.company'].create({'name': 'Transkript Firma B'})
        self.env.cr.execute(
            "UPDATE wb_voip_transkript_anbieter SET company_id = %s WHERE id = %s",
            (firma_b.id, self.anbieter.id))
        self.anbieter.invalidate_recordset()
        self._abgewiesen()

    # --- Start ---

    def test_start_legt_nachweis_an(self):
        ergebnis = self._starten()
        self.assertEqual(set(ergebnis), {'auftrag_id', 'token', 'format', 'stueck_s', 'max_dauer_s'})
        self.assertEqual(ergebnis['format'], 'kanaele')
        self.assertEqual(ergebnis['stueck_s'], STUECK_S)
        self.assertEqual(ergebnis['max_dauer_s'], MAX_DAUER_MIN_STANDARD * 60)
        auftrag = self._auftraege()
        self.assertEqual(auftrag.id, ergebnis['auftrag_id'])
        self.assertEqual(auftrag.zustand, 'aufnahme')
        self.assertEqual((auftrag.user_id, auftrag.partner_id, auftrag.anbieter_id, auftrag.art),
                         (self.user_t, self.kunde, self.anbieter, 'gespraech'))
        # Token nur als Hash gespeichert
        self.assertEqual(auftrag.upload_token_hash, hashlib.sha256(ergebnis['token'].encode()).hexdigest())
        self.assertGreaterEqual(len(ergebnis['token']), 40)
        self.assertTrue(auftrag.upload_bis)
        nachweis = auftrag.einwilligung_id
        self.assertEqual(nachweis, self._nachweise())
        self.assertEqual(nachweis.art, 'muendlich_je_anruf')
        self.assertEqual(nachweis.user_id, self.user_t)
        self.assertEqual(nachweis.company_id, self.firma)
        self.assertTrue(nachweis.zeit)
        self.assertTrue(nachweis.ansage_fassung.startswith('%d:' % self.firma.wb_voip_transkript_ansage_fassung))
        # Rufnummer nur als HMAC, nie im Klartext
        self.assertTrue(nachweis.nummer_hash)
        self.assertNotIn('1701234567', nachweis.nummer_hash)
        self.assertEqual(nachweis.nummer_hash, nummer_hash(self.env, '+491701234567'))
        self.assertNotEqual(nummer_hash(self.env, '+491701234567'), nummer_hash(self.env, '+491701234568'))

    def test_start_zweimal_selber_auftrag(self):
        erst = self._starten()
        zweit = self._starten()
        self.assertEqual(erst['auftrag_id'], zweit['auftrag_id'])
        self.assertNotEqual(erst['token'], zweit['token'])
        self.assertEqual(len(self._auftraege()), 1)
        self.assertEqual(len(self._nachweise()), 1)
        # altes Token gilt nicht mehr, neues schon
        self.assertEqual(self._stueck(erst), 403)
        self.assertEqual(self._stueck(zweit), 200)

    def test_start_ansage_automatisch_und_loeschfrist(self):
        self._abgewiesen(ansage_automatisch='ja')
        self._starten(ansage_automatisch=True)
        nachweis = self._nachweise()
        self.assertIs(nachweis.ansage_automatisch, True)
        self.assertEqual(nachweis.loeschen_ab, nachweis.zeit.date() + relativedelta(years=NACHWEIS_JAHRE))
        anruf = self._anruf(self.user_t, partner=self.kunde)
        self._starten(anruf=anruf)
        self.assertIs(self._nachweise(anruf).ansage_automatisch, False)

    def test_ansage_besondere_kategorien_und_fassung(self):
        anruf = self.anruf.with_user(self.user_t)
        text = anruf._wb_voip_transkript_ansage(self.firma)
        fassung = anruf._wb_voip_transkript_fassung(self.firma)
        self.assertNotIn('special categories', text)
        self.firma.wb_voip_transkript_besondere_kategorien = True
        mit_satz = anruf._wb_voip_transkript_ansage(self.firma)
        self.assertIn('special categories of personal data', mit_satz)
        self.assertIn('special categories', anruf.wb_voip_transkript_status()['ansage_text'])
        fassung_satz = anruf._wb_voip_transkript_fassung(self.firma)
        self.assertNotEqual(fassung_satz, fassung)
        # gleiche Fassungsnummer, aber gezeigter Text (URL) anders → anderer Hash
        self.firma.wb_voip_transkript_datenschutz_url = 'https://firma.example/datenschutz-neu'
        fassung_url = anruf._wb_voip_transkript_fassung(self.firma)
        self.assertNotEqual(fassung_url, fassung_satz)
        self.assertEqual(fassung_url.split(':')[0], fassung_satz.split(':')[0])
        # der Nachweis speichert die Fassung des gezeigten Texts
        self._starten()
        self.assertEqual(self._nachweise().ansage_fassung, fassung_url)

    def test_offene_aufnahme_eindeutig(self):
        werte = {'anruf_id': self.anruf.id, 'user_id': self.user_t.id, 'art': 'gespraech',
                 'company_id': self.firma.id, 'zustand': 'aufnahme'}
        self.Auftrag.create(werte)
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'):
            self.Auftrag.create(dict(werte, zustand='einwilligung'))
        # abgeschlossene Aufträge desselben Anrufs sind erlaubt
        self.Auftrag.create(dict(werte, zustand='hochgeladen'))

    def test_abgelehnt_dauerhaft(self):
        # ohne vorhandene Aufnahmen keine Frage nach dem Löschen (Entscheidung 06.12.2026)
        self.assertEqual(self._starten('abgelehnt', dauerhaft_ablehnen=True),
                         {'abgelehnt': True, 'loeschen_fragen': False, 'manager': False})
        self.assertEqual(self.kunde.wb_voip_aufnahme_einwilligung, 'abgelehnt')
        self.assertFalse(self._auftraege())
        self.assertFalse(self._nachweise())
        # ohne „dauerhaft“ bleibt der Kontakt unverändert
        anruf = self._anruf(self.user_t, partner=self.env['res.partner'].create({'name': 'Zweiter Kunde'}))
        self.assertEqual(self._starten('abgelehnt', anruf=anruf),
                         {'abgelehnt': True, 'loeschen_fragen': False, 'manager': False})
        self.assertEqual(anruf.partner_id.wb_voip_aufnahme_einwilligung, 'nachfragen')

    # --- Status ---

    def test_status(self):
        status = self.anruf.with_user(self.user_t).wb_voip_transkript_status()
        self.assertTrue(status['moeglich'])
        self.assertFalse(status['grund'])
        self.assertEqual(status['kontakt'], 'nachfragen')
        self.assertIn(self.firma.name, status['ansage_text'])
        self.assertNotIn('{company}', status['ansage_text'])
        self.assertEqual(status['datenschutz_url'], 'https://firma.example/datenschutz')
        self.assertFalse(status['ansage_audio_url'])
        self.assertFalse(status['auftrag'])
        ergebnis = self._starten()
        status = self.anruf.with_user(self.user_t).wb_voip_transkript_status()
        self.assertEqual(status['auftrag'], {'id': ergebnis['auftrag_id'], 'zustand': 'aufnahme'})
        # Grund statt Fehler, wenn etwas fehlt
        self.kunde.wb_voip_aufnahme_einwilligung = 'abgelehnt'
        status = self.anruf.with_user(self.user_t).wb_voip_transkript_status()
        self.assertFalse(status['moeglich'])
        self.assertTrue(status['grund'])
        self.assertEqual(status['kontakt'], 'abgelehnt')

    def test_status_ohne_transkript_gruppe(self):
        anruf = self._anruf(self.user_a, partner=self.kunde)
        status = anruf.with_user(self.user_a).wb_voip_transkript_status()
        self.assertFalse(status['moeglich'])
        self.assertTrue(status['grund'])
        self.assertFalse(status['ansage_text'])
        self.assertFalse(status['datenschutz_url'])

    def test_status_ohne_lizenz(self):
        self._lizenz_vtrs(gueltig=False)
        status = self.anruf.with_user(self.user_t).wb_voip_transkript_status()
        self.assertFalse(status['moeglich'])
        self.assertTrue(status['grund'])

    # --- Ende und Widerruf ---

    def test_ende_triggert_cron(self):
        ergebnis = self._starten()
        self.assertEqual(self._stueck(ergebnis), 200)
        cron = self.env.ref('wb_voip_transkript.cron_senden')
        with patch.object(type(self.env['ir.cron']), '_trigger', autospec=True) as trigger:
            self.env['wb.voip.anruf'].with_user(self.user_t).wb_voip_transkript_ende(
                ergebnis['auftrag_id'], 'aufgelegt')
        auftrag = self._auftraege()
        self.assertEqual(auftrag.zustand, 'hochgeladen')
        self.assertFalse(auftrag.upload_token_hash)
        self.assertEqual([aufruf.args[0] for aufruf in trigger.call_args_list], [cron])
        # zweites Ende ändert nichts
        self.env['wb.voip.anruf'].with_user(self.user_t).wb_voip_transkript_ende(
            ergebnis['auftrag_id'], 'stopp')
        self.assertEqual(auftrag.zustand, 'hochgeladen')

    def test_ende_ohne_stueck_abgebrochen(self):
        ergebnis = self._starten()
        with patch.object(type(self.env['ir.cron']), '_trigger', autospec=True) as trigger:
            self.env['wb.voip.anruf'].with_user(self.user_t).wb_voip_transkript_ende(
                ergebnis['auftrag_id'], 'konferenz')
        self.assertEqual(self._auftraege().zustand, 'abgebrochen')
        trigger.assert_not_called()

    def test_bus_status(self):
        """Start, end and revocation tell the user's tabs only call id and state."""
        Users = type(self.env['res.users'])
        with patch.object(Users, '_bus_send', autospec=True) as bus, \
                patch.object(type(self.env['ir.cron']), '_trigger', autospec=True):
            ergebnis = self._starten()
            self.assertEqual(self._stueck(ergebnis), 200)
            self.env['wb.voip.anruf'].with_user(self.user_t).wb_voip_transkript_ende(
                ergebnis['auftrag_id'], 'aufgelegt')
            self.env['wb.voip.anruf'].with_user(self.user_t).wb_voip_transkript_widerruf(
                ergebnis['auftrag_id'])
        meldungen = [(aufruf.args[0], aufruf.args[1], aufruf.args[2]) for aufruf in bus.call_args_list
                     if aufruf.args[1] == 'wb_voip_transkript/status']
        self.assertEqual(meldungen, [
            (self.user_t, 'wb_voip_transkript/status',
             {'anruf_id': self.anruf.id, 'auftrag_id': ergebnis['auftrag_id'], 'zustand': zustand})
            for zustand in ('aufnahme', 'hochgeladen', 'widerrufen')])

    def test_ende_pruefungen(self):
        ergebnis = self._starten()
        Anruf = self.env['wb.voip.anruf']
        with self.assertRaises(UserError):
            Anruf.with_user(self.user_t).wb_voip_transkript_ende(ergebnis['auftrag_id'], 'irgendwas')
        for user in (self.user_tm, self.user_a):
            with self.subTest(user=user.login), self.assertRaises(AccessError):
                Anruf.with_user(user).wb_voip_transkript_ende(ergebnis['auftrag_id'], 'stopp')
            with self.subTest(user=user.login), self.assertRaises(AccessError):
                Anruf.with_user(user).wb_voip_transkript_widerruf(ergebnis['auftrag_id'])
        self.assertEqual(self._auftraege().zustand, 'aufnahme')


@tagged('wb_voip_transkript', 'post_install', '-at_install')
class TestSessionInfo(HttpCase):
    """``session_info`` shows the record button only to transcript users with an active phone."""

    def test_session_info_aufnahmeknopf(self):
        benutzer = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Session Test', 'login': 'wb_voip_transkript_session',
            'password': 'transkript-test-pw', 'group_ids': [(6, 0, [self.env.ref('base.group_user').id])],
        })
        gruppe = self.env.ref('wb_voip_transkript.group_wb_voip_transkript_user')
        Users = type(self.env['res.users'])
        with patch.object(Users, '_wb_voip_session_aktiv', return_value=True):
            self.authenticate('wb_voip_transkript_session', 'transkript-test-pw')
            info = self.make_jsonrpc_request('/web/session/get_session_info', {})
            self.assertIs(info['wb_voip_transkript_benutzer'], False)
            benutzer.write({'group_ids': [(4, gruppe.id)]})
            info = self.make_jsonrpc_request('/web/session/get_session_info', {})
            self.assertIs(info['wb_voip_transkript_benutzer'], True)
