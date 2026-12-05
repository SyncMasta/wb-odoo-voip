import datetime

from psycopg2 import IntegrityError

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tools import mute_logger

from .test_ergebnis import ErgebnisCase
from .test_holen import _jetzt_patch

STATISTIK = 'wb.voip.kampagne.statistik'
BUCHUNG = 'wb.voip.kampagne.buchung'
PARAM_TAGE = 'wb_voip_kampagne.buchung_tage'


class TestStatistik(ErgebnisCase):
    """Statistics per call list (spec 7.9, ruling K47)."""

    def setUp(self):
        super().setUp()
        self.env.company.wb_voip_kampagne_agent_auswertung = False

    def _code(self, liste, code, ergebnis='erreicht', ist_abschluss=False):
        """Add a closing code that returns the entry to the pool (no seller, no script needed)."""
        return self.env['wb.voip.kampagne.abschluss'].create({
            'liste_id': liste.id, 'code': code, 'name': code, 'ergebnis': ergebnis, 'folge': 'topf',
            'ist_abschluss': ist_abschluss})

    def _gebucht(self, liste, code, ergebnis, dauer=0, user=None):
        """Fetch a new lead of ``liste``, write its call log with ``dauer`` and book ``code``."""
        user = user or self.agent1
        eintrag = self._geholt(liste, user)
        protokoll = self._protokoll(eintrag, user=user, ergebnis=ergebnis, dauer_sek=dauer)
        self._buchen(eintrag, code, protokoll, user=user)
        return eintrag

    def _statistik(self, user=None):
        """Return the statistics model as ``user`` (default: manager) after writing pending changes.

        The SQL view reads other tables: their pending ORM writes must reach the database first.
        """
        self.env.flush_all()
        Statistik = self.env[STATISTIK].with_user(user or self.manager)
        Statistik.invalidate_model()
        return Statistik

    def _kennzahlen(self, liste, user=None):
        """Return the aggregated figures of ``liste`` as seen by ``user`` (default: manager)."""
        Statistik = self._statistik(user)
        [(offen, versuche, erreicht, abschluesse, dauer)] = Statistik._read_group(
            [('liste_id', '=', liste.id)], [],
            ['offen:sum', 'versuche:sum', 'erreicht:sum', 'abschluesse:sum', 'dauer_erreicht_s:avg'])
        return {'offen': offen, 'versuche': versuche, 'erreicht': erreicht, 'abschluesse': abschluesse,
                'dauer': dauer}

    def _agenten(self, liste):
        """Return the agent groups of ``liste`` (booking rows only) as seen by the manager."""
        Statistik = self._statistik()
        return [agent for agent, _anzahl in Statistik._read_group(
            [('liste_id', '=', liste.id), ('versuche', '>', 0)], ['agent_id'], ['__count'])]

    # ------------------------------------------------------------------ Kennzahlen

    def test_ds_dauer_nur_erreicht(self):
        liste = self._liste()
        self._code(liste, 'erreicht_topf')
        self._gebucht(liste, 'erreicht_topf', 'erreicht', dauer=60)
        self._gebucht(liste, 'mailbox', 'mailbox', dauer=0)
        # Ein erreichtes Gespräch außerhalb der Listenarbeit zählt nicht mit
        fremd = self._lead('+49 170 7700001')
        self.env['wb.voip.protokoll'].sudo().create({
            'user_id': self.agent1.id, 'res_model': 'crm.lead', 'res_id': fremd.id, 'richtung': 'ausgehend',
            'ergebnis': 'erreicht', 'dauer_sek': 300, 'datum': fields.Datetime.now()})
        werte = self._kennzahlen(liste)
        self.assertEqual(werte['versuche'], 2)
        self.assertEqual(werte['erreicht'], 1)
        self.assertEqual(werte['dauer'], 60)

    def test_ds_dauer_folgt_protokoll(self):
        """The duration counts only while the call log says "reached" (e.g. corrected to voicemail)."""
        liste = self._liste()
        self._code(liste, 'erreicht_topf')
        eintrag = self._gebucht(liste, 'erreicht_topf', 'erreicht', dauer=40)
        self._gebucht(liste, 'erreicht_topf', 'erreicht', dauer=80)
        self.assertEqual(self._kennzahlen(liste)['dauer'], 60)
        protokoll = self.env[BUCHUNG].sudo().search([('eintrag_id', '=', eintrag.id)]).protokoll_id
        protokoll.ergebnis = 'mailbox'
        self.assertEqual(self._kennzahlen(liste)['dauer'], 80)

    def test_dauer_quelle_je_anlagenschicht(self):
        """With the PBX layer the call's (PBX) duration counts, 0 there falls back to the call log."""
        liste = self._liste()
        self._code(liste, 'erreicht_topf')
        mit_dauer = self._gebucht(liste, 'erreicht_topf', 'erreicht', dauer=30)
        ohne_dauer = self._gebucht(liste, 'erreicht_topf', 'erreicht', dauer=50)
        Buchung = self.env[BUCHUNG].sudo()
        Buchung.search([('eintrag_id', '=', mit_dauer.id)]).protokoll_id.anruf_id.dauer_sek = 90
        Buchung.search([('eintrag_id', '=', ohne_dauer.id)]).protokoll_id.anruf_id.dauer_sek = 0
        mit_anlage = 'wb_voip_herkunft' in self.env['wb.voip.anruf']._fields
        # Mit Anlage: (90 aus dem Anruf + 50 aus dem Protokoll, weil der Anruf 0 hat) / 2; ohne: (30 + 50) / 2
        self.assertEqual(self._kennzahlen(liste)['dauer'], 70 if mit_anlage else 40)

    def test_abschluesse_zaehlen_nur_ist_abschluss(self):
        liste = self._liste()
        self._code(liste, 'abschluss_topf', ist_abschluss=True)
        self._code(liste, 'erreicht_topf')
        self._gebucht(liste, 'abschluss_topf', 'erreicht', dauer=10)
        self._gebucht(liste, 'erreicht_topf', 'erreicht', dauer=10)
        self._gebucht(liste, 'nicht_erreicht', 'nicht_erreicht')
        werte = self._kennzahlen(liste)
        self.assertEqual(werte['versuche'], 3)
        self.assertEqual(werte['erreicht'], 2)
        self.assertEqual(werte['abschluesse'], 1)

    def test_offen_zaehlt_offene_eintraege(self):
        liste = self._liste()
        # Nach „nicht erreicht“ wieder im Topf: zählt als offen; die Wiedervorlage nicht
        self._gebucht(liste, 'nicht_erreicht', 'nicht_erreicht')
        for i in range(2):
            self._eintrag(liste, self._lead(f'+49 170 77100{i:02d}'))
        self._eintrag(liste, self._lead('+49 170 7710099'), zustand='wiedervorlage',
                      zustaendig_id=self.agent1.id, wiedervorlage_am=fields.Datetime.now())
        werte = self._kennzahlen(liste)
        self.assertEqual(werte['offen'], 3)
        self.assertEqual(werte['versuche'], 1)

    def test_datum_ist_buchungstag_in_firmenzeitzone(self):
        liste = self._liste()
        # 23:30 UTC am 3.12. ist in Berlin schon der 4.12.
        spaet = datetime.datetime(2026, 12, 3, 23, 30)
        with _jetzt_patch(spaet):
            eintrag = self._geholt(liste)
            self._buchen(eintrag, 'nicht_erreicht')
        Statistik = self._statistik()
        zeilen = Statistik.search([('liste_id', '=', liste.id), ('versuche', '>', 0)])
        self.assertEqual(zeilen.mapped('datum'), [datetime.date(2026, 12, 4)])

    def test_buchung_ohne_protokoll_zaehlt_als_versuch(self):
        liste = self._liste()
        eintrag = self._geholt(liste)
        self._buchen(eintrag, 'mailbox')
        werte = self._kennzahlen(liste)
        self.assertEqual(werte['versuche'], 1)
        self.assertEqual(werte['erreicht'], 0)
        self.assertFalse(werte['dauer'])

    # ------------------------------------------------------------------ Protokoll nur einmal

    def test_protokoll_nicht_doppelt_buchbar(self):
        liste = self._liste()
        eintrag = self._geholt(liste)
        protokoll = self._protokoll(eintrag, ergebnis='nicht_erreicht')
        self._buchen(eintrag, 'nicht_erreicht', protokoll)
        # Derselbe Vorgang in einer zweiten Liste, nach Ablauf der Sperrfrist geholt: das schon gebuchte
        # Protokoll ist für ihn nicht noch einmal buchbar
        liste2 = self._liste(name='Zweite Liste')
        eintrag2 = self._eintrag(liste2, eintrag.lead_id)
        with _jetzt_patch(fields.Datetime.now() + datetime.timedelta(days=4)):
            self.assertEqual(self._holen(liste2)['eintrag_id'], eintrag2.id)
            with self.assertRaisesRegex(UserError, "Invalid request."):
                self._buchen(eintrag2, 'nicht_erreicht', protokoll)
            self.assertEqual(eintrag2.zustand, 'in_arbeit')
            # Ohne das Protokoll geht die Buchung
            self._buchen(eintrag2, 'nicht_erreicht')
        self.assertEqual(self.env[BUCHUNG].sudo().search_count([('protokoll_id', '=', protokoll.id)]), 1)

    def test_protokoll_eindeutig_in_der_datenbank(self):
        liste = self._liste()
        eintrag = self._geholt(liste)
        protokoll = self._protokoll(eintrag)
        self._buchen(eintrag, 'nicht_erreicht', protokoll)
        buchung = self.env[BUCHUNG].sudo().search([('protokoll_id', '=', protokoll.id)])
        with mute_logger('odoo.sql_db'), self.assertRaises(IntegrityError), self.env.cr.savepoint():
            buchung.copy({'protokoll_id': protokoll.id})
            self.env.flush_all()

    # ------------------------------------------------------------------ Aufbewahrung (K49)

    def _alte_buchungen(self, liste, *tage_alt):
        """Book one attempt per value and backdate it by that many days; return the bookings."""
        buchungen = self.env[BUCHUNG].sudo()
        for tage in tage_alt:
            eintrag = self._geholt(liste)
            self._buchen(eintrag, 'nicht_erreicht')
            buchung = self.env[BUCHUNG].sudo().search([('eintrag_id', '=', eintrag.id)])
            buchung.datum = fields.Datetime.now() - datetime.timedelta(days=tage)
            buchungen |= buchung
        return buchungen

    def test_aufbewahrung_standard(self):
        self.env['ir.config_parameter'].sudo().search([('key', '=', PARAM_TAGE)]).unlink()
        self.assertEqual(self.env[BUCHUNG]._aufbewahrung_tage(), 365)
        liste = self._liste()
        alt, jung = self._alte_buchungen(liste, 400, 300)
        self.assertEqual(self._kennzahlen(liste)['versuche'], 2)
        self.env[BUCHUNG]._cron_aufraeumen()
        self.assertFalse(alt.exists())
        self.assertTrue(jung.exists())
        # Gelöschte Buchungen fehlen in der Auswertung
        self.assertEqual(self._kennzahlen(liste)['versuche'], 1)

    def test_aufbewahrung_eigener_wert(self):
        self.env['ir.config_parameter'].sudo().set_param(PARAM_TAGE, ' 10 ')
        self.assertEqual(self.env[BUCHUNG]._aufbewahrung_tage(), 10)
        liste = self._liste()
        alt, jung = self._alte_buchungen(liste, 20, 5)
        self.env[BUCHUNG]._cron_aufraeumen()
        self.assertFalse(alt.exists())
        self.assertTrue(jung.exists())
        self.assertEqual(self._kennzahlen(liste)['versuche'], 1)

    def test_aufbewahrung_ungueltig_gilt_standard(self):
        Param = self.env['ir.config_parameter'].sudo()
        for wert in ('abc', '0', '-5', '2.5', ''):
            Param.set_param(PARAM_TAGE, wert)
            self.assertEqual(self.env[BUCHUNG]._aufbewahrung_tage(), 365, wert)
        Param.set_param(PARAM_TAGE, '0')
        liste = self._liste()
        (jung,) = self._alte_buchungen(liste, 300)
        self.env[BUCHUNG]._cron_aufraeumen()
        self.assertTrue(jung.exists())

    # ------------------------------------------------------------------ Agent (Firmenschalter)

    def test_agent_spalte_aus_ohne_schalter(self):
        liste = self._liste()
        self._gebucht(liste, 'nicht_erreicht', 'nicht_erreicht', user=self.agent1)
        self._gebucht(liste, 'nicht_erreicht', 'nicht_erreicht', user=self.agent2)
        # Zeilenebene: ohne Schalter liefert die Ansicht nie einen Agenten, auch nicht gruppiert
        self.assertEqual([bool(agent) for agent in self._agenten(liste)], [False])
        zeilen = self._statistik().search_read(
            [('liste_id', '=', liste.id)], ['agent_id'])
        self.assertTrue(zeilen)
        self.assertFalse(any(zeile['agent_id'] for zeile in zeilen))
        # Auch nicht über eine Suche nach dem Agenten ertastbar
        self.assertFalse(self._statistik().search_count(
            [('agent_id', '=', self.agent1.id)]))

    def test_agent_spalte_mit_schalter(self):
        liste = self._liste()
        self._gebucht(liste, 'nicht_erreicht', 'nicht_erreicht', user=self.agent1)
        self._gebucht(liste, 'nicht_erreicht', 'nicht_erreicht', user=self.agent2)
        self.env.company.wb_voip_kampagne_agent_auswertung = True
        self.assertEqual(set(self._agenten(liste)), {self.agent1, self.agent2})
        # Wieder aus: sofort keine Agenten mehr (die Ansicht rechnet bei jeder Abfrage)
        self.env.company.wb_voip_kampagne_agent_auswertung = False
        self.assertEqual([bool(agent) for agent in self._agenten(liste)], [False])

    def test_agent_schalter_je_firma_der_liste(self):
        """The switch of the list's company decides, not the one of the viewer's current company."""
        firma2 = self.env['res.company'].create({'name': 'Statistik Firma Zwei', 'wb_voip_kampagne_agent_auswertung': True})
        self.manager.write({'company_ids': [(4, firma2.id)]})
        liste = self._liste()
        self._gebucht(liste, 'nicht_erreicht', 'nicht_erreicht')
        Statistik = self._statistik().with_context(
            allowed_company_ids=[firma2.id, self.env.company.id])
        zeilen = Statistik.search([('liste_id', '=', liste.id), ('versuche', '>', 0)])
        self.assertTrue(zeilen)
        self.assertFalse(zeilen.agent_id)

    def test_aktion_kennzeichnet_agent_spalte(self):
        liste = self._liste()
        aktion = liste.with_user(self.manager).action_statistik()
        self.assertEqual(aktion['res_model'], STATISTIK)
        self.assertIn(('liste_id', '=', liste.id), aktion['domain'])
        self.assertFalse(aktion['context'].get('wb_voip_kampagne_agent_auswertung'))
        self.env.company.wb_voip_kampagne_agent_auswertung = True
        aktion = self._statistik().action_oeffnen()
        self.assertTrue(aktion['context'].get('wb_voip_kampagne_agent_auswertung'))

    def test_aktion_einwaende_filtert_skript_der_liste(self):
        skript = self.env['wb.voip.skript'].create({'name': 'Statistik Skript'})
        liste = self._liste(skript_id=skript.id)
        aktion = liste.with_user(self.manager).action_einwaende()
        self.assertEqual(aktion['res_model'], 'wb.voip.skript.einwand.statistik')
        self.assertIn(('skript_id', '=', skript.id), aktion['domain'])

    # ------------------------------------------------------------------ Rechte

    def test_agent_ohne_zugriff(self):
        liste = self._liste()
        self._gebucht(liste, 'nicht_erreicht', 'nicht_erreicht')
        with self.assertRaises(AccessError):
            self.env[STATISTIK].with_user(self.agent1).search([])
        with self.assertRaises(AccessError):
            self.env[BUCHUNG].with_user(self.agent1).search([])
        # Auch nicht über die Aktionen (der Agent liest die Liste, aber nicht die Auswertung)
        with self.assertRaises(AccessError):
            liste.with_user(self.agent1).action_statistik()
        with self.assertRaises(AccessError):
            self.env[STATISTIK].with_user(self.agent1).action_oeffnen()

    def test_manager_ohne_zugriff_auf_buchungen(self):
        """The booking log holds the agent of every booking: not even managers read it directly."""
        with self.assertRaises(AccessError):
            self.env[BUCHUNG].with_user(self.manager).search([])

    def test_statistik_nur_lesen(self):
        liste = self._liste()
        self._gebucht(liste, 'nicht_erreicht', 'nicht_erreicht')
        zeile = self._statistik().search([('liste_id', '=', liste.id)], limit=1)
        with self.assertRaises(AccessError):
            zeile.write({'versuche': 5})

    def test_manager_fremder_firma_sieht_nichts(self):
        liste = self._liste()
        self._gebucht(liste, 'nicht_erreicht', 'nicht_erreicht')
        self._eintrag(liste, self._lead('+49 170 7720001'))
        firma2 = self.env['res.company'].create({'name': 'Statistik Fremdfirma'})
        fremd = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Kampagne Manager Fremd', 'login': 'wb_voip_kampagne_manager_fremd',
            'company_id': firma2.id, 'company_ids': [(6, 0, firma2.ids)],
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id,
                                  self.env.ref('wb_voip_kampagne.group_manager').id])]})
        Statistik = self._statistik(fremd)
        self.assertEqual(Statistik.search_count([]), 0)
        self.assertEqual(Statistik.search_count([('liste_id', '=', liste.id)]), 0)
        # Der Verwalter der eigenen Firma sieht die Zeilen
        self.assertTrue(self._statistik().search_count([('liste_id', '=', liste.id)]))

    def test_ansichten_laden(self):
        Statistik = self._statistik()
        ansichten = Statistik.get_views([(False, 'pivot'), (False, 'graph'), (False, 'list'), (False, 'search')])
        self.assertEqual(set(ansichten['views']), {'pivot', 'graph', 'list', 'search'})

    def test_firmenschalter_in_den_einstellungen(self):
        # Ohne Oberfläche wäre der Schalter nur per Datenbank setzbar (Fix-Welle Punkt 5)
        feld = self.env['res.config.settings']._fields['wb_voip_kampagne_agent_auswertung']
        self.assertEqual(feld.related, 'company_id.wb_voip_kampagne_agent_auswertung')
        self.assertEqual(feld.groups, 'base.group_system')
        self.env.company.wb_voip_kampagne_agent_auswertung = False
        self.env['res.config.settings'].create({'wb_voip_kampagne_agent_auswertung': True}).execute()
        self.assertTrue(self.env.company.wb_voip_kampagne_agent_auswertung)
        self.env['res.config.settings'].create({'wb_voip_kampagne_agent_auswertung': False}).execute()
        self.assertFalse(self.env.company.wb_voip_kampagne_agent_auswertung)
        ansicht = self.env.ref('wb_voip_kampagne.res_config_settings_view_form_wb_voip_kampagne')
        self.assertIn('wb_voip_kampagne_agent_auswertung', ansicht.arch_db)
        self.assertIn('87', ansicht.arch_db)
        # Kampagnen-Verwalter ohne Administratorrechte sehen das Feld nicht
        with self.assertRaises(AccessError):
            self.env['res.config.settings'].with_user(self.manager).create(
                {'wb_voip_kampagne_agent_auswertung': True})
