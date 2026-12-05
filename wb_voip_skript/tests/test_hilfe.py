from odoo.exceptions import AccessError

from odoo.addons.wb_voip_skript.tools.hilfe import ANLEITUNG_DE, ANLEITUNG_EN, anleitung_url

from .test_fassung import FassungCase


class TestHilfe(FassungCase):
    """Help button: guide URL by language, act_url in a new tab, URL in the editor data."""

    def test_url_nach_sprache(self):
        self.assertEqual(anleitung_url('de_DE'), ANLEITUNG_DE)
        self.assertEqual(anleitung_url('de_CH'), ANLEITUNG_DE)
        self.assertEqual(anleitung_url('en_US'), ANLEITUNG_EN)
        self.assertEqual(anleitung_url('fr_FR'), ANLEITUNG_EN)
        # Ohne Sprache englisch
        self.assertEqual(anleitung_url(False), ANLEITUNG_EN)
        self.assertEqual(anleitung_url(None), ANLEITUNG_EN)
        self.assertEqual(anleitung_url(''), ANLEITUNG_EN)

    def test_aktion_oeffnet_neuen_tab(self):
        skript, _fassung = self._skript()
        aktion = skript.with_user(self.editor).with_context(lang='en_US').action_hilfe_oeffnen()
        self.assertEqual(aktion, {
            'type': 'ir.actions.act_url', 'url': ANLEITUNG_EN, 'target': 'new'})
        # env.lang verlangt eine aktive Sprache
        self.env['res.lang']._activate_lang('de_DE')
        aktion = skript.with_user(self.editor).with_context(lang='de_DE').action_hilfe_oeffnen()
        self.assertEqual(aktion['url'], ANLEITUNG_DE)

    def test_aktion_fuer_voip_benutzer_ohne_editorrecht(self):
        # Die Hilfe braucht kein Editorrecht, nur WB VoIP (Gruppe des Formulars)
        skript, _fassung = self._skript()
        aktion = skript.with_user(self.user_a).with_context(lang='en_US').action_hilfe_oeffnen()
        self.assertEqual(aktion['url'], ANLEITUNG_EN)

    def test_aktion_nicht_fuer_fremde(self):
        skript, _fassung = self._skript()
        fremd = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Ohne VoIP', 'login': 'hilfe_ohne_voip',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id])]})
        with self.assertRaises(AccessError):
            skript.with_user(fremd).action_hilfe_oeffnen()

    def test_editor_daten_mit_hilfe(self):
        _skript, fassung = self._skript()
        daten = fassung.with_user(self.editor).with_context(lang='en_US').wb_voip_skript_editor_laden()
        self.assertEqual(daten['hilfe_url'], ANLEITUNG_EN)
