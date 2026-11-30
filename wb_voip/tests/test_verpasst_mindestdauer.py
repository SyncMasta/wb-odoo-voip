from datetime import timedelta
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import freeze_time, tagged

from ..models.wb_voip_anruf import MINDEST_DAUER_SEK
from .common import WbVoipCase

NUMMER = '+49 30 23125 101'
START = '2026-11-25 09:00:00'


@tagged('wb_voip', 'post_install', '-at_install')
class TestVerpasstMindestdauer(WbVoipCase):
    """Audit N-1: other users' missed entries close only after a call of minimum duration."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.kontakt = cls.env['res.partner'].create({'name': 'Mona Mindest', 'phone': NUMMER})
        cls.typ = cls.env.ref('wb_voip.wb_voip_activity_type_rueckruf')
        # D darf Kontakte lesen, aber nicht ändern
        cls.user_d = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'VoIP Benutzer D', 'login': 'wb_voip_mindest_d', 'lang': 'en_US',
            'email': 'wb_voip_mindest_d@example.com',
            'group_ids': [(6, 0, [cls.env.ref('base.group_user').id,
                                  cls.env.ref('wb_voip.group_wb_voip_user').id])],
        })

    def setUp(self):
        super().setUp()
        self._lizenz_gueltig()
        self._zaehler = 0
        # Bus-Meldungen nicht wirklich senden
        patcher = patch.object(type(self.env['res.users']), '_bus_send', lambda *a, **k: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    # --- Hilfen ---

    def _anruf(self, user, richtung='eingehend', nummer=NUMMER):
        self._zaehler += 1
        Anruf = self.env['wb.voip.anruf'].with_user(user)
        daten = Anruf.wb_voip_beginnen(richtung, nummer, f'mindest-{self._zaehler}', False, False)
        return Anruf.browse(daten['id'])

    def _verpasst(self, user, zeit):
        anruf = self._anruf(user)
        self.assertEqual(anruf.wb_voip_beendet(False, '487')['zustand'], 'verpasst')
        zeit.tick(timedelta(minutes=5))
        return anruf

    def _gespraech(self, user, zeit, sekunden, richtung='eingehend'):
        """Answered call of ``user`` that lasts ``sekunden`` (server time)."""
        anruf = self._anruf(user, richtung=richtung)
        anruf.wb_voip_angenommen()
        zeit.tick(timedelta(seconds=sekunden))
        anruf.wb_voip_beendet(False, False)
        return anruf

    def _aktive_aktivitaeten(self, user):
        return self.env['mail.activity'].sudo().search([
            ('activity_type_id', '=', self.typ.id), ('res_model', '=', 'res.partner'),
            ('res_id', '=', self.kontakt.id), ('user_id', '=', user.id)])

    def _notizen(self, ziel, teil):
        return ziel.sudo().message_ids.filtered(lambda m: teil in (m.body or ''))

    # --- Feld ---

    def test_konstante(self):
        self.assertEqual(MINDEST_DAUER_SEK, 5)

    def test_feld_nur_server(self):
        with freeze_time(START) as zeit:
            alt = self._verpasst(self.user_a, zeit)
        anruf = self._anruf(self.user_b)
        with self.assertRaises(UserError):
            alt.with_user(self.user_a).write({'erledigt_durch_anruf_id': anruf.id})
        with self.assertRaises(UserError):
            self.env['wb.voip.anruf'].with_user(self.user_a).create({
                'richtung': 'eingehend', 'erledigt_durch_anruf_id': anruf.id})
        feld = self.env['wb.voip.anruf']._fields['erledigt_durch_anruf_id']
        self.assertEqual(feld.ondelete, 'set null')
        self.assertIn('erledigt_durch_anruf_id', self.env['wb.voip.anruf']._wb_voip_nur_server())

    # --- Eingehend ---

    def test_echter_anruf_schliesst_und_bleibt_geschlossen(self):
        with freeze_time(START) as zeit:
            alt = self._verpasst(self.user_a, zeit)
            aktivitaet = alt.sudo().rueckruf_aktivitaet_id
            b = self._gespraech(self.user_b, zeit, MINDEST_DAUER_SEK)
        alt = alt.sudo()
        self.assertTrue(alt.erledigt)
        self.assertEqual(alt.erledigt_text, 'Answered by VoIP Benutzer B')
        self.assertEqual(alt.erledigt_durch_anruf_id, b.sudo())
        self.assertFalse(aktivitaet.active)
        self.assertFalse(self._aktive_aktivitaeten(self.user_a))
        notiz = self._notizen(self.kontakt, 'Closed by VoIP Benutzer B (call ')
        self.assertEqual(len(notiz), 1)
        self.assertEqual(notiz.author_id, self.user_b.partner_id)
        self.assertEqual(notiz.subtype_id, self.env.ref('mail.mt_note'))
        self.assertFalse(self._notizen(self.kontakt, 'Reopened'))

    def test_erfundener_anruf_schliesst_und_oeffnet_wieder(self):
        # Szenario N-1: beginnen + angenommen, nach 1 s beenden
        with freeze_time(START) as zeit:
            alt = self._verpasst(self.user_a, zeit)
            erste = alt.sudo().rueckruf_aktivitaet_id
            b = self._anruf(self.user_b)
            b.wb_voip_angenommen()
            # das Team sieht die Annahme sofort: vorläufig geschlossen, mit Nachweis
            self.assertTrue(alt.sudo().erledigt)
            self.assertEqual(alt.sudo().erledigt_durch_anruf_id, b.sudo())
            self.assertFalse(erste.active)
            zeit.tick(timedelta(seconds=1))
            b.wb_voip_beendet(False, False)
        alt = alt.sudo()
        self.assertFalse(alt.erledigt)
        self.assertFalse(alt.erledigt_text)
        self.assertFalse(alt.erledigt_durch_anruf_id)
        neu = alt.rueckruf_aktivitaet_id
        self.assertTrue(neu.active)
        self.assertNotEqual(neu, erste)
        # die archivierte bleibt archiviert
        self.assertTrue(erste.exists())
        self.assertFalse(erste.active)
        self.assertEqual(self._aktive_aktivitaeten(self.user_a), neu)
        self.assertEqual(len(self._notizen(self.kontakt, 'Closed by VoIP Benutzer B')), 1)
        self.assertEqual(len(self._notizen(self.kontakt, 'Reopened: the call lasted only 1 s')), 1)

    def test_kurzer_echter_anruf_oeffnet_wieder(self):
        # Review Focus 2: auch ein echter 3-s-Anruf (falsch verbunden) öffnet die Einträge wieder
        with freeze_time(START) as zeit:
            alt = self._verpasst(self.user_a, zeit)
            self._gespraech(self.user_b, zeit, 3)
        self.assertFalse(alt.sudo().erledigt)
        self.assertTrue(self._notizen(self.kontakt, 'Reopened: the call lasted only 3 s'))

    def test_kurzer_anruf_eigene_eintraege_bleiben_erledigt(self):
        with freeze_time(START) as zeit:
            eigen = self._verpasst(self.user_b, zeit)
            self._gespraech(self.user_b, zeit, 1)
        eigen = eigen.sudo()
        self.assertTrue(eigen.erledigt)
        self.assertFalse(eigen.erledigt_durch_anruf_id)
        self.assertFalse(self._notizen(self.kontakt, 'Closed by'))

    def test_erst_beim_beenden_angenommen_schliesst_keine_fremden(self):
        # angenommen=True ohne wb_voip_angenommen: Dauer 0, nichts Fremdes schließen und öffnen
        with freeze_time(START) as zeit:
            alt = self._verpasst(self.user_a, zeit)
            b = self._anruf(self.user_b)
            b.wb_voip_beendet(False, False, angenommen=True)
        self.assertEqual(b.sudo().zustand, 'beendet')
        self.assertFalse(alt.sudo().erledigt)
        self.assertTrue(alt.sudo().rueckruf_aktivitaet_id.active)
        self.assertFalse(self._notizen(self.kontakt, 'Closed by'))
        self.assertFalse(self._notizen(self.kontakt, 'Reopened'))

    def test_verwaister_kurzer_anruf_oeffnet_beim_aufraeumen_nicht(self):
        # M-1: angenommen, Absturz nach 2 s (letztes Lebenszeichen); der Cron schätzt das Ende
        # aus dem Lebenszeichen und öffnet deshalb nichts wieder
        with freeze_time(START) as zeit:
            alt = self._verpasst(self.user_a, zeit)
            b = self._anruf(self.user_b)
            b.wb_voip_angenommen()
            zeit.tick(timedelta(seconds=2))
            b.wb_voip_lebenszeichen()
            self.assertTrue(alt.sudo().erledigt)
            zeit.tick(timedelta(hours=5))
            self.env['wb.voip.anruf']._wb_voip_aufraeumen()
        self.assertEqual(b.sudo().zustand, 'beendet')
        self.assertEqual(b.sudo().dauer_sek, 2)
        self.assertTrue(alt.sudo().erledigt)
        self.assertEqual(alt.sudo().erledigt_durch_anruf_id, b.sudo())
        self.assertFalse(self._notizen(self.kontakt, 'Reopened'))

    # --- Übergabe (I-1) ---

    def test_schnelle_uebergabe_oeffnet_nicht_wieder(self):
        # Zentrale nimmt an und übergibt nach 2 s: der Kunde ist versorgt
        with freeze_time(START) as zeit:
            alt = self._verpasst(self.user_a, zeit)
            b = self._anruf(self.user_b)
            b.wb_voip_angenommen()
            zeit.tick(timedelta(seconds=2))
            b.wb_voip_beendet(False, 'bye', False, True)
        self.assertTrue(b.sudo().uebergeben)
        self.assertTrue(b.sudo()._wb_voip_mindestdauer())
        self.assertTrue(alt.sudo().erledigt)
        self.assertEqual(alt.sudo().erledigt_durch_anruf_id, b.sudo())
        self.assertFalse(self._notizen(self.kontakt, 'Reopened'))

    def test_uebergabe_ohne_gesehene_annahme_zaehlt_nicht(self):
        # Annahme erst beim Beenden gemeldet: das Kennzeichen wird nicht gespeichert
        with freeze_time(START) as zeit:
            alt = self._verpasst(self.user_a, zeit)
            b = self._anruf(self.user_b)
            b.wb_voip_beendet(False, 'bye', True, True)
        self.assertEqual(b.sudo().zustand, 'beendet')
        self.assertFalse(b.sudo().uebergeben)
        self.assertFalse(alt.sudo().erledigt)

    def test_uebergabe_ohne_annahme_zaehlt_nicht(self):
        with freeze_time(START):
            b = self._anruf(self.user_b)
            b.wb_voip_beendet(False, '487', False, True)
        self.assertEqual(b.sudo().zustand, 'verpasst')
        self.assertFalse(b.sudo().uebergeben)

    def test_uebergeben_pruefung_und_nur_server(self):
        b = self._anruf(self.user_b)
        for wert in ('ja', 1, None):
            with self.assertRaises(UserError), self.cr.savepoint():
                b.wb_voip_beendet(False, 'bye', False, wert)
        with self.assertRaises(UserError):
            b.write({'uebergeben': True})
        self.assertIn('uebergeben', self.env['wb.voip.anruf']._wb_voip_nur_server())

    def test_spaeterer_anruf_derselben_nummer_haelt_geschlossen(self):
        # B nimmt kurz an, D nimmt dieselbe Nummer danach an (z. B. übergebener Kunde): B öffnet
        # nichts wieder, der Nachweis geht an D; D spricht lange, der Eintrag bleibt geschlossen
        with freeze_time(START) as zeit:
            alt = self._verpasst(self.user_a, zeit)
            b = self._anruf(self.user_b)
            b.wb_voip_angenommen()
            zeit.tick(timedelta(seconds=1))
            d = self._anruf(self.user_d)
            d.wb_voip_angenommen()
            b.wb_voip_beendet(False, 'bye')
            self.assertTrue(alt.sudo().erledigt)
            self.assertEqual(alt.sudo().erledigt_durch_anruf_id, d.sudo())
            zeit.tick(timedelta(seconds=30))
            d.wb_voip_beendet(False, 'bye')
        self.assertTrue(alt.sudo().erledigt)
        self.assertFalse(self._notizen(self.kontakt, 'Reopened'))

    def test_spaeterer_kurzer_anruf_oeffnet_dann_wieder(self):
        # der spätere Anruf ist selbst zu kurz: an dessen Ende öffnet sich der Eintrag wieder
        with freeze_time(START) as zeit:
            alt = self._verpasst(self.user_a, zeit)
            b = self._anruf(self.user_b)
            b.wb_voip_angenommen()
            zeit.tick(timedelta(seconds=1))
            d = self._anruf(self.user_d)
            d.wb_voip_angenommen()
            b.wb_voip_beendet(False, 'bye')
            self.assertTrue(alt.sudo().erledigt)
            zeit.tick(timedelta(seconds=2))
            d.wb_voip_beendet(False, 'bye')
        self.assertFalse(alt.sudo().erledigt)
        self.assertTrue(alt.sudo().rueckruf_aktivitaet_id.active)

    def test_spaeterer_eigener_anruf_des_besitzers(self):
        # der Besitzer nimmt die Nummer danach selbst an: sein Eintrag bleibt geschlossen
        with freeze_time(START) as zeit:
            alt = self._verpasst(self.user_a, zeit)
            b = self._anruf(self.user_b)
            b.wb_voip_angenommen()
            zeit.tick(timedelta(seconds=1))
            a = self._anruf(self.user_a)
            a.wb_voip_angenommen()
            b.wb_voip_beendet(False, 'bye')
            zeit.tick(timedelta(seconds=1))
            a.wb_voip_beendet(False, 'bye')
        self.assertTrue(alt.sudo().erledigt)
        self.assertFalse(alt.sudo().erledigt_durch_anruf_id)

    def test_frueherer_anruf_haelt_nicht_geschlossen(self):
        # nur ein später angenommener Anruf zählt, kein früherer derselben Nummer
        with freeze_time(START) as zeit:
            frueher = self._gespraech(self.user_d, zeit, 30)
            zeit.tick(timedelta(minutes=1))
            alt = self._verpasst(self.user_a, zeit)
            self._gespraech(self.user_b, zeit, 1)
        self.assertTrue(frueher.sudo().annahme)
        self.assertFalse(alt.sudo().erledigt)

    def test_anderswo_logik_unveraendert(self):
        # gleichzeitig klingelnder Kollege wird „anderswo“ und bleibt es, auch bei kurzem Anruf
        with freeze_time(START) as zeit:
            a = self._anruf(self.user_a)
            b = self._anruf(self.user_b)
            b.wb_voip_angenommen()
            self.assertEqual(a.sudo().zustand, 'anderswo')
            zeit.tick(timedelta(seconds=1))
            b.wb_voip_beendet(False, False)
            a.wb_voip_beendet(False, 'anderswo')
        self.assertEqual(a.sudo().zustand, 'anderswo')
        self.assertEqual(a.sudo().angenommen_anruf_id, b.sudo())

    def test_notiz_am_protokoll_ohne_schreibrecht_am_kontakt(self):
        # D darf den Kontakt nicht ändern: Nachweis am Protokoll des Betroffenen
        with freeze_time(START) as zeit:
            alt = self._verpasst(self.user_a, zeit)
            protokoll = alt.sudo().protokoll_id
            self._gespraech(self.user_d, zeit, 1)
        self.assertFalse(self._notizen(self.kontakt, 'Closed by'))
        self.assertTrue(self._notizen(protokoll, 'Closed by VoIP Benutzer D (call '))
        self.assertTrue(self._notizen(protokoll, 'Reopened: the call lasted only 1 s'))

    def test_ohne_serverzeiten_hinweis(self):
        # alter Datensatz ohne Annahmezeit: gespeicherte Dauer, Hinweis in der Notiz
        with freeze_time(START) as zeit:
            alt = self._verpasst(self.user_a, zeit)
            b = self._gespraech(self.user_b, zeit, MINDEST_DAUER_SEK + 5).sudo()
            self.assertTrue(alt.sudo().erledigt)
            b.write({'annahme': False, 'dauer_sek': 2})
            self.assertEqual(b._wb_voip_server_dauer(), (2, False))
            b._wb_voip_kurz_wieder_oeffnen()
        self.assertFalse(alt.sudo().erledigt)
        self.assertTrue(self._notizen(
            self.kontakt, 'Reopened: the call lasted only 2 s (duration without server timestamps)'))

    def test_dauer_nur_aus_serverzeit(self):
        # die gespeicherte Dauer zählt nicht, solange Annahme und Ende vorliegen
        with freeze_time(START) as zeit:
            self._verpasst(self.user_a, zeit)
            b = self._gespraech(self.user_b, zeit, 1).sudo()
        b.write({'dauer_sek': 999})
        self.assertEqual(b._wb_voip_server_dauer(), (1, True))
        self.assertFalse(b._wb_voip_mindestdauer())

    # --- Ausgehend / Protokoll ---

    def test_ausgehend_kurz_schliesst_keine_fremden(self):
        with freeze_time(START) as zeit:
            alt = self._verpasst(self.user_a, zeit)
            eigen = self._verpasst(self.user_b, zeit)
            raus = self._gespraech(self.user_b, zeit, 2, richtung='ausgehend')
        self.assertEqual(raus.sudo().protokoll_id.ergebnis, 'erreicht')
        self.assertFalse(alt.sudo().erledigt)
        self.assertTrue(alt.sudo().rueckruf_aktivitaet_id.active)
        self.assertTrue(eigen.sudo().erledigt)

    def test_ausgehend_lang_schliesst_fremde_mit_nachweis(self):
        with freeze_time(START) as zeit:
            alt = self._verpasst(self.user_a, zeit)
            raus = self._gespraech(self.user_b, zeit, 30, richtung='ausgehend')
        alt = alt.sudo()
        self.assertTrue(alt.erledigt)
        self.assertEqual(alt.erledigt_text, 'Called back by VoIP Benutzer B')
        self.assertEqual(alt.erledigt_durch_anruf_id, raus.sudo())
        self.assertEqual(alt.erledigt_durch_protokoll_id, raus.sudo().protokoll_id)
        self.assertTrue(self._notizen(self.kontakt, 'Closed by VoIP Benutzer B (call '))

    def test_protokoll_erreicht_ohne_gespraech_schliesst_keine_fremden(self):
        with freeze_time(START) as zeit:
            alt = self._verpasst(self.user_a, zeit)
            eigen = self._verpasst(self.user_b, zeit)
            raus = self._anruf(self.user_b, richtung='ausgehend')
            daten = raus.wb_voip_beendet(False, '486')
            protokoll = self.env['wb.voip.protokoll'].sudo().browse(daten['protokoll_id'])
            protokoll.with_user(self.user_b).write({'ergebnis': 'erreicht'})
        self.assertFalse(alt.sudo().erledigt)
        self.assertTrue(alt.sudo().rueckruf_aktivitaet_id.active)
        self.assertTrue(eigen.sudo().erledigt)

    def test_protokoll_kurz_zurueck_auf_erreicht_schliesst_keine_fremden(self):
        with freeze_time(START) as zeit:
            alt = self._verpasst(self.user_a, zeit)
            raus = self._gespraech(self.user_b, zeit, 2, richtung='ausgehend')
            protokoll = raus.sudo().protokoll_id
            protokoll.with_user(self.user_b).write({'ergebnis': 'mailbox'})
            protokoll.with_user(self.user_b).write({'ergebnis': 'erreicht'})
        self.assertFalse(alt.sudo().erledigt)

    def test_ergebniswechsel_oeffnet_mit_notiz(self):
        # M-5: Wiederöffnen nach Ergebniswechsel hinterlässt wie nach kurzem Anruf eine Notiz
        with freeze_time(START) as zeit:
            alt = self._verpasst(self.user_a, zeit)
            eigen = self._verpasst(self.user_b, zeit)
            raus = self._gespraech(self.user_b, zeit, 30, richtung='ausgehend')
            protokoll = raus.sudo().protokoll_id
            self.assertTrue(alt.sudo().erledigt)
            protokoll.with_user(self.user_b).write({'ergebnis': 'mailbox'})
        self.assertFalse(alt.sudo().erledigt)
        self.assertFalse(eigen.sudo().erledigt)
        self.assertTrue(alt.sudo().rueckruf_aktivitaet_id.active)
        notiz = self._notizen(
            self.kontakt, 'Reopened by VoIP Benutzer B: the result of the call log changed')
        self.assertEqual(len(notiz), 1)
        self.assertEqual(notiz.author_id, self.user_b.partner_id)
