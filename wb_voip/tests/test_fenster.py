from odoo.exceptions import AccessError, ValidationError
from odoo.tests import HttpCase, tagged

from .common import WbVoipCase

STANDARD = {'ecke': 'unten_rechts', 'x': 0, 'y': 0, 'breite': 0, 'hoehe': 0}


@tagged('wb_voip', 'post_install', '-at_install')
class TestFenster(WbVoipCase):
    """Window position and size are the user's own settings; defaults change nothing."""

    def test_standardwerte(self):
        self.assertEqual(self.user_a._wb_voip_fenster_info(), STANDARD)

    def test_benutzer_schreibt_eigene_werte(self):
        a = self.user_a.with_user(self.user_a)
        a.write({
            'wb_voip_fenster_ecke': 'frei', 'wb_voip_fenster_x': 120, 'wb_voip_fenster_y': 80,
            'wb_voip_fenster_breite': 500, 'wb_voip_fenster_hoehe': 600})
        self.assertEqual(a.read([
            'wb_voip_fenster_ecke', 'wb_voip_fenster_x', 'wb_voip_fenster_y',
            'wb_voip_fenster_breite', 'wb_voip_fenster_hoehe'])[0] | {'id': 0}, {
                'id': 0, 'wb_voip_fenster_ecke': 'frei', 'wb_voip_fenster_x': 120,
                'wb_voip_fenster_y': 80, 'wb_voip_fenster_breite': 500, 'wb_voip_fenster_hoehe': 600})
        self.assertEqual(self.user_a._wb_voip_fenster_info(), {
            'ecke': 'frei', 'x': 120, 'y': 80, 'breite': 500, 'hoehe': 600})

    def test_werte_ueber_10000_abgelehnt(self):
        for feld in ('wb_voip_fenster_x', 'wb_voip_fenster_y',
                     'wb_voip_fenster_breite', 'wb_voip_fenster_hoehe'):
            for wert in (10001, -1):
                with self.subTest(feld=feld, wert=wert), self.assertRaises(ValidationError):
                    self.user_a.with_user(self.user_a).write({feld: wert})
        # Grenzen selbst sind erlaubt
        self.user_a.with_user(self.user_a).write({'wb_voip_fenster_x': 10000, 'wb_voip_fenster_y': 0})

    def test_fremde_benutzer_nicht_schreibbar(self):
        with self.assertRaises(AccessError):
            self.user_a.with_user(self.user_b).write({'wb_voip_fenster_ecke': 'oben_links'})

    def test_unbekannte_ecke_abgelehnt(self):
        with self.assertRaises(ValueError):
            self.user_a.write({'wb_voip_fenster_ecke': 'mitte'})


@tagged('wb_voip', 'post_install', '-at_install')
class TestFensterSession(HttpCase):
    """``session_info`` carries the window settings of the current user."""

    def test_session_info(self):
        benutzer = self.env.ref('base.user_admin')
        benutzer.write({
            'wb_voip_fenster_ecke': 'oben_links', 'wb_voip_fenster_breite': 450,
            'password': 'fenster-test-pw'})
        self.authenticate('admin', 'fenster-test-pw')
        info = self.make_jsonrpc_request('/web/session/get_session_info', {})
        self.assertEqual(info['wb_voip_fenster'], {
            'ecke': 'oben_links', 'x': 0, 'y': 0, 'breite': 450, 'hoehe': 0})


STANDARD_FAVORITEN = {'offen': False, 'andock': 'rechts', 'x': 0, 'y': 0, 'breite': 0, 'hoehe': 0}


@tagged('wb_voip', 'post_install', '-at_install')
class TestFavoritenFenster(WbVoipCase):
    """The favourites window settings are the user's own; the default is closed and docked right."""

    def test_standardwerte(self):
        self.assertEqual(self.user_a._wb_voip_favoriten_info(), STANDARD_FAVORITEN)

    def test_benutzer_schreibt_eigene_werte(self):
        a = self.user_a.with_user(self.user_a)
        a.write({
            'wb_voip_favoriten_offen': True, 'wb_voip_favoriten_andock': 'frei',
            'wb_voip_favoriten_x': 100, 'wb_voip_favoriten_y': 60,
            'wb_voip_favoriten_breite': 300, 'wb_voip_favoriten_hoehe': 400})
        self.assertEqual(a.read(['wb_voip_favoriten_offen', 'wb_voip_favoriten_andock'])[0]['wb_voip_favoriten_andock'], 'frei')
        self.assertEqual(self.user_a._wb_voip_favoriten_info(), {
            'offen': True, 'andock': 'frei', 'x': 100, 'y': 60, 'breite': 300, 'hoehe': 400})

    def test_werte_ueber_10000_abgelehnt(self):
        for feld in ('wb_voip_favoriten_x', 'wb_voip_favoriten_y',
                     'wb_voip_favoriten_breite', 'wb_voip_favoriten_hoehe'):
            for wert in (10001, -1):
                with self.subTest(feld=feld, wert=wert), self.assertRaises(ValidationError):
                    self.user_a.with_user(self.user_a).write({feld: wert})
        self.user_a.with_user(self.user_a).write({'wb_voip_favoriten_x': 10000})

    def test_fremde_benutzer_nicht_schreibbar(self):
        with self.assertRaises(AccessError):
            self.user_a.with_user(self.user_b).write({'wb_voip_favoriten_offen': True})

    def test_unbekannte_seite_abgelehnt(self):
        with self.assertRaises(ValueError):
            self.user_a.write({'wb_voip_favoriten_andock': 'mitte'})


@tagged('wb_voip', 'post_install', '-at_install')
class TestFavoritenFensterSession(HttpCase):
    """``session_info`` carries the favourites window settings of the current user."""

    def test_session_info(self):
        benutzer = self.env.ref('base.user_admin')
        benutzer.write({
            'wb_voip_favoriten_offen': True, 'wb_voip_favoriten_andock': 'links',
            'wb_voip_favoriten_breite': 280, 'password': 'fenster-test-pw'})
        self.authenticate('admin', 'fenster-test-pw')
        info = self.make_jsonrpc_request('/web/session/get_session_info', {})
        self.assertEqual(info['wb_voip_favoriten'], {
            'offen': True, 'andock': 'links', 'x': 0, 'y': 0, 'breite': 280, 'hoehe': 0})


@tagged('wb_voip', 'post_install', '-at_install')
class TestUebergabeWartezeitSession(HttpCase):
    """``session_info`` carries the wait of the transfer on answer of the current user."""

    def test_session_info(self):
        benutzer = self.env.ref('base.user_admin')
        benutzer.write({'wb_voip_uebergabe_wartezeit': 45, 'password': 'fenster-test-pw'})
        self.authenticate('admin', 'fenster-test-pw')
        info = self.make_jsonrpc_request('/web/session/get_session_info', {})
        self.assertEqual(info['wb_voip_uebergabe_wartezeit'], 45)
