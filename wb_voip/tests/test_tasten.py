import json
import re

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import HttpCase, tagged
from odoo.tools import SQL, file_path

from ..tools import tasten
from .common import WbVoipCase


@tagged('wb_voip', 'post_install', '-at_install')
class TestTasten(WbVoipCase):
    """Keyboard shortcuts are the user's own setting; checks run on the server."""

    def _schreibe(self, werte, benutzer=None):
        benutzer = benutzer or self.user_a
        benutzer.with_user(benutzer).write({'wb_voip_tasten': werte})

    def test_standard_bei_leerem_feld(self):
        self.assertEqual(self.user_a._wb_voip_tasten_info(), tasten.STANDARD)
        self.assertEqual(len(tasten.STANDARD), 15)

    def test_standard_ist_gueltig_ohne_doppelte_und_ohne_reserviertes(self):
        self.assertEqual(len(set(tasten.STANDARD.values())), len(tasten.STANDARD))
        for befehl, kuerzel in tasten.STANDARD.items():
            with self.subTest(befehl=befehl):
                self.assertTrue(tasten.kuerzel_gueltig(kuerzel))
                self.assertIsNone(tasten.kuerzel_reserviert(kuerzel))

    def test_eigene_belegung_schreiben_und_lesen(self):
        self._schreibe({'halten': 'Alt+Shift+K', 'favorit_1': 'Ctrl+Shift+F'})
        gelesen = self.user_a.with_user(self.user_a).read(['wb_voip_tasten'])[0]['wb_voip_tasten']
        self.assertEqual(gelesen, {'halten': 'Alt+Shift+K', 'favorit_1': 'Ctrl+Shift+F'})
        wirksam = self.user_a._wb_voip_tasten_info()
        self.assertEqual(wirksam['halten'], 'Alt+Shift+K')
        self.assertEqual(wirksam['favorit_1'], 'Ctrl+Shift+F')
        self.assertEqual(wirksam['auflegen'], tasten.STANDARD['auflegen'])

    def test_zuruecksetzen_ergibt_standard(self):
        self._schreibe({'halten': 'Alt+Shift+K'})
        self._schreibe(False)
        self.assertEqual(self.user_a._wb_voip_tasten_info(), tasten.STANDARD)

    def test_fremde_belegung_nicht_schreibbar(self):
        self._schreibe({'halten': 'Alt+Shift+K'})
        with self.assertRaises(AccessError):
            self.user_a.with_user(self.user_b).write({'wb_voip_tasten': {'halten': 'Alt+Shift+J'}})
        # Die eigene Belegung von B bleibt davon unberührt
        self.assertEqual(self.user_b._wb_voip_tasten_info(), tasten.STANDARD)

    def test_doppelte_innerhalb_eigener_eintraege(self):
        with self.assertRaises(ValidationError) as fehler:
            self._schreibe({'halten': 'Alt+Shift+K', 'stumm': 'Alt+Shift+K'})
        text = str(fehler.exception)
        self.assertIn('Alt+Shift+K', text)
        self.assertIn('Hold', text)
        self.assertIn('Mute', text)

    def test_doppelte_mit_standard_eines_anderen_befehls(self):
        # Alt+Shift+Y ist der Standard von „Annehmen“
        with self.assertRaises(ValidationError) as fehler:
            self._schreibe({'halten': tasten.STANDARD['annehmen']})
        self.assertIn('Answer', str(fehler.exception))
        self.assertIn('Hold', str(fehler.exception))

    def test_standard_eines_befehls_freigeben_wenn_er_anders_belegt_wird(self):
        # „Annehmen“ zieht um, dann ist Alt+Shift+Y frei für „Halten“
        self._schreibe({'annehmen': 'Alt+Shift+K', 'halten': 'Alt+Shift+Y'})
        wirksam = self.user_a._wb_voip_tasten_info()
        self.assertEqual((wirksam['annehmen'], wirksam['halten']), ('Alt+Shift+K', 'Alt+Shift+Y'))

    def test_reservierte_tasten_abgelehnt_mit_nennung(self):
        for kuerzel in ('F5', 'Ctrl+R', 'Ctrl+W', 'Ctrl+T', 'Ctrl+N', 'Ctrl+L', 'F11', 'F12', 'Alt+F4',
                        'Ctrl+Shift+B', 'Ctrl+Shift+O', 'Ctrl+Shift+M', 'Ctrl+Shift+Y', 'F7',
                        'Meta+L', 'Meta+D'):
            with self.subTest(kuerzel=kuerzel), self.assertRaises(ValidationError) as fehler:
                self._schreibe({'halten': kuerzel})
            self.assertIn(kuerzel, str(fehler.exception))
            self.assertIn('reserved', str(fehler.exception))

    def test_zeilenumbruch_und_leerzeichen_am_ende(self):
        for kuerzel in ('Ctrl+R\n', 'F5\n', 'Alt+Shift+K\n', 'Alt+Shift+K ', ' Alt+Shift+K', 'Alt+J\n'):
            with self.subTest(kuerzel=repr(kuerzel)), self.assertRaises(ValidationError):
                self._schreibe({'halten': kuerzel})
            self.assertFalse(tasten.kuerzel_gueltig(kuerzel))

    def test_ctrl_alt_abgelehnt(self):
        for kuerzel in ('Ctrl+Alt+F', 'Ctrl+Alt+Shift+K', 'Ctrl+Alt+Q', 'Ctrl+Alt+1'):
            with self.subTest(kuerzel=kuerzel), self.assertRaises(ValidationError):
                self._schreibe({'annehmen': kuerzel})

    def test_bearbeiten_tab_und_devtools_tasten_abgelehnt(self):
        for kuerzel in ('Ctrl+C', 'Ctrl+V', 'Ctrl+X', 'Ctrl+A', 'Ctrl+Z', 'Ctrl+S', 'Ctrl+P', 'Ctrl+F',
                        'Ctrl+0', 'Ctrl+5', 'Ctrl+9', 'Ctrl+Shift+I', 'Ctrl+Shift+J', 'Ctrl+Shift+C',
                        'Ctrl+Shift+P', 'Meta+C', 'Meta+V', 'Meta+Q'):
            with self.subTest(kuerzel=kuerzel), self.assertRaises(ValidationError):
                self._schreibe({'halten': kuerzel})
        # Strg+Umschalt+Ziffer bleibt erlaubt (Standard der Favoriten)
        self._schreibe({'halten': 'Ctrl+Shift+5', 'favorit_5': 'Ctrl+Shift+6', 'favorit_6': 'Ctrl+Shift+7',
                        'favorit_7': 'Ctrl+Shift+8', 'favorit_8': 'Ctrl+Shift+9', 'favorit_9': 'Ctrl+Shift+4',
                        'favorit_4': 'Ctrl+Shift+3', 'favorit_3': 'Ctrl+Shift+2', 'favorit_2': 'Ctrl+Shift+1',
                        'favorit_1': 'Ctrl+Shift+0'})

    def test_meldung_kuerzt_eingaben(self):
        lang = 'x' * 500
        for werte in ({lang: 'Alt+Shift+K'}, {'halten': lang}):
            with self.subTest(werte=list(werte)[0][:5]), self.assertRaises(ValidationError) as fehler:
                self._schreibe(werte)
            self.assertLess(len(str(fehler.exception)), 400)

    def test_odoo_kuerzel_abgelehnt(self):
        for kuerzel in ('Ctrl+K', 'Alt+Shift+A', 'Alt+Shift+M', 'Alt+Shift+T', 'Alt+Shift+4', 'Alt+J'):
            with self.subTest(kuerzel=kuerzel), self.assertRaises(ValidationError):
                self._schreibe({'halten': kuerzel})

    def test_unbekannter_befehl_abgelehnt(self):
        for befehl in ('beenden', 'favorit_0', 'favorit_10', 'favorit', ''):
            with self.subTest(befehl=befehl), self.assertRaises(ValidationError) as fehler:
                self._schreibe({befehl: 'Alt+Shift+K'})
            self.assertIn('Unknown command', str(fehler.exception))

    def test_ungueltige_schreibweise_abgelehnt(self):
        for kuerzel in ('alt+shift+k', 'Shift+Alt+K', 'Alt+Shift', 'Alt+KK', 'K', 'Shift+K', '1', 'Alt+F13',
                        'Alt+F0', '', 'Alt+Shift+ä', 'Alt+ Shift+K', 5, None, ['Alt+K']):
            with self.subTest(kuerzel=kuerzel), self.assertRaises(ValidationError):
                self._schreibe({'halten': kuerzel})

    def test_funktionstaste_allein_erlaubt(self):
        self._schreibe({'halten': 'F8'})
        self.assertEqual(self.user_a._wb_voip_tasten_info()['halten'], 'F8')

    def test_form_der_belegung(self):
        for wert in (['Alt+Shift+K'], 'Alt+Shift+K', 7):
            with self.subTest(wert=wert), self.assertRaises(ValidationError):
                self._schreibe(wert)

    def test_hoechstens_20_eintraege(self):
        viele = {f'x{n}': 'Alt+Shift+K' for n in range(21)}
        with self.assertRaises(ValidationError) as fehler:
            self._schreibe(viele)
        self.assertIn('20', str(fehler.exception))

    def test_beschaedigte_daten_liefern_standard(self):
        """Hand-edited data in the database never breaks ``session_info``."""
        def roh(wert):
            # an der Prüfung vorbei in die Datenbank schreiben (wie eine Änderung von Hand)
            self.env.cr.execute(SQL(
                "UPDATE res_users SET wb_voip_tasten = %s::jsonb WHERE id = %s",
                json.dumps(wert), self.user_a.id))
            self.user_a.invalidate_recordset(['wb_voip_tasten'])

        roh({'halten': 'F5', 'foo': 'Alt+Shift+K', 'stumm': 'x'})
        self.assertEqual(self.user_a._wb_voip_tasten_info(), tasten.STANDARD)
        roh(['kaputt'])
        self.assertEqual(self.user_a._wb_voip_tasten_info(), tasten.STANDARD)
        # gültig, aber doppelt belegt: Standard
        roh({'halten': 'Alt+Shift+K', 'stumm': 'Alt+Shift+K'})
        self.assertEqual(self.user_a._wb_voip_tasten_info(), tasten.STANDARD)

    def test_listen_in_js_und_python_gleich(self):
        """The browser lists the same defaults and reserved keys as the server."""
        quelle = open(file_path('wb_voip/static/src/tasten/tastenkuerzel.js'), encoding='utf-8').read()

        def liste(name):
            block = re.search(rf'const {name} = \[(.*?)\];', quelle, re.S).group(1)
            return set(re.findall(r'"([^"]+)"', block))

        self.assertEqual(liste('RESERVIERT_BROWSER'), set(tasten.RESERVIERT_BROWSER))
        self.assertEqual(liste('RESERVIERT_ODOO'), set(tasten.RESERVIERT_ODOO))
        standard = re.search(r'const STANDARD = Object\.freeze\(\{(.*?)\}\);', quelle, re.S).group(1)
        js = dict(re.findall(r'(\w+): "([^"]+)"', standard))
        # Favoriten-Plätze werden in JS per Schleife auf Strg+Umschalt+Ziffer gelegt
        self.assertIn('`Ctrl+Shift+${n}`', standard)
        js.update({f'favorit_{n}': f'Ctrl+Shift+{n}' for n in range(1, 10)})
        self.assertEqual(js, tasten.STANDARD)


@tagged('wb_voip', 'post_install', '-at_install')
class TestTastenSession(HttpCase):
    """``session_info`` carries the effective shortcuts of the current user."""

    def test_session_info(self):
        benutzer = self.env.ref('base.user_admin')
        benutzer.write({'password': 'tasten-test-pw'})
        self.authenticate('admin', 'tasten-test-pw')
        info = self.make_jsonrpc_request('/web/session/get_session_info', {})
        self.assertEqual(info['wb_voip_tasten'], tasten.STANDARD)
        benutzer.write({'wb_voip_tasten': {'halten': 'Alt+Shift+K'}})
        info = self.make_jsonrpc_request('/web/session/get_session_info', {})
        self.assertEqual(info['wb_voip_tasten']['halten'], 'Alt+Shift+K')
        self.assertEqual(info['wb_voip_tasten']['auflegen'], tasten.STANDARD['auflegen'])
