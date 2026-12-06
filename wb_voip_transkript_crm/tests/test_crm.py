from odoo.tests import tagged

from odoo.addons.wb_voip_transkript.tests.fake_adapter import CODE_ZUSAMMENFASSER
from odoo.addons.wb_voip_transkript.tests.test_ablauf import AblaufBasis

LEAD = 'crm.lead'
PROTOKOLL = 'wb.voip.protokoll'


@tagged('wb_voip_transkript_crm', 'post_install', '-at_install')
class TestTranskriptCrm(AblaufBasis):
    """Transcribed calls and their tasks on the opportunity."""

    def setUp(self):
        super().setUp()
        # Aktivitäten am Kontakt verlangen Schreibrecht am Kontakt
        self.user_t.group_ids = [(4, self.env.ref('base.group_partner_manager').id)]
        zusammenfasser = self.env['wb.voip.transkript.anbieter'].create({
            'name': 'Test Zusammenfasser', 'art': 'zusammenfassung', 'company_id': self.firma.id,
            'code': CODE_ZUSAMMENFASSER})
        self.firma.wb_voip_transkript_zusammenfasser_id = zusammenfasser
        self.lead = self.env[LEAD].create({
            'name': 'Vorgang', 'type': 'opportunity', 'partner_id': self.kunde.id})
        self.protokoll = self.env[PROTOKOLL].sudo().create({
            'anruf_id': self.anruf.id, 'user_id': self.user_t.id, 'partner_id': self.kunde.id,
            'richtung': 'ausgehend', 'res_model': LEAD, 'res_id': self.lead.id})
        self.anruf.sudo().write({
            'protokoll_id': self.protokoll.id, 'res_model': LEAD, 'res_id': self.lead.id})

    def _vertrieb(self):
        """Give ``user_t`` the CRM rights to see and edit every opportunity."""
        self.user_t.group_ids = [(4, self.env.ref('sales_team.group_sale_salesman_all_leads').id)]

    def _aufgaben(self):
        return self.env['mail.activity'].search([('summary', '=', 'Angebot senden')])

    def test_smart_button_zaehlt(self):
        self._vertrieb()
        auftrag = self._aufnehmen()
        lead = self.lead.with_user(self.user_t)
        # erst nach dem Anwenden zählt der Auftrag
        self.assertEqual(auftrag.res_model, LEAD)
        self.assertEqual(lead.wb_voip_transkript_anzahl, 0)
        self._crons()
        self.assertEqual(auftrag.zustand, 'angewendet')
        self.assertEqual(lead.wb_voip_transkript_anzahl, 1)
        # Aktion öffnet genau diesen Auftrag
        aktion = lead.action_wb_voip_transkript_auftraege()
        self.assertEqual(aktion['res_model'], 'wb.voip.transkript.auftrag')
        self.assertEqual(self.env[aktion['res_model']].with_user(self.user_t).search(aktion['domain']), auftrag)
        # Aufträge anderer Benutzer sieht ein Benutzer nicht (Datensatzregel), der Manager schon
        auftrag.sudo().user_id = self.user_tm
        self.env.invalidate_all()
        self.assertEqual(lead.wb_voip_transkript_anzahl, 0)
        self.assertEqual(self.lead.with_user(self.user_tm).wb_voip_transkript_anzahl, 1)
        # anderer Vorgang und andere Zustände zählen nicht
        anderer = self.env[LEAD].create({'name': 'Anderer', 'type': 'opportunity'})
        self.assertEqual(anderer.with_user(self.user_tm).wb_voip_transkript_anzahl, 0)
        auftrag.sudo().zustand = 'fehler'
        self.env.invalidate_all()
        self.assertEqual(self.lead.with_user(self.user_tm).wb_voip_transkript_anzahl, 0)

    def test_aufgabe_am_vorgang(self):
        self._vertrieb()
        auftrag = self._aufnehmen()
        self._crons()
        self.assertEqual(auftrag._ziel_fuer_aufgaben(), self.lead)
        self.assertEqual(auftrag.with_user(self.user_t).wb_voip_transkript_aufgaben_anlegen([0]), 1)
        aktivitaet, = self._aufgaben()
        self.assertEqual((aktivitaet.res_model, aktivitaet.res_id), (LEAD, self.lead.id))
        self.assertEqual(aktivitaet.user_id, self.user_t)

    def test_ohne_leserecht_kein_ziel(self):
        """No access to the opportunity: the task goes to the contact."""
        self.assertFalse(self.lead.with_user(self.user_t).has_access('read'))
        auftrag = self._aufnehmen()
        self._crons()
        self.assertEqual(auftrag._ziel_fuer_aufgaben(), self.kunde)
        self.assertEqual(auftrag.with_user(self.user_t).wb_voip_transkript_aufgaben_anlegen([0]), 1)
        aktivitaet, = self._aufgaben()
        self.assertEqual((aktivitaet.res_model, aktivitaet.res_id), ('res.partner', self.kunde.id))
        self.assertFalse(self.lead.activity_ids)
