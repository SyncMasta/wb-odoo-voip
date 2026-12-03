from odoo.exceptions import AccessError, UserError, ValidationError

from .common import SkriptCase


class FassungCase(SkriptCase):
    """Helpers to build script versions as the editor."""

    def _skript(self, name='Testskript'):
        skript = self.env['wb.voip.skript'].with_user(self.editor).create({'name': name})
        return skript, skript.entwurf_id

    def _schritt(self, fassung, name, **werte):
        return self.env['wb.voip.skript.schritt'].with_user(self.editor).create(
            dict({'fassung_id': fassung.id, 'name': name}, **werte))

    def _frage(self, schritt, key, **werte):
        return self.env['wb.voip.skript.frage'].with_user(self.editor).create(
            dict({'schritt_id': schritt.id, 'key': key, 'text': key, 'typ': 'text'}, **werte))

    def _uebergang(self, schritt, ziel, bedingung=None, **werte):
        return self.env['wb.voip.skript.uebergang'].with_user(self.editor).create(
            dict({'schritt_id': schritt.id, 'ziel_id': ziel.id, 'bedingung': bedingung}, **werte))

    def _einfach(self):
        """Start (question ``raucher``) → end; returns (skript, fassung, start, ende)."""
        skript, fassung = self._skript()
        ende = self._schritt(fassung, 'Ende', ist_ende=True)
        start = self._schritt(fassung, 'Start', standard_nachfolger_id=ende.id)
        self._frage(start, 'raucher', typ='janein')
        fassung.start_schritt_id = start
        return skript, fassung, start, ende


class TestFassung(FassungCase):

    def test_skript_legt_entwurf_an(self):
        skript, fassung = self._skript()
        self.assertEqual(fassung.zustand, 'entwurf')
        self.assertEqual(fassung.nummer, 1)
        self.assertFalse(skript.aktuelle_id)

    def test_veroeffentlichen_sperrt_aenderung(self):
        skript, fassung, start, ende = self._einfach()
        fassung.action_veroeffentlichen()
        self.assertEqual(fassung.zustand, 'veroeffentlicht')
        self.assertEqual(skript.aktuelle_id, fassung)
        self.assertFalse(skript.entwurf_id)
        self.assertEqual(fassung.veroeffentlicht_von, self.editor)
        self.assertTrue(fassung.veroeffentlicht_am)
        with self.assertRaises(UserError):
            start.write({'name': 'Neu'})
        with self.assertRaises(UserError):
            start.frage_ids.write({'text': 'Neu'})
        with self.assertRaises(UserError):
            ende.unlink()
        with self.assertRaises(UserError):
            self._frage(ende, 'neu')
        with self.assertRaises(UserError):
            fassung.write({'start_schritt_id': ende.id})
        with self.assertRaises(UserError):
            fassung.unlink()

    def test_zustand_nicht_direkt_schreibbar(self):
        _skript, fassung, _start, _ende = self._einfach()
        with self.assertRaises(UserError):
            fassung.write({'zustand': 'veroeffentlicht'})

    def test_pruefung_sackgasse(self):
        _skript, fassung = self._skript()
        sackgasse = self._schritt(fassung, 'Sackgasse Beratung')
        start = self._schritt(fassung, 'Start', standard_nachfolger_id=sackgasse.id)
        fassung.start_schritt_id = start
        with self.assertRaises(ValidationError) as fehler:
            fassung.action_veroeffentlichen()
        self.assertIn('Sackgasse Beratung', str(fehler.exception))
        self.assertEqual(fassung.zustand, 'entwurf')

    def test_pruefung_ohne_start(self):
        _skript, fassung = self._skript()
        self._schritt(fassung, 'Ende', ist_ende=True)
        with self.assertRaises(ValidationError):
            fassung.action_veroeffentlichen()

    def test_pruefung_unerreichbar(self):
        _skript, fassung, _start, _ende = self._einfach()
        self._schritt(fassung, 'Insel', ist_ende=True)
        with self.assertRaises(ValidationError) as fehler:
            fassung.action_veroeffentlichen()
        self.assertIn('Insel', str(fehler.exception))

    def test_pruefung_schleife_ohne_ausgang(self):
        _skript, fassung = self._skript()
        ende = self._schritt(fassung, 'Ende', ist_ende=True)
        a = self._schritt(fassung, 'Schleife A')
        b = self._schritt(fassung, 'Schleife B', standard_nachfolger_id=a.id)
        a.standard_nachfolger_id = b
        start = self._schritt(fassung, 'Start', standard_nachfolger_id=a.id)
        self._frage(start, 'weiter', typ='janein')
        self._uebergang(start, ende, {'frage': 'weiter', 'op': 'gleich', 'wert': False})
        fassung.start_schritt_id = start
        with self.assertRaises(ValidationError) as fehler:
            fassung.action_veroeffentlichen()
        meldung = str(fehler.exception)
        self.assertIn('Schleife A', meldung)
        self.assertIn('Schleife B', meldung)

    def test_pruefung_selbstschleife_ohne_ausgang(self):
        _skript, fassung = self._skript()
        a = self._schritt(fassung, 'Kreisel')
        a.standard_nachfolger_id = a
        fassung.start_schritt_id = a
        with self.assertRaises(ValidationError) as fehler:
            fassung.action_veroeffentlichen()
        self.assertIn('Kreisel', str(fehler.exception))

    def test_schleife_mit_ausgang_erlaubt(self):
        skript, fassung = self._skript()
        ende = self._schritt(fassung, 'Ende', ist_ende=True)
        a = self._schritt(fassung, 'A')
        b = self._schritt(fassung, 'B', standard_nachfolger_id=a.id)
        a.standard_nachfolger_id = b
        self._frage(b, 'fertig', typ='janein')
        self._uebergang(b, ende, {'frage': 'fertig', 'op': 'gleich', 'wert': True})
        fassung.start_schritt_id = a
        fassung.action_veroeffentlichen()
        self.assertEqual(skript.aktuelle_id, fassung)

    def test_bedingung_auf_spaetere_frage_abgelehnt(self):
        _skript, fassung = self._skript()
        ende = self._schritt(fassung, 'Ende', ist_ende=True)
        spaeter = self._schritt(fassung, 'Später', standard_nachfolger_id=ende.id)
        self._frage(spaeter, 'alter', typ='zahl')
        start = self._schritt(fassung, 'Start', standard_nachfolger_id=spaeter.id)
        self._uebergang(start, ende, {'frage': 'alter', 'op': 'groesser', 'wert': 60})
        fassung.start_schritt_id = start
        with self.assertRaises(ValidationError) as fehler:
            fassung.action_veroeffentlichen()
        self.assertIn('alter', str(fehler.exception))

    def test_sichtbarkeit_auf_spaetere_frage_abgelehnt(self):
        _skript, fassung = self._skript()
        ende = self._schritt(fassung, 'Ende', ist_ende=True)
        self._frage(ende, 'beruf')
        start = self._schritt(fassung, 'Start', standard_nachfolger_id=ende.id)
        self._frage(start, 'name', sichtbar_wenn={'frage': 'beruf', 'op': 'nicht_leer'})
        fassung.start_schritt_id = start
        with self.assertRaises(ValidationError):
            fassung.action_veroeffentlichen()

    def test_bedingung_auf_fruehere_und_eigene_frage_erlaubt(self):
        skript, fassung = self._skript()
        ende = self._schritt(fassung, 'Ende', ist_ende=True,
                             sichtbar_wenn={'frage': 'raucher', 'op': 'nicht_leer'})
        zweig = self._schritt(fassung, 'Zweig', standard_nachfolger_id=ende.id)
        self._frage(zweig, 'menge', typ='zahl',
                    sichtbar_wenn={'und': [{'frage': 'raucher', 'op': 'gleich', 'wert': True},
                                           {'frage': 'seit', 'op': 'nicht_leer'}]})
        self._frage(zweig, 'seit', typ='datum')
        start = self._schritt(fassung, 'Start', standard_nachfolger_id=ende.id)
        self._frage(start, 'raucher', typ='janein')
        self._uebergang(start, zweig, {'frage': 'raucher', 'op': 'gleich', 'wert': True})
        fassung.start_schritt_id = start
        fassung.action_veroeffentlichen()
        self.assertEqual(skript.aktuelle_id, fassung)

    def test_bedingung_ungueltig_beim_speichern(self):
        _skript, fassung, start, ende = self._einfach()
        with self.assertRaises(ValidationError):
            self._uebergang(start, ende, {'frage': 'raucher', 'op': 'eval', 'wert': 1})

    def test_art9_ohne_feldzuordnung(self):
        _skript, fassung, start, _ende = self._einfach()
        with self.assertRaises(ValidationError):
            self._frage(start, 'krankheit', besondere_kategorie=True,
                        ziel_modell='res.partner', ziel_feld='function')

    def test_feldzuordnung_nur_erlaubte_felder(self):
        _skript, fassung, start, _ende = self._einfach()
        with self.assertRaises(ValidationError):
            self._frage(start, 'verkaeufer', ziel_modell='crm.lead', ziel_feld='user_id')
        frage = self._frage(start, 'beruf', ziel_modell='res.partner', ziel_feld='function')
        self.assertEqual(frage.ziel_feld, 'function')

    def test_key_format_und_eindeutig(self):
        _skript, fassung, start, ende = self._einfach()
        with self.assertRaises(ValidationError):
            self._frage(start, 'Großbuchstabe')
        with self.assertRaises(ValidationError):
            # gleicher Key in derselben Fassung (auch in anderem Schritt)
            self._frage(ende, 'raucher')

    def test_optionen_gepruefte_liste(self):
        _skript, fassung, start, _ende = self._einfach()
        with self.assertRaises(ValidationError):
            self._frage(start, 'farbe', typ='auswahl')
        with self.assertRaises(ValidationError):
            self._frage(start, 'farbe', typ='auswahl', optionen=['rot', 1])
        with self.assertRaises(ValidationError):
            self._frage(start, 'farbe', typ='auswahl', optionen=['x'] * 51)
        frage = self._frage(start, 'farbe', typ='auswahl', optionen=['rot', 'grün'])
        self.assertEqual(frage.optionen, ['rot', 'grün'])

    def test_verweis_in_andere_fassung_abgelehnt(self):
        _skript, fassung, start, _ende = self._einfach()
        _skript2, fassung2 = self._skript('Anderes')
        fremd = self._schritt(fassung2, 'Fremd', ist_ende=True)
        with self.assertRaises(ValidationError):
            start.standard_nachfolger_id = fremd
        with self.assertRaises(ValidationError):
            fassung.start_schritt_id = fremd

    def test_inhalt_nicht_verschiebbar(self):
        _skript, fassung, start, ende = self._einfach()
        _skript2, fassung2 = self._skript('Anderes')
        with self.assertRaises(UserError):
            start.write({'fassung_id': fassung2.id})
        with self.assertRaises(UserError):
            start.frage_ids.write({'schritt_id': ende.id})
        with self.assertRaises(UserError):
            start.frage_ids.write({'fassung_id': fassung2.id})

    def test_kein_inhalt_in_fremder_firma(self):
        firma2 = self.env['res.company'].create({'name': 'Andere Firma Inhalt'})
        fremd = self.env['wb.voip.skript'].create({'name': 'Fremd', 'company_id': firma2.id})
        with self.assertRaises(AccessError):
            self._schritt(fremd.entwurf_id, 'Eingeschleust')

    def test_entwurf_kopie_behaelt_keys(self):
        skript, alt, start, ende = self._einfach()
        self._uebergang(start, ende, {'frage': 'raucher', 'op': 'gleich', 'wert': True},
                        knopf_text='Raucher')
        self.env['wb.voip.skript.einwand'].with_user(self.editor).create({
            'fassung_id': alt.id, 'name': 'Kein Interesse', 'antwort': '<p>Verstehe</p>',
            'sprung_id': ende.id})
        alt.action_veroeffentlichen()
        aktion = skript.with_user(self.editor).action_entwurf_anlegen()
        neu = skript.entwurf_id
        self.assertEqual(aktion['res_id'], neu.id)
        self.assertEqual(aktion['res_model'], 'wb.voip.skript.fassung')
        self.assertEqual(neu.nummer, 2)
        self.assertEqual(neu.zustand, 'entwurf')
        self.assertEqual(neu.schritt_ids.frage_ids.mapped('key'), ['raucher'])
        self.assertNotEqual(neu.schritt_ids.frage_ids, alt.schritt_ids.frage_ids)
        self.assertEqual(neu.start_schritt_id.fassung_id, neu)
        self.assertEqual(neu.start_schritt_id.name, 'Start')
        self.assertEqual(neu.start_schritt_id.standard_nachfolger_id.fassung_id, neu)
        self.assertEqual(neu.start_schritt_id.uebergang_ids.ziel_id.fassung_id, neu)
        self.assertEqual(neu.start_schritt_id.uebergang_ids.knopf_text, 'Raucher')
        self.assertEqual(neu.einwand_ids.sprung_id.fassung_id, neu)
        # Zweiter Aufruf liefert denselben Entwurf
        self.assertEqual(skript.with_user(self.editor).action_entwurf_anlegen()['res_id'], neu.id)
        neu.start_schritt_id.name = 'Begrüßung'
        neu.action_veroeffentlichen()
        self.assertEqual(alt.zustand, 'alt')
        self.assertEqual(skript.aktuelle_id, neu)
        self.assertEqual(alt.start_schritt_id.name, 'Start')

    def test_benutzer_sieht_nur_veroeffentlichte(self):
        skript, fassung, _start, _ende = self._einfach()
        Fassung = self.env['wb.voip.skript.fassung'].with_user(self.user_a)
        self.assertFalse(Fassung.search([('id', '=', fassung.id)]))
        fassung.action_veroeffentlichen()
        self.assertEqual(Fassung.search([('id', '=', fassung.id)]), fassung)
        self.assertEqual(len(Fassung.browse(fassung.id).schritt_ids), 2)
        with self.assertRaises(AccessError):
            self.env['wb.voip.skript'].with_user(self.user_a).create({'name': 'Verboten'})
        with self.assertRaises(AccessError):
            skript.with_user(self.user_a).action_entwurf_anlegen()

    def test_fremde_firma_unsichtbar(self):
        firma2 = self.env['res.company'].create({'name': 'Andere Firma Skript'})
        skript = self.env['wb.voip.skript'].create({'name': 'Fremd', 'company_id': firma2.id})
        fassung = skript.entwurf_id
        self.assertEqual(fassung.company_id, firma2)
        als_editor = self.env['wb.voip.skript'].with_user(self.editor)
        self.assertFalse(als_editor.search([('id', '=', skript.id)]))
        self.assertFalse(self.env['wb.voip.skript.fassung'].with_user(self.editor).search(
            [('id', '=', fassung.id)]))

    def test_ohne_lizenz_kein_veroeffentlichen(self):
        _skript, fassung, _start, _ende = self._einfach()
        self._lizenz_fehlt()
        with self.assertRaises(UserError):
            fassung.action_veroeffentlichen()
        self.assertEqual(fassung.zustand, 'entwurf')

    def test_meldung_deutsch(self):
        self.env['res.lang']._activate_lang('de_DE')
        _skript, fassung = self._skript()
        sackgasse = self._schritt(fassung, 'Sackgasse')
        fassung.start_schritt_id = sackgasse
        with self.assertRaises(ValidationError) as fehler:
            fassung.with_context(lang='de_DE').action_veroeffentlichen()
        self.assertIn('Nachfolger', str(fehler.exception))
        with self.assertRaises(ValidationError) as fehler:
            self.env['wb.voip.skript.uebergang'].with_user(self.editor).with_context(
                lang='de_DE').create({
                    'schritt_id': sackgasse.id, 'ziel_id': sackgasse.id,
                    'bedingung': {'frage': 'x', 'op': 'unbekannt', 'wert': 1}})
        self.assertIn('Unbekannter Vergleich', str(fehler.exception))
