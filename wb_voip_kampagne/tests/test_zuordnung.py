import datetime
import random
from types import SimpleNamespace
from unittest.mock import patch

from psycopg2 import IntegrityError
from psycopg2.errors import LockNotAvailable, SerializationFailure

from odoo import api, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

from .test_ergebnis import ErgebnisCase

LISTE = 'wb.voip.kampagne.liste'
GRUPPE = 'wb.voip.kampagne.gruppe'
NOTIZ = 'Diagnose Rücken'  # steht für Freitext, der nie in Aktivität oder Chatter darf (K18/K21)


class ZuordnungCase(ErgebnisCase):
    """Helpers: extra agents, extra sellers, assignment groups."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env['res.users'].with_context(no_reset_password=True, lang='en_US')
        basis = cls.env.ref('base.group_user')
        agent = cls.env.ref('wb_voip_kampagne.group_agent')
        verkauf = cls.env.ref('sales_team.group_sale_salesman')

        def benutzer(login, gruppe):
            return Users.create({
                'name': f'Zuordnung {login}', 'login': f'wb_voip_kampagne_zu_{login}', 'lang': 'en_US',
                'group_ids': [(6, 0, [basis.id, gruppe.id])],
            })

        cls.agenten = {n: benutzer(f'a{n}', agent) for n in (1, 2, 3, 10, 11, 12)}
        cls.vk3 = benutzer('vk3', verkauf)

    def _gruppe(self, liste, verkaeufer, agenten=None, verteilung='zufall', **vals):
        werte = {
            'liste_id': liste.id, 'name': f'Gruppe {len(liste.gruppe_ids) + 1}', 'verteilung': verteilung,
            'agent_ids': [(6, 0, agenten.ids if agenten else [])],
            'mitglied_ids': [(0, 0, {'user_id': vk.id}) for vk in verkaeufer],
        }
        werte.update(vals)
        return self.env[GRUPPE].create(werte)

    def _mitglied(self, gruppe, verkaeufer):
        return gruppe.mitglied_ids.filtered(lambda m: m.user_id == verkaeufer)

    def _offene(self, verkaeufer, anzahl, **vals):
        werte = {'name': 'Zuordnung Last', 'type': 'opportunity', 'user_id': verkaeufer.id,
                 'company_id': self.env.company.id}
        werte.update(vals)
        return self.env['crm.lead'].create([dict(werte) for _i in range(anzahl)])


class TestZuordnung(ZuordnungCase):

    def test_zwei_gruppen_beispiel_tobias(self):
        a = self.agenten
        vorne = a[1] | a[2] | a[3]
        hinten = a[10] | a[11] | a[12]
        liste = self._liste(agenten=vorne | hinten, zuordnung_art='n_zu_m')
        self._gruppe(liste, self.vk1, vorne)
        self._gruppe(liste, self.vk2, hinten)
        for agent in vorne:
            self.assertEqual(liste._verkaeufer_fuer(agent), (self.vk1, False), agent.name)
        for agent in hinten:
            self.assertEqual(liste._verkaeufer_fuer(agent), (self.vk2, False), agent.name)

        # Übergabe beim Buchen: Verkäufer, Aktivität mit festem Text, Agent als Erstkontakt
        eintrag = self._geholt(liste, a[11])
        lead = eintrag.lead_id
        protokoll = self._protokoll(eintrag, a[11], ergebnis='erreicht')
        self._buchen(eintrag, 'interesse', protokoll, notiz=NOTIZ, user=a[11])
        self.assertEqual(lead.user_id, self.vk2)
        self.assertEqual(lead.wb_voip_erstkontakt_id, a[11])
        aktivitaet = lead.activity_ids.filtered(lambda x: x.user_id == self.vk2)
        self.assertEqual(len(aktivitaet), 1)
        self.assertEqual(aktivitaet.summary, f'New lead from {a[11].name}')
        self.assertIn(liste.name, str(aktivitaet.note))
        self.assertIn('Interested', str(aktivitaet.note))
        self.assertIn('call log', str(aktivitaet.note))
        self.assertNotIn(NOTIZ, str(aktivitaet.note))
        self.assertNotIn(NOTIZ, ' '.join(str(m.body) for m in lead.message_ids))
        self.assertIn(NOTIZ, str(protokoll.beschreibung))

    def test_reihum_reihenfolge(self):
        liste = self._liste(zuordnung_art='n_zu_m')
        gruppe = self._gruppe(liste, self.vk1 | self.vk2 | self.vk3, self.agent1, verteilung='reihum')
        folge = [liste._verkaeufer_fuer(self.agent1)[0] for _i in range(6)]
        self.assertEqual(folge, [self.vk1, self.vk2, self.vk3] * 2)
        # Ein Verkäufer pausiert: Reihum geht an ihm vorbei und setzt danach fort
        self._mitglied(gruppe, self.vk2).nimmt_leads = False
        folge = [liste._verkaeufer_fuer(self.agent1)[0] for _i in range(3)]
        self.assertEqual(folge, [self.vk1, self.vk3, self.vk1])
        self.assertEqual(gruppe.rr_zeiger, self._mitglied(gruppe, self.vk1).id)

    def test_last_zaehlt_offene_ohne_verloren_und_gewonnen(self):
        liste = self._liste(zuordnung_art='n_zu_m')
        self._gruppe(liste, self.vk1 | self.vk2, self.agent1, verteilung='last')
        self._offene(self.vk1, 2)
        # Offen trotz 0 % (die Vorhersage gibt neuen Vorgängen oft 0 %)
        self._offene(self.vk2, 3, probability=0)
        # Verloren, gewonnen, archiviert zählen nicht
        self._offene(self.vk1, 3).action_set_lost()
        gewonnen = self.env['crm.stage'].create({'name': 'Zuordnung gewonnen', 'is_won': True})
        self._offene(self.vk1, 3, stage_id=gewonnen.id)
        self._offene(self.vk1, 2, active=False)
        # Lead (nicht nur Verkaufschance) und andere Pipeline zählen mit
        team = self.env['crm.team'].create({'name': 'Zuordnung andere Pipeline'})
        self.assertEqual(liste._verkaeufer_fuer(self.agent1), (self.vk1, False))
        self._offene(self.vk1, 1, type='lead', team_id=team.id)
        # Gleichstand 3:3 → vk2 (vk1 hatte gerade einen neuen Lead)
        self.assertEqual(liste._verkaeufer_fuer(self.agent1), (self.vk2, False))
        self._offene(self.vk1, 1, team_id=team.id)
        self.assertEqual(liste._verkaeufer_fuer(self.agent1), (self.vk2, False))
        # Andere Firma zählt nicht
        firma = self.env['res.company'].create({'name': 'Zuordnung Fremdfirma'})
        self.vk2.write({'company_ids': [(4, firma.id)]})
        self._offene(self.vk2, 5, company_id=firma.id)
        self.assertEqual(liste._verkaeufer_fuer(self.agent1), (self.vk2, False))

    def test_last_gewicht(self):
        liste = self._liste(zuordnung_art='n_zu_m')
        gruppe = self._gruppe(liste, self.vk1 | self.vk2, self.agent1, verteilung='last')
        self._mitglied(gruppe, self.vk1).gewicht = 2.0
        self._offene(self.vk1, 4)  # 4 / 2 = 2
        self._offene(self.vk2, 3)  # 3 / 1 = 3
        self.assertEqual(liste._verkaeufer_fuer(self.agent1)[0], self.vk1)
        self._offene(self.vk1, 3)  # 7 / 2 = 3,5
        self.assertEqual(liste._verkaeufer_fuer(self.agent1)[0], self.vk2)
        for falsch in (0.0, -1.0):
            with self.assertRaises(ValidationError):
                self._mitglied(gruppe, self.vk2).gewicht = falsch

    def test_last_gleichstand_aeltester(self):
        liste = self._liste(zuordnung_art='n_zu_m')
        gruppe = self._gruppe(liste, self.vk1 | self.vk2 | self.vk3, self.agent1, verteilung='last')
        m1, m2, m3 = (self._mitglied(gruppe, vk) for vk in (self.vk1, self.vk2, self.vk3))
        jetzt = fields.Datetime.now()
        m1.letzte_zuteilung = jetzt - datetime.timedelta(hours=1)
        m2.letzte_zuteilung = jetzt - datetime.timedelta(hours=2)
        m3.letzte_zuteilung = jetzt - datetime.timedelta(hours=3)
        self._offene(self.vk3, 1)  # vk3 hat mehr offene: trotz ältester Zuteilung nicht dran
        self.assertEqual(liste._verkaeufer_fuer(self.agent1)[0], self.vk2)
        self.assertGreater(m2.letzte_zuteilung, m1.letzte_zuteilung)
        self.assertEqual(liste._verkaeufer_fuer(self.agent1)[0], self.vk1)
        # Nie zugeteilt (leer) kommt zuerst, bei gleichem Stand die kleinste ID
        (m1 | m2).letzte_zuteilung = False
        self.assertEqual(liste._verkaeufer_fuer(self.agent1)[0], min(m1, m2, key=lambda m: m.id).user_id)

    def test_nimmt_keine_leads_uebersprungen(self):
        liste = self._liste(zuordnung_art='n_zu_m')
        for verteilung in ('zufall', 'reihum', 'last'):
            gruppe = self._gruppe(liste, self.vk1 | self.vk2, self.agent1, verteilung=verteilung)
            self._mitglied(gruppe, self.vk1).nimmt_leads = False
            for _i in range(5):
                self.assertEqual(liste._verkaeufer_fuer(self.agent1), (self.vk2, False), verteilung)
            gruppe.unlink()

    def test_keiner_verfuegbar_agent_selbst_mit_hinweis(self):
        liste = self._liste(zuordnung_art='n_zu_m', verwalter_ids=[(6, 0, self.manager.ids)])
        # Keine Gruppe und keine Standardgruppe
        verkaeufer, hinweis = liste._verkaeufer_fuer(self.agent1)
        self.assertEqual(verkaeufer, self.agent1)
        self.assertTrue(hinweis)
        # Gruppe, aber niemand nimmt Leads an
        gruppe = self._gruppe(liste, self.vk1, self.agent1)
        self._mitglied(gruppe, self.vk1).nimmt_leads = False
        verkaeufer, hinweis = liste._verkaeufer_fuer(self.agent1)
        self.assertEqual(verkaeufer, self.agent1)
        self.assertTrue(hinweis)

        # Beim Buchen: Agent wird Verkäufer, die Verwalter bekommen einen festen Hinweis
        eintrag = self._geholt(liste)
        lead = eintrag.lead_id
        self._buchen(eintrag, 'interesse', notiz=NOTIZ)
        self.assertEqual(lead.user_id, self.agent1)
        hinweis_nachricht = lead.message_ids.filtered(lambda m: self.manager.partner_id in m.partner_ids)
        self.assertEqual(len(hinweis_nachricht), 1)
        self.assertIn(liste.name, str(hinweis_nachricht.body))
        self.assertNotIn(NOTIZ, str(hinweis_nachricht.body))
        self.assertTrue(self.env['mail.notification'].search_count([
            ('mail_message_id', '=', hinweis_nachricht.id), ('res_partner_id', '=', self.manager.partner_id.id)]))
        aktivitaet = lead.activity_ids.filtered(lambda x: x.user_id == self.agent1)
        self.assertEqual(aktivitaet.summary, f'New lead from {self.agent1.name}')
        self.assertNotIn(NOTIZ, str(aktivitaet.note))

    def test_standardgruppe_fuer_agenten_ohne_gruppe(self):
        liste = self._liste(zuordnung_art='n_zu_m')
        self._gruppe(liste, self.vk1, self.agent1)
        standard = self._gruppe(liste, self.vk2)
        self.assertTrue(standard.ist_standard)
        self.assertEqual(liste._verkaeufer_fuer(self.agent2), (self.vk2, False))
        self.assertEqual(liste._verkaeufer_fuer(self.agent1), (self.vk1, False))

    def test_agent_in_zwei_gruppen_abgelehnt(self):
        liste = self._liste(zuordnung_art='n_zu_m')
        self._gruppe(liste, self.vk1, self.agent1)
        with self.assertRaises(ValidationError):
            self._gruppe(liste, self.vk2, self.agent1 | self.agent2)
        zweite = self._gruppe(liste, self.vk2, self.agent2)
        with self.assertRaises(ValidationError):
            zweite.agent_ids = [(4, self.agent1.id)]
        # In einer anderen Liste darf der Agent wieder in einer Gruppe stehen
        andere = self._liste(zuordnung_art='n_zu_m')
        self._gruppe(andere, self.vk1, self.agent1)
        # Höchstens eine Standardgruppe je Liste (Gruppe ohne Agenten gilt als Standard)
        self._gruppe(liste, self.vk1)
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.env.cr.savepoint():
            self._gruppe(liste, self.vk2)
            self.env.flush_all()
        # Ein Verkäufer steht je Gruppe nur einmal
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.env.cr.savepoint():
            zweite.mitglied_ids = [(0, 0, {'user_id': self.vk2.id})]
            self.env.flush_all()

    def test_vorhandener_verkaeufer_bleibt(self):
        liste = self._liste(zuordnung_art='n_zu_m')
        gruppe = self._gruppe(liste, self.vk1, self.agent1 | self.agent2, verteilung='reihum')
        eintrag = self._geholt(liste)
        lead = eintrag.lead_id
        # Vorgang bekommt während des Gesprächs einen Verkäufer (K3: fremder Verkäufer)
        lead.user_id = self.vk2
        self._buchen(eintrag, 'interesse', self._protokoll(eintrag, ergebnis='erreicht'), notiz=NOTIZ)
        self.assertEqual(lead.user_id, self.vk2)
        aktivitaet = lead.activity_ids.filtered(lambda x: x.user_id == self.vk2)
        self.assertEqual(aktivitaet.summary, f'New lead from {self.agent1.name}')
        self.assertFalse(lead.activity_ids.filtered(lambda x: x.user_id == self.vk1))
        # Keine Zuteilung verbraucht
        self.assertFalse(self._mitglied(gruppe, self.vk1).letzte_zuteilung)
        self.assertFalse(gruppe.rr_zeiger)

    def test_dynamisch_zufall_aus_liste(self):
        liste = self._liste(zuordnung_art='dynamisch')
        gruppe = self._gruppe(liste, self.vk1 | self.vk2)
        self.assertTrue(gruppe.ist_standard)
        gezogen = {liste._verkaeufer_fuer(agent)[0] for agent in (self.agent1, self.agent2) * 20}
        self.assertEqual(gezogen, {self.vk1, self.vk2})
        # Zufall aus dem Betriebssystem (nicht vorhersagbar), gezogen aus den verfügbaren Verkäufern
        with patch.object(random.SystemRandom, 'choice', side_effect=lambda folge: folge[-1]) as wahl:
            self.assertEqual(liste._verkaeufer_fuer(self.agent1), (self.vk2, False))
        self.assertEqual(len(wahl.call_args.args[0]), 2)

    def test_art_agent_selbst_ohne_hinweis(self):
        liste = self._liste()
        self.assertEqual(liste.zuordnung_art, 'agent')
        self._gruppe(liste, self.vk1)  # bleibt ohne Wirkung, solange die Art „Agent selbst“ ist
        self.assertEqual(liste._verkaeufer_fuer(self.agent1), (self.agent1, False))

    def test_rechte_gruppen_nur_manager(self):
        liste = self._liste(zuordnung_art='n_zu_m')
        gruppe = self._gruppe(liste, self.vk1, self.agent1)
        with self.assertRaises(AccessError):
            gruppe.with_user(self.agent1).read(['name'])
        with self.assertRaises(AccessError):
            self._mitglied(gruppe, self.vk1).with_user(self.agent1).read(['gewicht'])
        neu = self.env[GRUPPE].with_user(self.manager).create({'liste_id': liste.id, 'name': 'Vom Manager'})
        neu.with_user(self.manager).write({'mitglied_ids': [(0, 0, {'user_id': self.vk2.id})]})
        # Mehrfirmen: Gruppen anderer Firmen sind unsichtbar
        firma = self.env['res.company'].create({'name': 'Zuordnung Fremdfirma Rechte'})
        fremd = self._liste(company_id=firma.id, zuordnung_art='n_zu_m')
        fremde_gruppe = self._gruppe(fremd, self.vk1)
        self.assertFalse(self.env[GRUPPE].with_user(self.manager).search([('id', '=', fremde_gruppe.id)]))

    def test_verkaeufer_ohne_crm_recht_uebersprungen(self):
        ohne = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Zuordnung ohne CRM', 'login': 'wb_voip_kampagne_zu_ohne',
            'group_ids': [(6, 0, self.env.ref('base.group_user').ids)]})
        # Auswahl im Formular nur Vertriebsbenutzer
        Mitglied = self.env['wb.voip.kampagne.gruppe_vk']
        domain = Mitglied._fields['user_id'].domain(Mitglied)
        waehlbar = self.env['res.users'].search(domain + [('id', 'in', (ohne | self.vk1).ids)])
        self.assertEqual(waehlbar, self.vk1)
        liste = self._liste(zuordnung_art='n_zu_m')
        gruppe = self._gruppe(liste, ohne | self.vk1, self.agent1, verteilung='reihum')
        for _i in range(3):
            self.assertEqual(liste._verkaeufer_fuer(self.agent1), (self.vk1, False))
        # Verliert der letzte Verkäufer das Recht: Agent selbst und Hinweis
        self._mitglied(gruppe, self.vk1).user_id.write(
            {'group_ids': [(3, self.env.ref('sales_team.group_sale_salesman').id)]})
        verkaeufer, hinweis = liste._verkaeufer_fuer(self.agent1)
        self.assertEqual(verkaeufer, self.agent1)
        self.assertTrue(hinweis)

    def test_vorhandener_verkaeufer_ohne_recht(self):
        ohne = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Zuordnung Alt ohne CRM', 'login': 'wb_voip_kampagne_zu_alt',
            'group_ids': [(6, 0, self.env.ref('base.group_user').ids)]})
        liste = self._liste(zuordnung_art='n_zu_m', verwalter_ids=[(6, 0, self.manager.ids)])
        self._gruppe(liste, self.vk1, self.agent1)
        for fremd, vorbereiten in ((ohne, None), (self.vk2, lambda: self.vk2.write({'active': False}))):
            eintrag = self._geholt(liste)
            lead = eintrag.lead_id
            lead.user_id = fremd
            if vorbereiten:
                vorbereiten()
            self._buchen(eintrag, 'interesse', notiz=NOTIZ)
            # Buchung gelingt, Verkäufer bleibt, Aktivität an den Agenten, Hinweis an die Verwalter
            self.assertEqual(eintrag.zustand, 'zugeordnet', fremd.name)
            self.assertEqual(lead.user_id, fremd)
            self.assertEqual(lead.activity_ids.user_id, self.agent1, fremd.name)
            hinweis = lead.message_ids.filtered(lambda m: self.manager.partner_id in m.partner_ids)
            self.assertEqual(len(hinweis), 1, fremd.name)
            self.assertIn(fremd.name, str(hinweis.body))
            self.assertNotIn(NOTIZ, str(hinweis.body))


@tagged('post_install', '-at_install')
class TestZuordnungParallel(TransactionCase):
    """Two bookings assign sellers of one group at the same time, each in its own database transaction.

    Same set-up as ``TestHolenParallel``: committed data, removed again in the cleanup.
    """

    LOGINS = ('wb_voip_kampagne_zpar_a', 'wb_voip_kampagne_zpar_v1', 'wb_voip_kampagne_zpar_v2')
    PRAEFIX = 'Zuordnung Parallel'

    def setUp(self):
        super().setUp()
        lizenz = patch.object(type(self.env['wb.license.client']), 'check_license',
                              return_value=SimpleNamespace(is_valid=True, max_users=0, user_message=''))
        lizenz.start()
        self.addCleanup(lizenz.stop)

    def _cursor(self):
        cr = self.registry.cursor()
        cr.execute("SET LOCAL lock_timeout = '10s'")
        return cr

    def _aufraeumen(self):
        with self._cursor() as cr:
            env = api.Environment(cr, api.SUPERUSER_ID, {'active_test': False})
            env[LISTE].search([('name', '=', self.PRAEFIX)]).unlink()
            benutzer = env['res.users'].search([('login', 'in', self.LOGINS)])
            partner = benutzer.partner_id
            benutzer.unlink()
            partner.unlink()
            cr.commit()

    def _daten_anlegen(self, verteilung='reihum'):
        self._aufraeumen()
        self.addCleanup(self._aufraeumen)
        with self._cursor() as cr:
            env = api.Environment(cr, api.SUPERUSER_ID, {'lang': 'en_US'})
            basis = env.ref('base.group_user')
            agent, vk1, vk2 = env['res.users'].with_context(no_reset_password=True).create([
                {'name': f'{self.PRAEFIX} {login[-2:]}', 'login': login,
                 'group_ids': [(6, 0, (basis | env.ref(gruppe)).ids)]}
                for login, gruppe in zip(self.LOGINS, ('wb_voip_kampagne.group_agent',
                                                       'sales_team.group_sale_salesman',
                                                       'sales_team.group_sale_salesman'))])
            liste = env[LISTE].create({
                'name': self.PRAEFIX, 'filter_domain': False, 'zuordnung_art': 'n_zu_m',
                'agent_ids': [(6, 0, agent.ids)],
                'gruppe_ids': [(0, 0, {'name': self.PRAEFIX, 'verteilung': verteilung,
                                       'agent_ids': [(6, 0, agent.ids)],
                                       'mitglied_ids': [(0, 0, {'user_id': vk1.id}),
                                                        (0, 0, {'user_id': vk2.id})]})],
            })
            cr.commit()
            return {'liste': liste.id, 'agent': agent.id, 'vk': {vk1.id, vk2.id}}

    def _zuordnen(self, env, daten):
        verkaeufer, _hinweis = env[LISTE].browse(daten['liste'])._verkaeufer_fuer(
            env['res.users'].browse(daten['agent']))
        return verkaeufer.id

    def test_reihum_parallel(self):
        daten = self._daten_anlegen()
        with self._cursor() as cr_x, self._cursor() as cr_y:
            env_x = api.Environment(cr_x, api.SUPERUSER_ID, {})
            env_y = api.Environment(cr_y, api.SUPERUSER_ID, {})
            try:
                vk_x = self._zuordnen(env_x, daten)
                # X hält die Gruppe gesperrt: Y bekommt sofort LockNotAvailable statt denselben Verkäufer
                with self.assertRaises(LockNotAvailable), mute_logger('odoo.sql_db'):
                    self._zuordnen(env_y, daten)
                cr_y.rollback()
                cr_x.commit()
                # Wiederholung wie bei Odoos RPC: Y sieht den Zeiger von X und nimmt den nächsten
                vk_y = self._zuordnen(env_y, daten)
            finally:
                cr_x.rollback()
                cr_y.rollback()
        self.assertEqual({vk_x, vk_y}, daten['vk'])

    def _nach_commit(self, verteilung):
        """Y's snapshot is older than X's commit: Y must fail and, retried, take the other seller."""
        daten = self._daten_anlegen(verteilung)
        with self._cursor() as cr_x, self._cursor() as cr_y:
            env_x = api.Environment(cr_x, api.SUPERUSER_ID, {})
            env_y = api.Environment(cr_y, api.SUPERUSER_ID, {})
            try:
                # Y liest zuerst etwas: sein Snapshot (REPEATABLE READ) steht damit fest
                self.assertTrue(env_y[LISTE].browse(daten['liste']).name)
                vk_x = self._zuordnen(env_x, daten)
                cr_x.commit()
                # Ohne Schreiben der Gruppenzeile zählte Y aus dem alten Stand und nähme denselben
                with self.assertRaises(SerializationFailure), mute_logger('odoo.sql_db'):
                    self._zuordnen(env_y, daten)
                cr_y.rollback()
                vk_y = self._zuordnen(env_y, daten)
            finally:
                cr_x.rollback()
                cr_y.rollback()
        self.assertEqual({vk_x, vk_y}, daten['vk'])

    def test_reihum_nach_commit_wiederholt(self):
        self._nach_commit('reihum')

    def test_last_nach_commit_wiederholt(self):
        self._nach_commit('last')

    def test_zufall_nach_commit_scheitert(self):
        daten = self._daten_anlegen('zufall')
        with self._cursor() as cr_x, self._cursor() as cr_y:
            env_x = api.Environment(cr_x, api.SUPERUSER_ID, {})
            env_y = api.Environment(cr_y, api.SUPERUSER_ID, {})
            try:
                self.assertTrue(env_y[LISTE].browse(daten['liste']).name)
                self._zuordnen(env_x, daten)
                cr_x.commit()
                # Auch Zufall schreibt die Gruppe: letzte Zuteilung aus altem Stand wird wiederholt
                with self.assertRaises(SerializationFailure), mute_logger('odoo.sql_db'):
                    self._zuordnen(env_y, daten)
            finally:
                cr_x.rollback()
                cr_y.rollback()
