import base64
import os
from types import SimpleNamespace
from unittest.mock import Mock, patch

from cryptography.fernet import Fernet

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.wb_voip.tools import geheimnis

from .common import TranskriptCase

PARAM = 'wb_voip_transkript.anbieter_%s.api_key'


@tagged('wb_voip_transkript', 'post_install', '-at_install')
class TestEinstellungen(TranskriptCase):
    """Company settings, mandatory declarations, announcement version and provider API keys."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.firma = cls.env.company
        cls.anbieter = cls.env['wb.voip.transkript.anbieter'].create({
            'name': 'Test Anbieter', 'art': 'transkription', 'company_id': cls.firma.id})

    def _param(self, anbieter=None):
        anbieter = anbieter or self.anbieter
        return self.env['ir.config_parameter'].sudo().get_param(PARAM % anbieter.id)

    def _alles_setzen(self, firma=None):
        (firma or self.firma).write({
            'wb_voip_transkript_avv_bestaetigt': True,
            'wb_voip_transkript_dsfa_bestaetigt': True,
            'wb_voip_transkript_betriebsrat': 'keiner',
            'wb_voip_transkript_datenschutz_url': 'https://firma.example/datenschutz',
            'wb_voip_transkript_ansage_text': '<p>Ansage</p>',
        })

    # --- Pflichtangaben ---

    def test_bereit_nennt_fehlendes(self):
        self._alles_setzen()
        self.assertFalse(self.firma._wb_voip_transkript_bereit())
        self.firma.wb_voip_transkript_avv_bestaetigt = False
        grund = self.firma.with_context(lang='en_US')._wb_voip_transkript_bereit()
        self.assertIn('data processing agreement', grund)
        self._alles_setzen()
        for feld, wert, text in (
                ('wb_voip_transkript_dsfa_bestaetigt', False, 'impact assessment'),
                ('wb_voip_transkript_betriebsrat', False, 'works council'),
                ('wb_voip_transkript_datenschutz_url', False, 'privacy notice'),
                ('wb_voip_transkript_ansage_text', False, 'announcement')):
            with self.subTest(feld=feld):
                self.firma.write({feld: wert})
                self.assertIn(text, self.firma.with_context(lang='en_US')._wb_voip_transkript_bereit())
                self._alles_setzen()
        self.assertFalse(self.firma._wb_voip_transkript_bereit())

    def _assistent(self, benutzer, **werte):
        """Open the settings wizard as ``benutzer``, change ``werte`` and save."""
        Assistent = self.env['wb.voip.transkript.einstellungen.assistent'].with_user(benutzer)
        return Assistent.create(werte).action_speichern()

    def test_haken_setzt_datum_und_benutzer(self):
        self._assistent(self.user_tm, wb_voip_transkript_avv_bestaetigt=False,
                        wb_voip_transkript_betriebsrat=False)
        self._assistent(self.user_tm, wb_voip_transkript_avv_bestaetigt=True,
                        wb_voip_transkript_betriebsrat='vereinbarung')
        self.assertEqual(self.firma.wb_voip_transkript_avv_am, fields.Date.context_today(self.firma))
        self.assertEqual(self.firma.wb_voip_transkript_avv_user_id, self.user_tm)
        self.assertEqual(self.firma.wb_voip_transkript_betriebsrat_user_id, self.user_tm)
        self.assertTrue(self.firma.wb_voip_transkript_betriebsrat_am)
        # erneut gesetzt (Einstellungen speichern alles mit): Datum und Benutzer bleiben
        self.firma.write({'wb_voip_transkript_avv_bestaetigt': True})
        self._assistent(self.user_tm, wb_voip_transkript_ton_frist_h=20)
        self.assertEqual(self.firma.wb_voip_transkript_avv_user_id, self.user_tm)
        self._assistent(self.user_tm, wb_voip_transkript_avv_bestaetigt=False,
                        wb_voip_transkript_betriebsrat=False)
        self.assertFalse(self.firma.wb_voip_transkript_avv_am)
        self.assertFalse(self.firma.wb_voip_transkript_avv_user_id)
        self.assertFalse(self.firma.wb_voip_transkript_betriebsrat_am)
        self.assertFalse(self.firma.wb_voip_transkript_betriebsrat_user_id)

    def test_nachweisfelder_nur_server(self):
        admin = self.env.ref('base.user_admin')
        for werte in ({'wb_voip_transkript_avv_am': '2026-01-01'},
                      {'wb_voip_transkript_dsfa_user_id': self.user_t.id},
                      {'wb_voip_transkript_ansage_fassung': 99}):
            with self.subTest(werte=werte), self.assertRaises(AccessError):
                self.firma.with_user(admin).write(werte)
        # Werte des Assistenten für Nachweisfelder werden nicht übernommen
        self._assistent(self.user_tm, wb_voip_transkript_ansage_fassung=99,
                        wb_voip_transkript_avv_user_id=self.user_t.id)
        self.assertNotEqual(self.firma.wb_voip_transkript_ansage_fassung, 99)
        self.assertNotEqual(self.firma.wb_voip_transkript_avv_user_id, self.user_t)

    def test_assistent_laedt_und_speichert(self):
        self.firma.write({'wb_voip_transkript_ton_frist_h': 30, 'wb_voip_transkript_woerterbuch': 'Omega'})
        assistent = self.env['wb.voip.transkript.einstellungen.assistent'].with_user(self.user_tm).create({})
        self.assertEqual(assistent.company_id, self.firma)
        self.assertEqual(assistent.wb_voip_transkript_ton_frist_h, 30)
        self.assertEqual(assistent.wb_voip_transkript_woerterbuch, 'Omega')
        assistent.write({'wb_voip_transkript_ton_frist_h': 12,
                         'wb_voip_transkript_datenschutz_url': 'https://firma.example/ds'})
        assistent.action_speichern()
        self.assertEqual(self.firma.wb_voip_transkript_ton_frist_h, 12)
        self.assertEqual(self.firma.wb_voip_transkript_datenschutz_url, 'https://firma.example/ds')
        self.assertEqual(self.firma.wb_voip_transkript_woerterbuch, 'Omega')
        with self.assertRaises(ValidationError):
            self._assistent(self.user_tm, wb_voip_transkript_ton_frist_h=73)

    def test_einstellungen_nur_transkript_manager(self):
        Assistent = self.env['wb.voip.transkript.einstellungen.assistent']
        for benutzer in (self.user_t, self.user_manager, self.user_a):
            with self.subTest(benutzer=benutzer.login):
                with self.assertRaises(AccessError):
                    self._assistent(benutzer, wb_voip_transkript_ton_frist_h=6)
                with self.assertRaises(AccessError):
                    Assistent.with_user(benutzer).action_oeffnen()
                with self.assertRaises(AccessError):
                    self.firma.with_user(benutzer).read(['wb_voip_transkript_ansage_text'])
        # kein Schreibrecht an der Firma selbst, auch nicht für Transkript-Manager
        for benutzer in (self.user_tm, self.user_t):
            with self.subTest(direkt=benutzer.login), self.assertRaises(AccessError):
                self.firma.with_user(benutzer).write(
                    {'wb_voip_transkript_datenschutz_url': 'https://fremd.example/ds'})
        self.assertNotEqual(self.firma.wb_voip_transkript_datenschutz_url, 'https://fremd.example/ds')

    def test_keine_firmen_anhaenge(self):
        with self.assertRaises(AccessError):
            self.env['ir.attachment'].with_user(self.user_tm).create({
                'res_model': 'res.company', 'res_id': self.firma.id, 'name': 'x',
                'datas': base64.b64encode(b'x')})

    def test_fremde_firma_nicht(self):
        firma_b = self.env['res.company'].create({'name': 'Transkript Firma Fremd'})
        self.assertNotIn(firma_b, self.user_tm.company_ids)
        with self.assertRaises(AccessError):
            self._assistent(self.user_tm, company_id=firma_b.id, wb_voip_transkript_ton_frist_h=6)
        self.assertEqual(firma_b.wb_voip_transkript_ton_frist_h, 24)

    def test_einstellungen_menue(self):
        menue = self.env.ref('wb_voip_transkript.menu_root')
        self.assertFalse(menue.parent_id)
        self.assertIn(self.env.ref('wb_voip_transkript.group_wb_voip_transkript_manager'),
                      menue.group_ids)
        aktion = self.env.ref('wb_voip_transkript.einstellungen_action').with_user(self.user_tm).run()
        self.assertEqual(aktion['res_model'], 'wb.voip.transkript.einstellungen.assistent')

    def test_standardwerte(self):
        firma = self.env['res.company'].create({'name': 'Transkript Firma Neu'})
        self.assertEqual(firma.wb_voip_transkript_ton_frist_h, 24)
        self.assertEqual(firma.wb_voip_transkript_max_dauer_min, 90)
        self.assertFalse(firma.wb_voip_transkript_aufgaben_automatisch)
        self.assertEqual(firma.wb_voip_transkript_ansage_fassung, 1)
        self.assertIn('AI-assisted transcription',
                      firma.with_context(lang='en_US').wb_voip_transkript_ansage_text)
        self.assertIn('KI-gestützte',
                      firma.with_context(lang='de_DE').wb_voip_transkript_ansage_text)
        self.assertTrue(firma._wb_voip_transkript_bereit())

    def test_ansage_fassung_steigt(self):
        fassung = self.firma.wb_voip_transkript_ansage_fassung
        self._assistent(self.user_tm, wb_voip_transkript_ansage_text='<p>Neue Ansage</p>')
        self.assertEqual(self.firma.wb_voip_transkript_ansage_fassung, fassung + 1)
        # unveränderter Text (Einstellungen speichern alles mit) zählt nicht
        self.firma.wb_voip_transkript_ansage_text = '<p>Neue Ansage</p>'
        self._assistent(self.user_tm, wb_voip_transkript_ton_frist_h=10)
        self.assertEqual(self.firma.wb_voip_transkript_ansage_fassung, fassung + 1)
        self.env['res.lang']._activate_lang('de_DE')
        self.firma.with_context(lang='de_DE').wb_voip_transkript_ansage_text = '<p>Deutsche Ansage</p>'
        self.assertEqual(self.firma.wb_voip_transkript_ansage_fassung, fassung + 2)
        self.firma.write({'wb_voip_transkript_ton_frist_h': 11})
        self.assertEqual(self.firma.wb_voip_transkript_ansage_fassung, fassung + 2)

    def test_neue_firma_mit_eigenem_text(self):
        firma = self.env['res.company'].create({
            'name': 'Transkript Firma Text', 'wb_voip_transkript_ansage_text': '<p>Eigene Ansage</p>'})
        self.assertEqual(firma.wb_voip_transkript_ansage_fassung, 1)
        self.assertIn('Eigene Ansage', firma.wb_voip_transkript_ansage_text)

    def test_ton_frist_max(self):
        with self.assertRaises(ValidationError):
            self.firma.write({'wb_voip_transkript_ton_frist_h': 73})
        with self.assertRaises(ValidationError):
            self.firma.write({'wb_voip_transkript_ton_frist_h': 0})
        self.firma.write({'wb_voip_transkript_ton_frist_h': 72})
        for werte in ({'wb_voip_transkript_max_dauer_min': 0},
                      {'wb_voip_transkript_aufbewahrung_monate': -1},
                      {'wb_voip_transkript_datenschutz_url': 'http://firma.example/ds'},
                      {'wb_voip_transkript_datenschutz_url': 'javascript:alert(1)'},
                      {'wb_voip_transkript_datenschutz_url': 'https://:pw@firma.example/ds'},
                      {'wb_voip_transkript_datenschutz_url': 'https://nutzer@firma.example/ds'}):
            with self.subTest(werte=werte), self.assertRaises(ValidationError):
                self.firma.write(werte)

    def test_standardanbieter_passend(self):
        zusammenfasser = self.env['wb.voip.transkript.anbieter'].create({
            'name': 'Zusammenfasser', 'art': 'zusammenfassung', 'company_id': self.firma.id})
        self.firma.write({'wb_voip_transkript_anbieter_id': self.anbieter.id,
                          'wb_voip_transkript_zusammenfasser_id': zusammenfasser.id})
        with self.assertRaises(ValidationError):
            self.firma.write({'wb_voip_transkript_anbieter_id': zusammenfasser.id})
        firma_b = self.env['res.company'].create({'name': 'Transkript Firma C'})
        with self.assertRaises(ValidationError):
            firma_b.write({'wb_voip_transkript_anbieter_id': self.anbieter.id})

    def test_einstellungen_verknuepft(self):
        Settings = self.env['res.config.settings']
        for name in ('wb_voip_transkript_avv_bestaetigt', 'wb_voip_transkript_ansage_text',
                     'wb_voip_transkript_ton_frist_h', 'wb_voip_transkript_anbieter_id'):
            with self.subTest(feld=name):
                self.assertEqual(Settings._fields[name].related, 'company_id.' + name)

    # --- API-Schlüssel ---

    def test_api_key_nur_schreiben(self):
        self.anbieter.api_key = 'sk-test-123'
        self.assertFalse(self.anbieter.api_key)
        self.assertTrue(self.anbieter.api_key_gesetzt)
        self.assertTrue(self._param())
        self.assertNotEqual(self._param(), 'sk-test-123')
        self.assertNotIn('sk-test-123', self._param())
        self.assertEqual(self.anbieter._api_key(), 'sk-test-123')
        self.assertFalse(self.anbieter.read(['api_key'])[0]['api_key'])
        self.assertFalse(self.anbieter.search_read([('id', '=', self.anbieter.id)], ['api_key'])[0]['api_key'])
        self.assertNotIn('sk-test-123', str(self.anbieter.export_data(['api_key'])))
        self.assertTrue(self.anbieter.with_user(self.user_tm).api_key_gesetzt)
        self.assertTrue(self.anbieter.api_key_hinterlegt_am)
        with self.assertRaises(AccessError):
            self.anbieter.with_user(self.user_tm).read(['api_key_hinterlegt_am'])
        # leeren löscht den Parameter
        self.anbieter.api_key = False
        self.assertFalse(self._param())
        self.assertFalse(self.anbieter.api_key_gesetzt)
        self.assertFalse(self.anbieter.api_key_hinterlegt_am)
        with self.assertRaises(UserError):
            self.anbieter._api_key()

    def test_api_key_nur_system(self):
        for benutzer in (self.user_manager, self.user_tm):
            with self.subTest(benutzer=benutzer.login):
                with self.assertRaises(AccessError):
                    self.anbieter.with_user(benutzer).write({'api_key': 'sk-fremd'})
        with self.assertRaises(AccessError):
            self.anbieter.with_user(self.user_tm).read(['api_key'])
        self.assertFalse(self._param())

    def test_ziel_aendern_ohne_systemrecht_entfernt_schluessel(self):
        # I-1: Ein Transkript-Manager ohne Systemrecht leitet das Ziel um und testet die Verbindung;
        # der vom Administrator hinterlegte Schlüssel darf dabei nie hinausgehen
        self._lizenz_vtrs()
        Anbieter = self.env['wb.voip.transkript.anbieter']
        anbieter = Anbieter.create({'name': 'Mistral', 'art': 'transkription', 'code': 'voxtral'})
        anbieter.api_key = 'sk-geheim-123'
        anbieter._webhook_token_speichern('webhook-geheim')
        anbieter._webhook_angemeldet_setzen()
        als_tm = anbieter.with_user(self.user_tm).with_context(lang='en_US')
        # unveränderter Wert ist keine Zieländerung
        als_tm.write({'code': 'voxtral', 'name': 'Mistral EU'})
        self.assertTrue(anbieter.api_key_gesetzt)
        self.assertEqual(anbieter._webhook_token(), 'webhook-geheim')
        aufrufe = []

        def anfrage(methode, basis_url, pfad, timeout=None, headers=None, **kwargs):
            aufrufe.append((basis_url, dict(headers or {})))
            return SimpleNamespace(status_code=200, json=lambda: {'data': []}, headers={}, text='')

        with patch('odoo.addons.wb_voip_transkript.models.adapter_whisper._anfrage', side_effect=anfrage), \
                self.assertLogs('odoo.addons.wb_voip_transkript.models.anbieter', 'WARNING') as protokoll:
            als_tm.write({'code': 'whisper', 'basis_url': 'https://angreifer.example'})
            self.assertFalse(anbieter.api_key_gesetzt)
            self.assertFalse(self._param(anbieter))
            self.assertIsNone(anbieter._webhook_token())
            self.assertFalse(anbieter._webhook_angemeldet())
            als_tm.action_verbindung_testen()
        for _url, kopf in aufrufe:
            self.assertNotIn('sk-geheim-123', str(kopf))
        self.assertNotIn('sk-geheim-123', '\n'.join(protokoll.output))
        # auch Region und Claude-Route sind Ziele
        for werte in ({'region': 'EU'}, {'basis_url': 'https://anders.example'}):
            with self.subTest(werte=werte):
                anbieter.write({'code': 'voxtral', 'basis_url': False, 'region': False})
                anbieter.api_key = 'sk-geheim-123'
                with self.assertLogs('odoo.addons.wb_voip_transkript.models.anbieter', 'WARNING'):
                    als_tm.write(werte)
                self.assertFalse(anbieter.api_key_gesetzt)
        claude = Anbieter.create({'name': 'Claude', 'art': 'zusammenfassung', 'code': 'claude',
                                  'modell': 'anthropic.claude-sonnet-5-5'})
        claude.api_key = 'sk-geheim-123'
        with self.assertLogs('odoo.addons.wb_voip_transkript.models.anbieter', 'WARNING'):
            claude.with_user(self.user_tm).write({'claude_region': 'anthropic'})
        self.assertFalse(claude.api_key_gesetzt)

    def test_ziel_aendern_als_administrator_behaelt_schluessel(self):
        anbieter = self.env['wb.voip.transkript.anbieter'].create({
            'name': 'Mistral', 'art': 'transkription', 'code': 'voxtral'})
        anbieter.api_key = 'sk-geheim-123'
        # Administrator (Systemrecht) und Server dürfen das Ziel ändern, der Schlüssel bleibt
        anbieter.with_user(self.env.ref('base.user_admin')).write({'region': 'EU'})
        anbieter.write({'code': 'whisper', 'basis_url': 'https://whisper.example'})
        self.assertTrue(anbieter.api_key_gesetzt)
        self.assertEqual(anbieter._api_key(), 'sk-geheim-123')

    def test_api_key_ohne_fernet(self):
        umgebung = {k: v for k, v in os.environ.items() if k != 'WB_VOIP_FERNET_KEY'}
        with patch.dict(os.environ, umgebung, clear=True):
            with self.assertRaises(UserError) as fehler:
                self.anbieter.write({'api_key': 'sk-test-123'})
            self.assertEqual(str(fehler.exception), geheimnis.schluessel_meldung(self.env))
        self.assertNotIn('sk-test-123', str(fehler.exception))
        self.assertFalse(self._param())

    def test_schluessel_unlesbar(self):
        fremd = Fernet(Fernet.generate_key()).encrypt(b'sk-alt').decode()
        self.env['ir.config_parameter'].sudo().set_param(PARAM % self.anbieter.id, fremd)
        self.assertTrue(self.anbieter.api_key_gesetzt)
        with self.assertRaises(UserError) as fehler:
            self.anbieter.with_context(lang='en_US')._api_key()
        self.assertIn('API key unreadable', str(fehler.exception))
        self.assertNotIn('SIP', str(fehler.exception))
        self.assertIsNone(fehler.exception.__cause__)

    def test_anbieter_loeschen_loescht_schluessel(self):
        anbieter = self.env['wb.voip.transkript.anbieter'].create({'name': 'Weg', 'art': 'transkription'})
        anbieter.api_key = 'sk-weg'
        schluessel = PARAM % anbieter.id
        anbieter.unlink()
        self.assertFalse(self.env['ir.config_parameter'].sudo().get_param(schluessel))

    def test_kopie_ohne_schluessel(self):
        self.anbieter.api_key = 'sk-test-123'
        kopie = self.anbieter.copy()
        self.assertFalse(kopie.api_key_gesetzt)

    def test_verbindung_testen(self):
        self._lizenz_vtrs()
        anbieter = self.anbieter.with_user(self.user_tm).with_context(lang='en_US')
        ergebnis = anbieter.action_verbindung_testen()
        self.assertEqual(ergebnis['params']['type'], 'danger')
        self.assertNotIn('sk-', ergebnis['params']['message'])
        self.anbieter.api_key = 'sk-test-123'
        ergebnis = anbieter.action_verbindung_testen()
        self.assertEqual(ergebnis['params']['message'], 'No adapter installed for this provider.')
        self.assertNotIn('sk-test-123', str(ergebnis))
        with self.assertRaises(AccessError):
            self.anbieter.with_user(self.user_t).action_verbindung_testen()

    def test_verbindung_testen_adapterfehler(self):
        self._lizenz_vtrs()
        self.anbieter.api_key = 'sk-test-123'
        adapter = SimpleNamespace(_verbindung_testen=Mock(side_effect=RuntimeError('geheim sk-test-123')))
        Anbieter = type(self.env['wb.voip.transkript.anbieter'])
        with patch.object(Anbieter, '_adapter', return_value=adapter), \
                self.assertLogs('odoo.addons.wb_voip_transkript.models.anbieter', 'WARNING') as protokoll:
            ergebnis = self.anbieter.with_user(self.user_tm).with_context(lang='en_US').action_verbindung_testen()
        self.assertEqual(ergebnis['params']['type'], 'danger')
        self.assertIn('connection test failed', ergebnis['params']['message'])
        self.assertNotIn('geheim', str(ergebnis))
        self.assertNotIn('geheim', '\n'.join(protokoll.output))
        self.assertIn('RuntimeError', '\n'.join(protokoll.output))

    def test_verbindung_testen_ohne_lizenz(self):
        self._lizenz_vtrs(gueltig=False)
        with self.assertRaises(UserError):
            self.anbieter.with_user(self.user_tm).action_verbindung_testen()
