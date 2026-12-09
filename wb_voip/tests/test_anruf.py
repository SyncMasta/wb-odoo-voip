from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import freeze_time, tagged
from odoo.tools import mute_logger

from odoo.addons.wb_voip.models.wb_voip_anruf import ANRUFE_JE_MINUTE

from .common import WbVoipCase


@tagged('wb_voip', 'post_install', '-at_install')
class TestAnruf(WbVoipCase):

    def _beginnen(self, user=None, sip_call_id='abc', richtung='eingehend'):
        Anruf = self.env['wb.voip.anruf'].with_user(user or self.user_a)
        return Anruf.wb_voip_beginnen(richtung, '+49 170 1234567', sip_call_id, False, False)

    def setUp(self):
        super().setUp()
        self._lizenz_gueltig()

    def test_beginnen_idempotent(self):
        erster = self._beginnen()
        zweiter = self._beginnen()
        self.assertEqual(erster['id'], zweiter['id'])
        self.assertEqual(erster['zustand'], 'klingelt')
        self.assertEqual(self.env['wb.voip.anruf'].search_count([('sip_call_id', '=', 'abc')]), 1)

    def test_ablauf_angenommen_beendet(self):
        with freeze_time('2026-11-24 10:00:00') as zeit:
            daten = self._beginnen()
            anruf = self.env['wb.voip.anruf'].with_user(self.user_a).browse(daten['id'])
            self.assertEqual(anruf.wb_voip_angenommen()['zustand'], 'laeuft')
            zeit.tick(timedelta(seconds=65))
            ergebnis = anruf.wb_voip_beendet('Notiz', False)
        self.assertEqual(ergebnis['zustand'], 'beendet')
        self.assertEqual(ergebnis['dauer_sek'], 65)
        self.assertEqual(anruf.sudo().notiz, 'Notiz')

    def test_beendet_zweimal_noop(self):
        daten = self._beginnen()
        anruf = self.env['wb.voip.anruf'].with_user(self.user_a).browse(daten['id'])
        erst = anruf.wb_voip_beendet(False, '603')
        zweit = anruf.wb_voip_beendet(False, '486')
        self.assertEqual(erst, zweit)
        self.assertEqual(zweit['zustand'], 'abgelehnt')

    def test_ablehnen_603(self):
        daten = self._beginnen()
        anruf = self.env['wb.voip.anruf'].with_user(self.user_a).browse(daten['id'])
        self.assertEqual(anruf.wb_voip_beendet(False, '603')['zustand'], 'abgelehnt')
        # eingehend: 486 ist die eigene Abweisung (Anlage mit Abweisen-Code 486)
        daten = self._beginnen(sip_call_id='def')
        anruf = self.env['wb.voip.anruf'].with_user(self.user_a).browse(daten['id'])
        self.assertEqual(anruf.wb_voip_beendet(False, '486')['zustand'], 'abgelehnt')
        # ausgehend: Gegenstelle besetzt
        daten = self._beginnen(sip_call_id='ghi', richtung='ausgehend')
        anruf = self.env['wb.voip.anruf'].with_user(self.user_a).browse(daten['id'])
        self.assertEqual(anruf.wb_voip_beendet(False, '486')['zustand'], 'besetzt')

    def test_ablehnen_480(self):
        # Manche Telefonanlagen melden die Ablehnung des Gerufenen als 480 statt 603
        daten = self._beginnen()
        anruf = self.env['wb.voip.anruf'].with_user(self.user_a).browse(daten['id'])
        ergebnis = anruf.wb_voip_beendet(False, '480')
        self.assertEqual(ergebnis['zustand'], 'verpasst')
        protokoll = self.env['wb.voip.protokoll'].browse(ergebnis['protokoll_id'])
        self.assertEqual(protokoll.ergebnis, 'nicht_erreicht')

    def test_ohne_grund_fehlgeschlagen(self):
        daten = self._beginnen()
        anruf = self.env['wb.voip.anruf'].with_user(self.user_a).browse(daten['id'])
        self.assertEqual(anruf.wb_voip_beendet(False, False)['zustand'], 'fehlgeschlagen')

    def test_fremder_anruf_unsichtbar(self):
        daten = self._beginnen()
        Anruf_b = self.env['wb.voip.anruf'].with_user(self.user_b)
        self.assertFalse(Anruf_b.search([]))
        with self.assertRaises(AccessError):
            Anruf_b.browse(daten['id']).read(['zustand'])
        with self.assertRaises(AccessError):
            Anruf_b.browse(daten['id']).wb_voip_beendet(False, False)

    def test_gleiche_call_id_je_benutzer(self):
        a = self._beginnen(self.user_a)
        b = self._beginnen(self.user_b)
        self.assertNotEqual(a['id'], b['id'])

    def test_serverfeld_nicht_schreibbar(self):
        daten = self._beginnen()
        anruf = self.env['wb.voip.anruf'].with_user(self.user_a).browse(daten['id'])
        with self.assertRaises(UserError):
            anruf.write({'zustand': 'beendet'})
        with self.assertRaises(UserError):
            anruf.write({'sip_call_id': 'x'})
        with self.assertRaises(UserError):
            self.env['wb.voip.anruf'].with_user(self.user_a).create({
                'user_id': self.user_b.id, 'richtung': 'eingehend', 'nummer': '1'})

    def test_beginnen_ohne_lizenz_beenden_geht(self):
        daten = self._beginnen()
        anruf = self.env['wb.voip.anruf'].with_user(self.user_a).browse(daten['id'])
        self._lizenz_fehlt()
        with self.assertRaises(UserError):
            self._beginnen(sip_call_id='neu')
        self.assertEqual(anruf.wb_voip_beendet(False, False)['zustand'], 'fehlgeschlagen')

    def test_client_daten(self):
        partner = self.env['res.partner'].create({'name': 'Kunde'})
        anruf = self.env['wb.voip.anruf'].with_user(self.user_a).wb_voip_beginnen(
            'ausgehend', '0170 1234567', 'cd1', 'res.partner', partner.id)
        self.assertEqual(
            set(anruf), {'id', 'richtung', 'nummer', 'zustand', 'partner', 'res_model',
                         'res_id', 'res_name', 'beginn', 'dauer_sek', 'protokoll_id'})
        self.assertEqual(anruf['res_id'], partner.id)

    def test_aufraeumen_nach_4h(self):
        jetzt = fields.Datetime.now()
        alt = self.env['wb.voip.anruf'].sudo().create({
            'user_id': self.user_a.id, 'richtung': 'eingehend', 'nummer': '1',
            'sip_call_id': 'alt', 'zustand': 'laeuft',
            'zuletzt_gesehen': jetzt - timedelta(hours=4, minutes=1)})
        jung = self.env['wb.voip.anruf'].sudo().create({
            'user_id': self.user_a.id, 'richtung': 'eingehend', 'nummer': '1',
            'sip_call_id': 'jung', 'zustand': 'klingelt',
            'zuletzt_gesehen': jetzt - timedelta(hours=3, minutes=59)})
        self.env['wb.voip.anruf']._wb_voip_aufraeumen()
        self.assertEqual(alt.zustand, 'fehlgeschlagen')
        self.assertEqual(jung.zustand, 'klingelt')

    def test_lebenszeichen(self):
        with freeze_time('2026-11-24 10:00:00') as zeit:
            daten = self._beginnen()
            anruf = self.env['wb.voip.anruf'].with_user(self.user_a).browse(daten['id'])
            zeit.tick(timedelta(minutes=10))
            anruf.wb_voip_lebenszeichen()
            self.assertEqual(anruf.sudo().zuletzt_gesehen, fields.Datetime.now())

    def test_default_kontext_umgeht_sperre_nicht(self):
        Anruf = self.env['wb.voip.anruf'].with_user(self.user_a).with_context(
            default_zustand='beendet', default_sip_call_id='fake', default_dauer_sek=99,
            default_richtung='ausgehend')
        # richtung (Pflicht) wird aus dem Default entfernt -> NOT NULL schlägt an;
        # gelänge das Anlegen, dürften die gefälschten Werte nicht gespeichert sein.
        try:
            with mute_logger('odoo.sql_db'), self.env.cr.savepoint():
                anruf = Anruf.create({'nummer': '1'})
        except Exception:  # noqa: BLE001
            return
        self.assertNotEqual(anruf.sudo().zustand, 'beendet')
        self.assertFalse(anruf.sudo().sip_call_id)
        self.assertEqual(anruf.sudo().dauer_sek, 0)

    def test_beginnen_pflichtwerte(self):
        Anruf = self.env['wb.voip.anruf'].with_user(self.user_a)
        with self.assertRaises(UserError):
            Anruf.wb_voip_beginnen('eingehend', '1', False, False, False)
        with self.assertRaises(UserError):
            Anruf.wb_voip_beginnen('eingehend', '1', '  ', False, False)
        with self.assertRaises(UserError):
            Anruf.wb_voip_beginnen('eingehend', '', 'x1', False, False)

    def test_partner_nicht_schreibbar(self):
        daten = self._beginnen()
        partner = self.env['res.partner'].create({'name': 'P'})
        anruf = self.env['wb.voip.anruf'].with_user(self.user_a).browse(daten['id'])
        with self.assertRaises(UserError):
            anruf.write({'partner_id': partner.id})
        with self.assertRaises(UserError):
            anruf.write({'res_model': 'res.partner'})

    def test_anzeigename_richtung_nummer_zeit(self):
        # Ohne Namensfeld zeigte Odoo „wb.voip.anruf,333“ in Many2one-Feldern (z. B. am Protokoll)
        self.user_a.tz = 'Europe/Berlin'
        with freeze_time('2026-11-24 10:00:00'):
            daten = self._beginnen()
        anruf = self.env['wb.voip.anruf'].with_user(self.user_a).browse(daten['id'])
        name = anruf.with_context(lang='en_US').display_name
        self.assertNotIn('wb.voip.anruf', name)
        self.assertIn('Incoming', name)
        self.assertIn('+49 170 1234567', name)
        self.assertIn('11:00', name)  # Ortszeit des Benutzers, nicht UTC


@tagged('wb_voip', 'post_install', '-at_install')
class TestAnrufMenge(WbVoipCase):
    """N-2: rate limit per user and dial-character check for reported calls."""

    def setUp(self):
        super().setUp()
        self._lizenz_gueltig()

    def _beginnen(self, user, i, nummer='+49 30 23125 100'):
        return self.env['wb.voip.anruf'].with_user(user).wb_voip_beginnen(
            'eingehend', nummer, f'menge-{i}', False, False)

    def _anzahl(self, user):
        return self.env['wb.voip.anruf'].sudo().search_count([('user_id', '=', user.id)])

    def test_grenze_je_minute(self):
        with freeze_time('2026-11-25 09:00:00') as zeit:
            for i in range(ANRUFE_JE_MINUTE):
                self._beginnen(self.user_a, i)
            with self.assertRaises(UserError), self.cr.savepoint():
                self._beginnen(self.user_a, 999)
            self.assertEqual(self._anzahl(self.user_a), ANRUFE_JE_MINUTE)
            # derselbe Anruf erneut (idempotent) bleibt erlaubt
            self._beginnen(self.user_a, 0)
            # ein anderer Benutzer ist nicht betroffen
            self._beginnen(self.user_b, 1)
            zeit.tick(timedelta(seconds=61))
            self._beginnen(self.user_a, 1000)

    def test_grenze_abgewiesen(self):
        Anruf = self.env['wb.voip.anruf'].with_user(self.user_a)
        with freeze_time('2026-11-25 09:00:00') as zeit:
            for i in range(ANRUFE_JE_MINUTE):
                Anruf.wb_voip_abgewiesen_melden('+49 30 23125 101', f'abg-{i}')
            with self.assertRaises(UserError), self.cr.savepoint():
                Anruf.wb_voip_abgewiesen_melden('+49 30 23125 101', 'abg-x')
            zeit.tick(timedelta(seconds=61))
            Anruf.wb_voip_abgewiesen_melden('+49 30 23125 101', 'abg-y')

    def test_nummer_zeichen(self):
        # Wählzeichen und SIP-Benutzer (nicht reservierte Zeichen nach RFC 3261)
        for i, nummer in enumerate(['+49 30 23125 100', '030/23125-100', '(030) 23125100',
                                    '*97', '#31#', '100', 'anonymous', 'TelB', 'tel20',
                                    'tel.20_b~x', '030.123 ext 5', '0800-FLOWERS']):
            self._beginnen(self.user_a, i, nummer)
        for i, nummer in enumerate(['<script>', '<b>1</b>', '+49 30; DROP', '1\n2', 'a@b',
                                    'sip:TelB', '"x"', "it's", 'a&b', 'ä', ' ', 'x' * 65]):
            with self.assertRaises(UserError), self.cr.savepoint():
                self._beginnen(self.user_a, 100 + i, nummer)
            with self.assertRaises(UserError), self.cr.savepoint():
                self.env['wb.voip.anruf'].with_user(self.user_a).wb_voip_abgewiesen_melden(
                    nummer, f'x-{i}')

    def test_sip_benutzer_protokolliert_ohne_kontakt(self):
        # Favorit/Team zum Kollegen wählt dessen SIP-Benutzer: Anruf und Protokoll mit „TelB“
        self.env['res.partner'].create({'name': 'Tasten Tel', 'phone': '+49 835 20'})
        Anruf = self.env['wb.voip.anruf'].with_user(self.user_a)
        for i, nummer in enumerate(['TelB', 'tel20']):
            daten = Anruf.wb_voip_beginnen('ausgehend', nummer, f'sip-{i}', False, False)
            anruf = Anruf.browse(daten['id']).sudo()
            self.assertEqual(anruf.nummer, nummer)
            # Buchstaben nie als Tastenwahl in Ziffern umsetzen und einem Kontakt zuordnen
            self.assertFalse(anruf.nummer_e164)
            self.assertFalse(anruf.partner_id)
            Anruf.browse(daten['id']).wb_voip_angenommen()
            ende = Anruf.browse(daten['id']).wb_voip_beendet(False, False)
            self.assertTrue(ende['protokoll_id'])
            self.assertEqual(ende['nummer'], nummer)
        # numerische Nummern werden weiter zugeordnet
        kontakt = self.env['res.partner'].create({'name': 'Zahl Kontakt', 'phone': '+49 30 23125 109'})
        daten = Anruf.wb_voip_beginnen('ausgehend', '030 23125 109', 'sip-zahl', False, False)
        self.assertEqual(Anruf.browse(daten['id']).sudo().partner_id, kontakt)

