import datetime
import itertools

from odoo import fields
from odoo.exceptions import UserError

from .common import KampagneCase
from ..models.ergebnis import BUCHUNG
from .test_holen import EINTRAG, LEER_KEINE, HolenMixin, _jetzt_patch

STUNDE = datetime.timedelta(hours=1)
NICHT_MEHR = "Lead no longer available."

# Eigener Nummernkreis, damit Einträge aus test_holen nie stören
_nummern = itertools.count(1)


def _nummer():
    return f'+49 170 66{next(_nummern):05d}'


class ErgebnisCase(HolenMixin, KampagneCase):
    """Helpers for booking results: a fetched entry, its call log and the booking call."""

    def setUp(self):
        super().setUp()
        self.env.company.partner_id.tz = 'Europe/Berlin'
        self.Nummer = self.env['wb.voip.kampagne.nummer']

    def _geholt(self, liste, user=None, **lead_werte):
        """Create a lead with entry on ``liste`` and fetch it for ``user``; return the entry."""
        lead_werte.setdefault('user_id', False)
        lead = self._lead(_nummer(), **lead_werte)
        eintrag = self._eintrag(liste, lead)
        karte = self._holen(liste, user or self.agent1)
        self.assertEqual(karte['eintrag_id'], eintrag.id)
        return eintrag

    def _protokoll(self, eintrag, user=None, ergebnis='nicht_erreicht', **werte):
        """Create the call log the core writes when the call of ``eintrag`` ends."""
        anruf = self.env['wb.voip.anruf'].sudo().create({
            'user_id': (user or self.agent1).id, 'richtung': 'ausgehend', 'nummer': eintrag.nummer_e164,
            'nummer_e164': eintrag.nummer_e164, 'zustand': 'beendet',
            'res_model': 'crm.lead', 'res_id': eintrag.lead_id.id,
            'ende': fields.Datetime.now()})
        vals = {'anruf_id': anruf.id, 'user_id': anruf.user_id.id, 'res_model': 'crm.lead',
                'res_id': eintrag.lead_id.id, 'richtung': 'ausgehend', 'ergebnis': ergebnis,
                'datum': fields.Datetime.now()}
        vals.update(werte)
        return self.env['wb.voip.protokoll'].sudo().create(vals)

    def _abschluss(self, liste, code):
        abschluss = liste.abschluss_ids.filtered(lambda a: a.code == code)
        self.assertEqual(len(abschluss), 1, code)
        return abschluss

    def _buchen(self, eintrag, code, protokoll=False, notiz='', wiedervorlage_am=False, lauf=False, user=None):
        abschluss = self._abschluss(eintrag.liste_id, code)
        return eintrag.with_user(user or self.agent1).wb_voip_kampagne_ergebnis(
            abschluss.id, protokoll.id if protokoll else False, notiz, wiedervorlage_am,
            lauf.id if lauf else False)

    def _nicht_vor(self, eintrag):
        sperre = self.Nummer.sudo().search([
            ('nummer_e164', '=', eintrag.nummer_e164), ('company_id', '=', eintrag.company_id.id)])
        return sperre.nicht_vor


class TestErgebnis(ErgebnisCase):

    # ------------------------------------------------------------------ Tabelle der Spec

    def test_nicht_erreicht_zurueck_mit_frist(self):
        liste = self._liste(sperrfrist_h=72.0)
        eintrag = self._geholt(liste)
        protokoll = self._protokoll(eintrag, ergebnis='erreicht')
        antwort = self._buchen(eintrag, 'nicht_erreicht', protokoll, notiz='Klingelt <b>durch</b>')
        self.assertEqual(antwort, {'ok': True, 'naechster_in_s': None})
        self.assertEqual(eintrag.zustand, 'offen')
        self.assertEqual(eintrag.versuche, 1)
        self.assertEqual(eintrag.letztes_ergebnis, 'nicht_erreicht')
        self.assertEqual(eintrag.letzter_abschluss_id, self._abschluss(liste, 'nicht_erreicht'))
        self.assertTrue(eintrag.letzter_versuch)
        self.assertFalse(eintrag.sperre_user_id)
        self.assertFalse(eintrag.sperre_bis)
        self.assertAlmostEqual(self._nicht_vor(eintrag), fields.Datetime.now() + 72 * STUNDE,
                               delta=datetime.timedelta(minutes=2))
        # Protokoll: Grundergebnis des Codes und Notiz (escapet)
        self.assertEqual(protokoll.ergebnis, 'nicht_erreicht')
        self.assertIn('Klingelt &lt;b&gt;durch&lt;/b&gt;', str(protokoll.beschreibung))
        # Vor Ablauf der Frist nicht holbar, danach wieder
        self.assertEqual(self._holen(liste), LEER_KEINE)
        with _jetzt_patch(fields.Datetime.now() + 73 * STUNDE):
            self.assertEqual(self._holen(liste)['eintrag_id'], eintrag.id)

    def test_besetzt_kurze_frist(self):
        liste = self._liste(modus='power', nachbearbeitung_s=20)
        eintrag = self._geholt(liste)
        antwort = self._buchen(eintrag, 'besetzt', self._protokoll(eintrag, ergebnis='besetzt'))
        self.assertEqual(antwort, {'ok': True, 'naechster_in_s': 20})
        self.assertEqual(eintrag.zustand, 'offen')
        self.assertAlmostEqual(self._nicht_vor(eintrag), fields.Datetime.now() + datetime.timedelta(minutes=30),
                               delta=datetime.timedelta(minutes=2))

    def test_mailbox_frist(self):
        liste = self._liste(sperrfrist_h=72.0)
        self.env['wb.voip.kampagne.sperrfrist_ergebnis'].create(
            {'liste_id': liste.id, 'ergebnis': 'mailbox', 'stunden': 24.0})
        eintrag = self._geholt(liste)
        self._buchen(eintrag, 'mailbox')  # ohne Protokoll (z. B. Wählen gescheitert)
        self.assertEqual(eintrag.zustand, 'offen')
        self.assertAlmostEqual(self._nicht_vor(eintrag), fields.Datetime.now() + 24 * STUNDE,
                               delta=datetime.timedelta(minutes=2))

    def test_wiedervorlage_bleibt_beim_agenten(self):
        liste = self._liste()
        eintrag = self._geholt(liste)
        lead = eintrag.lead_id
        jetzt = fields.Datetime.now()
        # Termin Pflicht, in der Zukunft, höchstens ein Jahr; ungültige Werte schreiben nichts
        for falsch in (False, '', 'morgen', 42, fields.Datetime.to_string(jetzt - STUNDE),
                       fields.Datetime.to_string(jetzt + datetime.timedelta(days=367))):
            with self.assertRaises(UserError, msg=repr(falsch)):
                self._buchen(eintrag, 'wiedervorlage', wiedervorlage_am=falsch)
        self.assertEqual((eintrag.zustand, eintrag.versuche), ('in_arbeit', 0))

        termin = jetzt + datetime.timedelta(days=2)
        self._buchen(eintrag, 'wiedervorlage', notiz='Ab 15 Uhr',
                     wiedervorlage_am=termin.replace(microsecond=0).isoformat())
        self.assertEqual(eintrag.zustand, 'wiedervorlage')
        self.assertEqual(eintrag.zustaendig_id, self.agent1)
        self.assertEqual(eintrag.wiedervorlage_am, termin.replace(microsecond=0))
        self.assertEqual(eintrag.versuche, 1)
        self.assertFalse(lead.user_id)  # Zuständigkeit am Eintrag, nicht am Vorgang
        aktivitaet = lead.activity_ids.filtered(lambda a: a.user_id == self.agent1)
        self.assertEqual(len(aktivitaet), 1)
        # Freitext nie in Aktivität oder Chatter (K18), ohne Protokoll am Eintrag
        self.assertNotIn('Ab 15 Uhr', str(aktivitaet.note))
        self.assertNotIn('Ab 15 Uhr', ' '.join(str(m.body) for m in lead.message_ids))
        self.assertEqual(eintrag.letzte_notiz, 'Ab 15 Uhr')
        # Weder der Kollege noch der Agent selbst holt den Eintrag vor dem Termin
        self.assertEqual(self._holen(liste, self.agent2), LEER_KEINE)
        self.assertEqual(self._holen(liste, self.agent1), LEER_KEINE)
        with _jetzt_patch(termin + STUNDE):
            self.assertEqual(self._holen(liste, self.agent2), LEER_KEINE)
            self.assertEqual(self._holen(liste, self.agent1)['eintrag_id'], eintrag.id)

    def test_wiedervorlage_ueberfaellig_zurueck_in_topf(self):
        liste = self._liste()
        eintrag = self._eintrag(liste, self._lead(_nummer()))
        # Freitag, 04.12.2026, 10:00 Uhr in Berlin (09:00 UTC)
        termin = datetime.datetime(2026, 12, 4, 9, 0)
        eintrag.write({'zustand': 'wiedervorlage', 'zustaendig_id': self.agent1.id,
                       'wiedervorlage_am': termin, 'versuche': 1})
        Eintrag = self.env[EINTRAG]
        # Montag, 07.12., 23:59 in Berlin: noch beim Agenten
        with _jetzt_patch(datetime.datetime(2026, 12, 7, 22, 59)):
            Eintrag._cron_wiedervorlagen_zurueck()
        self.assertEqual((eintrag.zustand, eintrag.zustaendig_id), ('wiedervorlage', self.agent1))
        nachrichten = len(eintrag.lead_id.message_ids)
        # Dienstag, 08.12., 00:01 in Berlin: zurück in den Topf
        with _jetzt_patch(datetime.datetime(2026, 12, 7, 23, 1)):
            Eintrag._cron_wiedervorlagen_zurueck()
        self.assertEqual(eintrag.zustand, 'offen')
        self.assertFalse(eintrag.zustaendig_id)
        self.assertFalse(eintrag.wiedervorlage_am)
        self.assertEqual(eintrag.versuche, 1)
        self.assertEqual(len(eintrag.lead_id.message_ids), nachrichten + 1)

    def test_holen_gibt_ueberfaellige_wiedervorlage_zurueck(self):
        liste = self._liste()
        eintrag = self._eintrag(liste, self._lead(_nummer()))
        eintrag.write({'zustand': 'wiedervorlage', 'zustaendig_id': self.agent2.id,
                       'wiedervorlage_am': fields.Datetime.now() - datetime.timedelta(days=6)})
        # Beim Holen ohne Cron: die überfällige Wiedervorlage des Kollegen kommt in den Topf
        self.assertEqual(self._holen(liste, self.agent1)['eintrag_id'], eintrag.id)

    def test_weiter_ordnet_zu(self):
        stufe = self.env['crm.stage'].create({'name': 'Kampagne Termin', 'sequence': 50})
        liste = self._liste()
        self._abschluss(liste, 'termin').stage_id = stufe
        eintrag = self._geholt(liste)
        lead = eintrag.lead_id
        self._buchen(eintrag, 'termin', self._protokoll(eintrag, ergebnis='erreicht'), notiz='Termin Di')
        self.assertEqual(eintrag.zustand, 'zugeordnet')
        self.assertEqual(lead.stage_id, stufe)
        # Zuordnungsart der Liste „Agent selbst“ (Standard): der Agent wird Verkäufer
        self.assertEqual(lead.user_id, self.agent1)
        self.assertEqual(lead.wb_voip_erstkontakt_id, self.agent1)
        self.assertFalse(eintrag.sperre_user_id)
        self.assertEqual(self._holen(liste), LEER_KEINE)

    def test_weiter_ohne_phase_bleibt_phase(self):
        liste = self._liste()  # „Interesse“ hat keine Phase (K14)
        eintrag = self._geholt(liste)
        phase = eintrag.lead_id.stage_id
        self.assertFalse(self._abschluss(liste, 'interesse').stage_id)
        self._buchen(eintrag, 'interesse')
        self.assertEqual(eintrag.zustand, 'zugeordnet')
        self.assertEqual(eintrag.lead_id.stage_id, phase)

    def test_erstkontakt_bleibt(self):
        liste = self._liste()
        eintrag = self._geholt(liste)
        eintrag.lead_id.sudo().wb_voip_erstkontakt_id = self.agent2
        self._buchen(eintrag, 'interesse')
        self.assertEqual(eintrag.lead_id.wb_voip_erstkontakt_id, self.agent2)

    def test_kein_interesse_verloren(self):
        grund = self.env['crm.lost.reason'].create({'name': 'Kampagne kein Bedarf'})
        liste = self._liste()
        self._abschluss(liste, 'kein_interesse').lost_reason_id = grund
        eintrag = self._geholt(liste)
        lead = eintrag.lead_id
        self._buchen(eintrag, 'kein_interesse')
        self.assertEqual(eintrag.zustand, 'entfernt')
        self.assertFalse(lead.active)
        self.assertEqual(lead.lost_reason_id, grund)
        self.assertEqual(lead.won_status, 'lost')

    def test_verloren_ohne_grund(self):
        liste = self._liste()  # Standard „Kein Interesse“ ohne Grund (K14)
        eintrag = self._geholt(liste)
        self._buchen(eintrag, 'kein_interesse')
        self.assertEqual(eintrag.zustand, 'entfernt')
        self.assertFalse(eintrag.lead_id.active)
        self.assertFalse(eintrag.lead_id.lost_reason_id)

    def test_nicht_mehr_anrufen_sperrt(self):
        liste = self._liste()
        eintrag = self._geholt(liste)
        Sperrliste = self.env['wb.voip.kampagne.sperrliste']
        self._buchen(eintrag, 'nicht_mehr_anrufen')
        self.assertEqual(eintrag.zustand, 'entfernt')
        self.assertTrue(Sperrliste._ist_gesperrt(eintrag.nummer_e164, company=liste.company_id))
        # Nummer inzwischen schon gesperrt (z. B. von Hand): kein Fehler, kein zweiter Sperreintrag
        eintrag2 = self._geholt(self._liste(name='Zweite'))
        Sperrliste.create({'nummer_e164': eintrag2.nummer_e164, 'company_id': liste.company_id.id})
        self._buchen(eintrag2, 'nicht_mehr_anrufen')
        self.assertEqual(Sperrliste.search_count([('nummer_e164', '=', eintrag2.nummer_e164)]), 1)
        self.assertEqual(eintrag2.zustand, 'entfernt')

    def test_falsche_nummer_entfernt(self):
        liste = self._liste()
        eintrag = self._geholt(liste)
        lead = eintrag.lead_id
        nachrichten = len(lead.message_ids)
        self._buchen(eintrag, 'falsche_nummer', notiz='Anschluss gehört <i>Herrn X</i>')
        self.assertEqual(eintrag.zustand, 'entfernt')
        self.assertTrue(lead.active)
        self.assertGreater(len(lead.message_ids), nachrichten)
        texte = ' '.join(str(m.body) for m in lead.message_ids)
        self.assertIn('Wrong number', texte)
        self.assertNotIn('Herrn X', texte)
        # Entfernt: niemand bearbeitet den Eintrag mehr, die Notiz wird nicht aufbewahrt
        self.assertFalse(eintrag.letzte_notiz)

    # ------------------------------------------------------------------ Weitere Regeln

    def test_versuche_max_erschoepft(self):
        stufe = self.env['crm.stage'].create({'name': 'Kampagne erschöpft', 'sequence': 90})
        stichwort = self.env['crm.tag'].create({'name': 'Kampagne nicht erreicht'})
        liste = self._liste(versuche_max=2, erschoepft_stage_id=stufe.id,
                            erschoepft_tag_ids=[(6, 0, stichwort.ids)])
        eintrag = self._geholt(liste)
        self._buchen(eintrag, 'nicht_erreicht')
        self.assertEqual((eintrag.zustand, eintrag.versuche), ('offen', 1))
        self.assertNotEqual(eintrag.lead_id.stage_id, stufe)
        with _jetzt_patch(fields.Datetime.now() + 80 * STUNDE):
            self.assertEqual(self._holen(liste)['eintrag_id'], eintrag.id)
            self._buchen(eintrag, 'nicht_erreicht')
        self.assertEqual((eintrag.zustand, eintrag.versuche), ('erschoepft', 2))
        self.assertEqual(eintrag.lead_id.stage_id, stufe)
        self.assertIn(stichwort, eintrag.lead_id.tag_ids)
        self.assertTrue(eintrag.lead_id.active)

    def test_pflichtfragen_blockieren_termin(self):
        env = self.env(user=self.editor)
        skript = env['wb.voip.skript'].create({'name': 'Kampagne Skript'})
        fassung = skript.entwurf_id
        Schritt = env['wb.voip.skript.schritt']
        ende = Schritt.create({'fassung_id': fassung.id, 'name': 'Ende', 'ist_ende': True})
        start = Schritt.create({'fassung_id': fassung.id, 'name': 'Start', 'standard_nachfolger_id': ende.id})
        env['wb.voip.skript.frage'].create(
            {'schritt_id': start.id, 'key': 'budget', 'text': 'Budget', 'typ': 'zahl', 'pflicht': True})
        fassung.start_schritt_id = start
        fassung.action_veroeffentlichen()
        liste = self._liste(skript_id=skript.id)
        eintrag = self._geholt(liste)
        protokoll = self._protokoll(eintrag, ergebnis='erreicht')
        Lauf = self.env['wb.voip.skript.lauf'].with_user(self.agent1)
        zustand = Lauf.wb_voip_skript_starten(fassung.id, False, eintrag.lead_id.id, False)
        lauf = Lauf.browse(zustand['lauf_id'])

        # Ohne Lauf und mit offener Pflichtfrage: abgelehnt, nichts geschrieben
        for ohne in (False, lauf):
            with self.assertRaises(UserError):
                self._buchen(eintrag, 'termin', protokoll, notiz='x', lauf=ohne)
        self.assertEqual((eintrag.zustand, eintrag.versuche, eintrag.sperre_user_id),
                         ('in_arbeit', 0, self.agent1))
        self.assertEqual(protokoll.ergebnis, 'erreicht')
        self.assertFalse(protokoll.beschreibung)
        # Lauf eines anderen Agenten: abgelehnt (kein IDOR)
        fremd = self.env['wb.voip.skript.lauf'].sudo().create({
            'fassung_id': fassung.id, 'user_id': self.agent2.id, 'lead_id': eintrag.lead_id.id,
            'pfad': [start.id, ende.id], 'aktueller_schritt_id': ende.id})
        with self.assertRaises(UserError):
            self._buchen(eintrag, 'termin', protokoll, lauf=fremd)
        # Codes ohne Pflichtfragen gehen auch mit offenem Lauf
        self.assertFalse(self._abschluss(liste, 'wiedervorlage').braucht_pflichtfragen)

        lauf.wb_voip_skript_weiter({'budget': 5000}, False)
        self.assertEqual(lauf._pflicht_offen(), [])
        self._buchen(eintrag, 'termin', protokoll, lauf=lauf)
        self.assertEqual(eintrag.zustand, 'zugeordnet')

    def test_ergebnis_auf_archivierten_lead(self):
        liste = self._liste()
        eintrag = self._geholt(liste)
        eintrag.lead_id.active = False
        with self.assertRaisesRegex(UserError, NICHT_MEHR):
            self._buchen(eintrag, 'nicht_erreicht')
        self.assertEqual(eintrag.versuche, 0)
        # Gelöschter Vorgang: Eintrag ist mit ihm gegangen
        eintrag2 = self._geholt(liste)
        abschluss = self._abschluss(liste, 'nicht_erreicht')
        eintrag2.lead_id.unlink()
        with self.assertRaisesRegex(UserError, NICHT_MEHR):
            eintrag2.with_user(self.agent1).wb_voip_kampagne_ergebnis(abschluss.id, False, '', False, False)

    def test_ergebnis_auf_gewonnenen_lead(self):
        liste = self._liste()
        eintrag = self._geholt(liste)
        eintrag.lead_id.action_set_won()
        with self.assertRaisesRegex(UserError, NICHT_MEHR):
            self._buchen(eintrag, 'kein_interesse')
        self.assertEqual(eintrag.lead_id.won_status, 'won')
        self.assertEqual(eintrag.versuche, 0)

    def test_letzte_notiz_nur_verwalter_und_karte(self):
        self.assertEqual(self.env[EINTRAG]._fields['letzte_notiz'].groups, 'wb_voip_kampagne.group_manager')
        liste = self._liste()
        eintrag = self._geholt(liste)
        self._buchen(eintrag, 'nicht_erreicht', notiz='Nur Bandansage')
        self.assertEqual(eintrag.with_user(self.manager).letzte_notiz, 'Nur Bandansage')
        self.assertNotIn('Nur Bandansage', ' '.join(str(m.body) for m in eintrag.lead_id.message_ids))
        # Mit Protokoll bleibt der Freitext im Protokoll
        with _jetzt_patch(fields.Datetime.now() + 80 * STUNDE):
            karte = self._holen(liste)
            self.assertEqual(karte['letzte_notiz'], 'Nur Bandansage')
            protokoll = self._protokoll(eintrag)
            self._buchen(eintrag, 'nicht_erreicht', protokoll, notiz='Wieder Band')
        self.assertIn('Wieder Band', str(protokoll.beschreibung))
        # Spätere Buchung mit Protokoll: die alte Notiz hat sich erledigt
        self.assertFalse(eintrag.letzte_notiz)

    def test_ergebnis_fremde_sperre_abgelehnt(self):
        liste = self._liste()
        eintrag = self._geholt(liste, self.agent1)
        with self.assertRaisesRegex(UserError, NICHT_MEHR):
            self._buchen(eintrag, 'nicht_erreicht', user=self.agent2)
        self.assertEqual((eintrag.zustand, eintrag.sperre_user_id, eintrag.versuche),
                         ('in_arbeit', self.agent1, 0))
        # Gebucht ist gebucht: ein zweites Mal geht nicht (Doppelklick, zweiter Tab)
        self._buchen(eintrag, 'nicht_erreicht')
        with self.assertRaisesRegex(UserError, NICHT_MEHR):
            self._buchen(eintrag, 'nicht_erreicht')
        self.assertEqual(eintrag.versuche, 1)

    def test_eingaben_geprueft(self):
        liste = self._liste()
        andere = self._liste(name='Andere')
        eintrag = self._geholt(liste)
        abschluss = self._abschluss(liste, 'nicht_erreicht')
        fremder_abschluss = self._abschluss(andere, 'nicht_erreicht')
        Eintrag = eintrag.with_user(self.agent1)
        falsch = [
            (fremder_abschluss.id, False, '', False, False),   # Code einer anderen Liste
            ('1', False, '', False, False),
            (True, False, '', False, False),
            (abschluss.id, 'x', '', False, False),
            (abschluss.id, False, 42, False, False),
            (abschluss.id, False, 'x' * 2001, False, False),
            (abschluss.id, False, '', False, 'x'),
            (abschluss.id, 2 ** 31 - 1, '', False, False),     # Protokoll gibt es nicht
            (abschluss.id, False, '', False, 2 ** 31 - 1),     # Lauf gibt es nicht
        ]
        for args in falsch:
            with self.assertRaises(UserError, msg=repr(args)):
                Eintrag.wb_voip_kampagne_ergebnis(*args)
        # Protokoll eines Kollegen bzw. eines anderen Vorgangs
        fremd = self._protokoll(eintrag, user=self.agent2)
        with self.assertRaises(UserError):
            self._buchen(eintrag, 'nicht_erreicht', fremd)
        anderer_lead = self._lead(_nummer(), user_id=False)
        falscher = self._protokoll(eintrag, res_id=anderer_lead.id)
        falscher.anruf_id.sudo().write({'res_id': anderer_lead.id, 'nummer_e164': anderer_lead.wb_voip_nummer_e164})
        with self.assertRaises(UserError):
            self._buchen(eintrag, 'nicht_erreicht', falscher)
        self.assertEqual((eintrag.zustand, eintrag.versuche), ('in_arbeit', 0))
        self.assertEqual(fremd.ergebnis, 'nicht_erreicht')
        # Notiz mit genau 2000 Zeichen geht
        self._buchen(eintrag, 'nicht_erreicht', notiz='y' * 2000)

    def test_ergebnis_ohne_lizenz(self):
        liste = self._liste()
        eintrag = self._geholt(liste)
        self._lizenz_fehlt()
        with self.assertRaises(UserError):
            self._buchen(eintrag, 'nicht_erreicht')
        with self.assertRaises(UserError):
            eintrag.with_user(self.agent1).wb_voip_kampagne_halten()
        self.assertEqual(eintrag.zustand, 'in_arbeit')

    def test_paket_zu_klein_begonnenes_beenden(self):
        # Paket zu klein (VKMP oder VOIP): gehaltener Lead darf zu Ende gebucht werden
        for grenzen in ({'VKMP': 5}, {'VOIP': 5}):
            with self.subTest(grenzen=grenzen):
                liste = self._liste()
                eintrag = self._geholt(liste)
                anderer = self._eintrag(liste, self._lead(_nummer()))
                self._pakete(grenzen, anzahl=6)
                eintrag.with_user(self.agent1).wb_voip_kampagne_halten()
                self.assertEqual(self._buchen(eintrag, 'nicht_erreicht')['ok'], True)
                self.assertEqual(eintrag.zustand, 'offen')
                # Neues bleibt gesperrt: kein nächster Lead
                with self.assertRaisesRegex(UserError, 'too small'):
                    self._holen(liste)
                self.assertEqual(anderer.zustand, 'offen')
                self._pakete({}, anzahl=6)

    # ------------------------------------------------------------------ Halten (K13)

    def test_halten_verlaengert(self):
        liste = self._liste()
        eintrag = self._geholt(liste)
        spaeter = fields.Datetime.now() + datetime.timedelta(minutes=8)
        with _jetzt_patch(spaeter):
            antwort = eintrag.with_user(self.agent1).wb_voip_kampagne_halten()
        self.assertTrue(antwort['anrufbar'])
        self.assertEqual(fields.Datetime.to_datetime(antwort['bis']), spaeter + datetime.timedelta(minutes=10))
        self.assertEqual(eintrag.sperre_bis, spaeter + datetime.timedelta(minutes=10))
        # Nach den ursprünglichen 10 min gibt der Cron den Eintrag nicht frei
        with _jetzt_patch(spaeter + datetime.timedelta(minutes=5)):
            self.env[EINTRAG]._cron_sperren_loesen()
        self.assertEqual((eintrag.zustand, eintrag.sperre_user_id), ('in_arbeit', self.agent1))

    def test_halten_nur_sperrinhaber(self):
        liste = self._liste()
        eintrag = self._geholt(liste)
        bis = eintrag.sperre_bis
        with self.assertRaisesRegex(UserError, NICHT_MEHR):
            eintrag.with_user(self.agent2).wb_voip_kampagne_halten()
        self.assertEqual((eintrag.sperre_user_id, eintrag.sperre_bis), (self.agent1, bis))

    def test_halten_nicht_mehr_anrufbar(self):
        liste = self._liste()
        eintrag = self._geholt(liste)
        self.env['wb.voip.kampagne.sperrliste'].create({'nummer_e164': eintrag.nummer_e164})
        # Langes Gespräch: die Sperre bleibt beim Agenten, nur „anrufbar“ meldet den Stand (K15)
        spaeter = fields.Datetime.now() + datetime.timedelta(minutes=9)
        with _jetzt_patch(spaeter):
            antwort = eintrag.with_user(self.agent1).wb_voip_kampagne_halten()
        self.assertFalse(antwort['anrufbar'])
        self.assertEqual(eintrag.sperre_bis, spaeter + datetime.timedelta(minutes=10))
        self._buchen(eintrag, 'nicht_erreicht')
        self.assertEqual((eintrag.zustand, eintrag.versuche), ('offen', 1))

    def test_halten_bei_neuer_sperrfrist(self):
        liste = self._liste()
        eintrag = self._geholt(liste)
        # Ein Kollege erreicht dieselbe Person außerhalb der Liste: Sperrfrist der Nummer
        self.Nummer._sperre_setzen(eintrag.nummer_e164, fields.Datetime.now() + 72 * STUNDE,
                                   company=liste.company_id)
        spaeter = fields.Datetime.now() + datetime.timedelta(minutes=12)
        with _jetzt_patch(spaeter):
            antwort = eintrag.with_user(self.agent1).wb_voip_kampagne_halten()
            self.env[EINTRAG]._cron_sperren_loesen()
        self.assertFalse(antwort['anrufbar'])
        self.assertEqual((eintrag.zustand, eintrag.sperre_user_id), ('in_arbeit', self.agent1))
        self._buchen(eintrag, 'interesse', self._protokoll(eintrag, ergebnis='erreicht'))
        self.assertEqual(eintrag.zustand, 'zugeordnet')

    # ------------------------------------------------------------------ Anrufe außerhalb der Liste

    def test_erreicht_ausserhalb_setzt_sperre(self):
        kurz = self._liste(name='Kurz', sperrfrist_h=24.0)
        lang = self._liste(name='Lang', sperrfrist_h=72.0)
        lead = self._lead(_nummer(), user_id=False)
        eintrag = self._eintrag(kurz, lead)
        self._eintrag(lang, lead)
        datum = fields.Datetime.now() - STUNDE
        Protokoll = self.env['wb.voip.protokoll']
        # Von Hand erfasster, erreichter Anruf eines Verkäufers am Vorgang: längste Frist gewinnt
        Protokoll.sudo().create({'user_id': self.vk1.id, 'res_model': 'crm.lead', 'res_id': lead.id,
                                 'ergebnis': 'erreicht', 'datum': datum})
        self.assertEqual(self._nicht_vor(eintrag), datum + 72 * STUNDE)
        self.assertEqual(eintrag.versuche, 0)  # zählt nicht als Versuch der Liste

    def test_erreicht_ausserhalb_beim_aendern(self):
        liste = self._liste(sperrfrist_h=48.0)
        lead = self._lead(_nummer(), user_id=False)
        eintrag = self._eintrag(liste, lead)
        datum = fields.Datetime.now()
        protokoll = self.env['wb.voip.protokoll'].sudo().create({
            'user_id': self.vk1.id, 'res_model': 'crm.lead', 'res_id': lead.id,
            'ergebnis': 'mailbox', 'datum': datum})
        self.assertFalse(self._nicht_vor(eintrag))
        protokoll.write({'ergebnis': 'erreicht'})
        self.assertEqual(self._nicht_vor(eintrag), datum + 48 * STUNDE)

    def test_buchungskontext_nur_vom_server(self):
        liste = self._liste(sperrfrist_h=48.0)
        lead = self._lead(_nummer(), user_id=False)
        eintrag = self._eintrag(liste, lead)
        werte = {'res_model': 'crm.lead', 'res_id': lead.id, 'ergebnis': 'erreicht', 'user_id': self.vk1.id}
        Protokoll = self.env['wb.voip.protokoll'].sudo()
        # Server mit dem Python-Wert der Buchung: keine Sperre (die Buchung setzt sie selbst)
        Protokoll.with_context(wb_voip_kampagne_buchung=BUCHUNG).create(werte)
        self.assertFalse(self._nicht_vor(eintrag))
        # Jeder JSON-Wert (auch in einem sudo-Pfad) wirkt nicht
        Protokoll.with_context(wb_voip_kampagne_buchung=True).create(werte)
        self.assertTrue(self._nicht_vor(eintrag))

    def test_buchungskontext_ueber_anruf_ende(self):
        liste = self._liste(sperrfrist_h=48.0)
        lead = self._lead(_nummer(), user_id=False)
        eintrag = self._eintrag(liste, lead)
        jetzt = fields.Datetime.now()
        anruf = self.env['wb.voip.anruf'].sudo().create({
            'user_id': self.agent2.id, 'richtung': 'ausgehend', 'nummer': lead.phone,
            'nummer_e164': lead.wb_voip_nummer_e164, 'zustand': 'laeuft', 'beginn': jetzt - STUNDE,
            'annahme': jetzt - datetime.timedelta(minutes=50), 'res_model': 'crm.lead', 'res_id': lead.id})
        # Der Client schickt den Buchungsschlüssel mit; der Kern legt das Protokoll per sudo an
        anruf.with_user(self.agent2).with_context(wb_voip_kampagne_buchung=True).wb_voip_beendet(False, False)
        self.assertEqual(anruf.protokoll_id.ergebnis, 'erreicht')
        self.assertEqual(self._nicht_vor(eintrag), jetzt - STUNDE + 48 * STUNDE)

    def test_nicht_erreicht_ausserhalb_zaehlt_nicht(self):
        liste = self._liste()
        lead = self._lead(_nummer(), user_id=False)
        eintrag = self._eintrag(liste, lead)
        for ergebnis in ('nicht_erreicht', 'besetzt', 'mailbox', 'falsche_nummer'):
            self.env['wb.voip.protokoll'].sudo().create({
                'user_id': self.vk1.id, 'res_model': 'crm.lead', 'res_id': lead.id, 'ergebnis': ergebnis})
        self.assertFalse(self._nicht_vor(eintrag))
        self.assertEqual((eintrag.zustand, eintrag.versuche), ('offen', 0))
        self.assertEqual(self._holen(liste)['eintrag_id'], eintrag.id)

    def test_listenanruf_sperrt_andere_listen(self):
        liste = self._liste(sperrfrist_h=72.0)
        eintrag = self._geholt(liste)
        # Dieselbe Nummer steht in einer zweiten Liste der Firma offen
        zweite = self._liste(name='Zweite', sperrfrist_h=72.0)
        eintrag_b = self._eintrag(zweite, eintrag.lead_id)
        # Der Kern legt beim Auflegen das Protokoll „erreicht“ an: die zweite Liste wartet ihre Frist ab
        protokoll = self._protokoll(eintrag, ergebnis='erreicht')
        self.assertAlmostEqual(self._nicht_vor(eintrag), protokoll.datum + 72 * STUNDE,
                               delta=datetime.timedelta(minutes=2))
        termin = fields.Datetime.now() + datetime.timedelta(days=1)
        self._buchen(eintrag, 'wiedervorlage', protokoll, wiedervorlage_am=fields.Datetime.to_string(termin))
        with _jetzt_patch(termin + STUNDE):
            # Die eigene Wiedervorlage kommt trotz Sperrfrist (K16), die zweite Liste nicht
            self.assertEqual(self._holen(zweite, self.agent2), LEER_KEINE)
            self.assertEqual(self._holen(liste)['eintrag_id'], eintrag.id)
        self.assertEqual(eintrag_b.zustand, 'offen')

    def test_erreicht_weiter_sperrt_liste_b(self):
        liste_a = self._liste(name='A', sperrfrist_h=24.0)
        liste_b = self._liste(name='B', sperrfrist_h=96.0)
        eintrag = self._geholt(liste_a)
        eintrag_b = self._eintrag(liste_b, eintrag.lead_id)
        # Ohne Protokoll: die Buchung selbst setzt die Frist der anderen Listen
        self._buchen(eintrag, 'interesse')
        self.assertEqual(eintrag.zustand, 'zugeordnet')
        self.assertAlmostEqual(self._nicht_vor(eintrag), fields.Datetime.now() + 96 * STUNDE,
                               delta=datetime.timedelta(minutes=2))
        self.assertEqual(self._holen(liste_b, self.agent2), LEER_KEINE)
        with _jetzt_patch(fields.Datetime.now() + 97 * STUNDE):
            self.assertEqual(self._holen(liste_b, self.agent2)['eintrag_id'], eintrag_b.id)

    def test_eigene_wiedervorlage_trotz_nicht_vor(self):
        liste = self._liste()
        eintrag = self._eintrag(liste, self._lead(_nummer()), zustand='wiedervorlage',
                                zustaendig_id=self.agent1.id,
                                wiedervorlage_am=fields.Datetime.now() - datetime.timedelta(minutes=5))
        self.Nummer._sperre_setzen(eintrag.nummer_e164, fields.Datetime.now() + 72 * STUNDE,
                                   company=liste.company_id)
        self.assertEqual(self._holen(liste, self.agent2), LEER_KEINE)
        self.assertEqual(self._holen(liste, self.agent1)['eintrag_id'], eintrag.id)
        # Neuladen: die eigene Sperre gilt weiter (Neuprüfung mit derselben Ausnahme)
        self.assertEqual(self._holen(liste, self.agent1)['eintrag_id'], eintrag.id)
        self.assertTrue(eintrag.with_user(self.agent1).wb_voip_kampagne_halten()['anrufbar'])

    def test_phase_von_hand_ordnet_nicht_zu(self):
        stufe = self.env['crm.stage'].create({'name': 'Kampagne von Hand', 'sequence': 70})
        liste = self._liste()
        lead = self._lead(_nummer(), user_id=False)
        eintrag = self._eintrag(liste, lead)
        lead.stage_id = stufe
        self.assertEqual(eintrag.zustand, 'offen')
        self.assertFalse(lead.user_id)
        self.assertFalse(lead.wb_voip_erstkontakt_id)

    # ------------------------------------------------------------------ Rückruf-Aktivität (Fix-Welle)

    def _wiedervorlage_gebucht(self, liste):
        eintrag = self._geholt(liste)
        termin = (fields.Datetime.now() + datetime.timedelta(days=2)).replace(microsecond=0)
        self._buchen(eintrag, 'wiedervorlage', wiedervorlage_am=termin.isoformat())
        aktivitaet = eintrag.wiedervorlage_aktivitaet_id
        self.assertTrue(aktivitaet)
        self.assertEqual(aktivitaet.user_id, self.agent1)
        self.assertTrue(aktivitaet.active)
        return eintrag, aktivitaet, termin

    def test_rueckruf_gebucht_erledigt_aktivitaet(self):
        liste = self._liste()
        eintrag, aktivitaet, termin = self._wiedervorlage_gebucht(liste)
        with _jetzt_patch(termin + STUNDE):
            self.assertEqual(self._holen(liste, self.agent1)['eintrag_id'], eintrag.id)
            self._buchen(eintrag, 'nicht_erreicht')
        # Erledigt (Odoo 19 archiviert erledigte Aktivitäten), nicht mehr am Eintrag
        self.assertFalse(aktivitaet.active)
        self.assertTrue(aktivitaet.date_done)
        self.assertFalse(eintrag.wiedervorlage_aktivitaet_id)
        self.assertFalse(eintrag.lead_id.activity_ids.filtered(lambda a: a.user_id == self.agent1))

    def test_rueckruf_erneut_vereinbart_neue_aktivitaet(self):
        liste = self._liste()
        eintrag, alt, termin = self._wiedervorlage_gebucht(liste)
        with _jetzt_patch(termin + STUNDE):
            self._holen(liste, self.agent1)
            neu_termin = (termin + datetime.timedelta(days=3)).isoformat()
            self._buchen(eintrag, 'wiedervorlage', wiedervorlage_am=neu_termin)
        self.assertFalse(alt.active)
        self.assertTrue(eintrag.wiedervorlage_aktivitaet_id.active)
        self.assertNotEqual(eintrag.wiedervorlage_aktivitaet_id, alt)
        self.assertEqual(len(eintrag.lead_id.activity_ids.filtered(lambda a: a.user_id == self.agent1)), 1)

    def test_rueckruf_ueberfaellig_loescht_aktivitaet(self):
        liste = self._liste()
        eintrag, aktivitaet, termin = self._wiedervorlage_gebucht(liste)
        # Lange nach dem Termin: zurück in den Topf, die Aktivität des Agenten verschwindet
        with _jetzt_patch(termin + datetime.timedelta(days=10)):
            self.env[EINTRAG]._cron_wiedervorlagen_zurueck()
        self.assertEqual(eintrag.zustand, 'offen')
        self.assertFalse(aktivitaet.exists())
        self.assertFalse(eintrag.wiedervorlage_aktivitaet_id)

    def test_rueckruf_entfernt_loescht_aktivitaet(self):
        liste = self._liste()
        eintrag, aktivitaet, _termin = self._wiedervorlage_gebucht(liste)
        eintrag.with_user(self.manager).action_entfernen()
        self.assertFalse(aktivitaet.exists())
        self.assertEqual(eintrag.zustand, 'entfernt')
