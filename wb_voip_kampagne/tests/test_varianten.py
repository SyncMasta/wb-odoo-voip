import datetime
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError

from .test_ergebnis import ErgebnisCase, _nummer

FELD = 'wb_voip_kampagne_arbeitsplatz'
LEAD = 'crm.lead'
LAUF = 'wb.voip.skript.lauf'


class TestVarianten(ErgebnisCase):
    """Workplace variants: the user's choice, the company default, the bar and the menu entry."""

    # ------------------------------------------------------------------ Wahl der Variante

    def test_variante_firmenstandard(self):
        firma = self.env.company
        self.assertEqual(firma[FELD], 'voll')
        self.assertFalse(self.agent1.sudo()[FELD])
        Agent = self.agent1.with_user(self.agent1)
        self.assertEqual(Agent._wb_voip_kampagne_variante(), 'voll')
        # Leerer Firmenstandard (Spalte ohne NOT NULL, z. B. Firma vor der Installation angelegt): Vollbild
        firma[FELD] = False
        self.assertEqual(Agent._wb_voip_kampagne_variante(), 'voll')
        # Firmenstandard über die Einstellungen (verbundenes Feld der Firma)
        einstellungen = self.env['res.config.settings'].create({FELD: 'leiste'})
        einstellungen.execute()
        self.assertEqual(firma[FELD], 'leiste')
        self.assertEqual(Agent._wb_voip_kampagne_variante(), 'leiste')
        # Agenten ändern den Firmenstandard nicht
        with self.assertRaises(AccessError):
            firma.with_user(self.agent1).write({FELD: 'reiter'})
        self.assertEqual(firma[FELD], 'leiste')

    def test_variante_eigene_wahl(self):
        Agent = self.agent1.with_user(self.agent1)
        Agent.write({FELD: 'reiter'})
        self.assertEqual(Agent.read([FELD])[0][FELD], 'reiter')
        self.assertEqual(Agent._wb_voip_kampagne_variante(), 'reiter')
        # Die eigene Wahl geht vor den Firmenstandard; ohne Wahl gilt wieder der Firmenstandard
        self.env.company[FELD] = 'leiste'
        self.assertEqual(Agent._wb_voip_kampagne_variante(), 'reiter')
        Agent.write({FELD: False})
        self.assertEqual(Agent._wb_voip_kampagne_variante(), 'leiste')
        # In „Meine Präferenzen“ (Reiter Telefonie) sichtbar
        ansicht = self.env.ref('base.view_users_form_simple_modif')
        arch = Agent.get_views([(ansicht.id, 'form')])['views']['form']['arch']
        self.assertIn(f'name="{FELD}"', arch)

    def test_variante_nicht_fremd_schreibbar(self):
        self.agent2.sudo()[FELD] = 'voll'
        with self.assertRaises(AccessError):
            self.agent2.with_user(self.agent1).write({FELD: 'leiste'})
        with self.assertRaises(AccessError):
            self.agent2.with_user(self.agent1).read([FELD])
        self.assertEqual(self.agent2.sudo()[FELD], 'voll')
        # Ungültige Werte lehnt das Auswahlfeld ab
        with self.assertRaises(ValueError):
            self.agent1.with_user(self.agent1).write({FELD: 'fremd'})

    # ------------------------------------------------------------------ Leiste am Vorgang

    def _leiste(self, lead, user=None):
        return self.env[LEAD].with_user(user or self.agent1).wb_voip_kampagne_leiste(lead.id)

    def test_leiste_nur_bei_eigener_sperre(self):
        liste = self._liste()
        eintrag = self._geholt(liste)
        self.assertEqual(self._leiste(eintrag.lead_id), {'liste_id': liste.id, 'gesperrt': True})
        # Fremde Sperre, fremder Vorgang, unbekannter Vorgang: nichts (verrät nichts)
        self.assertIs(self._leiste(eintrag.lead_id, self.agent2), False)
        fremd = self._eintrag(liste, self._lead(_nummer()))
        self.assertIs(self._leiste(fremd.lead_id), False)
        self.assertIs(self.env[LEAD].with_user(self.agent1).wb_voip_kampagne_leiste(2 ** 31 - 1), False)
        for falsch in ('1', None, True, -1):
            with self.assertRaises(UserError):
                self.env[LEAD].with_user(self.agent1).wb_voip_kampagne_leiste(falsch)
        # Verkäufer ohne Agentenrolle: nichts, auch für einen lesbaren Vorgang
        voip = self.env.ref('wb_voip.group_wb_voip_user')
        self.vk1.group_ids = [(4, voip.id)]
        eigen_vk = self._eintrag(liste, self._lead(_nummer(), user_id=self.vk1.id))
        self.assertIs(self._leiste(eigen_vk.lead_id, self.vk1), False)
        # Abgelaufene Sperre: nichts mehr
        eintrag.sperre_bis = fields.Datetime.now() - datetime.timedelta(minutes=1)
        self.assertIs(self._leiste(eintrag.lead_id), False)
        # Fällige eigene Wiedervorlage: Leiste ohne Sperre; noch nicht fällig oder fremd: nichts
        eintrag.write({'zustand': 'wiedervorlage', 'sperre_user_id': False, 'sperre_bis': False,
                       'zustaendig_id': self.agent1.id,
                       'wiedervorlage_am': fields.Datetime.now() - datetime.timedelta(minutes=5)})
        self.assertEqual(self._leiste(eintrag.lead_id), {'liste_id': liste.id, 'gesperrt': False})
        self.assertIs(self._leiste(eintrag.lead_id, self.agent2), False)
        eintrag.wiedervorlage_am = fields.Datetime.now() + datetime.timedelta(days=1)
        self.assertIs(self._leiste(eintrag.lead_id), False)
        # Archivierte Liste oder kein Agent der Liste mehr: nichts
        eintrag.wiedervorlage_am = fields.Datetime.now() - datetime.timedelta(minutes=5)
        liste.agent_ids = [(3, self.agent1.id)]
        self.assertIs(self._leiste(eintrag.lead_id), False)
        liste.agent_ids = [(4, self.agent1.id)]
        liste.active = False
        self.assertIs(self._leiste(eintrag.lead_id), False)
        liste.active = True
        self._lizenz_fehlt()
        with self.assertRaises(UserError):
            self._leiste(eintrag.lead_id)

    # ------------------------------------------------------------------ Menü „Anruflisten“

    def _einstieg(self, user=None):
        return self.env['res.users'].with_user(user or self.agent1).wb_voip_kampagne_einstieg()

    def test_einstieg_je_variante(self):
        liste = self._liste(name='B Liste')
        self.assertEqual(self._einstieg(), {'variante': 'voll', 'lead_id': False})
        self.agent1.sudo()[FELD] = 'reiter'
        self.assertEqual(self._einstieg(), {'variante': 'reiter', 'lead_id': False})
        # Leiste: holt den nächsten Lead und öffnet ihn (Sperre gesetzt)
        self.agent1.sudo()[FELD] = 'leiste'
        self.assertEqual(self._einstieg(), {'variante': 'leiste', 'lead_id': False})
        eintrag = self._eintrag(liste, self._lead(_nummer()))
        self.assertEqual(self._einstieg(), {'variante': 'leiste', 'lead_id': eintrag.lead_id.id})
        self.assertEqual((eintrag.zustand, eintrag.sperre_user_id), ('in_arbeit', self.agent1))
        # Mit eigener Sperre in einer anderen Liste: dieselbe Sperre, kein zweiter Lead
        frueher = self._liste(name='A Liste')
        self._eintrag(frueher, self._lead(_nummer()))
        self.assertEqual(self._einstieg()['lead_id'], eintrag.lead_id.id)
        self.assertEqual(self.env['wb.voip.kampagne.eintrag'].search_count(
            [('sperre_user_id', '=', self.agent1.id), ('zustand', '=', 'in_arbeit')]), 1)
        # Ohne Lizenz: Fehler in jeder Variante (das Menü zeigt dann den Arbeitsplatz mit Hinweis)
        self._lizenz_fehlt()
        for variante in ('leiste', 'voll', 'reiter'):
            self.agent1.sudo()[FELD] = variante
            with self.assertRaises(UserError):
                self._einstieg()

    def test_einstieg_ueberspringt_liste_mit_fehler(self):
        """A list that raises while fetching is skipped; the next list gives the lead."""
        kaputt = self._liste(name='A kaputt')
        self._eintrag(kaputt, self._lead(_nummer()))
        gut = self._liste(name='B gut')
        eintrag = self._eintrag(gut, self._lead(_nummer()))
        self.agent1.sudo()[FELD] = 'leiste'
        Eintrag = type(self.env['wb.voip.kampagne.eintrag'])
        original = Eintrag.wb_voip_kampagne_holen

        def holen(modell, liste_id):
            if liste_id == kaputt.id:
                # Schreibt erst und scheitert dann: der Savepoint nimmt die Änderung zurück
                kaputt.sudo().name = 'A geändert'
                raise UserError("kaputt")
            return original(modell, liste_id)

        with patch.object(Eintrag, 'wb_voip_kampagne_holen', holen):
            self.assertEqual(self._einstieg(), {'variante': 'leiste', 'lead_id': eintrag.lead_id.id})
        self.assertEqual(kaputt.name, 'A kaputt')
        self.assertEqual((eintrag.zustand, eintrag.sperre_user_id), ('in_arbeit', self.agent1))

    # ------------------------------------------------------------------ Skript-Lauf und Anruf

    def _fassung(self):
        env = self.env(user=self.editor)
        skript = env['wb.voip.skript'].create({'name': 'Varianten Skript'})
        fassung = skript.entwurf_id
        ende = env['wb.voip.skript.schritt'].create({'fassung_id': fassung.id, 'name': 'Ende', 'ist_ende': True})
        start = env['wb.voip.skript.schritt'].create(
            {'fassung_id': fassung.id, 'name': 'Start', 'standard_nachfolger_id': ende.id})
        env['wb.voip.skript.frage'].create(
            {'schritt_id': start.id, 'key': 'budget', 'text': 'Budget', 'typ': 'zahl', 'pflicht': True})
        fassung.start_schritt_id = start
        fassung.action_veroeffentlichen()
        return skript, fassung

    def test_lauf_beim_buchen_verknuepft(self):
        """K45: the run stays open over the end of the call; booking links run and answers and ends it."""
        skript, fassung = self._fassung()
        liste = self._liste(skript_id=skript.id)
        eintrag = self._geholt(liste)
        Lauf = self.env[LAUF].with_user(self.agent1)
        lauf = Lauf.browse(Lauf.wb_voip_skript_starten(fassung.id, False, eintrag.lead_id.id, False)['lauf_id'])
        # Anruf endet (final, Protokoll geschrieben): der Lauf bleibt offen, Pflichtfrage noch beantwortbar
        protokoll = self._protokoll(eintrag, ergebnis='erreicht')
        anruf = protokoll.anruf_id
        anruf.write({'zustand': 'beendet'})
        self.assertFalse(lauf.beendet)
        self.assertFalse(lauf.anruf_id)
        lauf.wb_voip_skript_weiter({'budget': 100}, False)
        self.assertEqual(lauf._pflicht_offen(), [])
        antwort = lauf.sudo().antwort_ids
        self.assertEqual(len(antwort), 1)
        self.assertFalse(antwort.anruf_id)
        # Termin braucht die Pflichtfragen: gelingt, danach Lauf und Antworten am Anruf, Lauf beendet
        self.assertTrue(self._abschluss(liste, 'termin').braucht_pflichtfragen)
        self._buchen(eintrag, 'termin', protokoll, lauf=lauf)
        self.assertEqual(eintrag.zustand, 'zugeordnet')
        self.assertEqual(lauf.anruf_id, anruf)
        self.assertEqual(antwort.anruf_id, anruf)
        self.assertTrue(lauf.beendet)

    def test_lauf_beim_buchen_ohne_anruf_oder_mit_belegtem_anruf(self):
        skript, fassung = self._fassung()
        liste = self._liste(skript_id=skript.id)
        Lauf = self.env[LAUF].with_user(self.agent1)
        # Ohne Protokoll (Anruf kam nicht zustande): Lauf endet ohne Anruf
        eintrag = self._geholt(liste)
        lauf = Lauf.browse(Lauf.wb_voip_skript_starten(fassung.id, False, eintrag.lead_id.id, False)['lauf_id'])
        self._buchen(eintrag, 'nicht_erreicht', lauf=lauf)
        self.assertTrue(lauf.beendet)
        self.assertFalse(lauf.anruf_id)
        # Der Anruf hat schon einen Lauf derselben Fassung (z. B. aus dem Softphone): nur beenden
        eintrag = self._geholt(liste)
        protokoll = self._protokoll(eintrag)
        anruf = protokoll.anruf_id
        softphone = self.env[LAUF].sudo().create({
            'fassung_id': fassung.id, 'user_id': self.agent1.id, 'anruf_id': anruf.id,
            'lead_id': eintrag.lead_id.id, 'pfad': [fassung.start_schritt_id.id],
            'aktueller_schritt_id': fassung.start_schritt_id.id})
        lauf = Lauf.browse(Lauf.wb_voip_skript_starten(fassung.id, False, eintrag.lead_id.id, False)['lauf_id'])
        self.assertNotEqual(lauf, softphone)
        self._buchen(eintrag, 'nicht_erreicht', protokoll, lauf=lauf)
        self.assertTrue(lauf.beendet)
        self.assertFalse(lauf.anruf_id)
