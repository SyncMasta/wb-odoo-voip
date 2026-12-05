from types import SimpleNamespace
from unittest.mock import patch

import psycopg2

from odoo.exceptions import AccessError, UserError, ValidationError

from .test_fassung import FassungCase


class LaufCase(FassungCase):
    """A published script with branching, a hidden required question and objections."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Agent A darf alle Vorgänge lesen (sonst sieht er den Test-Vorgang nicht)
        cls.user_a.group_ids = [(4, cls.env.ref('sales_team.group_sale_salesman_all_leads').id)]

    def setUp(self):
        super().setUp()
        self.skript, self.fassung = self._skript('Raucher-Skript')
        f = self.fassung
        self.ende = self._schritt(f, 'Ende', ist_ende=True, abschluss_vorschlag='termin')
        self.s5a = self._schritt(f, '5a Nichtraucher', standard_nachfolger_id=self.ende.id)
        self.s5b = self._schritt(f, '5b Raucher', standard_nachfolger_id=self.ende.id)
        self.start = self._schritt(
            f, 'Start', text='<p>Hallo {name}, hier ist {agent}.</p>',
            standard_nachfolger_id=self.s5a.id)
        self._frage(self.start, 'raucher', typ='janein', pflicht=True, sequence=1)
        self._frage(self.start, 'seit_wann', pflicht=True, sequence=2,
                    sichtbar_wenn={'frage': 'raucher', 'op': 'gleich', 'wert': True})
        self._frage(self.s5b, 'menge', typ='zahl', pflicht=True)
        self._frage(self.s5a, 'sport', typ='auswahl', optionen=['ja', 'nein'])
        self.ueb_raucher = self._uebergang(
            self.start, self.s5b, {'frage': 'raucher', 'op': 'gleich', 'wert': True})
        self.knopf = self._uebergang(self.s5a, self.ende, None, knopf_text='Termin vereinbart')
        Einwand = self.env['wb.voip.skript.einwand'].with_user(self.editor)
        self.einwand_zeit = Einwand.create({
            'fassung_id': f.id, 'name': 'Keine Zeit', 'antwort': '<p>Nur zwei Minuten.</p>',
            'sprung_id': self.s5a.id})
        self.einwand_teuer = Einwand.create({
            'fassung_id': f.id, 'name': 'Zu teuer', 'antwort': '<p>Lohnt sich.</p>'})
        f.start_schritt_id = self.start
        f.with_user(self.editor).action_veroeffentlichen()
        self.Lauf = self.env['wb.voip.skript.lauf'].with_user(self.user_a)

    def _anruf(self, benutzer=None, zustand='laeuft'):
        return self.env['wb.voip.anruf'].sudo().create({
            'user_id': (benutzer or self.user_a).id, 'richtung': 'ausgehend',
            'nummer': '+49 170 1234567', 'zustand': zustand})

    def _starten(self, anruf=None, fassung=None):
        zustand = self.Lauf.wb_voip_skript_starten(
            (fassung or self.fassung).id, anruf.id if anruf else False, self.lead.id, False)
        return self.Lauf.browse(zustand['lauf_id']), zustand


class TestLauf(LaufCase):

    def test_starten_idempotent(self):
        anruf = self._anruf()
        lauf, zustand = self._starten(anruf)
        self.assertEqual(zustand['schritt']['id'], self.start.id)
        self.assertEqual(lauf.user_id, self.user_a)
        self.assertEqual(lauf.partner_id, self.kontakt)
        self.assertEqual(lauf.pfad, [self.start.id])
        # Platzhalter ersetzt (Kontakt und Agent)
        self.assertIn('Hallo Skript Kontakt', zustand['schritt']['text'])
        self.assertIn('VoIP Benutzer A', zustand['schritt']['text'])
        self.assertEqual([f['key'] for f in zustand['schritt']['fragen']], ['raucher', 'seit_wann'])
        self.assertEqual({e['name'] for e in zustand['einwaende']}, {'Keine Zeit', 'Zu teuer'})
        self.assertFalse(zustand['kann_zurueck'])
        lauf2, _zustand = self._starten(anruf)
        self.assertEqual(lauf2, lauf)
        self.assertEqual(self.Lauf.search_count([('anruf_id', '=', anruf.id)]), 1)

    def test_starten_nur_veroeffentlicht(self):
        _skript, entwurf, _start, _ende = self._einfach()
        # Agenten sehen Entwürfe nicht, Editoren dürfen sie nicht starten
        with self.assertRaises(AccessError):
            self._starten(self._anruf(), fassung=entwurf)
        with self.assertRaises(UserError):
            self.env['wb.voip.skript.lauf'].with_user(self.editor).wb_voip_skript_starten(
                entwurf.id, False, False, False)

    def test_starten_eingaben_geprueft(self):
        with self.assertRaises(UserError):
            self.Lauf.wb_voip_skript_starten('1', False, False, False)
        with self.assertRaises(UserError):
            self.Lauf.wb_voip_skript_starten(self.fassung.id, [1], False, False)
        with self.assertRaises(UserError):
            self.Lauf.wb_voip_skript_starten(self.fassung.id, False, True, False)

    def test_weiter_folgt_bedingung(self):
        lauf, _zustand = self._starten(self._anruf())
        zustand = lauf.wb_voip_skript_weiter({'raucher': True, 'seit_wann': '2010'}, False)
        self.assertEqual(zustand['schritt']['id'], self.s5b.id)
        self.assertEqual(lauf.pfad, [self.start.id, self.s5b.id])
        self.assertEqual(lauf.aktueller_schritt_id, self.s5b)
        self.assertTrue(zustand['kann_zurueck'])
        self.assertEqual(lauf._antworten(), {'raucher': True, 'seit_wann': '2010'})

    def test_weiter_standard_nachfolger(self):
        lauf, _zustand = self._starten(self._anruf())
        zustand = lauf.wb_voip_skript_weiter({'raucher': False}, False)
        self.assertEqual(zustand['schritt']['id'], self.s5a.id)
        self.assertEqual(zustand['schritt']['knoepfe'],
                         [{'id': self.knopf.id, 'text': 'Termin vereinbart', 'bedingung': None,
                           'pflicht_ignorieren': False}])
        # Knopf führt zum Ende; Weiter auf dem Ende-Schritt beendet den Lauf
        zustand = lauf.wb_voip_skript_weiter({'sport': 'ja'}, self.knopf.id)
        self.assertEqual(zustand['schritt']['id'], self.ende.id)
        self.assertTrue(zustand['schritt']['ist_ende'])
        self.assertEqual(zustand['schritt']['abschluss_vorschlag'], 'termin')
        self.assertFalse(lauf.beendet)
        zustand = lauf.wb_voip_skript_weiter({}, False)
        self.assertTrue(lauf.beendet)
        self.assertTrue(zustand['beendet'])
        self.assertFalse(zustand['kann_zurueck'])
        with self.assertRaises(UserError):
            lauf.wb_voip_skript_weiter({}, False)

    def test_weiter_fremder_knopf_abgelehnt(self):
        lauf, _zustand = self._starten(self._anruf())
        # Knopf gehört zu Schritt 5a, der Lauf steht auf Start
        with self.assertRaises(UserError):
            lauf.wb_voip_skript_weiter({'raucher': False}, self.knopf.id)
        self.assertEqual(lauf.aktueller_schritt_id, self.start)

    def test_weiter_antworten_geprueft(self):
        lauf, _zustand = self._starten(self._anruf())
        for antworten in ({'raucher': 'ja'}, {'unbekannt': 'x'}, ['raucher'],
                          {'raucher': False, 'seit_wann': 'x' * 5000}):
            with self.assertRaises(UserError):
                lauf.wb_voip_skript_weiter(antworten, False)
        self.assertEqual(lauf.aktueller_schritt_id, self.start)
        lauf.wb_voip_skript_weiter({'raucher': False}, False)
        with self.assertRaises(UserError):
            lauf.wb_voip_skript_weiter({'sport': 'vielleicht'}, False)

    def test_weiter_veralteter_schritt(self):
        lauf, _zustand = self._starten(self._anruf())
        lauf.wb_voip_skript_weiter({'raucher': False}, False, schritt_id=self.start.id)
        # Zweiter Tab mit altem Stand: kein doppelter Schritt
        with self.assertRaises(UserError):
            lauf.wb_voip_skript_weiter({}, False, schritt_id=self.start.id)
        self.assertEqual(lauf.aktueller_schritt_id, self.s5a)

    def test_pflichtfrage_blockiert_weiter(self):
        lauf, _zustand = self._starten(self._anruf())
        with self.assertRaises(UserError) as fehler:
            lauf.wb_voip_skript_weiter({}, False)
        self.assertIn('raucher', str(fehler.exception))
        # Sichtbare Pflichtfrage „seit_wann“ (raucher = ja) fehlt
        with self.assertRaises(UserError) as fehler:
            lauf.wb_voip_skript_weiter({'raucher': True, 'seit_wann': '  '}, False)
        self.assertIn('seit_wann', str(fehler.exception))
        self.assertEqual(lauf.aktueller_schritt_id, self.start)
        self.assertEqual(lauf._pflicht_offen(), ['raucher'])

    def test_ausgeblendete_pflichtfrage_blockiert_nicht(self):
        lauf, _zustand = self._starten(self._anruf())
        # „seit_wann“ ist bei raucher = nein ausgeblendet; eine mitgeschickte Antwort verfällt
        zustand = lauf.wb_voip_skript_weiter({'raucher': False, 'seit_wann': '2010'}, False)
        self.assertEqual(zustand['schritt']['id'], self.s5a.id)
        self.assertEqual(lauf._antworten(), {'raucher': False})
        self.assertEqual(zustand['pflicht_offen'], [])

    def test_pflicht_offen_auf_pfad(self):
        lauf, _zustand = self._starten(self._anruf())
        lauf.wb_voip_skript_weiter({'raucher': True, 'seit_wann': '2010'}, False)
        # Pflichtfrage „menge“ im aktuellen Schritt 5b ist noch offen
        self.assertEqual(lauf._pflicht_offen(), ['menge'])

    def test_zurueck_verwirft_abhaengige(self):
        lauf, _zustand = self._starten(self._anruf())
        lauf.wb_voip_skript_weiter({'raucher': True, 'seit_wann': '2010'}, False)
        lauf.wb_voip_skript_weiter({'menge': 20}, False)
        self.assertEqual(lauf.aktueller_schritt_id, self.ende)
        # Zurück vom Ende nach 5b: keine Antworten im Ende-Schritt, keine Rückfrage
        zustand = lauf.wb_voip_skript_zurueck(False)
        self.assertEqual(zustand['schritt']['id'], self.s5b.id)
        wert = {f['key']: f['wert'] for f in zustand['schritt']['fragen']}
        self.assertEqual(wert['menge'], 20)
        # Zurück von 5b nach Start: Antwort „menge“ hängt am verlassenen Schritt
        zustand = lauf.wb_voip_skript_zurueck(False)
        self.assertEqual(zustand, {'rueckfrage': ['menge']})
        self.assertEqual(lauf.aktueller_schritt_id, self.s5b)
        self.assertEqual(lauf._antworten()['menge'], 20)
        zustand = lauf.wb_voip_skript_zurueck(True)
        self.assertEqual(zustand['schritt']['id'], self.start.id)
        self.assertNotIn('menge', lauf._antworten())
        # Antworten des Schritts, auf den man zurückgeht, bleiben zum Ändern
        self.assertEqual(lauf._antworten(), {'raucher': True, 'seit_wann': '2010'})
        self.assertFalse(zustand['kann_zurueck'])
        with self.assertRaises(UserError):
            lauf.wb_voip_skript_zurueck(True)

    def test_einwand_zaehlt_und_springt(self):
        lauf, _zustand = self._starten(self._anruf())
        zustand = lauf.wb_voip_skript_einwand(self.einwand_teuer.id)
        self.assertEqual(zustand['schritt']['id'], self.start.id)
        zustand = lauf.wb_voip_skript_einwand(self.einwand_zeit.id)
        self.assertEqual(zustand['schritt']['id'], self.s5a.id)
        self.assertEqual(lauf.pfad, [self.start.id, self.s5a.id])
        self.assertEqual([e['einwand_id'] for e in lauf.einwand_log],
                         [self.einwand_teuer.id, self.einwand_zeit.id])
        self.assertTrue(all(e['zeit'] for e in lauf.einwand_log))
        # Zurück nach dem Sprung führt wieder auf den Schritt davor
        zustand = lauf.wb_voip_skript_zurueck(True)
        self.assertEqual(zustand['schritt']['id'], self.start.id)

    def test_einwand_fremder_fassung_abgelehnt(self):
        lauf, _zustand = self._starten(self._anruf())
        _skript, anders, _start, _ende = self._einfach()
        fremd = self.env['wb.voip.skript.einwand'].with_user(self.editor).create({
            'fassung_id': anders.id, 'name': 'Fremd'})
        with self.assertRaises(UserError):
            lauf.wb_voip_skript_einwand(fremd.id)
        with self.assertRaises(UserError):
            lauf.wb_voip_skript_einwand('1')
        self.assertFalse(lauf.einwand_log)

    def test_lauf_bleibt_auf_alter_fassung(self):
        lauf, _zustand = self._starten(self._anruf())
        entwurf = self.skript.with_user(self.editor)._entwurf_anlegen()
        neuer_start = entwurf.start_schritt_id
        neuer_start.with_user(self.editor).write({'name': 'Start neu'})
        entwurf.with_user(self.editor).action_veroeffentlichen()
        self.assertEqual(self.fassung.zustand, 'alt')
        zustand = lauf.wb_voip_skript_weiter({'raucher': True, 'seit_wann': '2010'}, False)
        self.assertEqual(lauf.fassung_id, self.fassung)
        self.assertEqual(zustand['schritt']['id'], self.s5b.id)
        # Derselbe Anruf mit der alten Fassung liefert den bestehenden Lauf
        lauf2, _zustand = self._starten(lauf.anruf_id)
        self.assertEqual(lauf2, lauf)
        # Ein neuer Lauf auf der alten Fassung entsteht nicht mehr
        with self.assertRaises(UserError):
            self._starten(self._anruf())

    def test_fremder_anruf_abgelehnt(self):
        anruf_b = self._anruf(self.user_b)
        with self.assertRaises(AccessError):
            self._starten(anruf_b)

    def test_fremder_lauf_abgelehnt(self):
        lauf, _zustand = self._starten(self._anruf())
        lauf_b = lauf.with_user(self.user_b)
        with self.assertRaises(AccessError):
            lauf_b.wb_voip_skript_weiter({'raucher': False}, False)
        with self.assertRaises(AccessError):
            lauf_b.wb_voip_skript_einwand(self.einwand_teuer.id)
        self.assertFalse(self.env['wb.voip.skript.lauf'].with_user(self.user_b).search([]))
        # Auch der Editor sieht fremde Läufe nicht (keine Übersicht über andere Agenten)
        als_editor = self.env['wb.voip.skript.lauf'].with_user(self.editor)
        self.assertNotIn(lauf, als_editor.search([]))
        with self.assertRaises(AccessError):
            lauf.with_user(self.editor).check_access('read')
        with self.assertRaises(AccessError):
            lauf.with_user(self.editor).wb_voip_skript_weiter({'raucher': False}, False)
        # Seine eigenen Läufe sieht er wie jeder Agent
        eigener = als_editor.browse(als_editor.wb_voip_skript_starten(
            self.fassung.id, False, False, False)['lauf_id'])
        self.assertEqual(als_editor.search([]), eigener)

    def test_lauf_nicht_direkt_schreibbar(self):
        lauf, _zustand = self._starten(self._anruf())
        with self.assertRaises(AccessError):
            lauf.write({'beendet': True})
        with self.assertRaises(AccessError):
            self.Lauf.create({'fassung_id': self.fassung.id})
        with self.assertRaises(AccessError):
            lauf.unlink()

    def test_vorgang_ohne_leserecht_abgelehnt(self):
        geheim = self.env['crm.lead'].create({'name': 'Geheim', 'type': 'opportunity'})
        agent = self.user_b  # ohne Vertriebsgruppe: kein Leserecht an Vorgängen
        with self.assertRaises(AccessError):
            self.env['wb.voip.skript.lauf'].with_user(agent).wb_voip_skript_starten(
                self.fassung.id, False, geheim.id, False)

    def test_anruf_ende_beendet_lauf(self):
        anruf = self._anruf()
        lauf, _zustand = self._starten(anruf)
        anruf.write({'zustand': 'beendet'})
        self.assertTrue(lauf.beendet)
        with self.assertRaises(UserError):
            lauf.wb_voip_skript_weiter({'raucher': False}, False)
        # Bestehender Lauf am beendeten Anruf bleibt abrufbar, ein neuer entsteht nicht
        _lauf, zustand = self._starten(anruf)
        self.assertTrue(zustand['beendet'])
        _skript, anders, start, _ende = self._einfach()
        anders.with_user(self.editor).action_veroeffentlichen()
        with self.assertRaises(UserError):
            self.Lauf.wb_voip_skript_starten(anders.id, anruf.id, False, False)

    def test_besondere_kategorie_nach_ende_ohne_wert(self):
        _skript, fassung = self._skript('Art. 9')
        ende = self._schritt(fassung, 'Ende', ist_ende=True)
        self._frage(ende, 'gesundheit', besondere_kategorie=True)
        self._frage(ende, 'notiz')
        fassung.start_schritt_id = ende
        fassung.with_user(self.editor).action_veroeffentlichen()
        anruf = self._anruf()
        lauf, _zustand = self._starten(anruf, fassung=fassung)
        zustand = lauf.wb_voip_skript_weiter({'gesundheit': 'krank', 'notiz': 'ok'}, False)
        werte = {f['key']: f['wert'] for f in zustand['schritt']['fragen']}
        self.assertEqual(werte, {'gesundheit': None, 'notiz': 'ok'})

    def test_antwort_typen(self):
        _skript, fassung = self._skript('Typen')
        ende = self._schritt(fassung, 'Ende', ist_ende=True)
        self._frage(ende, 'termin', typ='datum')
        self._frage(ende, 'themen', typ='mehrfach', optionen=['kfz', 'haus'])
        self._frage(ende, 'alter', typ='zahl')
        fassung.start_schritt_id = ende
        fassung.with_user(self.editor).action_veroeffentlichen()
        lauf, _zustand = self._starten(self._anruf(), fassung=fassung)
        for antworten in ({'termin': '2026-W49-1'}, {'termin': '2026-02-30'},
                          {'themen': ['boot']}, {'themen': 'kfz'}, {'alter': float('nan')},
                          {'alter': 2 ** 60}, {'alter': True}):
            with self.assertRaises(UserError):
                lauf.wb_voip_skript_weiter(antworten, False)
        # Mehrfachauswahl: nie mehr Werte als Optionen, keine doppelten Werte
        for themen in (['kfz', 'kfz'], ['kfz', 'haus', 'kfz'], ['kfz'] * 1000):
            with self.assertRaises(UserError):
                lauf.wb_voip_skript_weiter({'themen': themen}, False)
        lauf.wb_voip_skript_weiter(
            {'termin': '2026-12-03', 'themen': ['haus', 'kfz'], 'alter': 42}, False)
        self.assertEqual(lauf._antworten(),
                         {'termin': '2026-12-03', 'themen': ['haus', 'kfz'], 'alter': 42})

    def test_meldung_deutsch(self):
        self.env['res.lang']._activate_lang('de_DE')
        lauf, _zustand = self._starten(self._anruf())
        with self.assertRaises(UserError) as fehler:
            lauf.with_context(lang='de_DE').wb_voip_skript_weiter({}, False)
        self.assertIn('Bitte beantworten Sie die Pflichtfragen', str(fehler.exception))

    def test_ohne_lizenz_skript(self):
        lauf, _zustand = self._starten(self._anruf())
        self._lizenz_fehlt()
        with self.assertRaises(UserError):
            self._starten(self._anruf())
        with self.assertRaises(UserError):
            lauf.wb_voip_skript_weiter({'raucher': False}, False)
        with self.assertRaises(UserError):
            lauf.wb_voip_skript_zurueck(True)
        with self.assertRaises(UserError):
            lauf.wb_voip_skript_einwand(self.einwand_teuer.id)

    def test_ohne_lizenz_nur_skript(self):
        lauf, _zustand = self._starten(self._anruf())
        # Nur der Skript-Code fehlt, VOIP ist gültig
        info = {code: SimpleNamespace(is_valid=code != 'VSKR', max_users=0,
                                      user_message='' if code != 'VSKR' else 'fehlt')
                for code in ('VOIP', 'VSKR')}
        with patch.object(type(self.env['wb.license.client']), 'check_license',
                          side_effect=lambda code, **_kw: info[code]):
            with self.assertRaises(UserError):
                self._starten(self._anruf())
            with self.assertRaises(UserError):
                lauf.wb_voip_skript_weiter({'raucher': False}, False)
        self.assertEqual(lauf.aktueller_schritt_id, self.start)

    def test_skript_paket_zu_klein(self):
        lauf, _zustand = self._starten(self._anruf())
        # VoIP-Paket reicht, das Skript-Paket nicht: neuer Lauf gesperrt, ohne Zahlen für Benutzer
        self._pakete({'VOIP': 10, 'VSKR': 5}, anzahl=6)
        with self.assertRaises(UserError) as fehler:
            self._starten(self._anruf())
        self.assertEqual(
            str(fehler.exception),
            'Your WB VoIP licence package is too small. Please inform your administrator.')
        # Administratoren sehen Paket und Zahlen
        self.user_a.group_ids = [(4, self.env.ref('base.group_system').id)]
        with self.assertRaises(UserError) as fehler:
            self._starten(self._anruf())
        self.assertEqual(
            str(fehler.exception),
            'Your package “WB VoIP Call Scripts” allows 5 users, this database has 6 active users. '
            'Please upgrade your licence.')
        # Begonnenes beenden: der laufende Lauf geht weiter, auch Einwand und Zurück
        lauf.wb_voip_skript_weiter({'raucher': False}, False)
        self.assertEqual(lauf.aktueller_schritt_id, self.s5a)
        lauf.wb_voip_skript_zurueck(True)
        self.assertEqual(lauf.aktueller_schritt_id, self.start)
        self.assertTrue(lauf.wb_voip_skript_einwand(self.einwand_teuer.id))

    def test_skript_paket_zu_klein_nur_eigener_offener_lauf(self):
        # Begonnenes beenden gilt nur für den eigenen, offenen Lauf
        lauf, _zustand = self._starten(self._anruf())
        self._pakete({'VOIP': 10, 'VSKR': 5}, anzahl=6)
        with self.assertRaises(AccessError):
            lauf.with_user(self.user_b).wb_voip_skript_weiter({'raucher': False}, False)
        lauf.sudo().write({'beendet': True})
        with self.assertRaisesRegex(UserError, 'has ended'):
            lauf.wb_voip_skript_weiter({'raucher': False}, False)

    def test_skript_paket_passt(self):
        self._pakete({'VOIP': 5, 'VSKR': 5}, anzahl=5)
        lauf, _zustand = self._starten(self._anruf())
        self.assertTrue(lauf)

    def test_voip_paket_zu_klein_sperrt_skript(self):
        self.user_a.group_ids = [(4, self.env.ref('base.group_system').id)]
        self._pakete({'VOIP': 5, 'VSKR': 0}, anzahl=6)
        with self.assertRaisesRegex(UserError, '“WB VoIP” allows 5 users'):
            self._starten(self._anruf())

    def test_knopf_mit_falscher_bedingung_abgelehnt(self):
        bedingt = self._knopf_fassung({'frage': 'raucher', 'op': 'gleich', 'wert': True})
        lauf, _zustand = self._starten(self._anruf(), fassung=bedingt)
        knopf = lauf.aktueller_schritt_id.uebergang_ids.filtered('knopf_text')
        with self.assertRaises(UserError):
            lauf.wb_voip_skript_weiter({'raucher': False}, knopf.id)
        self.assertEqual(len(lauf.pfad), 1)
        lauf.wb_voip_skript_weiter({'raucher': True}, knopf.id)
        self.assertEqual(lauf.aktueller_schritt_id, knopf.ziel_id)

    def test_bedingter_uebergang_vor_standard_nachfolger(self):
        lauf, _zustand = self._starten(self._anruf())
        # Standard-Nachfolger von Start ist 5a, der bedingte Übergang (raucher = ja) führt nach 5b
        self.assertEqual(self.start.standard_nachfolger_id, self.s5a)
        zustand = lauf.wb_voip_skript_weiter({'raucher': True, 'seit_wann': '2010'}, False)
        self.assertEqual(zustand['schritt']['id'], self.s5b.id)

    def test_doppelstart_gleichzeitig(self):
        anruf = self._anruf()
        Lauf = type(self.env['wb.voip.skript.lauf'])
        original = Lauf.create

        def create(records, vals_list):
            original(records, vals_list)
            # Wie ein gleichzeitig angelegter Lauf desselben Anrufs, der hier noch unsichtbar ist
            raise psycopg2.errors.UniqueViolation()

        with patch.object(Lauf, 'create', create), self.assertRaises(UserError) as fehler:
            self._starten(anruf)
        self.assertIn('another window', str(fehler.exception))
        # Der Savepoint hat den halben Lauf zurückgenommen
        self.assertFalse(self.env['wb.voip.skript.lauf'].sudo().search([('anruf_id', '=', anruf.id)]))

    def test_knopf_ohne_pflichtfragen(self):
        _skript, fassung = self._skript('Kein Interesse')
        ende = self._schritt(fassung, 'Ende', ist_ende=True)
        ablehnung = self._schritt(fassung, 'Ablehnung', ist_ende=True)
        start = self._schritt(fassung, 'Start', standard_nachfolger_id=ende.id)
        self._frage(start, 'budget', typ='zahl', pflicht=True)
        termin = self._uebergang(start, ende, None, knopf_text='Termin', sequence=1)
        kein = self._uebergang(start, ablehnung, None, knopf_text='Kein Interesse', sequence=2,
                               pflicht_ignorieren=True)
        fassung.start_schritt_id = start
        fassung.with_user(self.editor).action_veroeffentlichen()
        lauf, zustand = self._starten(self._anruf(), fassung=fassung)
        self.assertEqual(
            [(k['text'], k['pflicht_ignorieren']) for k in zustand['schritt']['knoepfe']],
            [('Termin', False), ('Kein Interesse', True)])
        with self.assertRaises(UserError):
            lauf.wb_voip_skript_weiter({}, termin.id)
        with self.assertRaises(UserError):
            lauf.wb_voip_skript_weiter({}, False)
        zustand = lauf.wb_voip_skript_weiter({}, kein.id)
        self.assertEqual(zustand['schritt']['id'], ablehnung.id)
        self.assertEqual(zustand['pflicht_offen'], ['budget'])
        # Teil der Fassung: nach dem Veröffentlichen unveränderlich
        with self.assertRaises(UserError):
            kein.with_user(self.editor).write({'pflicht_ignorieren': False})

    def test_pflicht_ignorieren_nur_an_knopf(self):
        _skript, fassung, start, ende = self._einfach()
        with self.assertRaises(ValidationError):
            self._uebergang(start, ende, None, pflicht_ignorieren=True)

    def _knopf_fassung(self, bedingung):
        _skript, fassung = self._skript('Knopf')
        ende = self._schritt(fassung, 'Ende', ist_ende=True)
        start = self._schritt(fassung, 'Start', standard_nachfolger_id=ende.id)
        self._frage(start, 'raucher', typ='janein')
        self._uebergang(start, ende, bedingung, knopf_text='Weiter als Raucher')
        fassung.start_schritt_id = start
        fassung.with_user(self.editor).action_veroeffentlichen()
        return fassung

    def test_nur_voip_benutzer(self):
        with self.assertRaises(AccessError):
            self.env['wb.voip.skript.lauf'].with_user(self.env.ref('base.public_user')) \
                .wb_voip_skript_starten(self.fassung.id, False, False, False)


class TestLaufZiel(LaufCase):
    """Run targets: write access on the opportunity, contact matching it, runs without a call."""

    def _nur_lesen(self, datensatz):
        """Let users read but not change ``datensatz`` (global rule for write only)."""
        self.env['ir.rule'].create({
            'name': 'Test: nur lesen', 'model_id': self.env['ir.model']._get_id(datensatz._name),
            'domain_force': repr([('id', '!=', datensatz.id)]),
            'perm_read': False, 'perm_write': True, 'perm_create': False, 'perm_unlink': False})
        self.assertTrue(datensatz.with_user(self.user_a).has_access('read'))
        self.assertFalse(datensatz.with_user(self.user_a).has_access('write'))

    def test_vorgang_braucht_schreibrecht(self):
        self._nur_lesen(self.lead)
        with self.assertRaises(AccessError):
            self.Lauf.wb_voip_skript_starten(self.fassung.id, self._anruf().id, self.lead.id, False)

    def test_kontakt_muss_zum_vorgang_passen(self):
        fremd = self.env['res.partner'].create({'name': 'Fremder Kontakt'})
        with self.assertRaises(UserError):
            self.Lauf.wb_voip_skript_starten(
                self.fassung.id, self._anruf().id, self.lead.id, fremd.id)
        # Ansprechpartner derselben Firma passt (wie die Vorgangssuche von wb_voip_crm)
        firma = self.env['res.partner'].create({'name': 'Skript Firma', 'is_company': True})
        self.kontakt.parent_id = firma
        kollege = self.env['res.partner'].create({'name': 'Kollege', 'parent_id': firma.id})
        zustand = self.Lauf.wb_voip_skript_starten(
            self.fassung.id, self._anruf().id, self.lead.id, kollege.id)
        self.assertEqual(self.Lauf.browse(zustand['lauf_id']).partner_id, kollege)
        # Vorgang ohne Kontakt: kein Kontakt passt
        ohne = self.env['crm.lead'].create({'name': 'Ohne Kontakt', 'type': 'opportunity'})
        with self.assertRaises(UserError):
            self.Lauf.wb_voip_skript_starten(
                self.fassung.id, self._anruf().id, ohne.id, self.kontakt.id)

    def test_kontakt_ohne_vorgang_braucht_schreibrecht(self):
        self._nur_lesen(self.kontakt)
        with self.assertRaises(AccessError):
            self.Lauf.wb_voip_skript_starten(
                self.fassung.id, self._anruf().id, False, self.kontakt.id)
        # Kontakt des Anrufs ohne Schreibrecht: Lauf startet ohne Kontakt
        anruf = self._anruf()
        anruf.partner_id = self.kontakt
        zustand = self.Lauf.wb_voip_skript_starten(self.fassung.id, anruf.id, False, False)
        self.assertFalse(self.Lauf.browse(zustand['lauf_id']).partner_id)

    def test_kontakt_des_anrufs_mit_schreibrecht(self):
        anruf = self._anruf()
        anruf.partner_id = self.kontakt
        zustand = self.Lauf.wb_voip_skript_starten(self.fassung.id, anruf.id, False, False)
        self.assertEqual(self.Lauf.browse(zustand['lauf_id']).partner_id, self.kontakt)

    def test_ohne_anruf_offenen_lauf_wieder_aufnehmen(self):
        lauf, _zustand = self._starten()
        self.assertFalse(lauf.anruf_id)
        lauf.wb_voip_skript_weiter({'raucher': False}, False)
        # Zweiter Start für denselben Vorgang: derselbe Lauf, an derselben Stelle
        lauf2, zustand = self._starten()
        self.assertEqual(lauf2, lauf)
        self.assertEqual(zustand['schritt']['id'], self.s5a.id)
        # Anderes Ziel: eigener Lauf
        anderer = self.env['crm.lead'].create({
            'name': 'Anderer Vorgang', 'type': 'opportunity', 'partner_id': self.kontakt.id})
        zustand = self.Lauf.wb_voip_skript_starten(self.fassung.id, False, anderer.id, False)
        self.assertNotEqual(zustand['lauf_id'], lauf.id)
        # Nach dem Ende entsteht beim nächsten Start ein neuer Lauf
        lauf.wb_voip_skript_weiter({}, self.knopf.id)
        lauf.wb_voip_skript_weiter({}, False)
        self.assertTrue(lauf.beendet)
        lauf3, _zustand = self._starten()
        self.assertNotEqual(lauf3, lauf)
        self.assertEqual(self.Lauf.search_count([
            ('anruf_id', '=', False), ('lead_id', '=', self.lead.id), ('beendet', '=', False)]), 1)

    def test_ohne_anruf_je_agent_eigener_lauf(self):
        lauf, _zustand = self._starten()
        self.user_b.group_ids = [(4, self.env.ref('sales_team.group_sale_salesman_all_leads').id)]
        zustand = self.env['wb.voip.skript.lauf'].with_user(self.user_b).wb_voip_skript_starten(
            self.fassung.id, False, self.lead.id, False)
        self.assertNotEqual(zustand['lauf_id'], lauf.id)

    def test_platzhalter_nicht_in_attributen(self):
        _skript, fassung = self._skript('Link')
        ende = self._schritt(fassung, 'Ende', ist_ende=True, text=(
            '<p><a href="https://example.com/{name}">Link {name}</a></p>'))
        fassung.start_schritt_id = ende
        fassung.with_user(self.editor).action_veroeffentlichen()
        self.kontakt.name = 'javascript:alert(1)'
        _lauf, zustand = self._starten(self._anruf(), fassung=fassung)
        text = zustand['schritt']['text']
        self.assertIn('Link javascript:alert(1)</a>', text)
        self.assertNotIn('href="javascript', text)
