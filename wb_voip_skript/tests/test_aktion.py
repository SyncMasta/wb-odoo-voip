from types import SimpleNamespace
from unittest.mock import patch

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import SQL

from .test_lauf import LaufCase


class TestAktion(LaufCase):
    """Call button of type "script": opens the run window for the published version."""

    def _button(self, **werte):
        vals = {'name': 'Skript', 'art': 'skript', 'skript_id': self.skript.id,
                'ort_anrufer_fenster': True}
        vals.update(werte)
        return self.env['wb.voip.aktion'].sudo().create(vals)

    def _eigener_anruf(self, **werte):
        anruf = self._anruf()
        if werte:
            anruf.write(werte)
        return anruf.with_user(self.user_a)

    def test_art_und_ondelete(self):
        feld = self.env['wb.voip.aktion']._fields['art']
        self.assertIn('skript', dict(feld.selection))
        self.assertEqual(feld.ondelete['skript'], 'cascade')
        self.assertEqual(self.env['wb.voip.aktion']._fields['skript_id'].groups,
                         'wb_voip.group_wb_voip_manager')

    def test_aktion_skript_liefert_client_aktion(self):
        button = self._button()
        anruf = self._eigener_anruf()
        ergebnis = anruf.wb_voip_aktion_ausfuehren(button.id)
        self.assertEqual(ergebnis['type'], 'ir.actions.client')
        self.assertEqual(ergebnis['tag'], 'wb_voip_skript.lauf_fenster')
        self.assertEqual(ergebnis['target'], 'new')
        self.assertEqual(ergebnis['params'], {
            'fassung_id': self.skript.aktuelle_id.id,
            'anruf_id': anruf.id,
            'lead_id': False,
            'partner_id': False,
        })
        self.assertEqual(self.skript.aktuelle_id, self.fassung)

    def test_aktion_skript_mit_vorgang_und_kontakt(self):
        button = self._button()
        anruf = self._eigener_anruf(res_model='crm.lead', res_id=self.lead.id,
                                    partner_id=self.kontakt.id)
        params = anruf.wb_voip_aktion_ausfuehren(button.id)['params']
        self.assertEqual((params['lead_id'], params['partner_id']), (self.lead.id, self.kontakt.id))
        # Der Lauf startet mit genau diesen Werten
        zustand = self.Lauf.wb_voip_skript_starten(
            params['fassung_id'], params['anruf_id'], params['lead_id'], params['partner_id'])
        self.assertEqual(zustand['schritt']['id'], self.start.id)

    def test_nur_passende_ziele_uebergeben(self):
        button = self._button()
        fremd = self.env['res.partner'].create({'name': 'Fremder Anrufer'})
        anruf = self._eigener_anruf(res_model='crm.lead', res_id=self.lead.id, partner_id=fremd.id)
        params = anruf.wb_voip_aktion_ausfuehren(button.id)['params']
        # Kontakt passt nicht zum Vorgang: nicht übergeben, der Start nimmt den des Vorgangs
        self.assertEqual((params['lead_id'], params['partner_id']), (self.lead.id, False))
        zustand = self.Lauf.wb_voip_skript_starten(
            params['fassung_id'], params['anruf_id'], params['lead_id'], params['partner_id'])
        self.assertEqual(self.Lauf.browse(zustand['lauf_id']).partner_id, self.kontakt)

    def test_vorgang_ohne_schreibrecht_nicht_uebergeben(self):
        self.env['ir.rule'].create({
            'name': 'Test: Vorgang nur lesen', 'model_id': self.env['ir.model']._get_id('crm.lead'),
            'domain_force': repr([('id', '!=', self.lead.id)]),
            'perm_read': False, 'perm_write': True, 'perm_create': False, 'perm_unlink': False})
        button = self._button()
        anruf = self._eigener_anruf(res_model='crm.lead', res_id=self.lead.id,
                                    partner_id=self.kontakt.id)
        params = anruf.wb_voip_aktion_ausfuehren(button.id)['params']
        self.assertEqual((params['lead_id'], params['partner_id']), (False, self.kontakt.id))
        zustand = self.Lauf.wb_voip_skript_starten(
            params['fassung_id'], params['anruf_id'], params['lead_id'], params['partner_id'])
        lauf = self.Lauf.browse(zustand['lauf_id'])
        self.assertEqual((lauf.lead_id, lauf.partner_id), (self.lead.browse(), self.kontakt))

    def test_ohne_skript_lizenz_kein_button(self):
        button = self._button()
        anruf = self._eigener_anruf()
        self.assertIn(button.id, [a['id'] for a in anruf.wb_voip_kontext()['aktionen']])
        info = {code: SimpleNamespace(is_valid=code != 'VSKR', max_users=0,
                                      user_message='' if code != 'VSKR' else 'fehlt')
                for code in ('VOIP', 'VSKR')}
        with patch.object(type(self.env['wb.license.client']), 'check_license',
                          side_effect=lambda code, **_kw: info[code]):
            self.assertNotIn(button.id, [a['id'] for a in anruf.wb_voip_kontext()['aktionen']])
        # Lizenzprüfung scheitert technisch: Button fehlt, keine Ausnahme
        with patch.object(type(self.env['wb.license.client']), 'check_license',
                          side_effect=lambda code, **_kw: info['VOIP'] if code == 'VOIP'
                          else (_ for _ in ()).throw(RuntimeError('Server weg'))), \
                self.assertLogs('odoo.addons.wb_voip_skript.models.wb_voip_aktion', 'ERROR'):
            self.assertNotIn(button.id, [a['id'] for a in anruf.wb_voip_kontext()['aktionen']])

    def test_skript_paket_zu_klein_kein_button(self):
        button = self._button()
        anruf = self._eigener_anruf()
        self._pakete({'VSKR': 5}, anzahl=5)
        self.assertIn(button.id, [a['id'] for a in anruf.wb_voip_kontext()['aktionen']])
        self._pakete({'VSKR': 5}, anzahl=6)
        self.assertNotIn(button.id, [a['id'] for a in anruf.wb_voip_kontext()['aktionen']])

    def test_vorgang_ohne_leserecht_nicht_uebergeben(self):
        self.user_a.group_ids = [
            (3, self.env.ref('sales_team.group_sale_salesman_all_leads').id),
            (3, self.env.ref('sales_team.group_sale_salesman').id)]
        button = self._button()
        anruf = self._eigener_anruf(res_model='crm.lead', res_id=self.lead.id)
        self.assertFalse(anruf.wb_voip_aktion_ausfuehren(button.id)['params']['lead_id'])

    def test_ohne_veroeffentlichte_fassung(self):
        skript, _fassung, _start, _ende = self._einfach()
        button = self._button(skript_id=skript.id)
        anruf = self._eigener_anruf()
        # Button erscheint nicht und lässt sich nicht ausführen
        self.assertNotIn(button.id, [a['id'] for a in anruf.wb_voip_kontext()['aktionen']])
        with self.assertRaises(UserError):
            anruf.wb_voip_aktion_ausfuehren(button.id)
        with self.assertRaises(UserError):
            button.with_user(self.user_a)._wb_voip_aktion_skript(anruf, self.kontakt)

    def test_ohne_leserecht_an_der_fassung(self):
        button = self._button()
        anruf = self._eigener_anruf()
        andere = self.env['res.company'].create({'name': 'Andere Firma Skript'})
        # Skript in eine Firma verschieben, die der Agent nicht sieht (an den Sperren vorbei)
        for tabelle in ('wb_voip_skript', 'wb_voip_skript_fassung'):
            self.env.cr.execute(SQL(
                'UPDATE %s SET company_id = %s WHERE %s = %s', SQL.identifier(tabelle), andere.id,
                SQL.identifier('id' if tabelle == 'wb_voip_skript' else 'skript_id'),
                self.skript.id))
        self.env.invalidate_all()
        self.assertNotIn(button.id, [a['id'] for a in anruf.wb_voip_kontext()['aktionen']])
        with self.assertRaises(UserError):
            anruf.wb_voip_aktion_ausfuehren(button.id)
        with self.assertRaises(AccessError):
            button.with_user(self.user_a)._wb_voip_aktion_skript(anruf, self.kontakt)

    def test_standard_button_inaktiv_bis_skript_gewaehlt(self):
        standard = self.env.ref('wb_voip_skript.wb_voip_aktion_skript')
        self.assertFalse(standard.active)
        self.assertEqual(standard.art, 'skript')
        self.assertFalse(standard.skript_id)
        with self.assertRaises(ValidationError):
            standard.active = True
        standard.write({'skript_id': self.skript.id, 'active': True})
        self.assertTrue(standard.active)

    def test_skript_im_kontext_ohne_ziel(self):
        button = self._button()
        anruf = self._eigener_anruf()
        gefunden = [a for a in anruf.wb_voip_kontext()['aktionen'] if a['id'] == button.id]
        self.assertEqual(len(gefunden), 1)
        # keine Skript-ID an den Browser, nur die Art
        self.assertEqual(set(gefunden[0]), {'id', 'name', 'icon', 'farbe', 'art', 'orte'})


class TestZustandFruehereAntworten(LaufCase):
    """The state carries earlier answers that conditions of the current step use."""

    def test_zustand_liefert_fruehere_antworten_fuer_bedingungen(self):
        _skript, fassung = self._skript('Frühere Antworten')
        ende = self._schritt(fassung, 'Ende', ist_ende=True)
        zwei = self._schritt(fassung, 'Zwei', standard_nachfolger_id=ende.id)
        start = self._schritt(fassung, 'Start', standard_nachfolger_id=zwei.id)
        self._frage(start, 'raucher', typ='janein', sequence=1)
        self._frage(start, 'name', sequence=2)
        self._frage(zwei, 'menge', typ='zahl', sichtbar_wenn={
            'frage': 'raucher', 'op': 'gleich', 'wert': True})
        self._uebergang(zwei, ende, {'frage': 'raucher', 'op': 'nicht_leer'},
                        knopf_text='Fertig')
        fassung.start_schritt_id = start
        fassung.with_user(self.editor).action_veroeffentlichen()
        zustand = self.Lauf.wb_voip_skript_starten(
            fassung.id, self._anruf().id, self.lead.id, False)
        self.assertEqual(zustand['antworten_frueher'], {})
        lauf = self.Lauf.browse(zustand['lauf_id'])
        zustand = lauf.wb_voip_skript_weiter({'raucher': True, 'name': 'Erika'}, False)
        # Nur Keys, die Bedingungen dieses Schritts nutzen und nicht zu ihm gehören
        self.assertEqual(zustand['antworten_frueher'], {'raucher': True})
        self.assertEqual(zustand['antworten_unlesbar'], [])
        # Agent verliert das Leserecht am Vorgang: kein Wert, nur der Key als „unlesbar“
        self.user_a.group_ids = [
            (3, self.env.ref('sales_team.group_sale_salesman_all_leads').id),
            (3, self.env.ref('sales_team.group_sale_salesman').id)]
        zustand = lauf._zustand()
        self.assertEqual(zustand['antworten_frueher'], {})
        self.assertEqual(zustand['antworten_unlesbar'], ['raucher'])
