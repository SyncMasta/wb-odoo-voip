import json
import logging
from unittest.mock import patch
from urllib.parse import urlsplit

from odoo.tests import HttpCase, tagged

from odoo.addons.wb_voip_transkript.controllers.hook import GEHEIMNIS_FILTER, ratenbegrenzer_zuruecksetzen
from odoo.addons.wb_voip_transkript.models import WEBHOOK_GRENZE_IP

from .fake_adapter import CODE
from .test_ablauf import AblaufBasis

AUFTRAG = 'wb.voip.transkript.auftrag'


@tagged('wb_voip_transkript', 'post_install', '-at_install')
class TestHook(AblaufBasis, HttpCase):
    """Webhook ``/wb_voip_transkript/hook/<code>/<token>``: only triggers fetching (spec 7, 9.6, 14.3)."""

    def setUp(self):
        super().setUp()
        ratenbegrenzer_zuruecksetzen()
        self.addCleanup(ratenbegrenzer_zuruecksetzen)
        self.auftrag = self.Auftrag.create({
            'user_id': self.user_t.id, 'company_id': self.firma.id, 'art': 'gespraech',
            'anbieter_id': self.anbieter.id, 'zustand': 'gesendet', 'extern_id': 'fake-hook',
            'format': 'kanaele', 'kanaele': 2})
        # nur der Pfad: url_open spricht so den Testserver an, nicht web.base.url
        self.url = urlsplit(self.auftrag._webhook_url()).path
        self.abholen = self.env.ref('wb_voip_transkript.cron_abholen')

    def _post(self, url=None, daten=None):
        antwort = self.url_open(url or self.url, data=json.dumps(daten or {'id': 'fake-hook'}),
                                headers={'Content-Type': 'application/json'})
        self.env.invalidate_all()
        return antwort

    def _ausloeser(self):
        return patch.object(type(self.env['ir.cron']), '_trigger', autospec=True)

    def test_webhook_url(self):
        self.assertIn('/wb_voip_transkript/hook/%s/' % CODE, self.url)
        token = self.url.rsplit('/', 1)[1]
        self.assertGreaterEqual(len(token), 32)
        # nur der Hash ist gespeichert
        self.assertNotEqual(self.auftrag.webhook_token_hash, token)
        self.assertNotIn(token, self.auftrag.webhook_token_hash)

    def test_webhook_doppelt_idempotent(self):
        with self._ausloeser() as ausloeser:
            for _nummer in range(2):
                antwort = self._post()
                self.assertEqual(antwort.status_code, 200)
                self.assertEqual(antwort.json(), {})
        self.assertEqual(ausloeser.call_count, 2)
        self.assertEqual({aufruf.args[0].id for aufruf in ausloeser.call_args_list}, {self.abholen.id})
        # der Webhook selbst übernimmt nichts
        self.assertEqual(self.auftrag.zustand, 'gesendet')
        self.Auftrag._cron_abholen()
        self.Auftrag._cron_abholen()
        self.assertEqual(self.auftrag.zustand, 'transkribiert')
        # genau ein Übergang: Status und Ergebnis nur einmal beim Anbieter abgefragt
        self.assertEqual(self.fake.aufrufe['status'], [self.auftrag.id])
        self.assertEqual(self.fake.aufrufe['ergebnis'], [self.auftrag.id])

    def test_webhook_falscher_token(self):
        anderer = self.Auftrag.create({
            'user_id': self.user_t.id, 'company_id': self.firma.id, 'art': 'gespraech',
            'anbieter_id': self.anbieter.id, 'zustand': 'gesendet', 'extern_id': 'fake-anders'})
        token = self.url.rsplit('/', 1)[1]
        falsch = [
            '/wb_voip_transkript/hook/%s/%s' % (CODE, 'x' * 43),
            '/wb_voip_transkript/hook/%s/%s' % (CODE, token[:-1] + ('A' if token[-1] != 'A' else 'B')),
            '/wb_voip_transkript/hook/%s/%s' % ('anderer', token),
            '/wb_voip_transkript/hook/%s/%s' % (CODE, 'kurz'),
        ]
        with self._ausloeser() as ausloeser:
            for url in falsch:
                with self.subTest(url=url):
                    antwort = self._post(url)
                    self.assertEqual(antwort.status_code, 404)
                    self.assertEqual(antwort.json(), {})
        ausloeser.assert_not_called()
        self.assertEqual(anderer.zustand, 'gesendet')

    def test_webhook_ohne_gueltige_signatur(self):
        # Adapter erkennt den Aufruf nicht an (oder fremde extern_id): 200 ohne Auslöser
        with self._ausloeser() as ausloeser:
            for daten in ({'ohne': 'id'}, {'id': 'fake-anders'}):
                antwort = self._post(daten=daten)
                self.assertEqual(antwort.status_code, 200)
                self.assertEqual(antwort.json(), {})
        ausloeser.assert_not_called()

    def test_webhook_rate_limit(self):
        with self._ausloeser():
            for _nummer in range(WEBHOOK_GRENZE_IP):
                self.assertEqual(self._post().status_code, 200)
            antwort = self._post()
        self.assertEqual(antwort.status_code, 429)
        self.assertEqual(antwort.json(), {})

    def test_webhook_zu_gross(self):
        with self._ausloeser() as ausloeser:
            antwort = self._post(daten={'id': 'fake-hook', 'x': 'y' * (70 * 1024)})
        self.assertEqual(antwort.status_code, 413)
        ausloeser.assert_not_called()

    def test_webhook_token_nicht_im_log(self):
        token = self.url.rsplit('/', 1)[1]
        eintrag = logging.LogRecord('werkzeug', logging.INFO, __file__, 1, '%s - - "%s" %s',
                                    ('127.0.0.1', 'POST %s HTTP/1.1' % self.url, 200), None)
        GEHEIMNIS_FILTER.filter(eintrag)
        self.assertNotIn(token, eintrag.getMessage())

    def test_webhook_nach_abholen_harmlos(self):
        self.Auftrag._cron_abholen()
        self.assertEqual(self.auftrag.zustand, 'transkribiert')
        with self._ausloeser() as ausloeser:
            antwort = self._post()
        self.assertEqual(antwort.status_code, 200)
        ausloeser.assert_not_called()
        self.Auftrag._cron_abholen()
        self.assertEqual(self.fake.aufrufe['ergebnis'], [self.auftrag.id])
