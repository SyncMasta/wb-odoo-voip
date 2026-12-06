import importlib.util

from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tools import file_path
from odoo.tools.misc import format_amount

from .common import WbVoipCrmCase


def _migration():
    """Load the post-migration of 19.0.2.3.0 (the folder name is no valid module name)."""
    pfad = file_path('wb_voip_crm/migrations/19.0.2.3.0/post-migration.py')
    spec = importlib.util.spec_from_file_location('wb_voip_crm_migration_19_0_2_3_0', pfad)
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


@tagged('wb_voip_crm', 'post_install', '-at_install')
class TestBlockVorgaenge(WbVoipCrmCase):
    """Layout block "Vorgänge": open leads of the contact, only what the user may read."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Layout = cls.env['wb.voip.layout']
        cls.standard = cls.Layout.search(
            [('ort', '=', 'anrufer_fenster'), ('ist_standard', '=', True)], limit=1)

    def _block(self, benutzer, anruf=None, partner=None, anzahl=5):
        """Return the block data hook result as ``benutzer`` (never sudo)."""
        Layout = self.Layout.with_user(benutzer)
        anruf = anruf if anruf is not None else self.env['wb.voip.anruf'].with_user(benutzer)
        partner = (partner or self.kontakt).with_user(benutzer)
        return Layout._wb_voip_block_daten_vorgaenge(
            anruf, {'art': 'vorgaenge', 'anzahl': anzahl}, partner)

    def _anruf_von(self, benutzer):
        daten = self._beginnen(benutzer)
        return self.env['wb.voip.anruf'].with_user(benutzer).browse(daten['id'])

    # --- Blockart ---

    def test_art_im_anrufer_fenster_gezaehlt(self):
        arten = self.Layout._wb_voip_erlaubte_arten()
        self.assertIn('vorgaenge', arten['anrufer_fenster'])
        self.assertIn('vorgaenge', self.Layout._wb_voip_gezaehlte_arten())
        # das Popup hat keinen Zuordnen-Knopf: dort gibt es den Block nicht
        self.assertNotIn('vorgaenge', arten['protokoll_popup'])
        # der Kern bleibt unverändert
        self.assertEqual(arten['anrufer_fenster'][:2], ('kontaktkopf', 'felder'))

    def test_art_auch_auf_der_kontaktkarte(self):
        arten = self.Layout._wb_voip_erlaubte_arten()
        self.assertIn('vorgaenge', arten['kontaktkarte'])
        # die Karte hat keine Notiz, der Kern bleibt unverändert
        self.assertNotIn('notiz', arten['kontaktkarte'])
        self.assertEqual(arten['kontaktkarte'][:2], ('kontaktkopf', 'felder'))
        daten = self.Layout.with_user(self.user_manager).wb_voip_designer_laden(False)
        self.assertIn('vorgaenge', [a['art'] for a in daten['arten']['kontaktkarte']])

    def test_block_auf_der_kontaktkarte(self):
        """The card shows the open leads of the contact, never assigned (there is no call)."""
        karte = self.Layout.create({'name': 'Karte CRM', 'ort': 'kontaktkarte', 'sequence': 1})
        self.env['wb.voip.layout.block'].create({
            'layout_id': karte.id, 'art': 'vorgaenge', 'anzahl': 3})
        eigener = self._lead(name='Eigener')
        self._lead(name='Fremder', user_id=self.vertrieb_alle.id)  # V1: Regel „eigene“
        daten = self.env['res.partner'].with_user(self.vertrieb_eigene).wb_voip_kontaktkarte(
            self.kontakt.id)
        self.assertEqual(daten['layout']['id'], karte.id)
        block = daten['layout']['bloecke'][0]
        self.assertEqual(block['art'], 'vorgaenge')
        self.assertEqual([(v['id'], v['zugeordnet']) for v in block['daten']], [(eigener.id, False)])

    def test_block_in_layout_anlegen(self):
        block = self.env['wb.voip.layout.block'].create({
            'layout_id': self.standard.id, 'art': 'vorgaenge', 'titel': 'Vorgänge'})
        self.assertEqual(block.anzahl, 5)
        with self.assertRaises(ValidationError):
            block.anzahl = 21
        with self.assertRaises(ValidationError):
            block.anzahl = 0
        popup = self.Layout.search([('ort', '=', 'protokoll_popup'), ('ist_standard', '=', True)])
        with self.assertRaises(ValidationError):
            self.env['wb.voip.layout.block'].create({'layout_id': popup.id, 'art': 'vorgaenge'})

    def test_designer_kennt_die_art(self):
        daten = self.Layout.with_user(self.user_manager).wb_voip_designer_laden(False)
        arten = {a['art']: a for a in daten['arten']['anrufer_fenster']}
        self.assertEqual(arten['vorgaenge'], {'art': 'vorgaenge', 'label': 'Opportunities',
                                             'gezaehlt': True})
        self.assertNotIn('vorgaenge', [a['art'] for a in daten['arten']['protokoll_popup']])

    # --- Daten ---

    def test_nur_offene_lesbare_vorgaenge(self):
        eigener = self._lead(name='Eigener')
        self._lead(name='Fremder', user_id=self.vertrieb_alle.id)  # V1: Regel „eigene“
        gewonnen = self._lead(name='Gewonnen')
        gewonnen.action_set_won()
        archiviert = self._lead(name='Archiviert')
        archiviert.action_archive()
        self._lead(name='Anderer Kontakt', partner=self.firma)
        fremdfirma = self._lead(name='Andere Firma')
        fremdfirma.company_id = self.fremdfirma
        daten = self._block(self.vertrieb_eigene)
        self.assertEqual([v['name'] for v in daten], ['Eigener'])
        self.assertEqual(daten[0]['id'], eigener.id)
        self.assertEqual(set(daten[0]),
                         {'id', 'name', 'stufe', 'erwarteter_umsatz', 'zugeordnet'})
        # V2 sieht alle offenen Vorgänge des Kontakts
        namen = {v['name'] for v in self._block(self.vertrieb_alle)}
        self.assertEqual(namen, {'Eigener', 'Fremder'})

    def test_archivierte_auch_ohne_active_test(self):
        self._lead(name='Offen')
        self._lead(name='Archiviert').action_archive()
        Layout = self.Layout.with_user(self.vertrieb_eigene).with_context(active_test=False)
        daten = Layout._wb_voip_block_daten_vorgaenge(
            self.env['wb.voip.anruf'].with_user(self.vertrieb_eigene), {'anzahl': 5},
            self.kontakt.with_user(self.vertrieb_eigene))
        self.assertEqual([v['name'] for v in daten], ['Offen'])

    def test_firma_des_kontakts(self):
        lead = self._lead(name='Firmenvorgang', partner=self.firma)
        daten = self._block(self.vertrieb_eigene, partner=self.ansprechpartner)
        self.assertEqual([v['id'] for v in daten], [lead.id])

    def test_ohne_crm_recht_leer(self):
        self._lead(name='Geheim')
        self.assertEqual(self._block(self.ohne_crm), [])

    def test_ohne_kontakt_leer(self):
        self._lead()
        leer = self.env['res.partner']
        Layout = self.Layout.with_user(self.vertrieb_eigene)
        self.assertEqual(Layout._wb_voip_block_daten_vorgaenge(
            self.env['wb.voip.anruf'].with_user(self.vertrieb_eigene), {'anzahl': 5}, leer), [])

    def test_anzahl_und_reihenfolge(self):
        for nr in range(4):
            self._lead(name=f'V{nr}')
        namen = [v['name'] for v in self._block(self.vertrieb_eigene, anzahl=3)]
        self.assertEqual(namen, ['V3', 'V2', 'V1'])  # zuletzt geändert zuerst
        # ungültige Anzahl wird begrenzt, nicht ausgeführt
        self.assertEqual(len(self._block(self.vertrieb_eigene, anzahl=0)), 1)
        self.assertEqual(len(self._block(self.vertrieb_eigene, anzahl=10 ** 9)), 4)
        self.assertEqual(len(self._block(self.vertrieb_eigene, anzahl='x')), 4)

    def test_stufe_und_umsatz(self):
        lead = self._lead(name='Mit Umsatz', expected_revenue=1500)
        daten = self._block(self.vertrieb_eigene)[0]
        self.assertEqual(daten['stufe'], lead.stage_id.name)
        self.assertEqual(daten['erwarteter_umsatz'], format_amount(
            self.env(user=self.vertrieb_eigene), 1500, lead.company_currency))
        ohne = self._lead(name='Ohne Umsatz', expected_revenue=0)
        daten = {v['id']: v for v in self._block(self.vertrieb_eigene)}
        self.assertFalse(daten[ohne.id]['erwarteter_umsatz'])

    def test_umsatz_nur_wenn_feld_lesbar(self):
        self._lead(name='Mit Umsatz', expected_revenue=1500)
        Lead = type(self.env['crm.lead'])
        original = Lead._has_field_access

        def ohne_umsatz(modell, feld, operation):
            if feld.name == 'expected_revenue':
                return False
            return original(modell, feld, operation)

        self.patch(Lead, '_has_field_access', ohne_umsatz)
        daten = self._block(self.vertrieb_eigene)[0]
        self.assertFalse(daten['erwarteter_umsatz'])
        self.assertEqual(daten['name'], 'Mit Umsatz')

    def test_zugeordnet_markiert(self):
        erster = self._lead(name='Erster')
        zweiter = self._lead(name='Zweiter')
        anruf = self._anruf_von(self.vertrieb_eigene)
        # zwei offene Vorgänge, beide eigene: der zuletzt geänderte wurde zugeordnet
        daten = {v['id']: v for v in self._block(self.vertrieb_eigene, anruf=anruf)}
        self.assertEqual(sum(v['zugeordnet'] for v in daten.values()), 1)
        anruf.wb_voip_vorgang_setzen(erster.id)
        daten = {v['id']: v for v in self._block(self.vertrieb_eigene, anruf=anruf)}
        self.assertTrue(daten[erster.id]['zugeordnet'])
        self.assertFalse(daten[zweiter.id]['zugeordnet'])
        anruf.wb_voip_vorgang_setzen(False)
        daten = self._block(self.vertrieb_eigene, anruf=anruf)
        self.assertFalse(any(v['zugeordnet'] for v in daten))

    def test_vorschau_ohne_anruf_nie_zugeordnet(self):
        self._lead(name='Vorschau')
        daten = self._block(self.vertrieb_eigene)
        self.assertEqual([v['zugeordnet'] for v in daten], [False])

    # --- im Kontext des Fensters ---

    def test_im_fensterkontext(self):
        # ohne eigenen Block: das ausgelieferte Anrufer-Fenster enthält „Vorgänge“
        lead = self._lead(name='Im Fenster')
        anruf = self._anruf_von(self.vertrieb_eigene)
        kontext = anruf.wb_voip_kontext()
        bloecke = [b for b in kontext['layout']['bloecke'] if b['art'] == 'vorgaenge']
        self.assertEqual(len(bloecke), 1)
        self.assertEqual(bloecke[0]['anzahl'], 5)
        self.assertEqual([v['id'] for v in bloecke[0]['daten']], [lead.id])
        self.assertTrue(bloecke[0]['daten'][0]['zugeordnet'])

    def test_designer_vorschau(self):
        self._lead(name='Nur sichtbar mit Recht')
        Layout = self.Layout.with_user(self.user_manager)
        vorschau = Layout.wb_voip_designer_vorschau(self.standard.id, self.kontakt.id)
        bloecke = [b for b in vorschau['layout']['bloecke'] if b['art'] == 'vorgaenge']
        # Verwalter ohne CRM-Recht: leer, ohne Fehler
        self.assertEqual([b['daten'] for b in bloecke], [[]])

    def test_fensterkontext_firmenvorgang(self):
        """A call of a contact person also shows the open lead of the person's company."""
        lead = self._lead(name='Firmenvorgang', partner=self.firma)
        self.ansprechpartner.phone = '+49 170 7654321'
        daten = self._beginnen(self.vertrieb_eigene, nummer='+491707654321')
        anruf = self.env['wb.voip.anruf'].with_user(self.vertrieb_eigene).browse(daten['id'])
        self.assertEqual(anruf.partner_id, self.ansprechpartner)
        bloecke = [b for b in anruf.wb_voip_kontext()['layout']['bloecke'] if b['art'] == 'vorgaenge']
        self.assertEqual([[v['id'] for v in b['daten']] for b in bloecke], [[lead.id]])

    # --- ausgeliefertes Layout ---

    def _arten(self, layout):
        return [b.art for b in layout.block_ids.sorted(lambda b: (b.sequence, b.id))]

    def test_standard_fenster_hat_vorgaenge(self):
        """The delivered caller window shows the opportunities right after the buttons."""
        arten = self._arten(self.standard)
        self.assertEqual(arten.count('vorgaenge'), 1)
        self.assertEqual(arten[arten.index('buttons') + 1], 'vorgaenge')
        block = self.standard.block_ids.filtered(lambda b: b.art == 'vorgaenge')
        self.assertEqual(block.anzahl, 5)

    def test_zuruecksetzen_behaelt_vorgaenge(self):
        self.standard.block_ids.unlink()
        self.standard.with_user(self.user_manager).action_auf_standard_zuruecksetzen()
        self.assertEqual(self._arten(self.standard),
                         ['kontaktkopf', 'buttons', 'vorgaenge', 'protokolle', 'aufgaben', 'notiz'])

    def test_ersatz_mit_vorgaengen(self):
        ersatz = self.Layout._wb_voip_ersatz('anrufer_fenster')
        self.assertIn('vorgaenge', ersatz.block_ids.mapped('art'))
        # Popup und Kontaktkarte bleiben wie ausgeliefert
        self.assertNotIn('vorgaenge', self.Layout._wb_voip_ersatz('protokoll_popup').block_ids.mapped('art'))
        self.assertNotIn('vorgaenge', self.Layout._wb_voip_ersatz('kontaktkarte').block_ids.mapped('art'))

    def test_ergaenzen_idempotent_und_nach_den_buttons(self):
        """Install hook/migration: add the block once, after the buttons; keep everything else."""
        Block = self.env['wb.voip.layout.block']
        self.standard.block_ids.filtered(lambda b: b.art == 'vorgaenge').unlink()
        text = Block.create({'layout_id': self.standard.id, 'art': 'text', 'text': 'Eigener Text',
                             'sequence': 1})
        vorher = self.standard.block_ids
        self.Layout._wb_voip_crm_vorgaenge_ergaenzen()
        self.Layout._wb_voip_crm_vorgaenge_ergaenzen()
        neu = self.standard.block_ids - vorher
        self.assertEqual(neu.mapped('art'), ['vorgaenge'])
        self.assertEqual(neu.anzahl, 5)
        arten = self._arten(self.standard)
        self.assertEqual(arten[0], 'text')
        self.assertEqual(arten[arten.index('buttons') + 1], 'vorgaenge')
        self.assertTrue(text.exists())

    def test_ergaenzen_ohne_buttons_am_ende(self):
        self.standard.block_ids.filtered(lambda b: b.art in ('vorgaenge', 'buttons')).unlink()
        self.Layout._wb_voip_crm_vorgaenge_ergaenzen()
        self.assertEqual(self._arten(self.standard)[-1], 'vorgaenge')

    def test_ergaenzen_laesst_vorhandenen_block(self):
        """An administrator's own "Vorgänge" block (title, count) is never touched or doubled."""
        block = self.standard.block_ids.filtered(lambda b: b.art == 'vorgaenge')
        block.write({'titel': 'Offene Vorgänge', 'anzahl': 3, 'sequence': 999})
        self.Layout._wb_voip_crm_vorgaenge_ergaenzen()
        self.assertEqual(self.standard.block_ids.filtered(lambda b: b.art == 'vorgaenge'), block)
        self.assertEqual((block.titel, block.anzahl, block.sequence), ('Offene Vorgänge', 3, 999))

    def test_migration(self):
        self.standard.block_ids.filtered(lambda b: b.art == 'vorgaenge').unlink()
        _migration().migrate(self.env.cr, '19.0.2.2.0')
        self.assertEqual(self._arten(self.standard).count('vorgaenge'), 1)
