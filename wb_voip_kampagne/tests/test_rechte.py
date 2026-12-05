import datetime

from odoo import fields
from odoo.exceptions import AccessError

from .test_ergebnis import ErgebnisCase, _nummer
from .test_holen import EINTRAG, _jetzt_patch

LEAD = 'crm.lead'
ANTWORT = 'wb.voip.skript.antwort'
TAG = datetime.timedelta(days=1)


class TestRechte(ErgebnisCase):
    """Access of agents to leads, entries and special-category answers (spec 8.4, 9, 9a)."""

    def _fremder_lead(self, liste):
        """Lead of another seller on ``liste``: the CRM rule "own leads" hides it from agents (K3)."""
        lead = self._lead(_nummer(), user_id=self.vk1.id)
        return self._eintrag(liste, lead)

    def _sieht(self, user, lead):
        return self.env[LEAD].with_user(user).search_count([('id', '=', lead.id)])

    def _termin(self, tage=2):
        return (fields.Datetime.now() + tage * TAG).replace(microsecond=0).isoformat()

    # ------------------------------------------------------------------ Vorgänge

    def test_agent_sieht_lead_nur_mit_sperre(self):
        liste = self._liste()
        eintrag = self._fremder_lead(liste)
        lead = eintrag.lead_id
        self.assertEqual(self._sieht(self.agent1, lead), 0)
        with self.assertRaises(AccessError):
            lead.with_user(self.agent1).read(['name'])

        self.assertEqual(self._holen(liste)['eintrag_id'], eintrag.id)
        self.assertEqual(self._sieht(self.agent1, lead), 1)
        self.assertEqual(lead.with_user(self.agent1).read(['name'])[0]['name'], lead.name)
        # Lesen und schreiben, solange er die Sperre hält
        lead.with_user(self.agent1).write({'description': '<p>Ruft zurück</p>'})
        # Der andere Agent derselben Liste sieht ihn nicht
        self.assertEqual(self._sieht(self.agent2, lead), 0)

        self._buchen(eintrag, 'nicht_erreicht')
        self.assertEqual((eintrag.zustand, eintrag.sperre_user_id.id), ('offen', False))
        self.assertEqual(self._sieht(self.agent1, lead), 0)

    def test_agent_sieht_eigene_wiedervorlage(self):
        liste = self._liste()
        eintrag = self._fremder_lead(liste)
        lead = eintrag.lead_id
        self._holen(liste)
        self._buchen(eintrag, 'wiedervorlage', wiedervorlage_am=self._termin())
        self.assertEqual((eintrag.zustand, eintrag.zustaendig_id, eintrag.sperre_user_id.id),
                         ('wiedervorlage', self.agent1, False))
        self.assertEqual(self._sieht(self.agent1, lead), 1)
        self.assertEqual(self._sieht(self.agent2, lead), 0)
        # Überfällig zurück in den Topf: nicht mehr zuständig, nicht mehr sichtbar
        eintrag._wiedervorlagen_zurueck(fields.Datetime.now() + 10 * TAG)
        self.assertEqual((eintrag.zustand, eintrag.zustaendig_id.id), ('offen', False))
        self.assertEqual(self._sieht(self.agent1, lead), 0)

    def test_agent_kann_lead_nicht_loeschen(self):
        liste = self._liste()
        eintrag = self._fremder_lead(liste)
        self._holen(liste)
        lead = eintrag.lead_id.with_user(self.agent1)
        self.assertTrue(lead.has_access('write'))
        with self.assertRaises(AccessError):
            lead.unlink()
        self.assertTrue(eintrag.lead_id.exists())
        # Die Agenten-Regel gilt nur für Lesen und Schreiben; Anlegen und Löschen regelt allein das CRM
        regel = self.env.ref('wb_voip_kampagne.regel_lead_agent')
        self.assertEqual((regel.perm_read, regel.perm_write, regel.perm_create, regel.perm_unlink),
                         (True, True, False, False))

    # ------------------------------------------------------------------ Einträge

    def test_agent_liest_eintraege_seiner_listen(self):
        eigene = self._liste(agenten=self.agent1)
        fremde = self._liste(agenten=self.agent2)
        e_eigen = self._fremder_lead(eigene)
        e_fremd = self._fremder_lead(fremde)
        Eintrag = self.env[EINTRAG].with_user(self.agent1)
        self.assertEqual(Eintrag.search([('id', 'in', (e_eigen | e_fremd).ids)]), e_eigen)
        self.assertEqual(e_eigen.with_user(self.agent1).zustand, 'offen')
        with self.assertRaises(AccessError):
            e_fremd.with_user(self.agent1).read(['zustand'])
        # Manager sieht alle Einträge der Firma
        self.assertEqual(self.env[EINTRAG].with_user(self.manager).search_count(
            [('id', 'in', (e_eigen | e_fremd).ids)]), 2)

    def test_eintrag_nicht_direkt_schreibbar(self):
        liste = self._liste()
        eintrag = self._fremder_lead(liste)
        self._holen(liste)
        als_agent = eintrag.with_user(self.agent1)
        # Auch der Inhaber der Sperre schreibt nur über die RPC-Methoden
        with self.assertRaises(AccessError):
            als_agent.write({'zustand': 'offen'})
        with self.assertRaises(AccessError):
            als_agent.unlink()
        with self.assertRaises(AccessError):
            self.env[EINTRAG].with_user(self.agent1).create(
                {'liste_id': liste.id, 'lead_id': self._lead(_nummer()).id})
        self.assertEqual(eintrag.zustand, 'in_arbeit')

    def test_letzte_notiz_nicht_lesbar_fuer_agent(self):
        liste = self._liste()
        eintrag = self._fremder_lead(liste)
        self._holen(liste)
        self._buchen(eintrag, 'nicht_erreicht', notiz='Nur Bandansage')
        self.assertEqual(eintrag.letzte_notiz, 'Nur Bandansage')
        # Agent der Liste, weder Verwalter noch Inhaber der Sperre noch zuständig
        als_agent = eintrag.with_user(self.agent2)
        self.assertEqual(als_agent.read(['zustand'])[0]['zustand'], 'offen')
        with self.assertRaises(AccessError):
            als_agent.read(['letzte_notiz'])
        with self.assertRaises(AccessError):
            self.env[EINTRAG].with_user(self.agent2).search_read(
                [('id', '=', eintrag.id)], ['letzte_notiz'])
        with self.assertRaises(AccessError):
            self.env[EINTRAG].with_user(self.agent2).search([('letzte_notiz', 'ilike', 'Band')])
        self.assertEqual(eintrag.with_user(self.manager).letzte_notiz, 'Nur Bandansage')

    # ------------------------------------------------------------------ Art.-9-Antworten

    def _art9_antwort(self, lead):
        """Store a special-category answer on ``lead`` (recorded by nobody of the test agents)."""
        env = self.env(user=self.editor)
        skript = env['wb.voip.skript'].create({'name': 'Rechte Skript'})
        fassung = skript.entwurf_id
        Schritt = env['wb.voip.skript.schritt']
        ende = Schritt.create({'fassung_id': fassung.id, 'name': 'Ende', 'ist_ende': True})
        start = Schritt.create({'fassung_id': fassung.id, 'name': 'Start', 'standard_nachfolger_id': ende.id})
        frage = env['wb.voip.skript.frage'].create({
            'schritt_id': start.id, 'key': 'gesundheit', 'text': 'Health', 'typ': 'text',
            'besondere_kategorie': True})
        fassung.start_schritt_id = start
        fassung.action_veroeffentlichen()
        antwort = self.env[ANTWORT].sudo().create({
            'fassung_id': fassung.id, 'frage_id': frage.id, 'key': 'gesundheit', 'frage_text': 'Health',
            'typ': 'text', 'wert_text': 'Diabetes', 'lead_id': lead.id})
        self.assertTrue(antwort.besondere_kategorie)
        return antwort.sudo(False)

    def _antworten(self, user, lead):
        return self.env[ANTWORT].with_user(user).search([('lead_id', '=', lead.id)])

    def test_art9_fuer_wiedervorlage_agent_sichtbar(self):
        liste = self._liste()
        eintrag = self._fremder_lead(liste)
        lead = eintrag.lead_id
        antwort = self._art9_antwort(lead)
        self.assertFalse(self._antworten(self.agent1, lead))
        # Während der Sperre
        self._holen(liste)
        self.assertEqual(self._antworten(self.agent1, lead), antwort)
        # Als zuständiger Agent der Wiedervorlage
        self._buchen(eintrag, 'wiedervorlage', wiedervorlage_am=self._termin())
        self.assertEqual(self._antworten(self.agent1, lead), antwort)
        self.assertEqual(antwort.with_user(self.agent1).read(['wert_text'])[0]['wert_text'], 'Diabetes')
        # Zurück im Topf: weg
        eintrag._wiedervorlagen_zurueck(fields.Datetime.now() + 10 * TAG)
        self.assertFalse(self._antworten(self.agent1, lead))

    def test_art9_fuer_anderen_agenten_unsichtbar(self):
        liste = self._liste()
        eintrag = self._fremder_lead(liste)
        lead = eintrag.lead_id
        antwort = self._art9_antwort(lead)
        self._holen(liste)
        self._buchen(eintrag, 'wiedervorlage', wiedervorlage_am=self._termin())
        # Agent 2 liest den Vorgang (alle Vorgänge), die Art.-9-Antwort trotzdem nicht
        self.agent2.group_ids = [(4, self.env.ref('sales_team.group_sale_salesman_all_leads').id)]
        self.assertEqual(self._sieht(self.agent2, lead), 1)
        self.assertFalse(self._antworten(self.agent2, lead))
        with self.assertRaises(AccessError):
            antwort.with_user(self.agent2).read(['wert_text'])
        # Verkäufer des Vorgangs und Verwalter (Skript-Bearbeiter) lesen sie
        self.assertEqual(self._antworten(self.vk1, lead), antwort)
        self.assertEqual(self._antworten(self.manager, lead), antwort)

    def test_archivierte_liste_kein_zugriff(self):
        liste = self._liste()
        eintrag = self._fremder_lead(liste)
        lead = eintrag.lead_id
        antwort = self._art9_antwort(lead)
        self._holen(liste)
        self._buchen(eintrag, 'wiedervorlage', wiedervorlage_am=self._termin())
        self.assertEqual(self._sieht(self.agent1, lead), 1)
        self.assertEqual(self._antworten(self.agent1, lead), antwort)
        # Liste archiviert (K32): die gehaltene Wiedervorlage gibt keinen Zugriff mehr
        liste.active = False
        self.assertEqual(eintrag.zustaendig_id, self.agent1)
        self.assertEqual(self._sieht(self.agent1, lead), 0)
        self.assertFalse(self._antworten(self.agent1, lead))
        with self.assertRaises(AccessError):
            antwort.with_user(self.agent1).read(['wert_text'])

    # ------------------------------------------------------------------ Arbeitsplatz ohne sudo (K30/K31)

    def test_karte_liest_vorgang_mit_rechten_des_agenten(self):
        liste = self._liste()
        eintrag = self._fremder_lead(liste)
        lead = eintrag.lead_id
        lead.write({'description': '<p>Formular: Rückruf am Abend</p>'})
        karte = self._holen(liste)
        self.assertEqual((karte['lead_id'], karte['name'], karte['nummer']),
                         (lead.id, lead.name, lead.wb_voip_nummer_e164))
        self.assertIn('Rückruf am Abend', karte['formular_felder'])
        # Die Karte liest den Vorgang mit den Rechten des Aufrufers, nicht per sudo: ein Agent ohne
        # Sperre bekommt sie nicht
        with self.assertRaises(AccessError):
            eintrag.with_user(self.agent2)._karte()

    def test_buchung_aendert_fremden_vorgang_mit_sperre(self):
        # Vorgänge eines fremden Verkäufers: die Buchung ändert sie mit den Rechten des Agenten (Regel),
        # bevor sie die Sperre löst
        stufe = self.env['crm.stage'].create({'name': 'Rechte erschöpft', 'sequence': 91})
        liste = self._liste(versuche_max=1, erschoepft_stage_id=stufe.id)
        verloren = self._fremder_lead(liste)
        self._holen(liste)
        self._buchen(verloren, 'kein_interesse')
        self.assertEqual((verloren.zustand, verloren.lead_id.won_status), ('entfernt', 'lost'))
        erschoepft = self._fremder_lead(liste)
        self._holen(liste)
        self._buchen(erschoepft, 'nicht_erreicht')
        self.assertEqual(erschoepft.zustand, 'erschoepft')
        self.assertEqual(erschoepft.lead_id.stage_id, stufe)
        wv = self._fremder_lead(liste)
        self._holen(liste)
        self._buchen(wv, 'wiedervorlage', wiedervorlage_am=self._termin())
        aktivitaet = wv.lead_id.activity_ids.filtered(lambda a: a.user_id == self.agent1)
        self.assertEqual(len(aktivitaet), 1)

    # ------------------------------------------------------------------ Notiz und Grund (K18)

    def test_freigeben_grund_nie_im_chatter(self):
        liste = self._liste()
        eintrag = self._fremder_lead(liste)
        self._holen(liste)
        lead = eintrag.lead_id
        vorher = len(lead.message_ids)
        eintrag.with_user(self.agent1).wb_voip_kampagne_freigeben('Hat <b>Diabetes</b>')
        texte = ' '.join(str(m.body) for m in lead.message_ids)
        self.assertNotIn('Diabetes', texte)
        self.assertEqual(len(lead.message_ids), vorher + 1)
        self.assertIn(f'Skipped in call list {liste.name}.', lead.message_ids[0].body)
        self.assertFalse(eintrag.letzte_notiz)

    def test_letzte_notiz_geleert(self):
        def mit_notiz():
            """Entry with a note of an earlier booking, alone on its own list (fetch order)."""
            eintrag = self._fremder_lead(self._liste())
            eintrag.write({'letzte_notiz': 'Fremde Notiz'})
            return eintrag

        # Rückgabe an den Topf ohne Buchung: Freigeben, abgelaufene Sperre, überfällige Wiedervorlage
        freigegeben = mit_notiz()
        self.assertEqual(self._holen(freigegeben.liste_id)['letzte_notiz'], 'Fremde Notiz')
        freigegeben.with_user(self.agent1).wb_voip_kampagne_freigeben()
        self.assertEqual(freigegeben.zustand, 'offen')
        self.assertFalse(freigegeben.letzte_notiz)

        abgelaufen = mit_notiz()
        self.assertEqual(self._holen(abgelaufen.liste_id)['eintrag_id'], abgelaufen.id)
        with _jetzt_patch(fields.Datetime.now() + datetime.timedelta(minutes=30)):
            self.env[EINTRAG]._cron_sperren_loesen()
        self.assertEqual(abgelaufen.zustand, 'offen')
        self.assertFalse(abgelaufen.letzte_notiz)

        ueberfaellig = mit_notiz()
        ueberfaellig.write({'zustand': 'wiedervorlage', 'zustaendig_id': self.agent1.id,
                            'wiedervorlage_am': fields.Datetime.now() - 5 * TAG})
        ueberfaellig._wiedervorlagen_zurueck(fields.Datetime.now())
        self.assertEqual(ueberfaellig.zustand, 'offen')
        self.assertFalse(ueberfaellig.letzte_notiz)

        # Eigene Wiedervorlage freigegeben: bleibt beim Agenten, die Notiz auch
        wv = mit_notiz()
        wv.write({'zustand': 'wiedervorlage', 'zustaendig_id': self.agent2.id,
                  'wiedervorlage_am': fields.Datetime.now() - datetime.timedelta(minutes=5)})
        self.assertEqual(self._holen(wv.liste_id, self.agent2)['eintrag_id'], wv.id)
        wv.with_user(self.agent2).wb_voip_kampagne_freigeben()
        self.assertEqual((wv.zustand, wv.letzte_notiz), ('wiedervorlage', 'Fremde Notiz'))

        # Entfernt: durch den Verwalter und durch eine Buchung (auch mit eigener Notiz ohne Protokoll)
        entfernt = mit_notiz()
        entfernt.with_user(self.manager).action_entfernen()
        self.assertFalse(entfernt.letzte_notiz)
        falsch = self._geholt(self._liste(), user_id=self.vk1.id)
        self._buchen(falsch, 'falsche_nummer', notiz='Gehört Herrn X')
        self.assertEqual(falsch.zustand, 'entfernt')
        self.assertFalse(falsch.letzte_notiz)

        # Liste ausgeschöpft (K28), auch ohne neue Notiz
        erschoepft = self._fremder_lead(self._liste(versuche_max=1))
        erschoepft.write({'letzte_notiz': 'Fremde Notiz'})
        self._holen(erschoepft.liste_id)
        self._buchen(erschoepft, 'nicht_erreicht')
        self.assertEqual(erschoepft.zustand, 'erschoepft')
        self.assertFalse(erschoepft.letzte_notiz)

        # Vorgang gewonnen bzw. verloren (auch außerhalb der Liste); andere Änderungen lassen sie stehen
        gewonnen, verloren, andere = mit_notiz(), mit_notiz(), mit_notiz()
        gewonnen.lead_id.action_set_won()
        verloren.lead_id.action_set_lost()
        andere.lead_id.write({'description': '<p>Neu</p>'})
        self.assertFalse(gewonnen.letzte_notiz)
        self.assertFalse(verloren.letzte_notiz)
        self.assertEqual(andere.letzte_notiz, 'Fremde Notiz')

        # Spätere Buchung mit Protokoll: die Notiz steht dort, das Feld wird geleert
        self.assertEqual(self._holen(andere.liste_id)['eintrag_id'], andere.id)
        protokoll = self._protokoll(andere)
        self._buchen(andere, 'nicht_erreicht', protokoll, notiz='Wieder Band')
        self.assertIn('Wieder Band', str(protokoll.beschreibung))
        self.assertFalse(andere.letzte_notiz)
