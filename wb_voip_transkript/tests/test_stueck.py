import base64
import os
import struct
from datetime import timedelta
from unittest.mock import patch

from cryptography.fernet import Fernet

from odoo import fields, http
from odoo.exceptions import AccessError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.wb_voip_transkript.models import MAX_STUECK_BYTES

from .common import TranskriptCase

ROUTE = '/wb_voip_transkript/stueck'
WIDERRUF_ROUTE = '/wb_voip_transkript/widerruf'
AUFTRAG = 'wb.voip.transkript.auftrag'


class StueckBasis(TranskriptCase):

    def setUp(self):
        super().setUp()
        self._lizenz_vtrs()
        self.firma = self.env.company
        self._bereit(self.firma)
        self.kunde = self.env['res.partner'].create({'name': 'Kunde Muster', 'phone': '+49 170 1234567'})
        self.anruf = self._anruf(self.user_t, partner=self.kunde)
        self.Auftrag = self.env[AUFTRAG]

    def _starten(self):
        return self.anruf.with_user(self.user_t).wb_voip_transkript_starten('zugestimmt')

    def _stuecke(self, auftrag_id):
        # res_field im Filter, sonst blendet ir.attachment Feld-Anhänge aus
        return self.env['ir.attachment'].search([
            ('res_model', '=', AUFTRAG), ('res_id', '=', auftrag_id), ('res_field', '=', 'ton_stueck')])

    def _alle_anhaenge(self, auftrag_id):
        return self.env['ir.attachment'].search([
            ('res_model', '=', AUFTRAG), ('res_id', '=', auftrag_id),
            '|', ('res_field', '=', False), ('res_field', '!=', False)])


@tagged('wb_voip_transkript', 'post_install', '-at_install')
class TestStueck(StueckBasis):
    """Encrypted chunk storage, duplicates, gaps, late chunks and revocation (model level)."""

    def _stueck(self, ergebnis, folge=0, spur='0', daten=None, token=None):
        return self.Auftrag.with_user(self.user_t)._stueck_annehmen(
            ergebnis['auftrag_id'], token or ergebnis['token'], folge, spur,
            daten if daten is not None else b'OggS-ton-%d' % folge)

    def test_stueck_verschluesselt(self):
        ergebnis = self._starten()
        daten = b'OggS\x00\x02' + bytes(range(256))
        self.assertEqual(self._stueck(ergebnis, daten=daten), 200)
        stueck = self._stuecke(ergebnis['auftrag_id'])
        self.assertEqual(len(stueck), 1)
        self.assertEqual(stueck.name, '0-00000')
        self.assertNotEqual(stueck.raw, daten)
        self.assertNotIn(daten, stueck.raw)
        self.assertEqual(Fernet(self.voip_schluessel).decrypt(stueck.raw), daten)
        self.assertFalse(stueck.public)
        # Ton nie an Benutzer: weder der Aufnehmende noch der Manager liest das Stück
        for user in (self.user_t, self.user_tm):
            with self.subTest(user=user.login), self.assertRaises(AccessError):
                stueck.with_user(user).check_access('read')
            self.assertFalse(self.env['ir.attachment'].with_user(user).search([
                ('res_model', '=', AUFTRAG), ('res_id', '=', ergebnis['auftrag_id'])]))
        auftrag = self.Auftrag.browse(ergebnis['auftrag_id'])
        self.assertEqual(auftrag.stuecke, 1)
        self.assertTrue(auftrag.letztes_stueck_am)

    def test_stueck_doppelt_luecke_spaet(self):
        ergebnis = self._starten()
        auftrag = self.Auftrag.browse(ergebnis['auftrag_id'])
        self.assertEqual(self._stueck(ergebnis, 0), 200)
        self.assertEqual(self._stueck(ergebnis, 0, daten=b'anderer Inhalt'), 200)
        self.assertEqual(len(self._stuecke(auftrag.id)), 1)
        self.assertEqual(self._stueck(ergebnis, 2), 200)
        self.assertEqual(auftrag.luecken, '1')
        # die andere Spur hat eigene Folgen
        self.assertEqual(self._stueck(ergebnis, 0, spur='1'), 200)
        self.assertEqual(auftrag.luecken, '1')
        # nachgereichtes Stück schließt die Lücke
        self.assertEqual(self._stueck(ergebnis, 1), 200)
        self.assertFalse(auftrag.luecken)
        self.assertEqual(auftrag.stuecke, 4)
        self.env['wb.voip.anruf'].with_user(self.user_t).wb_voip_transkript_ende(auftrag.id, 'stopp')
        self.assertEqual(auftrag.zustand, 'hochgeladen')
        self.assertEqual(self._stueck(ergebnis, 3), 409)
        self.assertEqual(len(self._stuecke(auftrag.id)), 4)

    def test_stueck_ungueltige_angaben(self):
        ergebnis = self._starten()
        # Format „kanaele“: nur Spur 0 und 1; Folge nicht negativ und nicht über die Höchstdauer
        for folge, spur in ((0, 'm'), (-1, '0'), (10 ** 9, '0'), (0, '2')):
            with self.subTest(folge=folge, spur=spur):
                self.assertEqual(self._stueck(ergebnis, folge, spur), 400)
        self.assertFalse(self._stuecke(ergebnis['auftrag_id']))

    def test_stueck_token_abgelaufen_oder_falsch(self):
        ergebnis = self._starten()
        self.assertEqual(self._stueck(ergebnis, token='erfunden'), 403)
        self.Auftrag.browse(ergebnis['auftrag_id']).write(
            {'upload_bis': fields.Datetime.now() - timedelta(seconds=1)})
        self.assertEqual(self._stueck(ergebnis), 403)
        self.assertFalse(self._stuecke(ergebnis['auftrag_id']))

    @mute_logger('odoo.addons.wb_voip_transkript.models.auftrag')
    def test_stueck_ohne_fernet_schluessel(self):
        ergebnis = self._starten()
        with patch.dict(os.environ, {'WB_VOIP_FERNET_KEY': ''}):
            self.assertEqual(self._stueck(ergebnis), 503)
        self.assertFalse(self._stuecke(ergebnis['auftrag_id']))

    def test_widerruf_loescht(self):
        ergebnis = self._starten()
        auftrag = self.Auftrag.browse(ergebnis['auftrag_id'])
        self.assertEqual(self._stueck(ergebnis, 0), 200)
        self.assertEqual(self._stueck(ergebnis, 1), 200)
        self.assertEqual(len(self._stuecke(auftrag.id)), 2)
        self.env['wb.voip.anruf'].with_user(self.user_t).wb_voip_transkript_widerruf(auftrag.id)
        self.assertFalse(self._alle_anhaenge(auftrag.id))
        self.assertEqual(auftrag.zustand, 'widerrufen')
        self.assertFalse(auftrag.upload_token_hash)
        self.assertTrue(auftrag.ton_geloescht_am)
        self.assertTrue(auftrag.einwilligung_id.widerrufen_am)
        self.assertEqual(self._stueck(ergebnis, 2), 409)
        self.assertFalse(self._alle_anhaenge(auftrag.id))
        # zweiter Widerruf ist harmlos
        self.env['wb.voip.anruf'].with_user(self.user_t).wb_voip_transkript_widerruf(auftrag.id)
        self.assertEqual(auftrag.zustand, 'widerrufen')

    def test_widerruf_nach_ende_hochgeladen(self):
        """A revoke that arrives late (job already ``hochgeladen``, not yet sent) still deletes
        everything, so the cron never sends revoked audio."""
        ergebnis = self._starten()
        auftrag = self.Auftrag.browse(ergebnis['auftrag_id'])
        self.assertEqual(self._stueck(ergebnis, 0), 200)
        Anruf = self.env['wb.voip.anruf'].with_user(self.user_t)
        with patch.object(type(self.env['ir.cron']), '_trigger', autospec=True):
            Anruf.wb_voip_transkript_ende(auftrag.id, 'aufgelegt')
        self.assertEqual(auftrag.zustand, 'hochgeladen')
        self.assertTrue(self._stuecke(auftrag.id))
        Anruf.wb_voip_transkript_widerruf(auftrag.id)
        self.assertEqual(auftrag.zustand, 'widerrufen')
        self.assertFalse(self._alle_anhaenge(auftrag.id))
        self.assertTrue(auftrag.einwilligung_id.widerrufen_am)


@tagged('wb_voip_transkript', 'post_install', '-at_install')
class TestStueckRoute(StueckBasis, HttpCase):
    """The upload route: login, CSRF, token, owner, size (spec 14.1)."""

    PASSWORT = 'wb-voip-transkript-test-pw'

    def setUp(self):
        super().setUp()
        for user in (self.user_t, self.user_tm):
            user.password = self.PASSWORT

    def _post(self, auftrag_id, token, daten=b'OggS-ton', folge=0, spur='0', csrf=True):
        felder = {'auftrag_id': str(auftrag_id), 'token': token, 'folge': str(folge), 'spur': spur}
        if csrf:
            felder['csrf_token'] = http.Request.csrf_token(self)
        antwort = self.url_open(ROUTE, data=felder,
                                files={'daten': ('stueck.webm', daten, 'application/octet-stream')})
        self.env.invalidate_all()
        return antwort

    def test_stueck_route(self):
        ergebnis = self._starten()
        self.authenticate(self.user_t.login, self.PASSWORT)
        antwort = self._post(ergebnis['auftrag_id'], ergebnis['token'])
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(antwort.json(), {'ok': True})
        self.assertEqual(len(self._stuecke(ergebnis['auftrag_id'])), 1)

    def test_upload_ohne_einwilligung(self):
        # Auftrag ohne Start (kein Nachweis, kein Token) und erfundener Auftrag
        auftrag = self.Auftrag.create({
            'user_id': self.user_t.id, 'art': 'gespraech', 'company_id': self.firma.id,
            'anruf_id': self.anruf.id, 'zustand': 'aufnahme'})
        self.authenticate(self.user_t.login, self.PASSWORT)
        for auftrag_id in (auftrag.id, auftrag.id + 100000):
            with self.subTest(auftrag_id=auftrag_id):
                antwort = self._post(auftrag_id, 'erfundenes-token-0123456789')
                self.assertEqual(antwort.status_code, 403)
                self.assertEqual(antwort.json(), {'ok': False})
        self.assertFalse(self._alle_anhaenge(auftrag.id))

    def test_widerruf_route_ohne_sitzung(self):
        # Sitzung abgelaufen oder abgemeldet (Review M-3): das Token allein reicht, ohne CSRF
        ergebnis = self._starten()
        auftrag = self.Auftrag.browse(ergebnis['auftrag_id'])
        for felder, status in (({'auftrag_id': 'x', 'token': ergebnis['token']}, 400),
                               ({'auftrag_id': str(auftrag.id), 'token': 'falsch'}, 403)):
            with self.subTest(felder=felder):
                antwort = self.url_open(WIDERRUF_ROUTE, data=felder)
                self.assertEqual(antwort.status_code, status)
                self.assertEqual(antwort.json(), {'ok': False})
        self.env.invalidate_all()
        self.assertEqual(auftrag.zustand, 'aufnahme')
        antwort = self.url_open(WIDERRUF_ROUTE, data={'auftrag_id': str(auftrag.id), 'token': ergebnis['token']})
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(antwort.json(), {'ok': True})
        self.env.invalidate_all()
        self.assertEqual(auftrag.zustand, 'widerrufen')
        self.assertFalse(self._stuecke(auftrag.id))

    def test_stueck_zu_gross(self):
        ergebnis = self._starten()
        self.authenticate(self.user_t.login, self.PASSWORT)
        antwort = self._post(ergebnis['auftrag_id'], ergebnis['token'], daten=b'x' * (MAX_STUECK_BYTES + 1))
        self.assertEqual(antwort.status_code, 413)
        self.assertFalse(self._stuecke(ergebnis['auftrag_id']))

    def test_stueck_fremder_benutzer(self):
        ergebnis = self._starten()
        # der Manager sieht den Auftrag per Regel, darf aber nichts hochladen, auch mit echtem Token
        self.authenticate(self.user_tm.login, self.PASSWORT)
        antwort = self._post(ergebnis['auftrag_id'], ergebnis['token'])
        self.assertEqual(antwort.status_code, 403)
        self.assertFalse(self._stuecke(ergebnis['auftrag_id']))

    @mute_logger('odoo.http')
    def test_stueck_ohne_csrf(self):
        ergebnis = self._starten()
        self.authenticate(self.user_t.login, self.PASSWORT)
        antwort = self._post(ergebnis['auftrag_id'], ergebnis['token'], csrf=False)
        self.assertEqual(antwort.status_code, 400)
        self.assertFalse(self._stuecke(ergebnis['auftrag_id']))

    def test_ansage_audio(self):
        wav = (b'RIFF' + struct.pack('<I', 36) + b'WAVEfmt '
               + struct.pack('<IHHIIHH', 16, 1, 1, 8000, 16000, 2, 16) + b'data' + struct.pack('<I', 0))
        # ohne Audio: 404
        self.authenticate(self.user_t.login, self.PASSWORT)
        self.assertEqual(self.url_open('/wb_voip_transkript/ansage/%d' % self.anruf.id).status_code, 404)
        self.firma.wb_voip_transkript_ansage_audio = base64.b64encode(wav)
        url = self.anruf.with_user(self.user_t).wb_voip_transkript_status()['ansage_audio_url']
        self.assertTrue(url)
        self.authenticate(self.user_t.login, self.PASSWORT)
        antwort = self.url_open(url)
        self.assertEqual(antwort.status_code, 200)
        self.assertTrue(antwort.headers['Content-Type'].startswith('audio/'))
        self.assertEqual(antwort.content, wav)
        # fremder Anruf: nicht gefunden
        self.authenticate(self.user_tm.login, self.PASSWORT)
        self.assertEqual(self.url_open(url).status_code, 404)
        # keine Audiodatei (z. B. HTML): nie ausliefern
        self.firma.wb_voip_transkript_ansage_audio = base64.b64encode(
            b'<html><script>alert(1)</script></html>')
        self.authenticate(self.user_t.login, self.PASSWORT)
        self.assertEqual(self.url_open(url).status_code, 404)
