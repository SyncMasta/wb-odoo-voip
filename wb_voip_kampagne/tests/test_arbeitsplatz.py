import datetime

from odoo import fields
from odoo.exceptions import AccessError, UserError

from .test_ergebnis import ErgebnisCase, _nummer
from .test_holen import EINTRAG, _jetzt_patch

LEAD = 'crm.lead'
PROTOKOLL = 'wb.voip.protokoll'
ART9 = 'Diabetes Typ 2'


class TestArbeitsplatz(ErgebnisCase):
    """Server side of the workplace: own lists, preview, daily figures, info for the caller window."""

    def _vorschau(self, liste, user=None):
        return self.env[EINTRAG].with_user(user or self.agent1).wb_voip_kampagne_vorschau(liste.id)

    # ------------------------------------------------------------------ Listen

    def test_listen_nur_eigene(self):
        eigene = self._liste(name='Eigene', agenten=self.agent1, modus='power')
        self._liste(name='Fremde', agenten=self.agent2)
        self._geholt(eigene)
        self._eintrag(eigene, self._lead(_nummer()))
        listen = self.env[EINTRAG].with_user(self.agent1).wb_voip_kampagne_listen()
        self.assertEqual([liste['name'] for liste in listen if liste['id'] == eigene.id], ['Eigene'])
        self.assertNotIn('Fremde', [liste['name'] for liste in listen])
        daten = next(liste for liste in listen if liste['id'] == eigene.id)
        self.assertEqual((daten['modus'], daten['offen'], daten['gesperrt']), ('power', 1, 1))
        self.assertEqual({a['code'] for a in daten['abschluesse']}, set(eigene.abschluss_ids.mapped('code')))
        self.assertEqual(set(daten['abschluesse'][0]), {'id', 'name', 'code', 'folge', 'braucht_pflichtfragen'})
        self.assertFalse(daten['mit_skript'])
        # Ohne Lizenz gesperrt (Arbeitsplatz), Listen bleiben im Backend lesbar
        self._lizenz_fehlt()
        with self.assertRaises(UserError):
            self.env[EINTRAG].with_user(self.agent1).wb_voip_kampagne_listen()
        self.assertEqual(eigene.with_user(self.agent1).read(['name'])[0]['name'], 'Eigene')

    def test_listen_paket_zu_klein(self):
        eigene = self._liste(name='Eigene', agenten=self.agent1)
        self._pakete({'VKMP': 5}, anzahl=5)
        self.assertTrue(self.env[EINTRAG].with_user(self.agent1).wb_voip_kampagne_listen())
        self._pakete({'VKMP': 5}, anzahl=6)
        with self.assertRaises(UserError) as fehler:
            self.env[EINTRAG].with_user(self.agent1).wb_voip_kampagne_listen()
        self.assertEqual(
            str(fehler.exception),
            'Your WB VoIP licence package is too small. Please inform your administrator.')
        # Administratoren sehen Paket und Zahlen
        self.agent1.group_ids = [(4, self.env.ref('base.group_system').id)]
        with self.assertRaisesRegex(UserError, '“WB VoIP Campaigns” allows 5 users, this database has 6'):
            self.env[EINTRAG].with_user(self.agent1).wb_voip_kampagne_listen()
        self.agent1.group_ids = [(3, self.env.ref('base.group_system').id)]
        # Zu kleines VoIP-Paket sperrt den Arbeitsplatz ebenso
        self._pakete({'VOIP': 5}, anzahl=6)
        with self.assertRaisesRegex(UserError, 'too small'):
            self.env[EINTRAG].with_user(self.agent1).wb_voip_kampagne_listen()
        # Listen bleiben im Backend lesbar, nur der Arbeitsplatz ist gesperrt
        self.assertEqual(eigene.with_user(self.agent1).read(['name'])[0]['name'], 'Eigene')
        # Unbegrenztes Paket: frei
        self._pakete({'VKMP': 0}, anzahl=100000)
        self.assertTrue(self.env[EINTRAG].with_user(self.agent1).wb_voip_kampagne_listen())

    # ------------------------------------------------------------------ Vorschau

    def test_vorschau_ohne_sperre_und_ohne_art9(self):
        liste = self._liste()
        jetzt = fields.Datetime.now()
        # Vorgang eines fremden Verkäufers: der Agent sieht ihn erst mit der Sperre (K3), die Vorschau
        # zeigt trotzdem den Namen
        art9 = self._eintrag(liste, self._lead(
            _nummer(), user_id=self.vk1.id, contact_name='Erika Muster', partner_name=False,
            description=f'<p>{ART9}</p>', wb_voip_einwilligung_text=f'Ja, wegen {ART9}'),
            erstellt_am=jetzt - datetime.timedelta(hours=1))
        # Ohne Kontaktnamen: fester Text, nie der Titel des Vorgangs (Freitext, K42)
        self._eintrag(liste, self._lead(_nummer(), name=f'Anruf wegen {ART9}'),
                      erstellt_am=jetzt - datetime.timedelta(hours=2))
        wv = self._eintrag(liste, self._lead(_nummer(), contact_name='Rückruf Rudi'), zustand='wiedervorlage',
                           zustaendig_id=self.agent1.id, wiedervorlage_am=jetzt - datetime.timedelta(minutes=5),
                           versuche=1)
        erneut = self._eintrag(liste, self._lead(_nummer(), contact_name='Zweiter Versuch'), versuche=2,
                               letzter_versuch=jetzt - datetime.timedelta(days=4))
        # Nie in der Vorschau: in Arbeit, Sperrliste, Einwilligung „keine“, fremde Wiedervorlage
        in_arbeit = self._eintrag(liste, self._lead(_nummer(), contact_name='In Arbeit'),
                                  erstellt_am=jetzt + datetime.timedelta(hours=1))
        self.assertEqual(self._holen(liste, self.agent2)['eintrag_id'], in_arbeit.id)
        gesperrt = self._eintrag(liste, self._lead(_nummer(), contact_name='Gesperrt'))
        self.env['wb.voip.kampagne.sperrliste'].create({'nummer_e164': gesperrt.nummer_e164, 'grund': 'x'})
        self._eintrag(liste, self._lead(_nummer(), contact_name='Ohne Einwilligung', wb_voip_einwilligung='keine'))
        self._eintrag(liste, self._lead(_nummer(), contact_name='Fremde WV'), zustand='wiedervorlage',
                      zustaendig_id=self.agent2.id, wiedervorlage_am=jetzt - datetime.timedelta(minutes=5))

        vorher = {e.id: (e.zustand, e.sperre_user_id.id, e.sperre_bis) for e in liste.eintrag_ids}
        vorschau = self._vorschau(liste)
        self.assertEqual(vorschau, [
            {'name': 'Rückruf Rudi', 'grund': 'wiedervorlage'},
            {'name': 'Erika Muster', 'grund': 'neu'},
            {'name': 'Unnamed lead', 'grund': 'neu'},
            {'name': 'Zweiter Versuch', 'grund': 'erneut'},
        ])
        # Keine Sperre gesetzt, nichts geschrieben
        liste.eintrag_ids.invalidate_recordset()
        self.assertEqual({e.id: (e.zustand, e.sperre_user_id.id, e.sperre_bis) for e in liste.eintrag_ids}, vorher)
        # Keine Nummer, kein Freitext, keine Einwilligungstexte
        text = repr(vorschau)
        for verboten in (ART9, art9.nummer_e164, wv.nummer_e164, erneut.nummer_e164, '+49'):
            self.assertNotIn(verboten, text)
        # Der Agent hält trotzdem keine Sicht auf den Vorgang
        self.assertEqual(self.env[LEAD].with_user(self.agent1).search_count([('id', '=', art9.lead_id.id)]), 0)

    def test_vorschau_grenzen_und_rechte(self):
        liste = self._liste(agenten=self.agent1)
        for _i in range(7):
            self._eintrag(liste, self._lead(_nummer()))
        self.assertEqual(len(self._vorschau(liste)), 5)
        # Nur Agenten der Liste, ungültige Eingaben
        with self.assertRaises(AccessError):
            self._vorschau(liste, self.agent2)
        for falsch in ('1', None, True, -1):
            with self.assertRaises(UserError):
                self.env[EINTRAG].with_user(self.agent1).wb_voip_kampagne_vorschau(falsch)
        # Liste ohne zulässige Einwilligung: leer
        liste.einwilligung_arten = False
        self.assertEqual(self._vorschau(liste), [])
        self._lizenz_fehlt()
        with self.assertRaises(UserError):
            self._vorschau(liste)

    # ------------------------------------------------------------------ Tageszahlen

    def _protokoll_am(self, user, datum, ergebnis='erreicht', dauer=0, richtung='ausgehend'):
        return self.env[PROTOKOLL].sudo().create({
            'user_id': user.id, 'datum': datum, 'ergebnis': ergebnis, 'dauer_sek': dauer, 'richtung': richtung})

    def test_tag_zahlen_nur_eigene(self):
        self.agent1.tz = 'Europe/Berlin'
        jetzt = datetime.datetime(2026, 12, 4, 10, 0, 0)
        # 23:30 UTC am Vortag = 00:30 in Berlin: heute; 22:30 UTC = 23:30 in Berlin: gestern
        self._protokoll_am(self.agent1, datetime.datetime(2026, 12, 3, 23, 30), dauer=60)
        self._protokoll_am(self.agent1, datetime.datetime(2026, 12, 4, 9, 0), dauer=120)
        self._protokoll_am(self.agent1, datetime.datetime(2026, 12, 4, 9, 30), ergebnis='nicht_erreicht')
        self._protokoll_am(self.agent1, datetime.datetime(2026, 12, 3, 22, 30), dauer=600)
        self._protokoll_am(self.agent1, datetime.datetime(2026, 12, 4, 9, 45), richtung='eingehend', dauer=900)
        self._protokoll_am(self.agent2, datetime.datetime(2026, 12, 4, 9, 0), dauer=900)
        with _jetzt_patch(jetzt):
            zahlen = self.env[EINTRAG].with_user(self.agent1).wb_voip_kampagne_tag()
            self.assertEqual(zahlen, {'anrufe': 3, 'erreicht': 2, 'dauer_s': 90})
            # Ohne Anrufe: Nullen, keine Division durch null
            self.assertEqual(self.env[EINTRAG].with_user(self._agent_ohne_anrufe()).wb_voip_kampagne_tag(),
                             {'anrufe': 0, 'erreicht': 0, 'dauer_s': 0})
            # Administrator der Telefonie sieht alle Protokolle, zählt aber nur die eigenen
            self.agent1.group_ids = [(4, self.env.ref('wb_voip.group_wb_voip_manager').id)]
            self.assertEqual(self.env[EINTRAG].with_user(self.agent1).wb_voip_kampagne_tag()['anrufe'], 3)

    def _agent_ohne_anrufe(self):
        """A fresh agent without any calls."""
        return self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Kampagne leer', 'login': 'wb_voip_kampagne_leer',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id,
                                  self.env.ref('wb_voip_kampagne.group_agent').id])]})

    # ------------------------------------------------------------------ Info fürs Anrufer-Fenster

    def test_kampagne_info_nur_mit_leserecht(self):
        voip = self.env.ref('wb_voip.group_wb_voip_user')
        (self.vk1 | self.vk2).group_ids = [(4, voip.id)]
        liste = self._liste(name='Herbst')
        lead = self._lead(_nummer(), user_id=self.vk1.id, description=f'<p>{ART9}</p>')
        eintrag = self._eintrag(liste, lead, zustand='wiedervorlage', zustaendig_id=self.agent2.id,
                                wiedervorlage_am=fields.Datetime.now() + datetime.timedelta(days=1))
        Lead1 = self.env[LEAD].with_user(self.vk1)
        info = Lead1.wb_voip_kampagne_info(lead.id)
        self.assertEqual(info, {'eintraege': [
            {'liste': 'Herbst', 'zustand': 'Callback', 'ansprechpartner': self.agent2.name}]})
        self.assertNotIn(eintrag.nummer_e164, repr(info))
        self.assertNotIn(ART9, repr(info))
        # Ohne Zuständigen: Erstkontakt
        eintrag.write({'zustand': 'offen', 'zustaendig_id': False, 'wiedervorlage_am': False})
        lead.sudo().wb_voip_erstkontakt_id = self.agent1
        self.assertEqual(Lead1.wb_voip_kampagne_info(lead.id)['eintraege'][0]['ansprechpartner'], self.agent1.name)
        # Ohne Leserecht am Vorgang (fremder Verkäufer): nichts
        self.assertIs(self.env[LEAD].with_user(self.vk2).wb_voip_kampagne_info(lead.id), False)
        # Unbekannter Vorgang, Vorgang ohne Eintrag: nichts; ungültige Eingaben: Fehler
        self.assertIs(Lead1.wb_voip_kampagne_info(2 ** 31 - 1), False)
        self.assertIs(Lead1.wb_voip_kampagne_info(self._lead(_nummer(), user_id=self.vk1.id).id), False)
        for falsch in ('1', None, True):
            with self.assertRaises(UserError):
                Lead1.wb_voip_kampagne_info(falsch)
        # Entfernte Einträge und archivierte Listen zählen nicht
        eintrag.zustand = 'entfernt'
        self.assertIs(Lead1.wb_voip_kampagne_info(lead.id), False)

        # Block „Listeneintrag“ im Anrufer-Fenster: über die Nummer des eigenen Anrufs, nur lesbare Vorgänge
        eintrag.zustand = 'offen'
        Anruf = self.env['wb.voip.anruf'].sudo()
        werte = {'richtung': 'eingehend', 'nummer': eintrag.nummer_e164, 'nummer_e164': eintrag.nummer_e164,
                 'zustand': 'laeuft'}
        anruf1 = Anruf.create(dict(werte, user_id=self.vk1.id)).with_user(self.vk1).sudo(False)
        anruf2 = Anruf.create(dict(werte, user_id=self.vk2.id)).with_user(self.vk2).sudo(False)
        Layout = self.env['wb.voip.layout']
        self.assertEqual(Layout.with_user(self.vk1)._wb_voip_block_daten_listeneintrag(anruf1, {}, None),
                         [{'liste': 'Herbst', 'zustand': 'Open', 'ansprechpartner': self.agent1.name}])
        self.assertEqual(Layout.with_user(self.vk2)._wb_voip_block_daten_listeneintrag(anruf2, {}, None), [])
        # Designer-Vorschau ohne Anruf
        self.assertEqual(Layout.with_user(self.vk1)._wb_voip_block_daten_listeneintrag(
            self.env['wb.voip.anruf'], {}, None), [])
        self.assertIn('listeneintrag', Layout._wb_voip_erlaubte_arten()['anrufer_fenster'])
