from unittest.mock import patch

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import WbVoipCase

EINTRAG_SCHLUESSEL = {
    'id', 'name', 'art', 'farbe', 'ziel', 'partner_id', 'kollege_user_id', 'nebenstelle', 'gueltig', 'global_',
    'hinweis'}
GRUPPEN_SCHLUESSEL = {'id', 'name', 'farbe', 'global_', 'dynamisch', 'eintraege'}


class FavoritCase(WbVoipCase):
    """Shared setup: colleague B on the same PBX, a contact with a fictitious number."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user_b.write({'wb_voip_anlage_id': cls.anlage.id, 'wb_voip_sip_benutzer': '101'})
        cls.kontakt = cls.env['res.partner'].create({
            'name': 'Favorit Kontakt', 'phone': '+49 30 23125 101'})
        cls.Favorit = cls.env['wb.voip.favorit']
        cls.Gruppe = cls.env['wb.voip.favorit.gruppe']

    def _favoriten(self, user):
        return self.env['res.users'].with_user(user).wb_voip_favoriten()

    def _gruppe(self, ergebnis, name):
        return next(g for g in ergebnis['gruppen'] if g['name'] == name)


@tagged('wb_voip', 'post_install', '-at_install')
class TestFavorit(FavoritCase):
    """Favourites: own or global, targets, rights, limits and the RPC for the softphone."""

    def test_eigene_unsichtbar_fuer_andere(self):
        eigener = self.Favorit.with_user(self.user_a).create({
            'art': 'nummer', 'nummer': '+49 30 23125 107', 'name': 'Privat A'})
        self.assertEqual(eigener.user_id, self.user_a)
        self.assertFalse(self.Favorit.with_user(self.user_b).search([('id', '=', eigener.id)]))
        self.assertFalse(self.Favorit.with_user(self.user_manager).search([('id', '=', eigener.id)]))
        for fremder in (self.user_b, self.user_manager):
            with self.subTest(user=fremder.login):
                with self.assertRaises(AccessError):
                    eigener.with_user(fremder).write({'name': 'Gekapert'})
                with self.assertRaises(AccessError):
                    eigener.with_user(fremder).unlink()
        self.assertFalse([g for g in self._favoriten(self.user_b)['gruppen']])

    def test_globaler_favorit_nur_manager(self):
        globaler = self.Favorit.with_user(self.user_manager).create({
            'art': 'nummer', 'nummer': '+49 30 23125 108', 'name': 'Zentrale', 'global_': True})
        self.assertFalse(globaler.user_id)
        self.assertEqual(self.Favorit.with_user(self.user_a).search([('id', '=', globaler.id)]), globaler)
        with self.assertRaises(AccessError):
            globaler.with_user(self.user_a).write({'name': 'Anders'})
        with self.assertRaises(AccessError):
            self.Favorit.with_user(self.user_a).create({
                'art': 'nummer', 'nummer': '+49 30 23125 109', 'global_': True})
        with self.assertRaises(AccessError):
            self.Favorit.with_user(self.user_a).create({
                'art': 'nummer', 'nummer': '+49 30 23125 109', 'global_': True, 'user_id': False})

    def test_besitzer_nicht_aenderbar(self):
        eigener = self.Favorit.with_user(self.user_a).create({'art': 'nummer', 'nummer': '+49 30 23125 107'})
        with self.assertRaises(UserError):
            eigener.with_user(self.user_a).write({'user_id': self.user_b.id})
        with self.assertRaises(UserError):
            eigener.with_user(self.user_a).write({'global_': True})
        # Unveränderte Werte (Formular) stören nicht
        eigener.with_user(self.user_a).write({'user_id': self.user_a.id, 'name': 'Neu'})

    def test_ziel_pflicht(self):
        Favorit = self.Favorit.with_user(self.user_a)
        for werte in ({'art': 'kontakt'}, {'art': 'kollege'}, {'art': 'nummer'},
                      {'art': 'nummer', 'nummer': 'abc'}, {'art': 'nummer', 'nummer': '1' * 40}):
            with self.subTest(werte=werte), self.assertRaises(ValidationError):
                Favorit.create(werte)
        favorit = Favorit.create({'art': 'kontakt', 'partner_id': self.kontakt.id})
        with self.assertRaises(ValidationError):
            favorit.write({'art': 'kollege'})

    def test_farbe_grenzen(self):
        Favorit = self.Favorit.with_user(self.user_a)
        for farbe in (-1, 12):
            with self.subTest(farbe=farbe), self.assertRaises(ValidationError):
                Favorit.create({'art': 'nummer', 'nummer': '+49 30 23125 107', 'farbe': farbe})
        Favorit.create({'art': 'nummer', 'nummer': '+49 30 23125 107', 'farbe': 11})

    def test_unlesbarer_kontakt_abgelehnt(self):
        fremdfirma = self.env['res.company'].create({'name': 'Favorit Fremdfirma'})
        geheim = self.env['res.partner'].create({
            'name': 'Geheim', 'phone': '+49 30 23125 110', 'company_id': fremdfirma.id})
        with self.assertRaises(AccessError):
            self.Favorit.with_user(self.user_a).create({'art': 'kontakt', 'partner_id': geheim.id})

    def test_favorit_in_fremde_gruppe(self):
        gruppe_b = self.Gruppe.with_user(self.user_b).create({'name': 'Von B'})
        # Fremde Gruppe: schon das Verknüpfen scheitert am Leserecht
        with self.assertRaises(AccessError):
            self.Favorit.with_user(self.user_a).create({
                'art': 'nummer', 'nummer': '+49 30 23125 107', 'gruppe_ids': [(6, 0, gruppe_b.ids)]})
        # Globaler Favorit nur in globale Gruppen
        gruppe_m = self.Gruppe.with_user(self.user_manager).create({'name': 'Eigene des Managers'})
        with self.assertRaises(ValidationError):
            self.Favorit.with_user(self.user_manager).create({
                'art': 'nummer', 'nummer': '+49 30 23125 107', 'global_': True,
                'gruppe_ids': [(6, 0, gruppe_m.ids)]})
        # Nicht in dynamische Gruppen
        dynamisch = self.Gruppe.with_user(self.user_manager).create({
            'name': 'Alle Kollegen', 'global_': True, 'art': 'dynamisch', 'quelle': 'kollegen'})
        with self.assertRaises(ValidationError):
            self.Favorit.with_user(self.user_a).create({
                'art': 'nummer', 'nummer': '+49 30 23125 107', 'gruppe_ids': [(6, 0, dynamisch.ids)]})
        # Als Superuser verknüpft (ohne Leseprüfung) greift die Prüfung am Favoriten
        with self.assertRaises(ValidationError):
            self.Favorit.create({
                'art': 'nummer', 'nummer': '+49 30 23125 107', 'user_id': self.user_a.id,
                'gruppe_ids': [(6, 0, gruppe_b.ids)]})
        # Erlaubt: eigene und sichtbare globale Gruppe
        gruppe_a = self.Gruppe.with_user(self.user_a).create({'name': 'Von A'})
        global_ = self.Gruppe.with_user(self.user_manager).create({'name': 'Für alle', 'global_': True})
        self.Favorit.with_user(self.user_a).create({
            'art': 'nummer', 'nummer': '+49 30 23125 107',
            'gruppe_ids': [(6, 0, (gruppe_a | global_).ids)]})
        # Eine manuelle Gruppe mit Favoriten wird nicht nachträglich dynamisch
        with self.assertRaises(ValidationError):
            global_.with_user(self.user_manager).write({'art': 'dynamisch', 'quelle': 'kollegen'})
        # Globale Gruppe, die A nicht sieht: abgelehnt
        verborgen = self.Gruppe.with_user(self.user_manager).create({
            'name': 'Nur Manager', 'global_': True,
            'group_ids': [(6, 0, self.env.ref('wb_voip.group_wb_voip_manager').ids)]})
        with self.assertRaises(AccessError):
            self.Favorit.with_user(self.user_a).create({
                'art': 'nummer', 'nummer': '+49 30 23125 107', 'gruppe_ids': [(6, 0, verborgen.ids)]})

    def test_grenzen(self):
        Favorit = self.Favorit.with_user(self.user_a)
        Favorit.create([{'art': 'nummer', 'nummer': '+49 30 23125 %03d' % i} for i in range(100)])
        with self.assertRaises(ValidationError):
            Favorit.create({'art': 'nummer', 'nummer': '+49 30 23125 111'})
        # Globale Favoriten zählen nicht mit
        self.Favorit.with_user(self.user_manager).create({
            'art': 'nummer', 'nummer': '+49 30 23125 111', 'global_': True})

    def test_ohne_favoriten_leer(self):
        self.assertEqual(self._favoriten(self.user_a), {'gruppen': []})

    def test_nur_voip_benutzer(self):
        ohne = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Ohne VoIP', 'login': 'wb_voip_fav_ohne',
            'group_ids': [(6, 0, self.env.ref('base.group_user').ids)]})
        with self.assertRaises(AccessError):
            self._favoriten(ohne)

    def test_rpc_reihenfolge_und_schluessel(self):
        a = self.user_a
        eigene = self.Gruppe.with_user(a).create({'name': 'Meine', 'farbe': 3})
        globale = self.Gruppe.with_user(self.user_manager).create({'name': 'Zentral', 'global_': True})
        Favorit = self.Favorit.with_user(a)
        Favorit.create({'art': 'kontakt', 'partner_id': self.kontakt.id,
                        'gruppe_ids': [(6, 0, eigene.ids)], 'farbe': 2})
        Favorit.create({'art': 'kollege', 'kollege_user_id': self.user_b.id,
                        'gruppe_ids': [(6, 0, globale.ids)]})
        Favorit.create({'art': 'nummer', 'nummer': '+49 30 23125 112', 'name': 'Ohne Gruppe'})
        ergebnis = self._favoriten(a)
        self.assertEqual([g['name'] for g in ergebnis['gruppen']], ['Meine', 'Zentral', 'General'])
        for gruppe in ergebnis['gruppen']:
            self.assertEqual(set(gruppe), GRUPPEN_SCHLUESSEL)
            for eintrag in gruppe['eintraege']:
                self.assertEqual(set(eintrag), EINTRAG_SCHLUESSEL)
        meine = self._gruppe(ergebnis, 'Meine')
        self.assertEqual((meine['farbe'], meine['global_'], meine['dynamisch']), (3, False, False))
        kontakt = meine['eintraege'][0]
        self.assertEqual(
            {k: kontakt[k] for k in ('name', 'art', 'farbe', 'ziel', 'partner_id', 'kollege_user_id',
                                     'nebenstelle', 'gueltig', 'hinweis')},
            {'name': 'Favorit Kontakt', 'art': 'kontakt', 'farbe': 2, 'ziel': '+49 30 23125 101',
             'partner_id': self.kontakt.id, 'kollege_user_id': False, 'nebenstelle': False,
             'gueltig': True, 'hinweis': False})
        self.assertTrue(kontakt['id'])
        kollege = self._gruppe(ergebnis, 'Zentral')['eintraege'][0]
        self.assertEqual((kollege['name'], kollege['ziel'], kollege['nebenstelle'], kollege['kollege_user_id'],
                          kollege['partner_id'], kollege['gueltig']),
                         ('VoIP Benutzer B', '101', '101', self.user_b.id, False, True))
        self.assertFalse(kontakt['global_'])
        self.assertFalse(kollege['global_'])  # eigener Favorit in einer globalen Gruppe
        allgemein = self._gruppe(ergebnis, 'General')
        self.assertEqual((allgemein['id'], allgemein['global_'], allgemein['dynamisch']), (False, False, False))
        self.assertEqual([(e['name'], e['ziel']) for e in allgemein['eintraege']],
                         [('Ohne Gruppe', '+49 30 23125 112')])
        # B sieht weder die Gruppe noch die Favoriten von A, wohl aber die (leere) globale Gruppe
        self.assertEqual([(g['name'], g['eintraege']) for g in self._favoriten(self.user_b)['gruppen']],
                         [('Zentral', [])])

    def test_globaler_favorit_in_allgemein_traegt_global_kennzeichen(self):
        """Entries expose ``global_`` so the browser can hide the edit button of global favourites."""
        self.Favorit.with_user(self.user_manager).create({
            'art': 'nummer', 'nummer': '+49 30 23125 108', 'name': 'Zentrale', 'global_': True})
        allgemein = self._gruppe(self._favoriten(self.user_a), 'General')
        self.assertFalse(allgemein['global_'])
        self.assertEqual([(e['name'], e['global_']) for e in allgemein['eintraege']], [('Zentrale', True)])

    def test_globaler_favorit_in_verborgener_gruppe_unsichtbar(self):
        """A global favourite whose only group is hidden from the reader is invisible to him."""
        verborgen = self.Gruppe.with_user(self.user_manager).create({
            'name': 'Nur Manager', 'global_': True,
            'group_ids': [(6, 0, self.env.ref('wb_voip.group_wb_voip_manager').ids)]})
        favorit = self.Favorit.with_user(self.user_manager).create({
            'art': 'nummer', 'nummer': '+49 30 23125 108', 'name': 'Zentrale', 'global_': True,
            'gruppe_ids': [(6, 0, verborgen.ids)]})
        self.assertFalse(self.Favorit.with_user(self.user_a).search([('id', '=', favorit.id)]))
        with self.assertRaises(AccessError):
            favorit.with_user(self.user_a).read(['nummer'])
        self.assertEqual(self._favoriten(self.user_a), {'gruppen': []})
        self.assertEqual(
            [(g['name'], [e['name'] for e in g['eintraege']])
             for g in self._favoriten(self.user_manager)['gruppen']],
            [('Nur Manager', ['Zentrale'])])
        # Auch nicht über eine zusätzliche sichtbare Gruppe einer anderen Rolle
        sondergruppe = self.env['res.groups'].create({'name': 'Favoriten Sonder'})
        andere = self.Gruppe.with_user(self.user_manager).create({
            'name': 'Sonder', 'global_': True, 'group_ids': [(6, 0, sondergruppe.ids)]})
        favorit.with_user(self.user_manager).write({'gruppe_ids': [(4, andere.id)]})
        self.assertFalse(self.Favorit.with_user(self.user_a).search([('id', '=', favorit.id)]))
        # Ist eine der Gruppen sichtbar, sieht A den Favoriten dort
        self.user_a.write({'group_ids': [(4, sondergruppe.id)]})
        self.assertEqual(self.Favorit.with_user(self.user_a).search([('id', '=', favorit.id)]), favorit)
        self.assertEqual(
            [(g['name'], [e['name'] for e in g['eintraege']]) for g in self._favoriten(self.user_a)['gruppen']],
            [('Sonder', ['Zentrale'])])

    def test_globaler_favorit_ohne_gruppe_unter_allgemein(self):
        self.Favorit.with_user(self.user_manager).create({
            'art': 'nummer', 'nummer': '+49 30 23125 108', 'name': 'Zentrale', 'global_': True})
        for leser in (self.user_a, self.user_b, self.user_manager):
            with self.subTest(leser=leser.login):
                self.assertEqual(
                    [(g['name'], [e['name'] for e in g['eintraege']]) for g in self._favoriten(leser)['gruppen']],
                    [('General', ['Zentrale'])])

    def test_ungueltige_ziele_ohne_fehler(self):
        a = self.user_a
        archiviert = self.env['res.partner'].create({'name': 'Archiviert', 'phone': '+49 30 23125 113'})
        geloescht = self.env['res.partner'].create({'name': 'Gelöscht', 'phone': '+49 30 23125 114'})
        ohne_nummer = self.env['res.partner'].create({'name': 'Ohne Nummer'})
        Users = self.env['res.users'].with_context(no_reset_password=True)
        gruppen = [self.env.ref('base.group_user').id, self.env.ref('wb_voip.group_wb_voip_user').id]
        deaktiviert = Users.create({
            'name': 'Deaktiviert', 'login': 'wb_voip_fav_deak', 'group_ids': [(6, 0, gruppen)],
            'wb_voip_anlage_id': self.anlage.id, 'wb_voip_sip_benutzer': '150'})
        ohne_nebenstelle = Users.create({
            'name': 'Ohne Nebenstelle', 'login': 'wb_voip_fav_ohne_nst', 'group_ids': [(6, 0, gruppen)]})
        andere_anlage = self.env['wb.voip.anlage'].create({
            'name': 'Andere', 'modus': 'test', 'ws_url': 'wss://andere.test/ws', 'sip_domain': 'andere.test'})
        fremd = Users.create({
            'name': 'Andere Anlage', 'login': 'wb_voip_fav_fremd', 'group_ids': [(6, 0, gruppen)],
            'wb_voip_anlage_id': andere_anlage.id, 'wb_voip_sip_benutzer': '100'})
        geloeschter_kollege = Users.create({
            'name': 'Gelöschter Kollege', 'login': 'wb_voip_fav_weg', 'group_ids': [(6, 0, gruppen)],
            'wb_voip_anlage_id': self.anlage.id, 'wb_voip_sip_benutzer': '151'})
        Favorit = self.Favorit.with_user(a)
        Favorit.create([
            {'art': 'kontakt', 'partner_id': archiviert.id, 'sequence': 1},
            {'art': 'kontakt', 'partner_id': geloescht.id, 'sequence': 2},
            {'art': 'kontakt', 'partner_id': ohne_nummer.id, 'sequence': 3},
            {'art': 'kollege', 'kollege_user_id': deaktiviert.id, 'sequence': 4},
            {'art': 'kollege', 'kollege_user_id': ohne_nebenstelle.id, 'sequence': 5},
            {'art': 'kollege', 'kollege_user_id': fremd.id, 'sequence': 6},
            {'art': 'kollege', 'kollege_user_id': geloeschter_kollege.id, 'sequence': 7},
        ])
        archiviert.active = False
        geloescht.unlink()
        deaktiviert.active = False
        geloeschter_kollege.unlink()
        eintraege = self._gruppe(self._favoriten(a), 'General')['eintraege']
        self.assertEqual(len(eintraege), 7)
        for eintrag in eintraege:
            with self.subTest(eintrag=eintrag['name']):
                self.assertFalse(eintrag['gueltig'])
                self.assertTrue(eintrag['hinweis'])
                self.assertFalse(eintrag['ziel'])
        self.assertEqual([e['name'] for e in eintraege], [
            'Archiviert', 'Contact', 'Ohne Nummer', 'Deaktiviert', 'Ohne Nebenstelle', 'Andere Anlage',
            'Colleague'])
        # Kollegen: ein neutraler Hinweis, kein Grund (deaktiviert, ohne Nebenstelle, andere Anlage)
        self.assertEqual({e['hinweis'] for e in eintraege[3:6]}, {'Not available as colleague.'})

    def test_kontakt_ohne_leserecht_im_rpc(self):
        """A global contact favourite the reader cannot read reveals neither name nor number."""
        fremdfirma = self.env['res.company'].create({'name': 'Favorit Fremdfirma'})
        self.user_manager.write({'company_ids': [(4, fremdfirma.id)]})
        geheim = self.env['res.partner'].create({
            'name': 'Geheimkunde', 'phone': '+49 30 23125 110', 'company_id': fremdfirma.id})
        self.Favorit.with_user(self.user_manager).with_context(
            allowed_company_ids=[self.env.company.id, fremdfirma.id]).create({
                'art': 'kontakt', 'partner_id': geheim.id, 'global_': True})
        eintrag = self._gruppe(self._favoriten(self.user_a), 'General')['eintraege'][0]
        self.assertEqual((eintrag['name'], eintrag['ziel'], eintrag['partner_id'], eintrag['gueltig']),
                         ('Contact', False, False, False))
        self.assertTrue(eintrag['hinweis'])

    def test_nummernfeld_mit_gruppensperre_bricht_die_liste_nicht(self):
        """A group-restricted number field is skipped instead of failing the whole favourites list."""
        self.Favorit.with_user(self.user_a).create({'art': 'kontakt', 'partner_id': self.kontakt.id})
        felder = type(self.env['res.partner'])._fields
        with patch.object(felder['phone'], 'groups', 'wb_voip.group_wb_voip_manager'):
            ergebnis = self._favoriten(self.user_a)
        eintrag = self._gruppe(ergebnis, 'General')['eintraege'][0]
        self.assertEqual((eintrag['partner_id'], eintrag['ziel'], eintrag['gueltig']),
                         (self.kontakt.id, False, False))

    def test_anzeigename(self):
        favorit = self.Favorit.with_user(self.user_a).create({'art': 'kontakt', 'partner_id': self.kontakt.id})
        self.assertEqual(favorit.display_name, 'Favorit Kontakt')
        favorit.name = 'Mein Kunde'
        self.assertEqual(favorit.display_name, 'Mein Kunde')


@tagged('wb_voip', 'post_install', '-at_install')
class TestFavoritUebergabe(FavoritCase):
    """Transfer mode for favourites: own setting of each user."""

    def test_standard_rueckfrage(self):
        self.assertEqual(self.user_a.wb_voip_favorit_uebergabe, 'rueckfrage')

    def test_selbst_schreibbar(self):
        a = self.user_a.with_user(self.user_a)
        a.write({'wb_voip_favorit_uebergabe': 'rueckfrage'})
        self.assertEqual(a.read(['wb_voip_favorit_uebergabe'])[0]['wb_voip_favorit_uebergabe'], 'rueckfrage')
        with self.assertRaises(AccessError):
            self.user_a.with_user(self.user_b).write({'wb_voip_favorit_uebergabe': 'blind'})

    def test_bei_annahme_waehlbar_standard_bleibt_rueckfrage(self):
        a = self.user_a.with_user(self.user_a)
        a.write({'wb_voip_favorit_uebergabe': 'bei_annahme'})
        self.assertEqual(a.wb_voip_favorit_uebergabe, 'bei_annahme')
        self.assertEqual(self.user_b.wb_voip_favorit_uebergabe, 'rueckfrage')
        with self.assertRaises(Exception):
            self.user_a.write({'wb_voip_favorit_uebergabe': 'unbekannt'})

    def test_wartezeit_standard_und_grenzen(self):
        self.assertEqual(self.user_a.wb_voip_uebergabe_wartezeit, 20)
        a = self.user_a.with_user(self.user_a)
        for gut in (5, 120):
            a.write({'wb_voip_uebergabe_wartezeit': gut})
            self.assertEqual(a.wb_voip_uebergabe_wartezeit, gut)
        for schlecht in (4, 121, 0, -1):
            with self.assertRaises(ValidationError), self.cr.savepoint():
                a.write({'wb_voip_uebergabe_wartezeit': schlecht})

    def test_wartezeit_nur_selbst_schreibbar(self):
        with self.assertRaises(AccessError):
            self.user_a.with_user(self.user_b).write({'wb_voip_uebergabe_wartezeit': 30})
