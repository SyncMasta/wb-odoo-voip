import datetime
import itertools
from types import SimpleNamespace
from unittest.mock import patch

from odoo import api, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged

from .common import KampagneCase

LISTE = 'wb.voip.kampagne.liste'
EINTRAG = 'wb.voip.kampagne.eintrag'
KARTE_SCHLUESSEL = {
    'eintrag_id', 'lead_id', 'name', 'partner_name', 'nummer', 'quelle', 'kampagne', 'einwilligung',
    'versuche', 'versuche_max', 'letztes_ergebnis', 'letzter_versuch', 'formular_felder',
    'skript_fassung_id', 'modus', 'nachbearbeitung_s', 'letzte_notiz',
}
LEER_KEINE = {'leer': True, 'grund': 'keine'}
LEER_ANRUFZEIT = {'leer': True, 'grund': 'anrufzeit'}

# Laufende Nummern je Testlauf, damit Einträge anderer Tests oder Listen der Dev-Datenbank nie stören
_nummern = itertools.count(1)


def _nummer():
    return f'+49 170 77{next(_nummern):05d}'


def _jetzt_patch(zeit):
    """Patch the clock of the call list logic (``fields.Datetime.now``)."""
    return patch.object(fields.Datetime, 'now', return_value=zeit)


class HolenMixin:
    """Helpers shared by the fetch tests."""

    def _liste(self, agenten=None, **vals):
        werte = {
            'name': 'Holliste', 'filter_domain': False,
            'agent_ids': [(6, 0, (agenten or self.agent1 | self.agent2).ids)],
            # Rund um die Uhr, damit die Tests nicht von der Uhrzeit des Laufs abhängen
            'anrufzeit_von': 0.0, 'anrufzeit_bis': 24.0,
            'anrufzeit_sa': True, 'anrufzeit_so': True,
        }
        werte.update(vals)
        return self.env[LISTE].create(werte)

    def _eintrag(self, liste, lead, **vals):
        liste._eintraege_einfuegen(lead.ids, 'manuell')
        eintrag = self.env[EINTRAG].search([('liste_id', '=', liste.id), ('lead_id', '=', lead.id)])
        if vals:
            eintrag.write(vals)
        return eintrag

    def _holen(self, liste, user=None):
        return self.env[EINTRAG].with_user(user or self.agent1).wb_voip_kampagne_holen(liste.id)

    def _erledigen(self, eintrag):
        """Take a fetched entry out of the pool (stand-in for booking a result)."""
        eintrag.write({'zustand': 'zugeordnet', 'sperre_user_id': False, 'sperre_bis': False})


class TestHolen(HolenMixin, KampagneCase):

    def test_holen_reihenfolge(self):
        liste = self._liste()
        jetzt = fields.Datetime.now()
        stunden = datetime.timedelta(hours=1)
        neu_alt = self._eintrag(liste, self._lead(_nummer()), erstellt_am=jetzt - 48 * stunden)
        neu_neu = self._eintrag(liste, self._lead(_nummer()), erstellt_am=jetzt - 24 * stunden)
        wdh_alt = self._eintrag(liste, self._lead(_nummer()), versuche=2, letzter_versuch=jetzt - 3 * stunden,
                                erstellt_am=jetzt - 72 * stunden)
        wdh_neu = self._eintrag(liste, self._lead(_nummer()), versuche=1, letzter_versuch=jetzt - stunden,
                                erstellt_am=jetzt - 96 * stunden)
        wv = self._eintrag(liste, self._lead(_nummer()), zustand='wiedervorlage', zustaendig_id=self.agent1.id,
                           wiedervorlage_am=jetzt - datetime.timedelta(minutes=10), versuche=1,
                           letzter_versuch=jetzt - 5 * stunden)
        # Noch nicht fällig: kommt nie dran
        self._eintrag(liste, self._lead(_nummer()), zustand='wiedervorlage', zustaendig_id=self.agent1.id,
                      wiedervorlage_am=jetzt + stunden, versuche=1)

        reihenfolge = []
        for _i in range(5):
            karte = self._holen(liste)
            self.assertEqual(set(karte), KARTE_SCHLUESSEL)
            eintrag = self.env[EINTRAG].browse(karte['eintrag_id'])
            self.assertEqual(eintrag.zustand, 'in_arbeit')
            self.assertEqual(eintrag.sperre_user_id, self.agent1)
            self.assertAlmostEqual(eintrag.sperre_bis, fields.Datetime.now() + datetime.timedelta(minutes=10),
                                   delta=datetime.timedelta(minutes=1))
            reihenfolge.append(eintrag)
            self._erledigen(eintrag)
        self.assertEqual(reihenfolge, [wv, neu_neu, neu_alt, wdh_alt, wdh_neu])
        self.assertEqual(self._holen(liste), LEER_KEINE)

    def test_karte_inhalt(self):
        skript = self.env['wb.voip.skript'].create({'name': 'Holskript'})
        liste = self._liste(name='Frühjahr', modus='power', nachbearbeitung_s=20, versuche_max=4,
                            skript_id=skript.id)
        nummer = _nummer()
        lead = self._lead(nummer, name='Karte Vorgang', partner_name='Karte GmbH',
                          wb_voip_einwilligung_text='Ja, bitte anrufen',
                          description='<p>Budget: 5000</p>')
        eintrag = self._eintrag(liste, lead, versuche=1, letztes_ergebnis='besetzt')
        karte = self._holen(liste)
        self.assertEqual(karte['eintrag_id'], eintrag.id)
        self.assertEqual(karte['lead_id'], lead.id)
        self.assertEqual(karte['name'], 'Karte Vorgang')
        self.assertEqual(karte['partner_name'], 'Karte GmbH')
        self.assertEqual(karte['nummer'], lead.wb_voip_nummer_e164)
        self.assertEqual(karte['kampagne'], 'Frühjahr')
        self.assertEqual(karte['einwilligung']['art'], 'ausdruecklich')
        self.assertEqual(karte['einwilligung']['text'], 'Ja, bitte anrufen')
        self.assertTrue(karte['einwilligung']['datum'])
        self.assertEqual((karte['versuche'], karte['versuche_max']), (1, 4))
        self.assertEqual(karte['letztes_ergebnis'], 'besetzt')
        self.assertIn('Budget: 5000', karte['formular_felder'])
        self.assertEqual((karte['modus'], karte['nachbearbeitung_s']), ('power', 20))
        # Ohne veröffentlichte Fassung keine Fassung
        self.assertFalse(karte['skript_fassung_id'])

    def test_eigene_sperre_wird_wieder_geliefert(self):
        liste = self._liste()
        self._eintrag(liste, self._lead(_nummer()))
        self._eintrag(liste, self._lead(_nummer()))
        erste = self._holen(liste)
        # Erneutes Holen (z. B. Neuladen) liefert denselben Eintrag statt eines zweiten
        self.assertEqual(self._holen(liste)['eintrag_id'], erste['eintrag_id'])
        self.assertEqual(self.env[EINTRAG].search_count(
            [('liste_id', '=', liste.id), ('zustand', '=', 'in_arbeit')]), 1)

    def test_holen_respektiert_nicht_vor(self):
        liste = self._liste()
        lead = self._lead(_nummer())
        eintrag = self._eintrag(liste, lead)
        jetzt = fields.Datetime.now()
        self.env['wb.voip.kampagne.nummer']._sperre_setzen(
            lead.wb_voip_nummer_e164, jetzt + datetime.timedelta(hours=1), company=liste.company_id)
        self.assertEqual(self._holen(liste), LEER_KEINE)
        with _jetzt_patch(jetzt + datetime.timedelta(hours=2)):
            self.assertEqual(self._holen(liste)['eintrag_id'], eintrag.id)

    def test_holen_sperre_ueber_listen(self):
        liste_a = self._liste(name='A', agenten=self.agent1)
        liste_b = self._liste(name='B', agenten=self.agent2)
        nummer = _nummer()
        eintrag_a = self._eintrag(liste_a, self._lead(nummer, name='Lead A'))
        eintrag_b = self._eintrag(liste_b, self._lead(nummer, name='Lead B'))

        # Agent 2 arbeitet die Nummer in Liste B: in Liste A nicht holbar
        self.assertEqual(self._holen(liste_b, self.agent2)['eintrag_id'], eintrag_b.id)
        self.assertEqual(self._holen(liste_a, self.agent1), LEER_KEINE)
        eintrag_b.with_user(self.agent2).wb_voip_kampagne_freigeben()
        self.assertEqual(self._holen(liste_a, self.agent1)['eintrag_id'], eintrag_a.id)
        eintrag_a.with_user(self.agent1).wb_voip_kampagne_freigeben()

        # Sperrfrist aus Liste B (gleiche Firma) gilt auch in Liste A
        self.env['wb.voip.kampagne.nummer']._sperre_setzen(
            eintrag_b.nummer_e164, fields.Datetime.now() + datetime.timedelta(days=1),
            company=liste_b.company_id)
        jetzt = fields.Datetime.now() + datetime.timedelta(minutes=30)  # nach der Rückstellung
        with _jetzt_patch(jetzt):
            self.assertEqual(self._holen(liste_a, self.agent1), LEER_KEINE)

    def test_holen_sperre_fremde_firma_nur_ohne_firma(self):
        firma2 = self.env['res.company'].create({'name': 'Kampagne Holen Firma Zwei'})
        liste = self._liste()
        nummer_ohne, nummer_eigen = _nummer(), _nummer()
        ohne = self._eintrag(liste, self._lead(nummer_ohne, company_id=False))
        eigen = self._eintrag(liste, self._lead(nummer_eigen, company_id=self.env.company.id))
        self.assertFalse(ohne.lead_id.company_id)
        bis = fields.Datetime.now() + datetime.timedelta(days=1)
        Nummer = self.env['wb.voip.kampagne.nummer']
        Nummer._sperre_setzen(ohne.nummer_e164, bis, company=firma2)
        Nummer._sperre_setzen(eigen.nummer_e164, bis, company=firma2)
        # Ein Vorgang ohne Firma steht auch in Listen anderer Firmen: deren Sperre gilt; ein Vorgang der
        # eigenen Firma ist von der Sperre einer fremden Firma nicht betroffen
        self.assertEqual(self._holen(liste)['eintrag_id'], eigen.id)
        self._erledigen(eigen)
        self.assertEqual(self._holen(liste), LEER_KEINE)
        # Die Sperrliste einer fremden Firma trifft einen Vorgang der eigenen Firma ebenso wenig
        self.env['wb.voip.kampagne.sperrliste'].create({'company_id': firma2.id, 'nummer_e164': nummer_eigen})
        eigen.write({'zustand': 'offen'})
        self.assertEqual(self._holen(liste)['eintrag_id'], eigen.id)

    def test_holen_ohne_einwilligung_nie(self):
        Art = self.env['wb.voip.kampagne.einwilligungsart']
        erlaubt = Art.search([('code', '!=', 'keine')])
        for modus in ('preview', 'power'):
            liste = self._liste(modus=modus, einwilligung_arten=[(6, 0, erlaubt.ids)])
            self._eintrag(liste, self._lead(_nummer(), einwilligung='keine'))
            self.assertEqual(self._holen(liste), LEER_KEINE, modus)
            # Auch eine Liste, die „keine“ an der Prüfung vorbei (Altbestand, SQL) enthält, holt nie
            self.env.flush_all()
            self.env.cr.execute(
                "INSERT INTO wb_voip_kampagne_liste_einwilligung_rel (liste_id, art_id) VALUES (%s, %s)",
                [liste.id, self.env.ref('wb_voip_kampagne.einwilligungsart_keine').id])
            self.env.invalidate_all()
            self.assertIn('keine', liste._einwilligung_codes())
            self.assertEqual(self._holen(liste), LEER_KEINE, modus)

    def test_holen_gewonnen_nie(self):
        liste = self._liste()
        eintrag = self._eintrag(liste, self._lead(_nummer()))
        eintrag.lead_id.action_set_won()
        self.assertEqual(eintrag.lead_id.won_status, 'won')
        self.assertEqual(self._holen(liste), LEER_KEINE)

    def test_eigene_sperre_neu_geprueft_sperrliste(self):
        liste = self._liste()
        gesperrt = self._eintrag(liste, self._lead(_nummer()))
        anderer = self._eintrag(liste, self._lead(_nummer()),
                                erstellt_am=fields.Datetime.now() - datetime.timedelta(days=1))
        self.assertEqual(self._holen(liste)['eintrag_id'], gesperrt.id)
        self.env['wb.voip.kampagne.sperrliste'].create({'nummer_e164': gesperrt.nummer_e164})
        # Statt der eigenen, inzwischen gesperrten Nummer kommt der nächste Eintrag
        self.assertEqual(self._holen(liste)['eintrag_id'], anderer.id)
        self.assertEqual(gesperrt.zustand, 'offen')
        self.assertFalse(gesperrt.sperre_user_id)

    def test_eigene_sperre_neu_geprueft_einwilligung(self):
        liste = self._liste()
        eintrag = self._eintrag(liste, self._lead(_nummer()))
        wv = self._eintrag(liste, self._lead(_nummer()), zustand='wiedervorlage', zustaendig_id=self.agent1.id,
                           wiedervorlage_am=fields.Datetime.now() - datetime.timedelta(hours=1))
        self.assertEqual(self._holen(liste)['eintrag_id'], wv.id)
        wv.lead_id.wb_voip_einwilligung = 'keine'
        self.assertEqual(self._holen(liste)['eintrag_id'], eintrag.id)
        # Die gelöste Wiedervorlage bleibt beim Agenten, wird aber ohne Einwilligung nicht geholt
        self.assertEqual((wv.zustand, wv.zustaendig_id), ('wiedervorlage', self.agent1))
        self.assertEqual(eintrag.zustand, 'in_arbeit')

    def test_eigene_sperre_neu_geprueft_archiviert(self):
        liste = self._liste()
        eintrag = self._eintrag(liste, self._lead(_nummer()))
        self._holen(liste)
        eintrag.lead_id.active = False
        self.assertEqual(self._holen(liste), LEER_KEINE)
        self.assertEqual(eintrag.zustand, 'offen')

    def test_holen_einwilligung_nicht_in_liste(self):
        liste = self._liste()  # Standard: nur ausdrücklich
        firma = self.env['res.partner'].create({'name': 'Holen Firma', 'is_company': True})
        self._eintrag(liste, self._lead(_nummer(), einwilligung='b2b_mutmasslich', partner_id=firma.id))
        self.assertEqual(self._holen(liste), LEER_KEINE)

    def test_holen_b2b_privat_uebersprungen(self):
        b2b = self.env.ref('wb_voip_kampagne.einwilligungsart_b2b_mutmasslich')
        liste = self._liste(einwilligung_arten=[(6, 0, b2b.ids)])
        kontakt = self.env['res.partner'].create({'name': 'Holen Bald Privat', 'is_company': True})
        privat = self._eintrag(liste, self._lead(_nummer(), einwilligung='b2b_mutmasslich',
                                                 partner_id=kontakt.id))
        # An der Prüfung vorbei zur Privatperson gemacht (z. B. Import per SQL): Holen prüft selbst
        self.env.flush_all()
        self.env.cr.execute("UPDATE res_partner SET is_company = false WHERE id = %s", [kontakt.id])
        self.env.invalidate_all()
        firma = self.env['res.partner'].create({'name': 'Holen Echte Firma', 'is_company': True})
        echt = self._eintrag(liste, self._lead(_nummer(), einwilligung='b2b_mutmasslich', partner_id=firma.id),
                             erstellt_am=fields.Datetime.now() - datetime.timedelta(days=3))
        self.assertGreater(privat.erstellt_am, echt.erstellt_am)  # Privat käme zuerst dran
        self.assertEqual(self._holen(liste)['eintrag_id'], echt.id)
        self.assertEqual(privat.zustand, 'offen')
        self._erledigen(echt)
        self.assertEqual(self._holen(liste), LEER_KEINE)

    def test_holen_sperrliste(self):
        liste = self._liste()
        nummer = _nummer()
        self._eintrag(liste, self._lead(nummer))
        self.env['wb.voip.kampagne.sperrliste'].create({'nummer_e164': nummer, 'grund': 'Test'})
        self.assertEqual(self._holen(liste), LEER_KEINE)

    def test_holen_ohne_nummer_nie(self):
        liste = self._liste()
        self._eintrag(liste, self._lead(False))
        self.assertEqual(self._holen(liste), LEER_KEINE)

    def test_holen_archivierter_lead_nie(self):
        liste = self._liste()
        eintrag = self._eintrag(liste, self._lead(_nummer()))
        eintrag.lead_id.active = False
        self.assertEqual(self._holen(liste), LEER_KEINE)

    def test_anrufzeit_zeitzone_und_dst(self):
        self.env.company.partner_id.tz = 'America/New_York'
        liste = self._liste(anrufzeit_von=9.0, anrufzeit_bis=20.0, anrufzeit_sa=False, anrufzeit_so=False)
        eintrag = self._eintrag(liste, self._lead(_nummer()))
        # USA: Sommerzeit ab So 08.03.2026; 13:30 UTC ist am Mo 02.03. 08:30 EST, am Mo 09.03. 09:30 EDT
        with _jetzt_patch(datetime.datetime(2026, 3, 2, 13, 30)):
            self.assertEqual(self._holen(liste), LEER_ANRUFZEIT)
        with _jetzt_patch(datetime.datetime(2026, 3, 9, 13, 30)):
            self.assertEqual(self._holen(liste)['eintrag_id'], eintrag.id)
        eintrag.with_user(self.agent1).wb_voip_kampagne_freigeben()
        self._erledigen(eintrag)

        # Wochentag in der Firmenzeitzone: Sa 07.03. 03:00 UTC ist Fr 06.03. 22:00 in New York
        spaet = self._liste(anrufzeit_von=9.0, anrufzeit_bis=23.0, anrufzeit_sa=False, anrufzeit_so=False)
        eintrag2 = self._eintrag(spaet, self._lead(_nummer()))
        with _jetzt_patch(datetime.datetime(2026, 3, 7, 3, 0)):
            self.assertEqual(self._holen(spaet)['eintrag_id'], eintrag2.id)
        with _jetzt_patch(datetime.datetime(2026, 3, 7, 4, 30)):  # Fr 23:30: nach Ende
            self.assertEqual(self._holen(spaet, self.agent2), LEER_ANRUFZEIT)

        # Ohne Zeitzone der Firma: Europe/Berlin (09.03.2026 08:30 UTC = 09:30 MEZ)
        self.env.company.partner_id.tz = False
        with _jetzt_patch(datetime.datetime(2026, 3, 9, 7, 30)):
            self.assertEqual(self._holen(liste, self.agent2), LEER_ANRUFZEIT)

    def test_sperre_laeuft_ab(self):
        liste = self._liste()
        jetzt = fields.Datetime.now()
        eintrag = self._eintrag(liste, self._lead(_nummer()))
        wv = self._eintrag(liste, self._lead(_nummer()), zustand='wiedervorlage', zustaendig_id=self.agent1.id,
                           wiedervorlage_am=jetzt - datetime.timedelta(hours=1))
        self.assertEqual(self._holen(liste, self.agent1)['eintrag_id'], wv.id)
        self.assertEqual(self._holen(liste, self.agent2)['eintrag_id'], eintrag.id)
        self.env[EINTRAG]._cron_sperren_loesen()
        self.assertEqual((eintrag.zustand, wv.zustand), ('in_arbeit', 'in_arbeit'))

        with _jetzt_patch(jetzt + datetime.timedelta(minutes=11)):
            self.env[EINTRAG]._cron_sperren_loesen()
            self.assertEqual(eintrag.zustand, 'offen')
            self.assertFalse(eintrag.sperre_user_id)
            self.assertFalse(eintrag.sperre_bis)
            # Die Wiedervorlage geht zurück an ihren Agenten, nicht in den Topf
            self.assertEqual(wv.zustand, 'wiedervorlage')
            self.assertEqual(wv.zustaendig_id, self.agent1)
            self.assertEqual(eintrag.versuche, 0)
            self.assertEqual(self._holen(liste, self.agent1)['eintrag_id'], wv.id)

    def test_cron_ohne_lizenz(self):
        liste = self._liste()
        eintrag = self._eintrag(liste, self._lead(_nummer()))
        self._holen(liste)
        self._lizenz_fehlt()
        with _jetzt_patch(fields.Datetime.now() + datetime.timedelta(minutes=11)):
            self.env[EINTRAG]._cron_sperren_loesen()
        self.assertEqual(eintrag.zustand, 'offen')

    def test_fremde_wiedervorlage_nicht_holbar(self):
        liste = self._liste()
        wv = self._eintrag(liste, self._lead(_nummer()), zustand='wiedervorlage', zustaendig_id=self.agent2.id,
                           wiedervorlage_am=fields.Datetime.now() - datetime.timedelta(minutes=5))
        self.assertEqual(self._holen(liste, self.agent1), LEER_KEINE)
        self.assertEqual(self._holen(liste, self.agent2)['eintrag_id'], wv.id)

    def test_nur_agenten_der_liste(self):
        liste = self._liste(agenten=self.agent1)
        self._eintrag(liste, self._lead(_nummer()))
        with self.assertRaises(AccessError):
            self._holen(liste, self.agent2)
        # VoIP-Benutzer ohne Agentenrolle
        with self.assertRaises(AccessError):
            self._holen(liste, self.user_a)
        # Agent, aber Liste einer Firma, zu der er nicht gehört
        firma2 = self.env['res.company'].create({'name': 'Kampagne Holen Firma Drei'})
        fremd = self._liste(agenten=self.agent1, company_id=firma2.id)
        with self.assertRaises(AccessError):
            self._holen(fremd, self.agent1)
        for falsch in ('1', None, True, -1, 2 ** 31):
            with self.assertRaises(UserError):
                self.env[EINTRAG].with_user(self.agent1).wb_voip_kampagne_holen(falsch)
        # Nicht vorhandene Liste: keine Auskunft über das Bestehen
        with self.assertRaises(AccessError):
            self.env[EINTRAG].with_user(self.agent1).wb_voip_kampagne_holen(2 ** 31 - 1)
        self.assertEqual(self.env[EINTRAG].search_count(
            [('liste_id', '=', liste.id), ('zustand', '=', 'in_arbeit')]), 0)

    def test_holen_ohne_lizenz(self):
        liste = self._liste()
        eintrag = self._eintrag(liste, self._lead(_nummer()))
        self._lizenz_fehlt()
        with self.assertRaises(UserError):
            self._holen(liste)
        with self.assertRaises(UserError):
            eintrag.with_user(self.agent1).wb_voip_kampagne_freigeben()
        self.assertEqual(eintrag.zustand, 'offen')

    def test_freigeben_paket_zu_klein(self):
        liste = self._liste()
        eintrag = self._eintrag(liste, self._lead(_nummer()))
        self._holen(liste)
        self._pakete({'VKMP': 5}, anzahl=6)
        eintrag.with_user(self.agent1).wb_voip_kampagne_freigeben()
        self.assertEqual(eintrag.zustand, 'offen')

    def test_freigeben(self):
        liste = self._liste()
        eintrag = self._eintrag(liste, self._lead(_nummer()), versuche=1)
        anderer = self._eintrag(liste, self._lead(_nummer()))
        self.assertEqual(self._holen(liste)['eintrag_id'], anderer.id)
        # Nur der Inhaber der Sperre gibt frei
        with self.assertRaises(UserError):
            anderer.with_user(self.agent2).wb_voip_kampagne_freigeben()
        with self.assertRaises(UserError):
            eintrag.with_user(self.agent1).wb_voip_kampagne_freigeben()
        with self.assertRaises(UserError):
            anderer.with_user(self.agent1).wb_voip_kampagne_freigeben('x' * 201)
        with self.assertRaises(UserError):
            anderer.with_user(self.agent1).wb_voip_kampagne_freigeben(42)
        nachrichten = len(anderer.lead_id.message_ids)
        self.assertTrue(anderer.with_user(self.agent1).wb_voip_kampagne_freigeben('Spricht kein <b>Deutsch</b>'))
        self.assertEqual(anderer.zustand, 'offen')
        self.assertFalse(anderer.sperre_user_id)
        self.assertEqual(anderer.versuche, 0)  # Überspringen zählt nicht als Versuch
        notiz = anderer.lead_id.message_ids[0]
        self.assertEqual(len(anderer.lead_id.message_ids), nachrichten + 1)
        # Fester Text, der Freitext des Agenten kommt nie in den Chatter (K18)
        self.assertIn('Skipped in call list Holliste.', notiz.body)
        self.assertNotIn('Deutsch', notiz.body)
        self.assertEqual(notiz.author_id, self.agent1.partner_id)
        # Übersprungen: erst nach der Rückstellung wieder dran, solange kommt der nächste
        self.assertEqual(self._holen(liste)['eintrag_id'], eintrag.id)
        eintrag.with_user(self.agent1).wb_voip_kampagne_freigeben()
        self.assertEqual(self._holen(liste), LEER_KEINE)
        with _jetzt_patch(fields.Datetime.now() + datetime.timedelta(minutes=11)):
            self.assertEqual(self._holen(liste)['eintrag_id'], anderer.id)
        # Wiedervorlage freigegeben: bleibt beim Agenten
        wv = self._eintrag(liste, self._lead(_nummer()), zustand='wiedervorlage', zustaendig_id=self.agent2.id,
                           wiedervorlage_am=fields.Datetime.now() - datetime.timedelta(minutes=5))
        self.assertEqual(self._holen(liste, self.agent2)['eintrag_id'], wv.id)
        wv.with_user(self.agent2).wb_voip_kampagne_freigeben()
        self.assertEqual((wv.zustand, wv.zustaendig_id), ('wiedervorlage', self.agent2))


@tagged('post_install', '-at_install')
class TestHolenParallel(TransactionCase):
    """Two agents fetch at the same time, each in its own database transaction.

    The data lives in committed transactions (other cursors do not see the test transaction) and is
    removed again in the cleanup; the test database is shared. Deliberately not based on
    ``KampagneCase``: its users, created in the test transaction, lock rows (e.g. digests) that
    creating users in another transaction must update.
    """

    LOGINS = ('wb_voip_kampagne_par_x', 'wb_voip_kampagne_par_y')

    def setUp(self):
        super().setUp()
        # Lizenz gültig, auch in den anderen Transaktionen (Patch auf der Klasse)
        lizenz = patch.object(type(self.env['wb.license.client']), 'check_license',
                              return_value=SimpleNamespace(is_valid=True, max_users=0, user_message=''))
        lizenz.start()
        self.addCleanup(lizenz.stop)

    def _cursor(self):
        cr = self.registry.cursor()
        # Nie endlos auf Sperren der Testtransaktion warten
        cr.execute("SET LOCAL lock_timeout = '10s'")
        return cr

    def _aufraeumen(self):
        with self._cursor() as cr:
            env = api.Environment(cr, api.SUPERUSER_ID, {'active_test': False})
            benutzer = env['res.users'].search([('login', 'in', self.LOGINS)])
            env[LISTE].search([('name', '=like', 'Parallel %')]).unlink()
            leads = env['crm.lead'].search([('name', '=like', 'Parallel Lead %')])
            # Ohne Einwilligung gelöscht: kein Nachweis bleibt in der Datenbank zurück
            leads.write({'wb_voip_einwilligung': 'keine'})
            leads.unlink()
            partner = benutzer.partner_id
            benutzer.unlink()
            partner.unlink()
            cr.commit()

    def _daten_anlegen(self):
        self._aufraeumen()  # Reste eines abgebrochenen Laufs
        self.addCleanup(self._aufraeumen)
        with self._cursor() as cr:
            env = api.Environment(cr, api.SUPERUSER_ID, {'lang': 'en_US'})
            gruppen = (env.ref('base.group_user') | env.ref('wb_voip_kampagne.group_agent')).ids
            agent_x, agent_y = env['res.users'].with_context(no_reset_password=True).create([
                {'name': f'Parallel {login[-1]}', 'login': login, 'group_ids': [(6, 0, gruppen)]}
                for login in self.LOGINS])
            Liste = env[LISTE]

            def liste(name, agenten):
                return Liste.create({'name': f'Parallel {name}', 'filter_domain': False,
                                     'agent_ids': [(6, 0, agenten.ids)], 'anrufzeit_von': 0.0,
                                     'anrufzeit_bis': 24.0, 'anrufzeit_sa': True, 'anrufzeit_so': True})

            def leads(anzahl, nummer=None):
                return env['crm.lead'].create([
                    {'name': f'Parallel Lead {i}', 'type': 'opportunity', 'phone': nummer or _nummer(),
                     'wb_voip_einwilligung': 'ausdruecklich'} for i in range(anzahl)])

            beide = agent_x | agent_y
            zwei, eins = liste('Zwei', beide), liste('Eins', beide)
            ueber_a, ueber_b = liste('Ueber A', agent_x), liste('Ueber B', agent_y)
            zwei._eintraege_einfuegen(leads(2).ids, 'manuell')
            eins._eintraege_einfuegen(leads(1).ids, 'manuell')
            gemeinsam = _nummer()
            ueber_a._eintraege_einfuegen(leads(1, gemeinsam).ids, 'manuell')
            ueber_b._eintraege_einfuegen(leads(1, gemeinsam).ids, 'manuell')
            cr.commit()
            return {'x': agent_x.id, 'y': agent_y.id, 'zwei': zwei.id, 'eins': eins.id,
                    'ueber_a': ueber_a.id, 'ueber_b': ueber_b.id}

    def _gleichzeitig(self, daten, liste_x, liste_y):
        """Fetch as agent x and, while x's transaction is still open, as agent y; roll both back."""
        with self._cursor() as cr_x, self._cursor() as cr_y:
            try:
                env_x = api.Environment(cr_x, daten['x'], {})
                env_y = api.Environment(cr_y, daten['y'], {})
                karte_x = env_x[EINTRAG].wb_voip_kampagne_holen(daten[liste_x])
                karte_y = env_y[EINTRAG].wb_voip_kampagne_holen(daten[liste_y])
                return karte_x, karte_y
            finally:
                cr_x.rollback()
                cr_y.rollback()

    def test_holen_parallel_zwei_cursor(self):
        daten = self._daten_anlegen()

        # Zwei Kandidaten: beide Agenten bekommen verschiedene Einträge
        karte_x, karte_y = self._gleichzeitig(daten, 'zwei', 'zwei')
        self.assertTrue(karte_x.get('eintrag_id'))
        self.assertTrue(karte_y.get('eintrag_id'))
        self.assertNotEqual(karte_x['eintrag_id'], karte_y['eintrag_id'])

        # Ein Kandidat: der zweite geht leer aus, statt denselben zu bekommen
        karte_x, karte_y = self._gleichzeitig(daten, 'eins', 'eins')
        self.assertTrue(karte_x.get('eintrag_id'))
        self.assertEqual(karte_y, LEER_KEINE)

        # Dieselbe Nummer in zwei Listen: nie gleichzeitig bei zwei Agenten
        karte_x, karte_y = self._gleichzeitig(daten, 'ueber_a', 'ueber_b')
        self.assertTrue(karte_x.get('eintrag_id'))
        self.assertEqual(karte_y, LEER_KEINE)
