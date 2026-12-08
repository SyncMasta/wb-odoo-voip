import hashlib
import hmac
import json
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import urlparse

from psycopg2 import IntegrityError

from odoo import fields, sql_db
from odoo.exceptions import AccessError, ConcurrencyError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.wb_voip_kampagne.controllers import eingang as eingang_controller

from .common import KampagneCase

PFAD = '/wb_voip/kampagne/eingang/'


@tagged('post_install', '-at_install')
class TestWebhook(KampagneCase, HttpCase):
    """Webhook intake of a call list (spec 7.8): secret, limits, dedupe, consent, no details."""

    def setUp(self):
        super().setUp()
        # Der In-Memory-Begrenzer lebt je Prozess; jeder Test beginnt ohne frühere Anfragen
        eingang_controller.ratenbegrenzer_zuruecksetzen()
        self.liste = self.env['wb.voip.kampagne.liste'].create({
            'name': 'Webhook Liste', 'filter_domain': False, 'agent_ids': [(6, 0, [self.agent1.id])]})
        self.pfad = self._neues_geheimnis(self.liste)
        self.technik = self.env.ref('wb_voip_kampagne.benutzer_eingang')

    # ------------------------------------------------------------------ Hilfen

    def _neues_geheimnis(self, liste):
        aktion = liste.with_user(self.manager).action_webhook_neu()
        return urlparse(aktion['context']['default_url']).path

    def _senden(self, daten=None, pfad=None, headers=None, roh=None, form=False):
        pfad = pfad or self.pfad
        if roh is not None:
            antwort = self.url_open(pfad, data=roh, headers=headers or {'Content-Type': 'application/json'})
        elif form:
            antwort = self.url_open(pfad, data=daten, headers=headers)
        else:
            antwort = self.url_open(pfad, json=daten or {}, headers=headers)
        self.env.invalidate_all()
        return antwort

    def _eintraege(self, liste=None):
        return self.env['wb.voip.kampagne.eintrag'].search([('liste_id', '=', (liste or self.liste).id)])

    def _eingaenge(self, liste=None):
        return self.env['wb.voip.kampagne.eingang'].search([('liste_id', '=', (liste or self.liste).id)])

    def _ip_hash(self, ip='127.0.0.1'):
        geheim = self.env['ir.config_parameter'].sudo().get_param('database.secret')
        return hmac.new(geheim.encode(), ip.encode(), hashlib.sha256).hexdigest()

    # ------------------------------------------------------------------ Tests

    def test_webhook_legt_lead_und_eintrag_an(self):
        antwort = self._senden({
            'vorname': 'Erika', 'nachname': 'Muster', 'telefon': '0170 1112233',
            'email': 'Erika.Muster@Example.com', 'einwilligung_art': 'ausdruecklich',
            'einwilligung_text': 'Ich willige in Anrufe ein', 'notiz': 'Diagnose vertraulich',
            'utm_source': 'Meta', 'utm_campaign': 'Herbst',
        })
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(antwort.json(), {'ok': True})
        eintrag = self._eintraege()
        self.assertEqual(len(eintrag), 1)
        self.assertEqual(eintrag.herkunft, 'webhook')
        self.assertEqual(eintrag.zustand, 'offen')
        lead = eintrag.lead_id
        self.assertFalse(lead.user_id)
        self.assertFalse(lead.team_id)
        self.assertEqual(lead.create_uid, self.technik)
        self.assertEqual(lead.company_id, self.liste.company_id)
        self.assertEqual(lead.partner_id.name, 'Erika Muster')
        self.assertEqual(lead.partner_id.email, 'Erika.Muster@Example.com')
        self.assertEqual(lead.wb_voip_nummer_e164, '+491701112233')
        self.assertEqual(lead.wb_voip_einwilligung, 'ausdruecklich')
        self.assertTrue(lead.wb_voip_einwilligung_datum)
        self.assertEqual(lead.wb_voip_einwilligung_text, 'Ich willige in Anrufe ein')
        self.assertIn('Webhook Liste', lead.wb_voip_einwilligung_quelle)
        self.assertEqual(lead.source_id.name, 'Meta')
        self.assertEqual(lead.campaign_id.name, 'Herbst')
        # Freitext nur im Feld der Verwalter (K53), nie in Beschreibung oder Chatter (Art. 9 DSGVO)
        self.assertIn('Diagnose vertraulich', lead.sudo().wb_voip_kampagne_eingang_text)
        self.assertFalse(lead.description)
        for nachricht in lead.message_ids:
            self.assertNotIn('Diagnose', nachricht.body or '')
            self.assertNotIn('willige', nachricht.body or '')
        nachweis = lead.sudo().wb_voip_einwilligung_nachweis
        self.assertIn('Ich willige in Anrufe ein', nachweis)
        self.assertNotIn('Diagnose', nachweis)
        self.assertNotIn(self.pfad.rsplit('/', 1)[1], nachweis)
        eingang = self._eingaenge()
        self.assertEqual(eingang.ergebnis, 'angenommen')
        self.assertEqual(eingang.lead_id, lead)
        self.assertEqual(eingang.ip_hash, self._ip_hash())
        self.assertNotIn('127.0.0.1', eingang.ip_hash)
        # Der technische Benutzer meldet sich nie an
        self.assertFalse(self.technik.active)
        self.assertFalse(self.technik.share)
        self.assertTrue(self.technik.has_group('sales_team.group_sale_salesman'))
        self.assertFalse(self.technik.has_group('sales_team.group_sale_salesman_all_leads'))

    def test_webhook_form_und_zuordnung(self):
        self.liste.write({'webhook_zuordnung_ids': [
            (0, 0, {'eingangsfeld': 'full_name', 'ziel': 'name'}),
            (0, 0, {'eingangsfeld': 'phone_number', 'ziel': 'telefon'}),
        ]})
        antwort = self._senden({'full_name': 'Max Form', 'phone_number': '+49 170 2223344',
                                'telefon': '+49 170 9999999'}, form=True)
        self.assertEqual(antwort.status_code, 200)
        lead = self._eintraege().lead_id
        self.assertEqual(lead.partner_id.name, 'Max Form')
        self.assertEqual(lead.wb_voip_nummer_e164, '+491702223344')

    def test_webhook_falsches_geheimnis_404(self):
        antwort = self._senden({'telefon': '+49 170 1112233'}, pfad=PFAD + 'x' * 43)
        self.assertEqual(antwort.status_code, 404)
        self.assertEqual(antwort.json(), {'ok': False})
        # Abgeschaltet oder archiviert: ebenfalls unbekannt
        self.liste.webhook_aktiv = False
        self.assertEqual(self._senden({'telefon': '+49 170 1112233'}).status_code, 404)
        self.liste.write({'webhook_aktiv': True, 'active': False})
        self.assertEqual(self._senden({'telefon': '+49 170 1112233'}).status_code, 404)
        self.assertFalse(self.env['wb.voip.kampagne.eingang'].search([]))
        # Nur POST
        self.liste.active = True
        self.assertNotEqual(self.url_open(self.pfad).status_code, 200)

    def test_webhook_rate_limit_429(self):
        # Je IP: 20 Anfragen je Minute, auch abgelehnte zählen
        for _ in range(20):
            self.assertEqual(self._senden({'name': 'ohne Nummer'}).status_code, 400)
        antwort = self._senden({'telefon': '+49 170 1112233'})
        self.assertEqual(antwort.status_code, 429)
        self.assertEqual(antwort.json(), {'ok': False})
        self.assertFalse(self._eintraege())
        self.assertEqual(len(self._eingaenge().filtered(lambda e: e.ergebnis == 'abgelehnt')), 21)

    def test_webhook_rate_limit_je_liste_ueber_db(self):
        # Andere Worker: 60 Eingänge der Liste in der letzten Minute stehen nur in der Datenbank
        self.env['wb.voip.kampagne.eingang'].sudo().create([
            {'liste_id': self.liste.id, 'ergebnis': 'angenommen', 'ip_hash': f'fremd{n}'} for n in range(60)])
        antwort = self._senden({'telefon': '+49 170 1112233'})
        self.assertEqual(antwort.status_code, 429)
        self.assertFalse(self._eintraege())
        # Ältere Eingänge zählen nicht
        self.env.cr.execute("UPDATE wb_voip_kampagne_eingang SET zeit = zeit - interval '2 minutes'")
        eingang_controller.ratenbegrenzer_zuruecksetzen()
        self.assertEqual(self._senden({'telefon': '+49 170 1112233'}).status_code, 200)

    def test_webhook_zu_gross_413_oder_400(self):
        gross = {'telefon': '+49 170 1112233', 'notiz': 'A' * (70 * 1024)}
        antwort = self._senden(gross)
        self.assertIn(antwort.status_code, (413, 400))
        self.assertNotIn('AAAA', antwort.text)
        antwort = self._senden(gross, form=True)
        self.assertIn(antwort.status_code, (413, 400))
        self.assertNotIn('AAAA', antwort.text)
        self.assertFalse(self._eintraege())

    def test_webhook_ohne_nummer_und_mail_400(self):
        for daten in ({'name': 'Nur Name'}, {'telefon': 'keine Nummer'}, {'email': 'keine-mail'},
                      {'telefon': 'abc', 'email': 'kaputt@'}):
            antwort = self._senden(daten)
            self.assertEqual(antwort.status_code, 400, daten)
            self.assertEqual(antwort.json(), {'ok': False})
        self.assertEqual(self._senden(roh=b'{kein json').status_code, 400)
        self.assertEqual(self._senden(roh=b'[1, 2]').status_code, 400)
        self.assertFalse(self._eintraege())
        # Nur E-Mail reicht
        self.assertEqual(self._senden({'email': 'nur.mail@example.com', 'name': 'Nur Mail'}).status_code, 200)

    def test_webhook_bestehender_kontakt_unveraendert(self):
        kontakt = self.env['res.partner'].create({
            'name': 'Alt Kontakt', 'phone': '+49 170 4445566', 'email': 'alt@example.com'})
        vorher = kontakt.read(['name', 'phone', 'email', 'write_date'])[0]
        antwort = self._senden({'name': 'Neu Name', 'telefon': '0170 4445566', 'email': 'neu@example.com',
                                'notiz': 'Erster Hinweis'})
        self.assertEqual(antwort.status_code, 200)
        lead = self._eintraege().lead_id
        self.assertEqual(lead.partner_id, kontakt)
        self.assertEqual(kontakt.read(['name', 'phone', 'email', 'write_date'])[0], vorher)
        # Über E-Mail (Groß-/Kleinschreibung egal): zweiter Eingang hängt nur eine Notiz an
        antwort = self._senden({'name': 'Noch mal', 'email': 'ALT@Example.com', 'notiz': 'Zweiter Hinweis'})
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(antwort.json(), {'ok': True})
        self.assertEqual(len(self._eintraege()), 1)
        angaben = lead.sudo().wb_voip_kampagne_eingang_text
        self.assertIn('Erster Hinweis', angaben)
        self.assertIn('Zweiter Hinweis', angaben)
        self.assertFalse(lead.description)
        self.assertFalse(any('Hinweis' in (m.body or '') for m in lead.message_ids))
        self.assertTrue(any('Webhook Liste' in (m.body or '') for m in lead.message_ids))
        self.assertEqual(kontakt.read(['name', 'phone', 'email', 'write_date'])[0], vorher)
        self.assertEqual(self._eingaenge().sorted('id').mapped('ergebnis'), ['angenommen', 'dublette'])
        # Kontakte anderer Firmen bleiben unberührt: neuer Kontakt
        firma2 = self.env['res.company'].create({'name': 'Webhook Firma 2'})
        fremd = self.env['res.partner'].create({
            'name': 'Fremd', 'phone': '+49 170 7778899', 'company_id': firma2.id})
        self.assertEqual(self._senden({'name': 'Neu', 'telefon': '+49 170 7778899'}).status_code, 200)
        neu = self._eintraege().lead_id.partner_id - kontakt
        self.assertTrue(neu)
        self.assertNotEqual(neu, fremd)

    def test_webhook_wiederholung_idempotent(self):
        daten = {'telefon': '+49 170 1112233', 'name': 'Idem'}
        kopf = {'Idempotency-Key': 'zapier-123'}
        self.assertEqual(self._senden(daten, headers=kopf).status_code, 200)
        antwort = self._senden(daten, headers=kopf)
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(antwort.json(), {'ok': True})
        self.assertEqual(len(self._eintraege()), 1)
        # Feld „id“ wirkt genauso
        daten2 = {'telefon': '+49 170 5556677', 'name': 'Idem Zwei', 'id': 'lead-42'}
        self.assertEqual(self._senden(daten2).status_code, 200)
        self.assertEqual(self._senden(daten2).status_code, 200)
        self.assertEqual(len(self._eintraege()), 2)
        self.assertEqual(sorted(self._eingaenge().mapped('ergebnis')),
                         ['angenommen', 'angenommen', 'dublette', 'dublette'])
        # Je Liste: derselbe Schlüssel in einer anderen Liste ist neu
        liste2 = self.env['wb.voip.kampagne.liste'].create({'name': 'Zweite', 'filter_domain': False})
        pfad2 = self._neues_geheimnis(liste2)
        self.assertEqual(self._senden({'telefon': '+49 170 3334455'}, pfad=pfad2, headers=kopf).status_code, 200)
        self.assertEqual(len(self._eintraege(liste2)), 1)
        # Zu lange Schlüssel sind ungültig
        self.assertEqual(self._senden(daten, headers={'Idempotency-Key': 'k' * 129}).status_code, 400)

    def test_webhook_schluessel_eindeutig_in_der_datenbank(self):
        Eingang = self.env['wb.voip.kampagne.eingang'].sudo()
        Eingang.create({'liste_id': self.liste.id, 'ergebnis': 'angenommen', 'schluessel': 'k1'})
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.env.cr.savepoint():
            Eingang.create({'liste_id': self.liste.id, 'ergebnis': 'angenommen', 'schluessel': 'k1'})
            Eingang.flush_model()

    def test_webhook_ohne_lizenz_nimmt_an(self):
        self._lizenz_fehlt()
        antwort = self._senden({'telefon': '+49 170 1112233', 'name': 'Ohne Lizenz'})
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(len(self._eintraege()), 1)

    def test_webhook_paket_zu_klein_nimmt_an(self):
        # Kein Lead geht verloren: auch bei zu kleinem Paket nimmt der Eingang an
        self._pakete({'VOIP': 5, 'VKMP': 5}, anzahl=6)
        antwort = self._senden({'telefon': '+49 170 1112234', 'name': 'Paket zu klein'})
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(len(self._eintraege()), 1)

    def test_webhook_einwilligung_standard_keine(self):
        self.assertEqual(self.liste.webhook_einwilligung_standard, 'keine')
        self._senden({'telefon': '+49 170 1000001', 'name': 'A'})
        self._senden({'telefon': '+49 170 1000002', 'name': 'B', 'einwilligung_art': 'irgendwas'})
        # Firmenarten nur mit Firma (UWG § 7 Abs. 2 Nr. 1)
        self._senden({'telefon': '+49 170 1000003', 'name': 'C', 'einwilligung_art': 'b2b_mutmasslich'})
        self._senden({'telefon': '+49 170 1000004', 'name': 'D', 'firma': 'D GmbH',
                      'einwilligung_art': 'b2b_mutmasslich'})
        self.liste.webhook_einwilligung_standard = 'ausdruecklich'
        self._senden({'telefon': '+49 170 1000005', 'name': 'E'})
        arten = {e.lead_id.wb_voip_nummer_e164: e.lead_id.wb_voip_einwilligung for e in self._eintraege()}
        self.assertEqual(arten, {
            '+491701000001': 'keine', '+491701000002': 'keine', '+491701000003': 'keine',
            '+491701000004': 'b2b_mutmasslich', '+491701000005': 'ausdruecklich'})
        lead_d = self._eintraege().filtered(lambda e: e.nummer_e164 == '+491701000004').lead_id
        self.assertTrue(lead_d.partner_id.parent_id.is_company)
        self.assertEqual(lead_d.partner_id.parent_id.name, 'D GmbH')
        # Ohne Zeitangabe gilt die Eingangszeit, eine Zeitangabe wird übernommen
        self._senden({'telefon': '+49 170 1000006', 'name': 'F', 'einwilligung_art': 'ausdruecklich',
                      'einwilligung_zeit': '2026-11-30T10:15:00+01:00'})
        lead_f = self._eintraege().filtered(lambda e: e.nummer_e164 == '+491701000006').lead_id
        self.assertEqual(lead_f.wb_voip_einwilligung_datum, fields.Datetime.to_datetime('2026-11-30 09:15:00'))

    def test_webhook_antwort_ohne_details(self):
        faelle = [
            self._senden(roh=b'{kaputt'),
            self._senden({'name': 'ohne'}),
            self._senden({'telefon': '+49 170 1112233'}, pfad=PFAD + 'unbekannt'),
        ]
        for antwort in faelle:
            self.assertEqual(antwort.text, json.dumps({'ok': False}))
            self.assertNotIn('Traceback', antwort.text)

    def test_geheimnis_nur_als_hash(self):
        geheimnis = self.pfad.rsplit('/', 1)[1]
        self.assertGreaterEqual(len(geheimnis), 43)  # 32 Byte urlsafe
        self.env.cr.execute("SELECT row_to_json(l)::text FROM wb_voip_kampagne_liste l WHERE id = %s",
                            [self.liste.id])
        zeile = self.env.cr.fetchone()[0]
        self.assertNotIn(geheimnis, zeile)
        self.assertEqual(self.liste.sudo().webhook_hash, hashlib.sha256(geheimnis.encode()).hexdigest())
        # Kein Datensatz des Assistenten hält die URL
        self.env.cr.execute("SELECT count(*) FROM wb_voip_kampagne_webhook_url")
        self.assertEqual(self.env.cr.fetchone()[0], 0)
        # Hash nur für Systemadministratoren lesbar
        with self.assertRaises(AccessError):
            self.liste.with_user(self.manager).read(['webhook_hash'])
        self.assertTrue(self.liste.with_user(self.manager).webhook_gesetzt)
        # Neues Geheimnis macht das alte ungültig
        neu = self._neues_geheimnis(self.liste)
        self.assertEqual(self._senden({'telefon': '+49 170 1112233'}).status_code, 404)
        self.assertEqual(self._senden({'telefon': '+49 170 1112233'}, pfad=neu).status_code, 200)
        # Nur Manager erzeugen Geheimnisse
        with self.assertRaises(AccessError):
            self.liste.with_user(self.agent1).action_webhook_neu()

    def test_eingang_nur_manager_und_aufraeumen(self):
        self._senden({'telefon': '+49 170 1112233'})
        eingang = self._eingaenge()
        self.assertEqual(len(eingang.with_user(self.manager).search([('id', '=', eingang.id)])), 1)
        with self.assertRaises(AccessError):
            eingang.with_user(self.agent1).read(['ergebnis'])
        with self.assertRaises(AccessError):
            self.liste.with_user(self.agent1).read(['webhook_zuordnung_ids'])
        alt = self.env['wb.voip.kampagne.eingang'].sudo().create({
            'liste_id': self.liste.id, 'ergebnis': 'abgelehnt',
            'zeit': fields.Datetime.now() - timedelta(days=31)})
        self.env['wb.voip.kampagne.eingang']._cron_aufraeumen()
        self.assertFalse(alt.exists())
        self.assertTrue(eingang.exists())

    # ------------------------------------------------------------------ Rulings K34–K37

    def test_webhook_kontakt_per_mail_andere_nummer_k34(self):
        self.liste.write({'anrufzeit_von': 0.0, 'anrufzeit_bis': 24.0, 'anrufzeit_sa': True,
                          'anrufzeit_so': True})
        kontakt = self.env['res.partner'].create({
            'name': 'Mail Kontakt', 'phone': '+49 170 1110001', 'email': 'x@example.com'})
        vorher = kontakt.read(['name', 'phone', 'email', 'write_date'])[0]
        antwort = self._senden({'name': 'Mail Neu', 'telefon': '+49 170 1110002', 'email': 'X@example.com',
                                'einwilligung_art': 'ausdruecklich'})
        self.assertEqual(antwort.status_code, 200)
        eintrag = self._eintraege()
        lead = eintrag.lead_id
        self.assertFalse(lead.partner_id)
        self.assertEqual(lead.contact_name, 'Mail Neu')
        self.assertEqual(lead.wb_voip_nummer_e164, '+491701110002')
        self.assertEqual(eintrag.nummer_e164, '+491701110002')
        self.assertEqual(lead.email_from, 'X@example.com')
        self.assertEqual(kontakt.read(['name', 'phone', 'email', 'write_date'])[0], vorher)
        self.assertTrue(any('Possible duplicate contact.' in (m.body or '') for m in lead.message_ids))
        # Anrufbar: der Agent holt genau diesen Eintrag
        karte = self.env['wb.voip.kampagne.eintrag'].with_user(self.agent1).wb_voip_kampagne_holen(
            self.liste.id)
        self.assertEqual(karte.get('eintrag_id'), eintrag.id)
        # Zweiter Eingang derselben Person: kein zweiter Vorgang
        self.assertEqual(self._senden({'telefon': '+49 170 1110002', 'email': 'x@example.com'}).status_code, 200)
        self.assertEqual(len(self._eintraege()), 1)
        self.assertEqual(kontakt.read(['name', 'phone', 'email', 'write_date'])[0], vorher)
        # Ohne übermittelte Nummer bleibt die Verknüpfung über die E-Mail
        liste2 = self.env['wb.voip.kampagne.liste'].create({'name': 'Mail Liste', 'filter_domain': False})
        self._senden({'email': 'x@example.com'}, pfad=self._neues_geheimnis(liste2))
        self.assertEqual(self._eintraege(liste2).lead_id.partner_id, kontakt)

    def test_webhook_dublette_einwilligung_k35(self):
        self._senden({'telefon': '+49 170 2220001', 'name': 'Einw'})
        lead = self._eintraege().lead_id
        self.assertEqual(lead.wb_voip_einwilligung, 'keine')
        # Ungültig oder „keine“: unverändert
        self._senden({'telefon': '+49 170 2220001', 'einwilligung_art': 'quatsch'})
        self._senden({'telefon': '+49 170 2220001', 'einwilligung_art': 'b2b_mutmasslich'})
        self.assertEqual(lead.wb_voip_einwilligung, 'keine')
        # Gültige Einwilligung ersetzt mit neuem Nachweis
        self._senden({'telefon': '+49 170 2220001', 'einwilligung_art': 'ausdruecklich',
                      'einwilligung_text': 'Neue Zustimmung', 'einwilligung_zeit': '2026-12-01T08:00:00Z'})
        self.assertEqual(lead.wb_voip_einwilligung, 'ausdruecklich')
        self.assertEqual(lead.wb_voip_einwilligung_text, 'Neue Zustimmung')
        self.assertEqual(lead.wb_voip_einwilligung_datum, fields.Datetime.to_datetime('2026-12-01 08:00:00'))
        self.assertIn('Neue Zustimmung', lead.sudo().wb_voip_einwilligung_nachweis)
        self.assertEqual(len(self._eintraege()), 1)
        # „keine“ nimmt eine bestehende Einwilligung nicht zurück
        self._senden({'telefon': '+49 170 2220001', 'einwilligung_art': 'keine'})
        self.assertEqual(lead.wb_voip_einwilligung, 'ausdruecklich')
        self.assertEqual(lead.wb_voip_einwilligung_text, 'Neue Zustimmung')

    def test_webhook_skript_frage_vorbelegt(self):
        self.liste.skript_id = self.env['wb.voip.skript'].create({'name': 'Webhook Skript'})
        self.env['wb.voip.kampagne.webhook_feld'].create({
            'liste_id': self.liste.id, 'eingangsfeld': 'nachricht', 'ziel': 'skript_frage', 'frage_key': 'wunsch'})
        self._senden({'telefon': '+49 170 3330101', 'name': 'Vorbelegt', 'nachricht': 'Rückruf abends'})
        eintrag = self._eintraege()
        self.assertEqual(eintrag.sudo().vorbelegung, {'wunsch': 'Rückruf abends'})
        # Der Wert bleibt bei den Angaben des Eingangs für die Verwalter
        self.assertIn('nachricht: Rückruf abends', eintrag.lead_id.sudo().wb_voip_kampagne_eingang_text)
        # Dublette ersetzt den Vorschlag
        self._senden({'telefon': '+49 170 3330101', 'nachricht': 'lieber morgens'})
        self.assertEqual(eintrag.sudo().vorbelegung, {'wunsch': 'lieber morgens'})

    def test_webhook_freie_felder_bei_angaben_k53(self):
        self._senden({'telefon': '+49 170 3330001', 'name': 'Frei', 'id': 'schluessel-1',
                      'budget': '<b>50k</b>', 'lang': 'x' * 2000, 'notiz': 'Hallo'})
        lead = self._eintraege().lead_id
        angaben = lead.sudo().wb_voip_kampagne_eingang_text
        # Klartext (die Karte zeigt ihn escapet), nie in der Beschreibung
        self.assertIn('budget: <b>50k</b>', angaben)
        self.assertIn('lang: ' + 'x' * 500, angaben)
        self.assertNotIn('x' * 501, angaben)
        self.assertNotIn('schluessel-1', angaben)
        self.assertNotIn('telefon', angaben)
        self.assertIn('Hallo', angaben)
        self.assertFalse(lead.description)
        # Gesamtgrenze
        viele = {f'f{n}': 'y' * 400 for n in range(30)}
        self._senden(dict(viele, telefon='+49 170 3330002'))
        lead2 = self._eintraege().filtered(lambda e: e.nummer_e164 == '+491703330002').lead_id
        angaben2 = lead2.sudo().wb_voip_kampagne_eingang_text
        self.assertGreater(angaben2.count(': y'), 0)
        self.assertLess(angaben2.count(': y'), 30)
        # Dublette hängt freie Felder an, nie in den Chatter
        self._senden({'telefon': '+49 170 3330001', 'rueckruf': 'abends'})
        self.assertIn('rueckruf: abends', lead.sudo().wb_voip_kampagne_eingang_text)
        self.assertIn('Hallo', lead.sudo().wb_voip_kampagne_eingang_text)
        self.assertFalse(any('abends' in (m.body or '') for m in lead.message_ids))
        # Hat der Vorgang schon einen Verkäufer, gehen neue Angaben escapet in die Beschreibung
        lead.user_id = self.vk1
        self._senden({'telefon': '+49 170 3330001', 'wunsch': '<i>Angebot</i>'})
        self.assertIn('wunsch: &lt;i&gt;Angebot&lt;/i&gt;', lead.description)
        self.assertNotIn('<i>Angebot', lead.description)

    def test_webhook_angaben_nur_sperrinhaber_und_verkaeufer_k53(self):
        self.liste.write({'anrufzeit_von': 0.0, 'anrufzeit_bis': 24.0, 'anrufzeit_sa': True,
                          'anrufzeit_so': True, 'agent_ids': [(6, 0, (self.agent1 | self.agent2).ids)]})
        self._senden({'telefon': '+49 170 3340001', 'name': 'Art Neun', 'einwilligung_art': 'ausdruecklich',
                      'notiz': 'Diagnose geheim', 'kasse': 'privat'})
        eintrag = self._eintraege()
        lead = eintrag.lead_id
        self.assertFalse(lead.user_id)
        # Ohne Sperre: Agenten sehen den Vorgang (K3), aber nicht die Angaben; die Beschreibung ist leer
        for agent in (self.agent1, self.agent2):
            self.assertFalse(lead.with_user(agent).description)
            with self.assertRaises(AccessError):
                lead.with_user(agent).read(['wb_voip_kampagne_eingang_text'])
        # Inhaber der Sperre: Angaben auf der Karte
        karte = self.env['wb.voip.kampagne.eintrag'].with_user(self.agent1).wb_voip_kampagne_holen(self.liste.id)
        self.assertEqual(karte['eintrag_id'], eintrag.id)
        self.assertIn('Diagnose geheim', karte['formular_felder'])
        self.assertIn('kasse: privat', karte['formular_felder'])
        with self.assertRaises(AccessError):
            lead.with_user(self.agent2).read(['wb_voip_kampagne_eingang_text'])
        # Übergabe an den Verkäufer (weiter): Angaben in die Beschreibung, Feld leer
        abschluss = self.liste.abschluss_ids.filtered(lambda a: a.code == 'termin')
        eintrag.with_user(self.agent1).wb_voip_kampagne_ergebnis(abschluss.id)
        self.assertTrue(lead.user_id)
        self.assertIn('Diagnose geheim', lead.description)
        self.assertIn('kasse: privat', lead.description)
        self.assertFalse(lead.sudo().wb_voip_kampagne_eingang_text)

    def test_webhook_angaben_bei_verkaeufer_von_hand_k57(self):
        self._senden({'telefon': '+49 170 3340002', 'name': 'Hand Zuweisung', 'einwilligung_art': 'ausdruecklich',
                      'notiz': 'nachmittags <b>anrufen</b>', 'kasse': 'privat'})
        lead = self._eintraege().lead_id
        self.assertFalse(lead.user_id)
        self.assertFalse(lead.description)
        # Verkäufer setzt sich selbst von Hand, ohne Recht auf das Verwalter-Feld
        lead.with_user(self.vk1).write({'user_id': self.vk1.id})
        self.assertIn('nachmittags &lt;b&gt;anrufen&lt;/b&gt;', lead.description)
        self.assertIn('kasse: privat', lead.description)
        self.assertFalse(lead.sudo().wb_voip_kampagne_eingang_text)
        # Ein weiterer Verkäuferwechsel hängt nichts doppelt an
        lead.write({'user_id': self.vk2.id})
        self.assertEqual(lead.description.count('kasse: privat'), 1)

    def test_webhook_angaben_bei_anlage_mit_verkaeufer_k57(self):
        lead = self.env['crm.lead'].create({
            'name': 'Mit Verkäufer', 'user_id': self.vk1.id, 'wb_voip_kampagne_eingang_text': 'Wunsch: Rückruf'})
        self.assertIn('Wunsch: Rückruf', lead.description)
        self.assertFalse(lead.sudo().wb_voip_kampagne_eingang_text)

    def test_webhook_firma_wiederverwenden_k37(self):
        firma = self.env['res.partner'].create({'name': 'Muster & Co_KG', 'is_company': True})
        andere = self.env['res.partner'].create({'name': 'AlphaX', 'is_company': True})
        fremd = self.env['res.partner'].create({
            'name': 'Fremd AG', 'is_company': True,
            'company_id': self.env['res.company'].create({'name': 'Webhook Firma K37'}).id})
        vorher = firma.read(['name', 'phone', 'email', 'write_date'])[0]
        self._senden({'telefon': '+49 170 4440001', 'name': 'Anna', 'firma': 'muster & co_kg'})
        kontakt = self._eintraege().lead_id.partner_id
        self.assertEqual(kontakt.parent_id, firma)
        self.assertEqual(firma.read(['name', 'phone', 'email', 'write_date'])[0], vorher)
        # Platzhalter gelten nicht, andere Firmen der Datenbank auch nicht
        self._senden({'telefon': '+49 170 4440002', 'name': 'Bert', 'firma': 'Alpha_'})
        self._senden({'telefon': '+49 170 4440003', 'name': 'Carl', 'firma': 'Fremd AG'})
        eltern = self._eintraege().lead_id.partner_id.parent_id
        self.assertNotIn(andere, eltern)
        self.assertNotIn(fremd, eltern)
        self.assertEqual(len(eltern), 3)

    # ------------------------------------------------------------------ Fix-Welle (K52, K55)

    def test_webhook_ersetzte_einwilligung_bleibt_nachweis_k52(self):
        from ..models.crm_lead import nummer_hash
        self._senden({'telefon': '+49 170 2230001', 'name': 'Nachweis', 'einwilligung_art': 'ausdruecklich',
                      'einwilligung_text': 'Erste Zustimmung'})
        lead = self._eintraege().lead_id
        Nachweis = self.env['wb.voip.kampagne.einwilligung_nachweis']
        domain = [('nummer_hash', '=', nummer_hash(self.env, '+491702230001'))]
        self.assertFalse(Nachweis.search(domain))
        self._senden({'telefon': '+49 170 2230001', 'einwilligung_art': 'ausdruecklich',
                      'einwilligung_text': 'Zweite Zustimmung'})
        self.assertEqual(lead.wb_voip_einwilligung_text, 'Zweite Zustimmung')
        alt = Nachweis.search(domain)
        self.assertEqual(len(alt), 1)
        self.assertEqual((alt.text, alt.anlass), ('Erste Zustimmung', 'ersetzt'))

    def test_webhook_oeffnet_erschoepften_eintrag_k55(self):
        self._senden({'telefon': '+49 170 2240001', 'name': 'Erschoepft', 'einwilligung_art': 'ausdruecklich'})
        self._senden({'telefon': '+49 170 2240002', 'name': 'Entfernt', 'einwilligung_art': 'ausdruecklich'})
        erschoepft = self._eintraege().filtered(lambda e: e.nummer_e164 == '+491702240001')
        entfernt = self._eintraege().filtered(lambda e: e.nummer_e164 == '+491702240002')
        erschoepft.write({'zustand': 'erschoepft', 'versuche': 5})
        entfernt.write({'zustand': 'entfernt', 'versuche': 2})
        Nummer = self.env['wb.voip.kampagne.nummer']
        bis = fields.Datetime.now() + timedelta(days=3)
        for nummer in ('+491702240001', '+491702240002'):
            Nummer._sperre_setzen(nummer, bis, company=self.liste.company_id)
        # Ohne neue Einwilligung: bleibt erschöpft
        self._senden({'telefon': '+49 170 2240001', 'notiz': 'Nur Notiz'})
        self.assertEqual(erschoepft.zustand, 'erschoepft')
        # Neue gültige Einwilligung: wieder offen, Versuche und Wartezeit zurückgesetzt
        self._senden({'telefon': '+49 170 2240001', 'einwilligung_art': 'ausdruecklich'})
        self.assertEqual((erschoepft.zustand, erschoepft.versuche), ('offen', 0))
        self.assertFalse(Nummer.search([('nummer_e164', '=', '+491702240001')]))
        # Entfernt bleibt entfernt (Entscheidung des Verwalters)
        self._senden({'telefon': '+49 170 2240002', 'einwilligung_art': 'ausdruecklich'})
        self.assertEqual((entfernt.zustand, entfernt.versuche), ('entfernt', 2))
        self.assertTrue(Nummer.search([('nummer_e164', '=', '+491702240002')]))

    def test_webhook_steuerzeichen_nie_500(self):
        antwort = self._senden({'telefon': '+49 170 2250001', 'name': 'Nul\x00l\x07', 'fr\x00ei': 'a\x00b',
                                'notiz': 'Zeile 1\nZeile\t2\x1f'})
        self.assertEqual(antwort.status_code, 200)
        lead = self._eintraege().lead_id
        self.assertEqual(lead.partner_id.name, 'Null')
        angaben = lead.sudo().wb_voip_kampagne_eingang_text
        self.assertIn('Zeile 1\nZeile\t2', angaben)
        self.assertIn('frei: ab', angaben)
        self.assertNotIn('\x00', angaben)
        # Formular und rohes JSON mit NUL
        antwort = self._senden({'telefon': '+49 170 2250002', 'name': 'Form\x00ular'}, form=True)
        self.assertEqual(antwort.status_code, 200)
        antwort = self._senden(roh=b'{"telefon": "+49 170 2250003", "na\\u0000me": "Roh\\u0000"}')
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(len(self._eintraege()), 3)
        # Einzelne UTF-16-Surrogates übersteht json.loads; die Datenbank nähme sie nicht (K56)
        antwort = self._senden(roh=b'{"telefon": "+49 170 2250004", "name": "Sur\\ud800rogat", "\\udfffx": "y"}')
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(len(self._eintraege()), 4)
        self.assertIn('Surrogat', self._eintraege().lead_id.partner_id.mapped('name'))

    def test_webhook_geheimnis_nicht_im_access_log(self):
        geheimnis = self.pfad.rsplit('/', 1)[1]
        logger = __import__('logging').getLogger('werkzeug')
        self.assertTrue(any(isinstance(f, eingang_controller._GeheimnisFilter) for f in logger.filters))
        # Wie werkzeug/Odoo: Adresse, Datum, dann die Anfragezeile als Argument
        satz = __import__('logging').LogRecord(
            'werkzeug', 20, __file__, 1, '%s - - [%s] "%s" %s %s',
            ('127.0.0.1', '05/Dec/2026 10:00:00', f'POST {self.pfad} HTTP/1.1', '200', '-'), None)
        self.assertTrue(eingang_controller.GEHEIMNIS_FILTER.filter(satz))
        text = satz.getMessage()
        self.assertNotIn(geheimnis, text)
        self.assertIn('POST /wb_voip/kampagne/eingang/*** HTTP/1.1', text)
        # Andere Pfade bleiben unverändert
        anders = __import__('logging').LogRecord(
            'werkzeug', 20, __file__, 1, '"%s" %s', ('GET /odoo/action-1 HTTP/1.1', '200'), None)
        eingang_controller.GEHEIMNIS_FILTER.filter(anders)
        self.assertEqual(anders.getMessage(), '"GET /odoo/action-1 HTTP/1.1" 200')

    def _sperre_halten(self, merkmal):
        """Hold the intake lock of ``merkmal`` in a second connection, as a concurrent request would."""
        cr2 = sql_db.db_connect(self.env.cr.dbname).cursor()
        self.addCleanup(cr2.close)
        self.addCleanup(cr2.rollback)
        cr2.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    [f'wb_voip_kampagne_eingang:{self.liste.id}:{merkmal}'])
        return cr2

    def test_webhook_sperre_je_person_k56(self):
        # K56: Odoo läuft in REPEATABLE READ; wer auf die Sperre wartet, sähe den Vorgang des ersten
        # Eingangs nicht. Belegte Sperre → ConcurrencyError, Odoo wiederholt mit frischem Snapshot
        liste = self.liste.sudo()
        daten = {'telefon': '+49 170 2260001', 'email': 'sperre@example.com'}
        # Ein wartendes Sperren darf den Test nicht aufhängen (es stünde auf der zweiten Verbindung)
        self.env.cr.execute("SET LOCAL lock_timeout = '2s'")
        for merkmal in ('nummer:+491702260001', 'email:sperre@example.com'):
            cr2 = self._sperre_halten(merkmal)
            with self.assertRaises(ConcurrencyError), self.env.cr.savepoint():
                liste._webhook_annehmen(daten, None, 'ip', fields.Datetime.now())
            self.assertFalse(self._eintraege())
            cr2.rollback()
        # Nach der Freigabe läuft der Eingang durch; ein zweiter findet den Vorgang (keine Dublette)
        self.assertEqual(liste._webhook_annehmen(daten, None, 'ip', fields.Datetime.now()), 'angenommen')
        self.assertEqual(liste._webhook_annehmen(daten, None, 'ip', fields.Datetime.now()), 'dublette')
        self.assertEqual(len(self._eintraege()), 1)

    def test_webhook_wiederholung_nach_sperre_k56(self):
        # Der Controller reicht ConcurrencyError an Odoo weiter (kein 500); Odoo wiederholt die ganze
        # Anfrage, der Körper ist dabei noch lesbar
        Liste = self.registry['wb.voip.kampagne.liste']
        original = Liste._webhook_annehmen
        aufrufe = []

        def einmal_belegt(liste, *args, **kwargs):
            aufrufe.append(1)
            if len(aufrufe) == 1:
                raise ConcurrencyError('Eingang derselben Person läuft')
            return original(liste, *args, **kwargs)

        with patch.object(Liste, '_webhook_annehmen', einmal_belegt), \
                mute_logger('odoo.service.model', 'odoo.http'):
            antwort = self._senden({'telefon': '+49 170 2260002', 'name': 'Wiederholt'})
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(len(aufrufe), 2)
        self.assertEqual(len(self._eintraege()), 1)
        self.assertEqual(self._eintraege().lead_id.partner_id.name, 'Wiederholt')
