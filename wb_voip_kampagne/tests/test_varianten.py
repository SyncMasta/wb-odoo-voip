import datetime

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
        # Ohne Lizenz: Fehler (das Menü zeigt dann den Arbeitsplatz mit Hinweis)
        self._lizenz_fehlt()
        with self.assertRaises(UserError):
            self._einstieg()

    # ------------------------------------------------------------------ Skript-Lauf und Anruf

    def _fassung(self):
        env = self.env(user=self.editor)
        skript = env['wb.voip.skript'].create({'name': 'Varianten Skript'})
        fassung = skript.entwurf_id
        ende = env['wb.voip.skript.schritt'].create({'fassung_id': fassung.id, 'name': 'Ende', 'ist_ende': True})
        start = env['wb.voip.skript.schritt'].create(
            {'fassung_id': fassung.id, 'name': 'Start', 'standard_nachfolger_id': ende.id})
        env['wb.voip.skript.frage'].create(
            {'schritt_id': start.id, 'key': 'budget', 'text': 'Budget', 'typ': 'zahl'})
        fassung.start_schritt_id = start
        fassung.action_veroeffentlichen()
        return skript, fassung

    def _anruf(self, lead, user=None, zustand='laeuft'):
        return self.env['wb.voip.anruf'].sudo().create({
            'user_id': (user or self.agent1).id, 'richtung': 'ausgehend', 'nummer': lead.phone,
            'nummer_e164': lead.wb_voip_nummer_e164, 'zustand': zustand,
            'res_model': 'crm.lead', 'res_id': lead.id})

    def test_lauf_mit_anruf_verknuepfen(self):
        skript, fassung = self._fassung()
        liste = self._liste(skript_id=skript.id)
        eintrag = self._geholt(liste)
        Lauf = self.env[LAUF].with_user(self.agent1)
        lauf = Lauf.browse(Lauf.wb_voip_skript_starten(fassung.id, False, eintrag.lead_id.id, False)['lauf_id'])
        lauf.wb_voip_skript_weiter({'budget': 100}, False)
        self.assertFalse(lauf.anruf_id)
        antwort = lauf.sudo().antwort_ids
        self.assertEqual(len(antwort), 1)
        self.assertFalse(antwort.anruf_id)

        # Fremder Anruf, Anruf zu einem anderen Vorgang, ungültige Eingaben: abgelehnt
        with self.assertRaises(AccessError):
            lauf.wb_voip_kampagne_anruf_setzen(self._anruf(eintrag.lead_id, self.agent2).id)
        with self.assertRaises(UserError):
            lauf.wb_voip_kampagne_anruf_setzen(self._anruf(self._lead(_nummer())).id)
        for falsch in ('1', None, True, 0):
            with self.assertRaises(UserError):
                lauf.wb_voip_kampagne_anruf_setzen(falsch)
        # Fremder Lauf: abgelehnt
        anruf = self._anruf(eintrag.lead_id)
        with self.assertRaises(AccessError):
            lauf.with_user(self.agent2).wb_voip_kampagne_anruf_setzen(anruf.id)
        self.assertFalse(lauf.anruf_id)

        # Eigener Anruf zum Vorgang des Laufs: verknüpft, auch bisherige Antworten; doppelt ist harmlos
        self.assertTrue(lauf.wb_voip_kampagne_anruf_setzen(anruf.id))
        self.assertEqual(lauf.anruf_id, anruf)
        self.assertEqual(antwort.anruf_id, anruf)
        self.assertTrue(lauf.wb_voip_kampagne_anruf_setzen(anruf.id))
        # Ein anderer Anruf ersetzt die Verknüpfung nicht
        with self.assertRaises(UserError):
            lauf.wb_voip_kampagne_anruf_setzen(self._anruf(eintrag.lead_id).id)
        # Wie bei Läufen aus dem Softphone: Ende des Anrufs beendet den Lauf
        anruf.write({'zustand': 'beendet'})
        self.assertTrue(lauf.beendet)

    def test_lauf_verknuepfen_nach_anrufende(self):
        skript, fassung = self._fassung()
        liste = self._liste(skript_id=skript.id)
        eintrag = self._geholt(liste)
        Lauf = self.env[LAUF].with_user(self.agent1)
        lauf = Lauf.browse(Lauf.wb_voip_skript_starten(fassung.id, False, eintrag.lead_id.id, False)['lauf_id'])
        # Anruf kam nie zum Klingeln (besetzt): erst beim Ende bekannt, der Lauf endet mit
        anruf = self._anruf(eintrag.lead_id, zustand='beendet')
        self.assertTrue(lauf.wb_voip_kampagne_anruf_setzen(anruf.id))
        self.assertEqual(lauf.anruf_id, anruf)
        self.assertTrue(lauf.beendet)
        # Hat der Anruf schon einen Lauf derselben Fassung: nichts verknüpft
        zweiter = Lauf.browse(Lauf.wb_voip_skript_starten(fassung.id, False, eintrag.lead_id.id, False)['lauf_id'])
        self.assertNotEqual(zweiter, lauf)
        self.assertFalse(zweiter.wb_voip_kampagne_anruf_setzen(anruf.id))
        self.assertFalse(zweiter.anruf_id)
        self._lizenz_fehlt()
        with self.assertRaises(UserError):
            zweiter.wb_voip_kampagne_anruf_setzen(anruf.id)
