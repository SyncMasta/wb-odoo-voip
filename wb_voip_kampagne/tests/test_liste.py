import ast
from unittest.mock import patch

from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import mute_logger

from .common import KampagneCase

LISTE = 'wb.voip.kampagne.liste'
EINTRAG = 'wb.voip.kampagne.eintrag'


class TestListe(KampagneCase):

    def _liste(self, **vals):
        werte = {'name': 'Testliste', 'filter_domain': "[('name', 'like', 'Nie-Treffer-xyz')]"}
        werte.update(vals)
        return self.env[LISTE].create(werte)

    def _eintraege(self, liste):
        return self.env[EINTRAG].search([('liste_id', '=', liste.id)])

    def test_standard_abschluesse_bei_anlage(self):
        liste = self._liste()
        codes = {a.code: a for a in liste.abschluss_ids}
        self.assertEqual(set(codes), {
            'termin', 'interesse', 'wiedervorlage', 'kein_interesse', 'nicht_mehr_anrufen',
            'nicht_erreicht', 'mailbox', 'besetzt', 'falsche_nummer'})
        self.assertEqual(codes['termin'].folge, 'weiter')
        self.assertTrue(codes['termin'].ist_abschluss)
        self.assertTrue(codes['termin'].braucht_pflichtfragen)
        self.assertEqual(codes['interesse'].folge, 'weiter')
        self.assertFalse(codes['interesse'].ist_abschluss)
        self.assertTrue(codes['interesse'].braucht_pflichtfragen)
        self.assertEqual(codes['wiedervorlage'].folge, 'wiedervorlage')
        self.assertEqual(codes['kein_interesse'].folge, 'verloren')
        self.assertEqual(codes['nicht_mehr_anrufen'].folge, 'sperren')
        self.assertEqual((codes['nicht_erreicht'].folge, codes['nicht_erreicht'].ergebnis),
                         ('topf', 'nicht_erreicht'))
        self.assertEqual((codes['mailbox'].folge, codes['mailbox'].ergebnis), ('topf', 'mailbox'))
        self.assertEqual((codes['besetzt'].folge, codes['besetzt'].ergebnis), ('topf', 'besetzt'))
        self.assertEqual(codes['falsche_nummer'].folge, 'entfernen')
        self.assertEqual(codes['termin'].ergebnis, 'erreicht')
        # Ergebnisregel: besetzt 30 min
        self.assertEqual([(r.ergebnis, r.stunden) for r in liste.sperrfrist_ergebnis_ids], [('besetzt', 0.5)])
        # Standardwerte der Liste
        self.assertEqual(liste.modus, 'preview')
        self.assertEqual(liste.nachbearbeitung_s, 15)
        self.assertEqual(liste.versuche_max, 5)
        self.assertEqual(liste.sperrfrist_h, 72)
        self.assertEqual((liste.anrufzeit_von, liste.anrufzeit_bis), (9.0, 20.0))
        self.assertEqual(
            [liste.anrufzeit_mo, liste.anrufzeit_di, liste.anrufzeit_mi, liste.anrufzeit_do,
             liste.anrufzeit_fr, liste.anrufzeit_sa, liste.anrufzeit_so],
            [True] * 5 + [False] * 2)
        self.assertEqual(liste.einwilligung_arten.mapped('code'), ['ausdruecklich'])
        self.assertEqual(liste._einwilligung_codes(), {'ausdruecklich'})
        self.assertEqual(self.env[LISTE].create({'name': 'Standard'}).filter_domain,
                         "[('user_id', '=', False)]")
        # Eigene Abschlusscodes bei Anlage ersetzen die Standards
        eigene = self._liste(abschluss_ids=[(0, 0, {'name': 'Nur einer', 'code': 'einer'})])
        self.assertEqual(eigene.abschluss_ids.mapped('code'), ['einer'])

    def test_ergebnis_auswahl_aus_dem_kern(self):
        kern = [w for w, _l in self.env['wb.voip.protokoll']._fields['ergebnis'].selection]
        for modell in ('wb.voip.kampagne.abschluss', 'wb.voip.kampagne.sperrfrist_ergebnis', EINTRAG):
            feld = 'letztes_ergebnis' if modell == EINTRAG else 'ergebnis'
            werte = [w for w, _l in self.env[modell]._fields[feld]._description_selection(self.env)]
            self.assertEqual(werte, kern, modell)

    def test_einwilligungsarten_fest(self):
        arten = self.env['wb.voip.kampagne.einwilligungsart'].search([])
        self.assertEqual(set(arten.mapped('code')),
                         {'ausdruecklich', 'bestandskunde', 'b2b_mutmasslich', 'keine'})
        with self.assertRaises(UserError):
            arten[:1].with_user(self.manager).unlink()

    def test_einwilligung_keine_nicht_waehlbar(self):
        keine = self.env.ref('wb_voip_kampagne.einwilligungsart_keine')
        feld = self.env[LISTE]._fields['einwilligung_arten']
        self.assertNotIn(keine, self.env['wb.voip.kampagne.einwilligungsart'].search(Domain(ast.literal_eval(feld.domain))))
        with self.assertRaises(ValidationError):
            self._liste(einwilligung_arten=[(4, keine.id)])
        liste = self._liste()
        with self.assertRaises(ValidationError):
            liste.with_user(self.manager).write({'einwilligung_arten': [(4, keine.id)]})
        self.assertEqual(liste._einwilligung_codes(), {'ausdruecklich'})

    def test_grenzen_der_liste(self):
        with self.assertRaises(ValidationError):
            self._liste(nachbearbeitung_s=601)
        with self.assertRaises(ValidationError):
            self._liste(nachbearbeitung_s=-1)
        with self.assertRaises(ValidationError):
            self._liste(anrufzeit_von=20.0, anrufzeit_bis=9.0)
        with self.assertRaises(ValidationError):
            self._liste(versuche_max=0)
        with self.assertRaises(ValidationError):
            self._liste(sperrfrist_h=-1)
        self.assertEqual(self._liste(nachbearbeitung_s=600).nachbearbeitung_s, 600)

    def test_abgleich_legt_eintraege_an(self):
        treffer = self._lead('+49 170 2220001', name='AbgleichA eins')
        zwei = self._lead('+49 170 2220002', name='AbgleichA zwei')
        fremd = self._lead('+49 170 2220003', name='Anderer Name')
        gewonnen = self._lead('+49 170 2220004', name='AbgleichA gewonnen')
        gewonnen.action_set_won()
        verloren = self._lead('+49 170 2220005', name='AbgleichA verloren')
        verloren.action_set_lost()
        archiviert = self._lead('+49 170 2220006', name='AbgleichA archiviert', active=False)
        liste = self._liste(filter_domain="[('name', 'like', 'AbgleichA')]")
        self.assertEqual(liste._abgleich(), 2)
        eintraege = self._eintraege(liste)
        self.assertEqual(eintraege.lead_id, treffer | zwei)
        self.assertNotIn(fremd, eintraege.lead_id)
        self.assertNotIn(gewonnen | verloren | archiviert, eintraege.lead_id)
        eintrag = eintraege.filtered(lambda e: e.lead_id == treffer)
        self.assertEqual(eintrag.zustand, 'offen')
        self.assertEqual(eintrag.herkunft, 'filter')
        self.assertEqual(eintrag.versuche, 0)
        self.assertEqual(eintrag.nummer_e164, '+491702220001')
        self.assertEqual(eintrag.company_id, liste.company_id)
        self.assertTrue(eintrag.erstellt_am)
        # Der Abgleich entfernt nichts: passt der Vorgang nicht mehr, bleibt der Eintrag
        treffer.name = 'Umbenannt'
        liste._abgleich()
        self.assertIn(treffer, self._eintraege(liste).lead_id)
        # Archivierte Liste gleicht nicht ab
        liste.active = False
        neu = self._lead('+49 170 2220007', name='AbgleichA spaeter')
        self.env[LISTE]._cron_abgleich()
        self.assertNotIn(neu, self._eintraege(liste).lead_id)
        # Ohne Filter (nur Webhook/manuell) kein Abgleich
        ohne = self._liste(filter_domain=False)
        self.assertEqual(ohne._abgleich(), 0)

    def test_abgleich_paket_zu_klein_laeuft(self):
        self._pakete({'VOIP': 5, 'VKMP': 5}, anzahl=6)
        lead = self._lead('+49 170 2220021', name='ZuKlein eins')
        liste = self._liste(filter_domain="[('name', 'like', 'ZuKlein')]")
        self.env[LISTE]._cron_abgleich()
        self.assertEqual(self._eintraege(liste).lead_id, lead)

    def test_abgleich_ohne_lizenz_laeuft(self):
        self._lizenz_fehlt()
        lead = self._lead('+49 170 2220011', name='OhneLizenz eins')
        liste = self._liste(filter_domain="[('name', 'like', 'OhneLizenz')]")
        self.env[LISTE]._cron_abgleich()
        self.assertEqual(self._eintraege(liste).lead_id, lead)
        # auch der Hook beim Anlegen
        neu = self._lead('+49 170 2220012', name='OhneLizenz zwei')
        self.assertIn(neu, self._eintraege(liste).lead_id)
        # Manager pflegen die Liste weiter
        spaet = self._lead('+49 170 2220013', name='Manuell ohne Lizenz')
        self.assertEqual(liste.with_user(self.manager).action_hinzufuegen([spaet.id]), 1)

    def test_abgleich_nur_eigene_firma(self):
        firma2 = self.env['res.company'].create({'name': 'Kampagne Firma Zwei'})
        eigen = self._lead('+49 170 2220021', name='FirmaTest eigen', company_id=self.env.company.id)
        ohne = self._lead('+49 170 2220022', name='FirmaTest ohne', company_id=False)
        fremd = self._lead('+49 170 2220023', name='FirmaTest fremd', company_id=firma2.id)
        liste = self._liste(filter_domain="[('name', 'like', 'FirmaTest')]")
        liste._abgleich()
        leads = self._eintraege(liste).lead_id
        self.assertIn(eigen, leads)
        self.assertIn(ohne, leads)
        self.assertNotIn(fremd, leads)
        # Neuer Vorgang der fremden Firma kommt auch über den Hook nicht hinein
        fremd2 = self._lead('+49 170 2220024', name='FirmaTest fremd2', company_id=firma2.id)
        self.assertNotIn(fremd2, self._eintraege(liste).lead_id)
        # Neuer Vorgang ohne Firma kommt über den Hook hinein
        ohne2 = self._lead('+49 170 2220025', name='FirmaTest ohne2', company_id=False)
        self.assertFalse(ohne2.company_id)
        self.assertIn(ohne2, self._eintraege(liste).lead_id)
        # Manuell nur Vorgänge der eigenen Firma
        with self.assertRaises(UserError):
            liste.with_user(self.manager).action_hinzufuegen([fremd.id])

    def test_neuer_lead_kommt_sofort(self):
        liste = self._liste(filter_domain="[('name', 'like', 'Sofort')]")
        lead = self._lead('+49 170 2220031', name='Sofort eins')
        self.assertEqual(self._eintraege(liste).lead_id, lead)
        # auch wenn ein Verkäufer ohne Listenrechte den Vorgang anlegt
        von_vk = self.env['crm.lead'].with_user(self.vk1).create({
            'name': 'Sofort vom Verkaeufer', 'type': 'opportunity', 'phone': '+49 170 2220032'})
        self.assertIn(von_vk, self._eintraege(liste).lead_id)
        self.assertEqual(self._eintraege(liste).filtered(lambda e: e.lead_id == von_vk).herkunft, 'filter')

    def test_hook_fehler_bricht_anlage_nicht_ab(self):
        liste = self._liste(filter_domain="[('name', 'like', 'HookFehler')]")
        with patch.object(type(self.env[LISTE]), '_abgleich', side_effect=RuntimeError('kaputt')), \
                mute_logger('odoo.addons.wb_voip_kampagne.models.liste'):
            lead = self._lead('+49 170 2220041', name='HookFehler eins')
        self.assertTrue(lead.exists())
        self.assertFalse(self._eintraege(liste))
        # Der nächste Abgleich holt ihn nach
        liste._abgleich()
        self.assertEqual(self._eintraege(liste).lead_id, lead)

    def test_kein_doppelter_eintrag(self):
        lead = self._lead('+49 170 2220051', name='Doppelt eins')
        liste = self._liste(filter_domain="[('name', 'like', 'Doppelt')]")
        self.assertEqual(liste._abgleich(), 1)
        self.assertEqual(liste._abgleich(), 0)
        self.assertEqual(liste.with_user(self.manager).action_hinzufuegen([lead.id]), 0)
        self.assertEqual(len(self._eintraege(liste)), 1)
        with mute_logger('odoo.sql_db'), self.assertRaises(IntegrityError), self.env.cr.savepoint():
            self.env[EINTRAG].create({'liste_id': liste.id, 'lead_id': lead.id})

    def test_hinzufuegen_und_entfernen(self):
        lead = self._lead('+49 170 2220061', name='Manuell eins')
        liste = self._liste()
        with self.assertRaises(AccessError):
            liste.with_user(self.agent1).action_hinzufuegen([lead.id])
        with self.assertRaises(UserError):
            liste.with_user(self.manager).action_hinzufuegen('1')
        with self.assertRaises(UserError):
            liste.with_user(self.manager).action_hinzufuegen([True])
        self.assertEqual(liste.with_user(self.manager).action_hinzufuegen([lead.id]), 1)
        eintrag = self._eintraege(liste)
        self.assertEqual(eintrag.herkunft, 'manuell')
        with self.assertRaises(AccessError):
            eintrag.with_user(self.agent1).action_entfernen()
        eintrag.with_user(self.manager).action_entfernen()
        self.assertEqual(eintrag.zustand, 'entfernt')
        # Der Abgleich holt entfernte Einträge nicht zurück
        liste.filter_domain = "[('name', 'like', 'Manuell')]"
        liste._abgleich()
        self.assertEqual(eintrag.zustand, 'entfernt')
        # Manuell wieder hinzufügen öffnet ihn
        self.assertEqual(liste.with_user(self.manager).action_hinzufuegen([lead.id]), 1)
        self.assertEqual(eintrag.zustand, 'offen')

    def test_domain_ungueltig_abgelehnt(self):
        for text in ("[('name', '=',",                       # Syntaxfehler
                     "[('lst_price', '>', 1)]",               # Feld eines fremden Modells
                     "[('partner_id.nicht_da', '=', 1)]",     # Pfad ins Leere
                     "42",                                     # keine Domain
                     "__import__('os').getcwd()"):            # kein Fremdcode
            with self.subTest(text=text), self.assertRaises(ValidationError):
                self._liste(filter_domain=text)
        liste = self._liste()
        with self.assertRaises(ValidationError):
            liste.filter_domain = "[('foo', '=', 1)]"
        # gültig, auch mit Datumsausdruck des Domain-Editors
        self._liste(filter_domain="[('create_date', '>=', (context_today() - relativedelta(days=7))"
                                  ".strftime('%Y-%m-%d'))]")
        self._liste(filter_domain="['|', ('user_id', '=', False), ('team_id', '!=', False)]")

    def test_filter_mit_rechten_des_bearbeiters(self):
        Liste = self.env[LISTE].with_user(self.manager)
        # Feld mit Feldgruppe, die der Manager nicht hat (base.group_system): abgelehnt
        with self.assertRaises(ValidationError):
            Liste.create({'name': 'Ertasten',
                          'filter_domain': "[('user_id.wb_voip_sip_passwort_enc', '!=', False)]"})
        liste = Liste.create({'name': 'Erlaubt', 'filter_domain': "[('name', 'like', 'Rechte')]"})
        with self.assertRaises(ValidationError):
            liste.filter_domain = "[('user_id.wb_voip_sip_passwort_enc', '=', 'x')]"
        # Kontakte einer fremden Firma: die Prüfung als Manager findet sie nicht (Datensatzregel greift)
        firma2 = self.env['res.company'].create({'name': 'Kampagne Firma Vier'})
        geheim = self.env['res.partner'].create({'name': 'Geheim Kontakt xyz', 'company_id': firma2.id})
        lead = self._lead('+49 170 2220081', name='Kontakt fremd')
        lead.message_subscribe(partner_ids=geheim.ids)
        liste.filter_domain = "[('message_partner_ids.name', '=', 'Geheim Kontakt xyz')]"
        # Gegenprobe: als Server trifft derselbe Filter (Restlücke des sudo-Abgleichs, siehe Kommentar)
        self.assertTrue(self.env['crm.lead'].search(liste._filter_domain() & Domain('id', '=', lead.id)))
        self.assertFalse(self.env['crm.lead'].with_user(self.manager).search(
            liste._filter_domain() & Domain('id', '=', lead.id)))
        # Server (sudo) überspringt die Rechteprüfung, der Abgleich bleibt sudo
        self.env[LISTE].create({'name': 'Server',
                                'filter_domain': "[('user_id.wb_voip_sip_passwort_enc', '!=', False)]"})

    def test_firma_nicht_aenderbar_mit_eintraegen(self):
        firma2 = self.env['res.company'].create({'name': 'Kampagne Firma Fuenf'})
        leer = self._liste()
        leer.company_id = firma2
        self.assertEqual(leer.company_id, firma2)
        lead = self._lead('+49 170 2220091', name='FirmaWechsel eins')
        liste = self._liste(filter_domain="[('name', 'like', 'FirmaWechsel')]")
        liste._abgleich()
        self.assertEqual(self._eintraege(liste).lead_id, lead)
        with self.assertRaises(UserError):
            liste.company_id = firma2
        # dieselbe Firma erneut schreiben ist kein Wechsel
        liste.write({'company_id': liste.company_id.id, 'name': 'Umbenannt'})

    def test_agenten_aus_team(self):
        team = self.env['crm.team'].create({'name': 'Kampagne Team', 'member_ids': [(6, 0, [self.agent2.id])]})
        liste = self._liste(agent_ids=[(6, 0, [self.agent1.id])], team_ids=[(6, 0, [team.id])])
        self.assertEqual(liste._agenten(), self.agent1 | self.agent2)
        # Teammitglieder ohne Agenten-Gruppe zählen nicht
        team.member_ids = [(4, self.vk1.id)]
        self.assertEqual(liste._agenten(), self.agent1 | self.agent2)
        # Agenten sehen nur ihre Listen (direkt oder über das Team), samt Abschlusscodes
        andere = self._liste(name='Andere Liste')
        for agent in (self.agent1, self.agent2):
            sichtbar = self.env[LISTE].with_user(agent).search([('id', 'in', (liste | andere).ids)])
            self.assertEqual(sichtbar, liste)
            codes = self.env['wb.voip.kampagne.abschluss'].with_user(agent).search(
                [('liste_id', 'in', (liste | andere).ids)])
            self.assertEqual(codes.liste_id, liste)
        with self.assertRaises(AccessError):
            liste.with_user(self.agent1).write({'name': 'Neu'})
        # Agenten lesen nur Einträge ihrer Listen (auch über das Team), schreiben keine
        lead = self.env['crm.lead'].create({'name': 'Kampagne Team-Lead', 'phone': '+49 170 5550001'})
        for eine in (liste, andere):
            eine._eintraege_einfuegen(lead.ids, 'manuell')
        for agent in (self.agent1, self.agent2):
            sichtbar = self.env[EINTRAG].with_user(agent).search([('lead_id', '=', lead.id)])
            self.assertEqual(sichtbar.liste_id, liste)
            with self.assertRaises(AccessError):
                sichtbar.with_user(agent).write({'zustand': 'entfernt'})
        # Manager sehen alle Listen
        self.assertEqual(self.env[LISTE].with_user(self.manager).search(
            [('id', 'in', (liste | andere).ids)]), liste | andere)

    def test_mehrfirmen_regel(self):
        firma2 = self.env['res.company'].create({'name': 'Kampagne Firma Drei'})
        liste2 = self._liste(company_id=firma2.id)
        self.assertFalse(self.env[LISTE].with_user(self.manager).search([('id', '=', liste2.id)]))
        self.assertFalse(self.env['wb.voip.kampagne.abschluss'].with_user(self.manager).search(
            [('liste_id', '=', liste2.id)]))

    def test_manager_sieht_alle_vorgaenge(self):
        gruppe = self.env.ref('sales_team.group_sale_salesman_all_leads')
        self.assertIn(gruppe, self.env.ref('wb_voip_kampagne.group_manager').implied_ids)
        fremd = self._lead('+49 170 2220071', name='Fremder Vorgang', user_id=self.vk1.id)
        self.assertTrue(self.env['crm.lead'].with_user(self.manager).search([('id', '=', fremd.id)]))
        # Agenten bleiben bei „eigene Vorgänge“
        self.assertFalse(self.env['crm.lead'].with_user(self.agent1).search([('id', '=', fremd.id)]))

    def test_menue_konfiguration_nur_manager(self):
        # Hauptmenü mit dem Arbeitsplatz für Agenten (Verwalter sind Agenten), Konfiguration nur Verwalter
        menue = self.env.ref('wb_voip_kampagne.menu_root')
        self.assertEqual(menue.group_ids, self.env.ref('wb_voip_kampagne.group_agent'))
        # Der Menüpunkt verzweigt je Arbeitsplatz-Variante (Task 11); Variante A bleibt eigene Aktion
        self.assertEqual(self.env.ref('wb_voip_kampagne.menu_arbeitsplatz').action,
                         self.env.ref('wb_voip_kampagne.einstieg_action'))
        self.assertEqual(self.env.ref('wb_voip_kampagne.arbeitsplatz_action').tag, 'wb_voip_kampagne.arbeitsplatz')
        self.assertEqual(self.env.ref('wb_voip_kampagne.menu_konfiguration').group_ids,
                         self.env.ref('wb_voip_kampagne.group_manager'))
        self.assertEqual(self.env.ref('wb_voip_kampagne.menu_sperrliste').parent_id,
                         self.env.ref('wb_voip_kampagne.menu_konfiguration'))
