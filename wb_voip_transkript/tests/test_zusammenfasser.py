import json
from unittest.mock import patch

import requests

from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.wb_voip_transkript.models.adapter import TranskriptFehler
from odoo.addons.wb_voip_transkript.models.zusammenfasser import SCHEMA, SYSTEM_PROMPT

from .common import TranskriptCase
from .test_adapter_voxtral import FakeAntwort

AUFTRAG = 'wb.voip.transkript.auftrag'
CLAUDE = 'wb.voip.zusammenfassung.adapter.claude'
MISTRAL = 'wb.voip.zusammenfassung.adapter.mistral'
# Beide Adapter rufen über _anfrage des Voxtral-Moduls (gemeinsame Fehlerabbildung); dort wird gepatcht
MODUL_CLAUDE = MODUL_MISTRAL = 'odoo.addons.wb_voip_transkript.models.adapter_voxtral'
LOGGER_ABLAUF = 'odoo.addons.wb_voip_transkript.models.auftrag_ablauf'
LOGGER_ZF = 'odoo.addons.wb_voip_transkript.models.zusammenfasser'
SCHLUESSEL = 'test-schluessel-zf-geheim'
TEXT = 'Employee: Guten Tag\nKunde Muster: Ich brauche ein Angebot'
KONTEXT = {'firma': 'Firma GmbH', 'kontakt': 'Kunde Muster', 'richtung': 'eingehend', 'datum': '2026-12-05'}
GUELTIG = {
    'zusammenfassung_html': '<p>Kunde wünscht ein Angebot.</p>',
    'aufgaben': [{'titel': 'Angebot senden', 'notiz': '', 'faellig_in_tagen': 3, 'fuer': 'ich'}],
    'themen': ['Angebot'],
}
UNGUELTIG = {'zusammenfassung_html': 5}


def _claude(daten=None, stop_reason='end_turn', text=None, mit_thinking=False):
    """Answer of the Messages API with ``daten`` as JSON text."""
    inhalt = [{'type': 'thinking', 'thinking': '', 'signature': 'x'}] if mit_thinking else []
    inhalt.append({'type': 'text', 'text': text if text is not None else json.dumps(daten)})
    return FakeAntwort(200, {'id': 'msg_1', 'type': 'message', 'role': 'assistant', 'content': inhalt,
                             'stop_reason': stop_reason, 'usage': {'input_tokens': 1, 'output_tokens': 1}})


def _mistral(daten=None, finish_reason='stop', inhalt=None):
    """Answer of Mistral chat completions with ``daten`` as JSON text."""
    return FakeAntwort(200, {'id': 'c1', 'choices': [{
        'index': 0, 'finish_reason': finish_reason,
        'message': {'role': 'assistant', 'content': inhalt if inhalt is not None else json.dumps(daten)}}]})


@tagged('wb_voip_transkript', 'post_install', '-at_install')
class TestZusammenfasser(TranskriptCase):
    """Summary adapters Claude and Mistral with a patched ``requests`` (no network, spec 8.3)."""

    def setUp(self):
        super().setUp()
        self._lizenz_vtrs()
        self.firma = self.env.company
        self.anbieter = self._bereit(self.firma)
        self.anbieter.write({'code': 'voxtral', 'modell': False})
        Anbieter = self.env['wb.voip.transkript.anbieter']
        self.claude = Anbieter.create({
            'name': 'Claude', 'art': 'zusammenfassung', 'company_id': self.firma.id, 'code': 'claude',
            'modell': 'claude-sonnet-5-5'})
        self.claude.api_key = SCHLUESSEL
        self.mistral = Anbieter.create({
            'name': 'Mistral', 'art': 'zusammenfassung', 'company_id': self.firma.id, 'code': 'mistral_chat',
            'modell': 'mistral-large-latest'})
        self.mistral.api_key = SCHLUESSEL
        self.aufrufe = []

    def _post(self, modul, antworten):
        """Patch ``requests.post`` of ``modul``; answers are consumed in order, calls recorded."""
        antworten = list(antworten)

        def post(url, **kwargs):
            self.aufrufe.append(dict(kwargs, url=url))
            antwort = antworten.pop(0)
            if isinstance(antwort, Exception):
                raise antwort
            return antwort

        patcher = patch(modul + '.requests.post', side_effect=post)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _auftrag(self, zusammenfasser, partner=None, segmente=None):
        """Create a transcribed job with a stored result and ``zusammenfasser``."""
        auftrag = self.env[AUFTRAG].create({
            'user_id': self.user_t.id, 'company_id': self.firma.id, 'art': 'gespraech',
            'anbieter_id': self.anbieter.id, 'zusammenfasser_id': zusammenfasser.id,
            'zustand': 'transkribiert', 'format': 'kanaele', 'kanaele': 2, 'dauer_sek': 30,
            'partner_id': partner.id if partner else False})
        segmente = segmente or [{'spur': '0', 'start': 0.0, 'ende': 2.0, 'text': 'Guten Tag'},
                                {'spur': '1', 'start': 2.5, 'ende': 4.0, 'text': 'Ich brauche ein Angebot'}]
        auftrag._ergebnis_speichern({'sprache': 'de', 'segmente': segmente,
                                     'text': ' '.join(s['text'] for s in segmente)})
        return auftrag

    # --- Schema und einmalige Wiederholung ---

    def test_schema_gueltig(self):
        self._post(MODUL_CLAUDE, [_claude(GUELTIG)])
        self.assertEqual(self.env[CLAUDE]._zusammenfassen(self.claude, TEXT, KONTEXT), GUELTIG)
        self._post(MODUL_MISTRAL, [_mistral(GUELTIG)])
        self.assertEqual(self.env[MISTRAL]._zusammenfassen(self.mistral, TEXT, KONTEXT), GUELTIG)
        self.assertEqual(len(self.aufrufe), 2)

    def test_schema_ungueltig_einmal_neu(self):
        for modul, adapter, anbieter, antwort in (
                (MODUL_CLAUDE, CLAUDE, self.claude, _claude),
                (MODUL_MISTRAL, MISTRAL, self.mistral, _mistral)):
            with self.subTest(adapter=adapter):
                # erst ungültig, dann gültig → Ergebnis
                self.aufrufe.clear()
                self._post(modul, [antwort(UNGUELTIG), antwort(GUELTIG)])
                with mute_logger(LOGGER_ZF):
                    self.assertEqual(self.env[adapter]._zusammenfassen(anbieter, TEXT, KONTEXT), GUELTIG)
                self.assertEqual(len(self.aufrufe), 2)
                # kein JSON, dann gültig → Ergebnis
                self.aufrufe.clear()
                self._post(modul, [antwort(text='kein json') if adapter == CLAUDE else antwort(inhalt='kein json'),
                                   antwort(GUELTIG)])
                with mute_logger(LOGGER_ZF):
                    self.assertEqual(self.env[adapter]._zusammenfassen(anbieter, TEXT, KONTEXT), GUELTIG)
                # zweimal ungültig → dauerhaft, kein dritter Versuch
                self.aufrufe.clear()
                self._post(modul, [antwort(UNGUELTIG), antwort(UNGUELTIG), antwort(GUELTIG)])
                with mute_logger(LOGGER_ZF), self.assertRaises(TranskriptFehler) as ctx:
                    self.env[adapter]._zusammenfassen(anbieter, TEXT, KONTEXT)
                self.assertEqual((ctx.exception.art, ctx.exception.text), ('dauerhaft', 'Invalid summary'))
                self.assertEqual(len(self.aufrufe), 2)

    def test_schema_ungueltig_cron_wendet_nur_transkript_an(self):
        auftrag = self._auftrag(self.claude)
        self._post(MODUL_CLAUDE, [_claude(UNGUELTIG), _claude(UNGUELTIG)])
        with mute_logger(LOGGER_ABLAUF, LOGGER_ZF):
            self.env[AUFTRAG]._cron_zusammenfassen()
        self.assertEqual(auftrag.zustand, 'zusammengefasst')
        self.assertFalse(auftrag.zusammenfassung)
        self.assertFalse(auftrag.aufgaben_json)
        self.assertIn('Summary not available', ' '.join(auftrag.message_ids.mapped('body')))
        self.assertEqual(len(self.aufrufe), 2)

    def test_cron_mit_gueltiger_zusammenfassung(self):
        auftrag = self._auftrag(self.mistral)
        self._post(MODUL_MISTRAL, [_mistral(GUELTIG)])
        self.env[AUFTRAG]._cron_zusammenfassen()
        self.assertEqual(auftrag.zustand, 'zusammengefasst')
        self.assertIn('Kunde wünscht ein Angebot.', auftrag.zusammenfassung)
        self.assertIn('Angebot senden', auftrag.aufgaben_json)

    def test_claude_max_tokens_zaehlt_als_ungueltig(self):
        self._post(MODUL_CLAUDE, [_claude(text='{"zusammen', stop_reason='max_tokens'), _claude(GUELTIG)])
        with mute_logger(LOGGER_ZF):
            self.assertEqual(self.env[CLAUDE]._zusammenfassen(self.claude, TEXT, KONTEXT), GUELTIG)
        self.assertEqual(len(self.aufrufe), 2)

    def test_claude_refusal_dauerhaft_ohne_wiederholung(self):
        self._post(MODUL_CLAUDE, [_claude(text='', stop_reason='refusal'), _claude(GUELTIG)])
        with self.assertRaises(TranskriptFehler) as ctx:
            self.env[CLAUDE]._zusammenfassen(self.claude, TEXT, KONTEXT)
        self.assertEqual(ctx.exception.art, 'dauerhaft')
        self.assertEqual(len(self.aufrufe), 1)

    def test_claude_nur_text_bloecke(self):
        self._post(MODUL_CLAUDE, [_claude(GUELTIG, mit_thinking=True)])
        self.assertEqual(self.env[CLAUDE]._zusammenfassen(self.claude, TEXT, KONTEXT), GUELTIG)

    def test_mistral_finish_length_und_chunks(self):
        chunks = [{'type': 'text', 'text': json.dumps(GUELTIG)[:20]},
                  {'type': 'text', 'text': json.dumps(GUELTIG)[20:]}]
        # abgeschnitten (length) zählt wie eine ungültige Antwort, auch wenn der Text zufällig passt
        self._post(MODUL_MISTRAL, [_mistral(GUELTIG, finish_reason='length'), _mistral(inhalt=chunks)])
        with mute_logger(LOGGER_ZF):
            self.assertEqual(self.env[MISTRAL]._zusammenfassen(self.mistral, TEXT, KONTEXT), GUELTIG)
        self.assertEqual(len(self.aufrufe), 2)

    # --- Datensparsamkeit ---

    def test_kontext_nur_vier_felder(self):
        kunde = self.env['res.partner'].create({
            'name': 'Kunde Muster', 'phone': '+49 170 1234567', 'email': 'kunde@example.com',
            'street': 'Geheimweg 7'})
        for anbieter, modul, antwort in ((self.claude, MODUL_CLAUDE, _claude),
                                         (self.mistral, MODUL_MISTRAL, _mistral)):
            with self.subTest(code=anbieter.code):
                self.aufrufe.clear()
                auftrag = self._auftrag(anbieter, partner=kunde)
                self._post(modul, [antwort(GUELTIG)])
                self.env[AUFTRAG]._cron_zusammenfassen()
                self.assertEqual(auftrag.zustand, 'zusammengefasst')
                # Cron-Pfad nutzt den Timeout der Zusammenfassung
                self.assertEqual(self.aufrufe[0]['timeout'], (5, 120))
                koerper = json.dumps(self.aufrufe[0]['json'], ensure_ascii=False)
                for verboten in ('1234567', 'kunde@example.com', 'Geheimweg', 'Transkript Benutzer',
                                 'wb_voip_transkript_t'):
                    self.assertNotIn(verboten, koerper)
                self.assertIn('Kunde Muster', koerper)
                # Sprecher: Mitarbeiter neutral, Kontakt mit Namen
                self.assertIn('Employee: Guten Tag', koerper)
                self.assertIn('Kunde Muster: Ich brauche ein Angebot', koerper)
        # auch ein zu großer Kontext gelangt nicht in die Anfrage (nur die vier Felder)
        self.aufrufe.clear()
        self._post(MODUL_CLAUDE, [_claude(GUELTIG)])
        zu_viel = dict(KONTEXT, telefon='+49 170 7654321', email='x@example.com', vorgang='Lead 4711')
        self.env[CLAUDE]._zusammenfassen(self.claude, TEXT, zu_viel)
        koerper = json.dumps(self.aufrufe[0]['json'], ensure_ascii=False)
        for verboten in ('7654321', 'x@example.com', 'Lead 4711', 'telefon', 'vorgang'):
            self.assertNotIn(verboten, koerper)
        for wert in KONTEXT.values():
            self.assertIn(wert, koerper)

    def test_sprecher_ohne_kontakt(self):
        segmente = [{'spur': '0', 'start': 0.0, 'ende': 1.0, 'text': 'Hallo'},
                    {'spur': '1', 'start': 1.0, 'ende': 2.0, 'text': 'Ja bitte'},
                    {'spur': '?', 'start': 2.0, 'ende': 3.0, 'text': 'Wer noch'}]
        auftrag = self._auftrag(self.claude, segmente=segmente)
        # feste englische Labels, unabhängig von der Sprache des Benutzers
        for sprache in ('en_US', 'de_DE'):
            with self.subTest(sprache=sprache):
                deutsch = auftrag.with_context(lang=sprache)
                text = deutsch._text_mit_sprechern(deutsch._ergebnis_lesen())
                self.assertEqual(text, 'Employee: Hallo\nSpeaker: Ja bitte\nSpeaker: Wer noch')
        # mit Kontakt: dessen Name statt „Speaker“
        auftrag.partner_id = self.env['res.partner'].create({'name': 'Frau Beispiel'})
        text = auftrag._text_mit_sprechern(auftrag._ergebnis_lesen())
        self.assertEqual(text, 'Employee: Hallo\nFrau Beispiel: Ja bitte\nSpeaker: Wer noch')

    # --- Prompt ---

    def test_prompt_verbietet_bewertung(self):
        for satz in ('Do not assess', 'Do not invent', 'unklar', 'German', 'JSON', '"Employee"', '"Speaker"'):
            self.assertIn(satz, SYSTEM_PROMPT)
        # nur die festen englischen Labels, keine übersetzten Varianten
        for wort in ('Mitarbeiter', 'Sprecher'):
            self.assertNotIn(wort, SYSTEM_PROMPT)
        # das Schema steht im Prompt (Mistral json_object verlangt die Vorgabe im Text)
        self.assertIn(json.dumps(SCHEMA, sort_keys=True), SYSTEM_PROMPT)
        self._post(MODUL_CLAUDE, [_claude(GUELTIG)])
        self.env[CLAUDE]._zusammenfassen(self.claude, TEXT, KONTEXT)
        self.assertEqual(self.aufrufe[0]['json']['system'], SYSTEM_PROMPT)
        self._post(MODUL_MISTRAL, [_mistral(GUELTIG)])
        self.env[MISTRAL]._zusammenfassen(self.mistral, TEXT, KONTEXT)
        nachrichten = self.aufrufe[1]['json']['messages']
        self.assertEqual(nachrichten[0], {'role': 'system', 'content': SYSTEM_PROMPT})
        self.assertEqual(nachrichten[1]['role'], 'user')

    # --- Anfragen je Anbieter ---

    def test_claude_standard_eu(self):
        # Spec 8.3: ohne ausdrückliche Wahl läuft Claude über die EU-Route, nie über die globale API
        self.assertEqual(self.claude.claude_region, 'bedrock_eu')
        neu = self.env['wb.voip.transkript.anbieter'].create({
            'name': 'Claude neu', 'art': 'zusammenfassung', 'company_id': self.firma.id, 'code': 'claude',
            'modell': 'anthropic.claude-sonnet-5-5'})
        self.assertEqual(neu.claude_region, 'bedrock_eu')
        # auch ein leerer Wert (alte Daten, RPC) fällt auf die EU-Route zurück
        self.env.cr.execute("UPDATE wb_voip_transkript_anbieter SET claude_region = NULL WHERE id = %s", [neu.id])
        neu.invalidate_recordset()
        neu.api_key = SCHLUESSEL
        self._post(MODUL_CLAUDE, [_claude(GUELTIG)])
        self.env[CLAUDE]._zusammenfassen(neu, TEXT, KONTEXT)
        self.assertEqual(self.aufrufe[0]['url'], 'https://bedrock-mantle.eu-central-1.api.aws/anthropic/v1/messages')
        self.assertNotIn('x-api-key', self.aufrufe[0]['headers'])

    def test_claude_header(self):
        # Anthropic-API direkt nur auf ausdrücklichen Wunsch
        self.claude.claude_region = 'anthropic'
        self._post(MODUL_CLAUDE, [_claude(GUELTIG)])
        self.env[CLAUDE]._zusammenfassen(self.claude, TEXT, KONTEXT)
        aufruf = self.aufrufe[0]
        self.assertEqual(aufruf['url'], 'https://api.anthropic.com/v1/messages')
        self.assertEqual(aufruf['headers'], {'x-api-key': SCHLUESSEL, 'anthropic-version': '2026-10-21',
                                             'content-type': 'application/json'})
        # Zusammenfassung: eigener, längerer Timeout (nicht gestreamt)
        self.assertEqual(aufruf['timeout'], (5, 120))
        self.assertNotIn('verify', aufruf)
        koerper = aufruf['json']
        self.assertEqual(koerper['model'], 'claude-sonnet-5-5')
        self.assertTrue(koerper['max_tokens'] > 0)
        # 2026-10-21: Sampling-Parameter sind ein 400, Prefill ebenso; thinking wird weggelassen
        for verboten in ('temperature', 'top_p', 'top_k', 'thinking', 'output_format'):
            self.assertNotIn(verboten, koerper)
        self.assertEqual([n['role'] for n in koerper['messages']], ['user'])
        format_ = koerper['output_config']['format']
        self.assertEqual(format_['type'], 'json_schema')
        # nicht unterstützte Grenzen fehlen im gesendeten Schema, geprüft wird lokal
        schema_text = json.dumps(format_['schema'])
        for grenze in ('maxLength', 'minLength', 'maximum', 'minimum', 'maxItems'):
            self.assertNotIn(grenze, schema_text)
        self.assertEqual(format_['schema']['required'], SCHEMA['required'])

    def test_claude_bedrock_eu(self):
        self.claude.write({'claude_region': 'bedrock_eu', 'modell': 'anthropic.claude-sonnet-5-5'})
        self._post(MODUL_CLAUDE, [_claude(GUELTIG)])
        self.env[CLAUDE]._zusammenfassen(self.claude, TEXT, KONTEXT)
        aufruf = self.aufrufe[0]
        self.assertEqual(aufruf['url'], 'https://bedrock-mantle.eu-central-1.api.aws/anthropic/v1/messages')
        self.assertEqual(aufruf['headers'], {'Authorization': 'Bearer ' + SCHLUESSEL,
                                             'anthropic-version': '2026-10-21',
                                             'content-type': 'application/json'})
        self.assertEqual(aufruf['json']['model'], 'anthropic.claude-sonnet-5-5')

    def test_claude_vertex_nicht_verfuegbar(self):
        self.claude.claude_region = 'vertex_eu'
        self._post(MODUL_CLAUDE, [_claude(GUELTIG)])
        with self.assertRaises(TranskriptFehler) as ctx:
            self.env[CLAUDE]._zusammenfassen(self.claude, TEXT, KONTEXT)
        self.assertEqual(ctx.exception.art, 'dauerhaft')
        self.assertEqual(self.aufrufe, [])
        with self.assertRaises(UserError):
            self.env[CLAUDE]._verbindung_testen(self.claude)
        # Auswahl zeigt den Weg als nicht verfügbar
        beschriftung = dict(self.claude._fields['claude_region']._description_selection(self.env))
        self.assertIn('not available', beschriftung['vertex_eu'])

    def test_mistral_header(self):
        self._post(MODUL_MISTRAL, [_mistral(GUELTIG), _mistral(GUELTIG)])
        self.env[MISTRAL]._zusammenfassen(self.mistral, TEXT, KONTEXT)
        aufruf = self.aufrufe[0]
        self.assertEqual(aufruf['url'], 'https://api.mistral.ai/v1/chat/completions')
        self.assertEqual(aufruf['headers'], {'Authorization': 'Bearer ' + SCHLUESSEL})
        self.assertEqual(aufruf['timeout'], (5, 120))
        self.assertNotIn('verify', aufruf)
        koerper = aufruf['json']
        self.assertEqual(koerper['model'], 'mistral-large-latest')
        self.assertEqual(koerper['response_format'], {'type': 'json_object'})
        # EU-Endpunkt wie beim Voxtral-Adapter
        self.mistral.region = 'EU'
        self.env[MISTRAL]._zusammenfassen(self.mistral, TEXT, KONTEXT)
        self.assertEqual(self.aufrufe[1]['url'], 'https://api.eu.mistral.ai/v1/chat/completions')

    # --- Modell-ID, Fehler, Verbindungstest ---

    def test_modell_pflicht(self):
        Anbieter = self.env['wb.voip.transkript.anbieter']
        for code in ('claude', 'mistral_chat'):
            with self.subTest(code=code), self.assertRaises(ValidationError):
                Anbieter.create({'name': 'Ohne Modell', 'art': 'zusammenfassung', 'company_id': self.firma.id,
                                 'code': code, 'modell': '  '})
        # fehlt die Modell-ID trotzdem (alte Daten): dauerhaft beim Lauf, klare Meldung beim Test
        self.env.cr.execute("UPDATE wb_voip_transkript_anbieter SET modell = NULL WHERE id IN %s",
                            [(self.claude.id, self.mistral.id)])
        self.env.invalidate_all()
        self._post(MODUL_CLAUDE, [_claude(GUELTIG)])
        for adapter, anbieter in ((CLAUDE, self.claude), (MISTRAL, self.mistral)):
            with self.subTest(adapter=adapter):
                with self.assertRaises(TranskriptFehler) as ctx:
                    self.env[adapter]._zusammenfassen(anbieter, TEXT, KONTEXT)
                self.assertEqual((ctx.exception.art, ctx.exception.text), ('dauerhaft', 'Model ID missing'))
                with self.assertRaises(UserError):
                    self.env[adapter]._verbindung_testen(anbieter)
        self.assertEqual(self.aufrufe, [])

    def test_fehlerabbildung_ohne_schluessel(self):
        faelle = [
            (FakeAntwort(429, {}), 'voruebergehend', 'HTTP 429'),
            (FakeAntwort(529, {}), 'voruebergehend', 'HTTP 529'),
            (requests.exceptions.Timeout('x'), 'voruebergehend', 'Timeout'),
            (FakeAntwort(401, {'error': 'bad key ' + SCHLUESSEL}, text=SCHLUESSEL), 'dauerhaft', 'HTTP 401'),
            (FakeAntwort(400, {}), 'dauerhaft', 'HTTP 400'),
        ]
        for modul, adapter, anbieter in ((MODUL_CLAUDE, CLAUDE, self.claude), (MODUL_MISTRAL, MISTRAL, self.mistral)):
            for antwort, art, text in faelle:
                with self.subTest(adapter=adapter, text=text):
                    self.aufrufe.clear()
                    self._post(modul, [antwort])
                    with self.assertRaises(TranskriptFehler) as ctx:
                        self.env[adapter]._zusammenfassen(anbieter, TEXT, KONTEXT)
                    self.assertEqual((ctx.exception.art, ctx.exception.text), (art, text))
                    self.assertNotIn(SCHLUESSEL, repr(ctx.exception))
                    # HTTP-Fehler werden nicht im Adapter wiederholt (das macht der Auftrag mit Backoff)
                    self.assertEqual(len(self.aufrufe), 1)

    def test_log_ohne_inhalt(self):
        auftrag = self._auftrag(self.claude)
        self._post(MODUL_CLAUDE, [_claude(text='Ich brauche ein Angebot ' + SCHLUESSEL),
                                  _claude(text='Ich brauche ein Angebot')])
        with self.assertLogs('odoo.addons.wb_voip_transkript', level='DEBUG') as logs:
            self.env[AUFTRAG]._cron_zusammenfassen()
        self.assertEqual(auftrag.zustand, 'zusammengefasst')
        for zeile in logs.output:
            for verboten in ('Angebot', 'Guten Tag', SCHLUESSEL):
                self.assertNotIn(verboten, zeile)

    def test_verbindung_testen(self):
        self._post(MODUL_CLAUDE, [_claude(text='OK')])
        text = self.env[CLAUDE]._verbindung_testen(self.claude)
        self.assertNotIn(SCHLUESSEL, text)
        # Standardroute EU (Spec 8.3)
        self.assertEqual(self.aufrufe[0]['url'], 'https://bedrock-mantle.eu-central-1.api.aws/anthropic/v1/messages')
        self.assertEqual(self.aufrufe[0]['timeout'], (5, 30))
        self.assertEqual(self.aufrufe[0]['json']['model'], 'claude-sonnet-5-5')

        def get(url, **kwargs):
            self.aufrufe.append(dict(kwargs, url=url))
            return FakeAntwort(200, {'data': []})

        with patch(MODUL_MISTRAL + '.requests.get', side_effect=get):
            text = self.env[MISTRAL]._verbindung_testen(self.mistral)
        self.assertNotIn(SCHLUESSEL, text)
        self.assertEqual(self.aufrufe[1]['url'], 'https://api.mistral.ai/v1/models')
        self.assertEqual(self.aufrufe[1]['headers'], {'Authorization': 'Bearer ' + SCHLUESSEL})
        # Verbindungstest bleibt beim kurzen Timeout
        self.assertEqual(self.aufrufe[1]['timeout'], (5, 30))
        with patch(MODUL_MISTRAL + '.requests.get', return_value=FakeAntwort(401, {})):
            with self.assertRaises(TranskriptFehler):
                self.env[MISTRAL]._verbindung_testen(self.mistral)
        # über die Schaltfläche: Meldung ohne Schlüssel
        self._post(MODUL_CLAUDE, [_claude(text='OK')])
        ergebnis = self.claude.with_user(self.user_tm).action_verbindung_testen()
        self.assertEqual(ergebnis['params']['type'], 'success')
