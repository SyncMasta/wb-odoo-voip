import datetime

from odoo import fields
from odoo.exceptions import AccessError

from .test_ergebnis import ErgebnisCase
from .test_holen import _jetzt_patch

STATISTIK = 'wb.voip.kampagne.statistik'
BUCHUNG = 'wb.voip.kampagne.buchung'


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
        """With the PBX layer the call's (PBX) duration, without it the call log's; the view builds both ways."""
        mit_anlage = 'wb_voip_herkunft' in self.env['wb.voip.anruf']._fields
        code = self.env[STATISTIK]._dauer_sql().code
        self.assertEqual(code, 'COALESCE(an.dauer_sek, p.dauer_sek)' if mit_anlage else 'p.dauer_sek')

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
