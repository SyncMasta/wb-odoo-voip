from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .test_ablauf import AblaufBasis

BUS_STATUS = 'wb_voip_transkript/status'


@tagged('wb_voip_transkript', 'post_install', '-at_install')
class TestWiderrufNachStopp(AblaufBasis):
    """Revocation after the stop until the result is applied (decision 06.12.2026) and with the
    revocation token when the session is gone (review M-3)."""

    def _ansicht(self, auftrag, user=None):
        return auftrag.with_user(user or self.user_t)._fuer_ansicht()

    def _widerrufen(self, auftrag):
        return self.env['wb.voip.anruf'].with_user(self.user_t).wb_voip_transkript_widerruf(auftrag.id)

    def test_widerruf_nach_stopp_in_jedem_zwischenstand(self):
        for zustand in ('hochgeladen', 'gesendet', 'transkribiert'):
            with self.subTest(zustand=zustand):
                self.fake.aufrufe['loeschen'].clear()
                self.anruf = self._anruf(self.user_t, partner=self.kunde)
                auftrag = self._aufnehmen()
                if zustand != 'hochgeladen':
                    self.fake.status_folge = ['wartet'] if zustand == 'gesendet' else []
                    self.Auftrag._cron_senden()
                    self.Auftrag._cron_abholen()
                self.assertEqual(auftrag.zustand, zustand)
                self.assertTrue(self._ansicht(auftrag)['darf_widerrufen'])
                self.assertTrue(self._widerrufen(auftrag))
                self.assertEqual(auftrag.zustand, 'widerrufen')
                self.assertFalse(self._stuecke(auftrag))
                self.assertFalse(auftrag.transkript_attachment_id)
                self.assertTrue(auftrag.einwilligung_id.widerrufen_am)
                if zustand == 'hochgeladen':
                    self.assertFalse(auftrag.anbieter_loeschen_ab)
                else:
                    # schon beim Anbieter: dort wird ebenfalls gelöscht
                    self.assertTrue(auftrag.anbieter_loeschen_ab)
                    self.Auftrag._cron_anbieter_loeschen()
                    self.assertEqual(self.fake.aufrufe['loeschen'], ['fake-%d' % auftrag.id])
                # danach wird nichts mehr gesendet oder abgeholt
                gesendet = list(self.fake.aufrufe['senden'])
                self._crons()
                self.assertEqual(self.fake.aufrufe['senden'], gesendet)
                self.assertEqual(auftrag.zustand, 'widerrufen')
                self.assertFalse(self._ansicht(auftrag)['darf_widerrufen'])

    def test_darf_widerrufen_nur_eigene_gespraeche_vor_dem_anwenden(self):
        auftrag = self._aufnehmen(ende=False)
        # während der Aufnahme widerruft die Anzeige, nicht die Ergebnisansicht
        self.assertFalse(self._ansicht(auftrag)['darf_widerrufen'])
        self.env['wb.voip.anruf'].with_user(self.user_t).wb_voip_transkript_ende(auftrag.id, 'stopp')
        self.assertTrue(self._ansicht(auftrag)['darf_widerrufen'])
        # Manager sieht den Auftrag, widerruft aber nicht für den Aufnehmenden
        self.assertFalse(self._ansicht(auftrag, self.user_tm)['darf_widerrufen'])
        with self.assertRaises(AccessError):
            self.env['wb.voip.anruf'].with_user(self.user_tm).wb_voip_transkript_widerruf(auftrag.id)
        self._crons()
        self.assertEqual(auftrag.zustand, 'angewendet')
        self.assertFalse(self._ansicht(auftrag)['darf_widerrufen'])
        with self.assertRaises(UserError):
            self._widerrufen(auftrag)
        self.assertEqual(auftrag.zustand, 'angewendet')

    def test_widerruf_token_bleibt_bis_zum_anwenden(self):
        start = self.anruf.with_user(self.user_t).wb_voip_transkript_starten('zugestimmt')
        auftrag = self.Auftrag.browse(start['auftrag_id'])
        for spur in ('0', '1'):
            self.assertEqual(self.Auftrag.with_user(self.user_t)._stueck_annehmen(
                auftrag.id, start['token'], 0, spur, b'ton'), 200)
        self.assertTrue(auftrag.sudo().widerruf_token_hash)
        self.assertNotEqual(auftrag.sudo().widerruf_token_hash, start['token'])
        self.env['wb.voip.anruf'].with_user(self.user_t).wb_voip_transkript_ende(auftrag.id, 'stopp')
        # Upload-Token endet mit der Aufnahme, das Widerrufs-Token nicht
        self.assertTrue(auftrag._widerruf_token_gueltig(start['token']))
        self._crons()
        self.assertEqual(auftrag.zustand, 'angewendet')
        self.assertFalse(auftrag.sudo().widerruf_token_hash)
        self.assertEqual(self.Auftrag._widerruf_per_token(auftrag.id, start['token']), 403)

    def test_token_widerruf_nach_abbruch_ohne_sitzung(self):
        # Sitzung abgelaufen, die Aufnahme bleibt ohne Stücke: der Cron beendet sie als abgebrochen
        start = self.anruf.with_user(self.user_t).wb_voip_transkript_starten('zugestimmt')
        auftrag = self.Auftrag.browse(start['auftrag_id'])
        self.assertEqual(self.Auftrag.with_user(self.user_t)._stueck_annehmen(
            auftrag.id, start['token'], 0, '0', b'ton'), 200)
        auftrag.letztes_stueck_am = fields.Datetime.now() - timedelta(minutes=6)
        self.Auftrag._cron_abbruch()
        self.assertEqual(auftrag.zustand, 'hochgeladen')
        # Widerruf ohne Sitzung (öffentlicher Benutzer), nur mit dem Token
        oeffentlich = self.env.ref('base.public_user')
        Oeffentlich = self.Auftrag.with_user(oeffentlich)
        self.assertEqual(Oeffentlich._widerruf_per_token(auftrag.id, 'falsches-token'), 403)
        self.assertEqual(Oeffentlich._widerruf_per_token(auftrag.id + 100000, start['token']), 403)
        self.assertEqual(Oeffentlich._widerruf_per_token('x', start['token']), 400)
        self.assertEqual(Oeffentlich._widerruf_per_token(auftrag.id, None), 400)
        self.assertEqual(auftrag.zustand, 'hochgeladen')
        with patch.object(type(self.env['res.users']), '_bus_send', autospec=True) as senden:
            self.assertEqual(Oeffentlich._widerruf_per_token(auftrag.id, start['token']), 200)
        self.assertEqual(auftrag.zustand, 'widerrufen')
        self.assertFalse(self._stuecke(auftrag))
        self.assertTrue(auftrag.einwilligung_id.widerrufen_am)
        # Bus nur mit Kennungen, nie mit dem Token
        for aufruf in senden.call_args_list:
            self.assertNotIn(start['token'], str(aufruf.args))
        # wiederholt: bleibt erledigt; der widerrufene Ton wird nie gesendet
        self.assertEqual(Oeffentlich._widerruf_per_token(auftrag.id, start['token']), 200)
        self._crons()
        self.assertFalse(self.fake.aufrufe['senden'])

    def test_token_widerruf_waehrend_der_aufnahme(self):
        start = self.anruf.with_user(self.user_t).wb_voip_transkript_starten('zugestimmt')
        auftrag = self.Auftrag.browse(start['auftrag_id'])
        oeffentlich = self.Auftrag.with_user(self.env.ref('base.public_user'))
        self.assertEqual(oeffentlich._widerruf_per_token(auftrag.id, start['token']), 200)
        self.assertEqual(auftrag.zustand, 'widerrufen')
        # weitere Stücke nimmt der Server nicht mehr an
        self.assertEqual(self.Auftrag.with_user(self.user_t)._stueck_annehmen(
            auftrag.id, start['token'], 0, '0', b'ton'), 409)

    def test_token_widerruf_altes_token_nach_neustart(self):
        # zweiter Start im selben Anruf: neues Token, das alte gilt nicht mehr
        alt = self.anruf.with_user(self.user_t).wb_voip_transkript_starten('zugestimmt')
        neu = self.anruf.with_user(self.user_t).wb_voip_transkript_starten('zugestimmt')
        self.assertEqual(alt['auftrag_id'], neu['auftrag_id'])
        self.assertEqual(self.Auftrag._widerruf_per_token(alt['auftrag_id'], alt['token']), 403)
        self.assertEqual(self.Auftrag._widerruf_per_token(neu['auftrag_id'], neu['token']), 200)
