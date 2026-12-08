from odoo.exceptions import ValidationError

from .test_ergebnis import ErgebnisCase


class TestVorbelegung(ErgebnisCase):
    """Webhook fields mapped to "Script question" suggest answers in the agent's script run."""

    def setUp(self):
        super().setUp()
        env = self.env(user=self.editor)
        self.skript = env['wb.voip.skript'].create({'name': 'Vorbelegung'})
        fassung = self.skript.entwurf_id
        Schritt = env['wb.voip.skript.schritt']
        ende = Schritt.create({'fassung_id': fassung.id, 'name': 'Ende', 'ist_ende': True})
        start = Schritt.create({'fassung_id': fassung.id, 'name': 'Start', 'standard_nachfolger_id': ende.id})
        Frage = env['wb.voip.skript.frage']
        Frage.create({'schritt_id': start.id, 'key': 'budget', 'text': 'Budget', 'typ': 'zahl'})
        Frage.create({'schritt_id': start.id, 'key': 'wunsch', 'text': 'Wunsch', 'typ': 'text'})
        Frage.create({'schritt_id': start.id, 'key': 'diagnose', 'text': 'Diagnose', 'typ': 'text',
                      'besondere_kategorie': True})
        fassung.start_schritt_id = start
        fassung.action_veroeffentlichen()
        self.fassung = fassung
        self.liste = self._liste(skript_id=self.skript.id)
        Feld = self.env['wb.voip.kampagne.webhook_feld']
        for eingang, key in (('budget_eur', 'budget'), ('nachricht', 'wunsch'), ('gesundheit', 'diagnose')):
            Feld.create({'liste_id': self.liste.id, 'eingangsfeld': eingang, 'ziel': 'skript_frage',
                         'frage_key': key})

    def _starten(self, eintrag, user=None):
        Lauf = self.env['wb.voip.skript.lauf'].with_user(user or self.agent1)
        zustand = Lauf.wb_voip_skript_starten(self.fassung.id, False, eintrag.lead_id.id, False)
        return {f['key']: f for f in zustand['schritt']['fragen']}, Lauf.browse(zustand['lauf_id'])

    def test_zuordnung_braucht_frage_key(self):
        Feld = self.env['wb.voip.kampagne.webhook_feld']
        for key in (False, 'Budget', '1x', 'a' * 41):
            with self.assertRaises(ValidationError):
                Feld.create({'liste_id': self.liste.id, 'eingangsfeld': f'f_{key}', 'ziel': 'skript_frage',
                             'frage_key': key})
        with self.assertRaises(ValidationError):
            Feld.create({'liste_id': self.liste.id, 'eingangsfeld': 'vn', 'ziel': 'vorname', 'frage_key': 'x'})

    def test_vorbelegung_aus_anfrage(self):
        liste = self.liste.sudo()
        self.assertEqual(
            liste._webhook_vorbelegung({'budget_eur': ' 5000 ', 'nachricht': 'x' * 900, 'gesundheit': 'Asthma',
                                        'budget': '9', 'leer': ''}),
            {'budget': '5000', 'wunsch': 'x' * 500, 'diagnose': 'Asthma'})
        # Nicht als Feld gleichen Namens: ohne Zuordnung keine Vorbelegung
        self.assertEqual(liste._webhook_vorbelegung({'wunsch': 'abends'}), {})
        # Werte bleiben auch bei den Angaben des Eingangs für die Verwalter
        self.assertIn('nachricht: Hallo', liste._webhook_zusatz({'nachricht': 'Hallo'}))

    def test_merken_ersetzt_je_frage(self):
        lead = self._lead('+49 170 6690001')
        eintrag = self._eintrag(self.liste, lead)
        self.liste.sudo()._webhook_vorbelegung_merken(lead, {'budget_eur': '5000', 'nachricht': 'abends'})
        self.liste.sudo()._webhook_vorbelegung_merken(lead, {'budget_eur': '7000'})
        self.assertEqual(eintrag.sudo().vorbelegung, {'budget': '7000', 'wunsch': 'abends'})
        # Nur der Server liest das Feld
        self.assertNotIn('vorbelegung', eintrag.with_user(self.manager).fields_get())

    def test_agent_mit_sperre_bekommt_vorschlaege_einmal(self):
        eintrag = self._geholt(self.liste)
        eintrag.sudo().vorbelegung = {'budget': '5.000', 'wunsch': 'abends', 'diagnose': 'Asthma'}
        fragen, lauf = self._starten(eintrag)
        self.assertEqual(fragen['wunsch']['vorschlag'], 'abends')
        # Mehrdeutiges („5.000“: Tausender oder Dezimal?) fällt weg, Art. 9 nie
        self.assertNotIn('vorschlag', fragen['budget'])
        self.assertNotIn('vorschlag', fragen['diagnose'])
        self.assertEqual(lauf.sudo().vorbelegung, {'wunsch': 'abends'})
        # Aus dem Eintrag verschoben: ein zweiter Lauf bekommt nichts mehr
        self.assertFalse(eintrag.sudo().vorbelegung)

    def test_ohne_eigene_sperre_keine_vorschlaege(self):
        eintrag = self._geholt(self.liste)
        eintrag.sudo().vorbelegung = {'wunsch': 'abends'}
        Lauf = self.env['wb.voip.skript.lauf'].with_user(self.agent2)
        leer = self.env['wb.voip.anruf']
        self.assertEqual(Lauf._wb_voip_vorbelegung(self.fassung, leer, eintrag.lead_id, self.env['res.partner']), {})
        self.assertEqual(eintrag.sudo().vorbelegung, {'wunsch': 'abends'})

    def test_entfernen_und_erledigt_leeren(self):
        eintrag = self._eintrag(self.liste, self._lead('+49 170 6690002'))
        eintrag.sudo().vorbelegung = {'wunsch': 'abends'}
        eintrag.with_user(self.manager).action_entfernen()
        self.assertFalse(eintrag.sudo().vorbelegung)
        lead = self._lead('+49 170 6690003')
        eintrag = self._eintrag(self.liste, lead)
        eintrag.sudo().vorbelegung = {'wunsch': 'abends'}
        lead.action_set_won()
        self.assertFalse(eintrag.sudo().vorbelegung)
