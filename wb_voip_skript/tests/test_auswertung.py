from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tools import SQL

from odoo.addons.wb_voip_skript.models.lauf import AUFBEWAHRUNG_PARAMETER

from .test_antwort import AntwortCase
from .test_lauf import LaufCase


class TestEinwandStatistik(LaufCase):

    def _statistik(self, benutzer=None):
        Statistik = self.env['wb.voip.skript.einwand.statistik']
        if benutzer:
            Statistik = Statistik.with_user(benutzer)
        self.env.flush_all()
        return Statistik.search([('fassung_id', '=', self.fassung.id)])

    def test_einwand_statistik_zaehlt(self):
        lauf, _zustand = self._starten(self._anruf())
        lauf.wb_voip_skript_einwand(self.einwand_teuer.id)
        lauf.wb_voip_skript_einwand(self.einwand_teuer.id)
        lauf.wb_voip_skript_einwand(self.einwand_zeit.id)
        # Zweiter Lauf (anderer Anruf) zählt mit
        lauf2, _zustand = self._starten(self._anruf())
        lauf2.wb_voip_skript_einwand(self.einwand_teuer.id)
        zeilen = self._statistik()
        nach_einwand = {}
        for zeile in zeilen:
            nach_einwand[zeile.einwand_id] = nach_einwand.get(zeile.einwand_id, 0) + zeile.anzahl
        self.assertEqual(nach_einwand, {self.einwand_teuer: 3, self.einwand_zeit: 1})
        self.assertEqual(zeilen.skript_id, self.skript)
        self.assertEqual(zeilen.company_id, self.env.company)
        # Gruppiert wie die Pivot-Ansicht
        gruppen = self.env['wb.voip.skript.einwand.statistik']._read_group(
            [('fassung_id', '=', self.fassung.id)], ['einwand_id'], ['anzahl:sum'])
        self.assertEqual(dict(gruppen), {self.einwand_teuer: 3, self.einwand_zeit: 1})

    def test_einwand_statistik_ohne_agent_und_antworten(self):
        felder = set(self.env['wb.voip.skript.einwand.statistik']._fields)
        self.assertFalse(felder & {'user_id', 'lauf_id', 'antwort_ids', 'partner_id', 'lead_id'})

    def test_einwand_statistik_rechte(self):
        lauf, _zustand = self._starten(self._anruf())
        lauf.wb_voip_skript_einwand(self.einwand_teuer.id)
        self.assertEqual(self._statistik(self.editor).anzahl, 1)
        self.assertEqual(self._statistik(self.user_manager).anzahl, 1)
        # Agenten sehen die Auswertung nicht
        with self.assertRaises(AccessError):
            self._statistik(self.user_a)
        # Andere Firma: nicht sichtbar
        firma = self.env['res.company'].create({'name': 'Andere Firma Statistik'})
        self.editor.write({'company_ids': [(4, firma.id)], 'company_id': firma.id})
        self.assertFalse(self.env['wb.voip.skript.einwand.statistik'].with_user(self.editor)
                         .with_context(allowed_company_ids=[firma.id])
                         .search([('fassung_id', '=', self.fassung.id)]))


class TestAufbewahrung(AntwortCase):

    def _zurueckdatieren(self, lauf=None, antworten=None, tage=91):
        alt = fields.Datetime.now() - timedelta(days=tage)
        self.env.flush_all()
        if lauf:
            self.env.cr.execute(SQL('UPDATE wb_voip_skript_lauf SET write_date = %s WHERE id = %s',
                                    alt, lauf.id))
        if antworten:
            self.env.cr.execute(SQL('UPDATE wb_voip_skript_antwort SET datum = %s WHERE id IN %s',
                                    alt, tuple(antworten.ids)))
        self.env.invalidate_all()

    def _beendet(self, **kwargs):
        lauf = self._lauf(**kwargs)
        lauf.wb_voip_skript_weiter({'beruf': 'Bäcker', 'kinder': 2}, False)
        lauf.wb_voip_skript_weiter({}, False)
        self.assertTrue(lauf.beendet)
        return lauf

    def test_aufbewahrung_loescht_alte_beendete_laeufe(self):
        alt = self._beendet()
        antworten = self._alle(alt)
        self.assertEqual(len(antworten), 2)
        jung = self._beendet()
        offen = self._lauf()
        self._zurueckdatieren(lauf=alt)
        self._zurueckdatieren(lauf=offen)
        self.env['wb.voip.skript.lauf']._cron_aufbewahrung()
        self.assertFalse(alt.exists())
        self.assertTrue(jung.exists())
        # Offene Läufe beendet erst der andere Cron, gelöscht werden nur beendete
        self.assertTrue(offen.exists())
        # Antworten am Vorgang/Kontakt bleiben (ohne Lauf) und gehen erst mit dem Vorgang
        self.assertEqual(len(antworten.exists()), 2)
        self.assertFalse(antworten.exists().lauf_id)
        self.assertEqual(antworten.exists().lead_id, self.lead)

    def test_aufbewahrung_loescht_verwaiste_antworten(self):
        lauf = self._beendet(lead=False, anruf=False)
        self.assertFalse(lauf.lead_id or lauf.partner_id)
        verwaist = self._alle(lauf)
        self.assertEqual(len(verwaist), 2)
        frisch = self._alle(self._beendet(lead=False, anruf=False))
        am_kontakt = self._alle(self._beendet(lead=False, partner=self.kontakt, anruf=False))
        self.assertTrue(am_kontakt.partner_id)
        self._zurueckdatieren(antworten=verwaist | am_kontakt)
        self.env['wb.voip.skript.lauf']._cron_aufbewahrung()
        self.assertFalse(verwaist.exists())
        self.assertEqual(len(frisch.exists()), 2)
        self.assertEqual(len(am_kontakt.exists()), 2)

    def test_aufbewahrung_frist_aus_parameter(self):
        lauf = self._beendet()
        self._zurueckdatieren(lauf=lauf, tage=20)
        Parameter = self.env['ir.config_parameter'].sudo()
        Lauf = self.env['wb.voip.skript.lauf']
        self.assertEqual(Parameter.get_param(AUFBEWAHRUNG_PARAMETER), '90')
        Lauf._cron_aufbewahrung()
        self.assertTrue(lauf.exists())
        # Ungültige Werte: Standardfrist (90 Tage), nie „alles löschen“
        for wert in ('0', '-5', 'abc', ' '):
            Parameter.set_param(AUFBEWAHRUNG_PARAMETER, wert)
            with self.assertLogs('odoo.addons.wb_voip_skript.models.lauf', 'WARNING'):
                self.assertEqual(Lauf._aufbewahrung_tage(), 90)
                Lauf._cron_aufbewahrung()
            self.assertTrue(lauf.exists())
        Parameter.set_param(AUFBEWAHRUNG_PARAMETER, '10')
        self.assertEqual(Lauf._aufbewahrung_tage(), 10)
        Lauf._cron_aufbewahrung()
        self.assertFalse(lauf.exists())

    def test_aufbewahrung_cron_eingerichtet(self):
        cron = self.env.ref('wb_voip_skript.cron_aufbewahrung')
        self.assertTrue(cron.active)
        self.assertEqual((cron.interval_number, cron.interval_type), (1, 'days'))
        self.assertEqual(cron.model_id.model, 'wb.voip.skript.lauf')
