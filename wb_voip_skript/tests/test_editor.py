from odoo.exceptions import AccessError, UserError

from odoo.addons.wb_voip_skript.models.editor import EditorKonflikt

from .test_fassung import FassungCase


def _schritt(ref, name, **werte):
    """Return a step as the editor sends it (all keys, no questions or transitions)."""
    daten = {
        'id': ref, 'name': name, 'text': '', 'ist_ende': False, 'abschluss_vorschlag': False,
        'standard_nachfolger_id': False, 'sichtbar_wenn': None, 'pos_x': 0, 'pos_y': 0,
        'fragen': [], 'uebergaenge': [],
    }
    daten.update(werte)
    return daten


def _frage(ref, key, **werte):
    daten = {
        'id': ref, 'key': key, 'text': key, 'typ': 'text', 'optionen': None, 'pflicht': False,
        'sichtbar_wenn': None, 'besondere_kategorie': False, 'ziel_modell': False,
        'ziel_feld': False,
    }
    daten.update(werte)
    return daten


def _uebergang(ref, ziel, **werte):
    daten = {'id': ref, 'ziel_id': ziel, 'bedingung': None, 'knopf_text': False,
             'pflicht_ignorieren': False}
    daten.update(werte)
    return daten


class TestEditor(FassungCase):

    def _stand(self, fassung):
        return fassung.with_user(self.editor).wb_voip_skript_editor_laden()['fassung']['stand']

    def _speichern(self, fassung, aenderungen, benutzer=None):
        if isinstance(aenderungen, dict) and 'stand' not in aenderungen:
            aenderungen = dict(aenderungen, stand=self._stand(fassung))
        return fassung.with_user(benutzer or self.editor).wb_voip_skript_editor_speichern(aenderungen)

    def _zwei_schritte(self):
        """Payload: start (question ``raucher``) → end, both new."""
        return {
            'start_schritt_id': 'neu_1',
            'schritte': [
                _schritt('neu_1', 'Start', pos_x=40, pos_y=60, standard_nachfolger_id='neu_2',
                         fragen=[_frage('neu_3', 'raucher', typ='janein', pflicht=True)]),
                _schritt('neu_2', 'Ende', ist_ende=True, pos_x=300, pos_y=60),
            ],
            'einwaende': [],
        }

    def test_editor_speichert_neue_schritte_und_uebergaenge(self):
        _skript, fassung = self._skript()
        daten = self._zwei_schritte()
        daten['schritte'][0]['uebergaenge'] = [_uebergang(
            'neu_4', 'neu_2', bedingung={'frage': 'raucher', 'op': 'gleich', 'wert': True},
            knopf_text='Raucher')]
        daten['einwaende'] = [{'id': 'neu_5', 'name': 'Keine Zeit', 'antwort': '<p>Kurz</p>',
                               'sprung_id': 'neu_2'}]
        ergebnis = self._speichern(fassung, daten)
        ids = ergebnis['ids']
        start = self.env['wb.voip.skript.schritt'].browse(ids['neu_1'])
        ende = self.env['wb.voip.skript.schritt'].browse(ids['neu_2'])
        self.assertEqual(fassung.start_schritt_id, start)
        self.assertEqual((start.pos_x, start.pos_y), (40, 60))
        self.assertEqual(start.standard_nachfolger_id, ende)
        self.assertEqual(start.frage_ids.key, 'raucher')
        self.assertEqual(start.uebergang_ids.ziel_id, ende)
        self.assertEqual(start.uebergang_ids.knopf_text, 'Raucher')
        self.assertEqual(fassung.einwand_ids.sprung_id, ende)
        # Ergebnis enthält den neuen Stand (wie Laden) ohne Befunde: veröffentlichbar
        self.assertEqual([s['id'] for s in ergebnis['schritte']], [start.id, ende.id])
        self.assertEqual(ergebnis['befunde'], [])
        fassung.with_user(self.editor).action_veroeffentlichen()

    def test_editor_aendert_und_loescht(self):
        _skript, fassung, start, ende = self._einfach()
        alt = self._schritt(fassung, 'Weg damit')
        daten = fassung.with_user(self.editor).wb_voip_skript_editor_laden()
        self.assertEqual({s['name'] for s in daten['schritte']}, {'Start', 'Ende', 'Weg damit'})
        schritte = [s for s in daten['schritte'] if s['id'] != alt.id]
        for s in schritte:
            if s['id'] == start.id:
                s['name'] = 'Begrüßung'
                s['pos_x'] = 500
                s['fragen'] = []
        self._speichern(fassung, {'start_schritt_id': start.id, 'schritte': schritte,
                                  'einwaende': []})
        self.assertFalse(alt.exists())
        self.assertEqual(start.name, 'Begrüßung')
        self.assertEqual(start.pos_x, 500)
        self.assertFalse(start.frage_ids)
        self.assertEqual(ende.name, 'Ende')

    def test_editor_nur_entwurf(self):
        _skript, fassung, start, _ende = self._einfach()
        fassung.with_user(self.editor).action_veroeffentlichen()
        daten = fassung.with_user(self.editor).wb_voip_skript_editor_laden()
        self.assertFalse(daten['fassung']['bearbeitbar'])
        daten['schritte'][0]['name'] = 'Neu'
        with self.assertRaises(UserError):
            self._speichern(fassung, {'start_schritt_id': start.id, 'schritte': daten['schritte'],
                                      'einwaende': []})
        self.assertEqual(start.name, 'Start')

    def test_editor_nur_editor(self):
        _skript, fassung, _start, _ende = self._einfach()
        with self.assertRaises(AccessError):
            self._speichern(fassung, self._zwei_schritte(), benutzer=self.user_a)
        with self.assertRaises(AccessError):
            fassung.with_user(self.user_a).wb_voip_skript_editor_laden()
        # Auch eine veröffentlichte Fassung (für Agenten lesbar) lädt der Editor nur für Editoren
        fassung.with_user(self.editor).action_veroeffentlichen()
        with self.assertRaises(AccessError):
            fassung.with_user(self.user_a).wb_voip_skript_editor_laden()

    def test_editor_lehnt_fremde_ids_ab(self):
        _skript, fassung, start, ende = self._einfach()
        _skript2, fremd, fremd_start, _fremd_ende = self._einfach()
        faelle = [
            # Schritt einer anderen Fassung
            {'start_schritt_id': start.id, 'einwaende': [], 'schritte': [
                _schritt(start.id, 'Start', standard_nachfolger_id=ende.id),
                _schritt(ende.id, 'Ende', ist_ende=True),
                _schritt(fremd_start.id, 'Fremd', ist_ende=True)]},
            # Nachfolger in einer anderen Fassung
            {'start_schritt_id': start.id, 'einwaende': [], 'schritte': [
                _schritt(start.id, 'Start', standard_nachfolger_id=fremd_start.id),
                _schritt(ende.id, 'Ende', ist_ende=True)]},
            # Frage einer anderen Fassung
            {'start_schritt_id': start.id, 'einwaende': [], 'schritte': [
                _schritt(start.id, 'Start', standard_nachfolger_id=ende.id,
                         fragen=[_frage(fremd_start.frage_ids.id, 'raucher')]),
                _schritt(ende.id, 'Ende', ist_ende=True)]},
            # Frage eines anderen Schritts derselben Fassung (Verschieben ist nicht erlaubt)
            {'start_schritt_id': start.id, 'einwaende': [], 'schritte': [
                _schritt(start.id, 'Start', standard_nachfolger_id=ende.id),
                _schritt(ende.id, 'Ende', ist_ende=True,
                         fragen=[_frage(start.frage_ids.id, 'raucher')])]},
            # Ziel eines Übergangs aus einer anderen Fassung
            {'start_schritt_id': start.id, 'einwaende': [], 'schritte': [
                _schritt(start.id, 'Start', standard_nachfolger_id=ende.id,
                         uebergaenge=[_uebergang('neu_1', fremd_start.id)]),
                _schritt(ende.id, 'Ende', ist_ende=True)]},
            # Einwand-Sprung in eine andere Fassung
            {'start_schritt_id': start.id, 'schritte': [
                _schritt(start.id, 'Start', standard_nachfolger_id=ende.id),
                _schritt(ende.id, 'Ende', ist_ende=True)],
             'einwaende': [{'id': 'neu_1', 'name': 'x', 'antwort': '', 'sprung_id': fremd_start.id}]},
            # Start in einer anderen Fassung (als Zahl)
            {'start_schritt_id': fremd_start.id, 'einwaende': [], 'schritte': [
                _schritt(start.id, 'Start', standard_nachfolger_id=ende.id),
                _schritt(ende.id, 'Ende', ist_ende=True)]},
            # Unbekannte vorläufige Id als Ziel
            {'start_schritt_id': 'neu_9', 'einwaende': [], 'schritte': [
                _schritt(start.id, 'Start', standard_nachfolger_id=ende.id),
                _schritt(ende.id, 'Ende', ist_ende=True)]},
            # Dieselbe Id zweimal
            {'start_schritt_id': start.id, 'einwaende': [], 'schritte': [
                _schritt(start.id, 'Start', standard_nachfolger_id=ende.id),
                _schritt(start.id, 'Start 2', ist_ende=True),
                _schritt(ende.id, 'Ende', ist_ende=True)]},
        ]
        for daten in faelle:
            with self.subTest(daten=daten), self.assertRaises(UserError):
                self._speichern(fassung, daten)
        # Nichts geändert, auch nicht an der fremden Fassung
        self.assertEqual(fassung.schritt_ids, start | ende)
        self.assertEqual(start.frage_ids.key, 'raucher')
        self.assertEqual(fremd_start.name, 'Start')
        self.assertEqual(fremd.schritt_ids.fassung_id, fremd)

    def test_editor_prueft_eingaben(self):
        _skript, fassung = self._skript()
        faelle = []
        for aenderung in [
            lambda d: d['schritte'][0].update(name=''),
            lambda d: d['schritte'][0].update(name='x' * 201),
            lambda d: d['schritte'][0].update(pos_x='10'),
            lambda d: d['schritte'][0].update(ist_ende='ja'),
            lambda d: d['schritte'][0].update(unbekannt=1),
            lambda d: d['schritte'][0].update(sichtbar_wenn={'frage': 'gibtsnicht', 'op': 'leer'}),
            lambda d: d['schritte'][0].update(sichtbar_wenn={'frage': 'raucher', 'op': 'eval'}),
            lambda d: d['schritte'][0]['fragen'][0].update(typ='sql'),
            lambda d: d['schritte'][0]['fragen'][0].update(ziel_modell='crm.lead',
                                                           ziel_feld='user_id'),
            lambda d: d['schritte'][0]['fragen'][0].update(ziel_modell='res.users',
                                                           ziel_feld='name'),
            lambda d: d['schritte'][0]['fragen'][0].update(besondere_kategorie=True,
                                                           ziel_modell='res.partner',
                                                           ziel_feld='comment'),
            # Typen vor dem Vergleich prüfen (Listen/Objekte sind nicht hashbar)
            lambda d: d['schritte'][0]['fragen'][0].update(typ=['janein']),
            lambda d: d['schritte'][0]['fragen'][0].update(ziel_modell=['crm.lead'], ziel_feld='name'),
            lambda d: d['schritte'][0]['fragen'][0].update(ziel_modell={'a': 1}),
            lambda d: d['schritte'][0]['fragen'][0].update(ziel_feld=['name']),
            lambda d: d['schritte'][0]['fragen'][0].update(key=['raucher']),
            # Optionen: nur bei Auswahl, Liste verschiedener Texte, Anzahl und Länge begrenzt
            lambda d: d['schritte'][0]['fragen'][0].update(optionen=['ja']),
            lambda d: d['schritte'][0]['fragen'][0].update(typ='auswahl', optionen=[]),
            lambda d: d['schritte'][0]['fragen'][0].update(typ='auswahl', optionen='ja'),
            lambda d: d['schritte'][0]['fragen'][0].update(typ='auswahl', optionen=[1, 2]),
            lambda d: d['schritte'][0]['fragen'][0].update(typ='auswahl', optionen=[['a']]),
            lambda d: d['schritte'][0]['fragen'][0].update(typ='auswahl', optionen=['a', 'a']),
            lambda d: d['schritte'][0]['fragen'][0].update(typ='auswahl', optionen=['x' * 201]),
            lambda d: d['schritte'][0]['fragen'][0].update(
                typ='auswahl', optionen=[f'o{i}' for i in range(51)]),
            # Steuer- und Bidi-Zeichen in Namen, Fragen, Knöpfen und Optionen
            lambda d: d['schritte'][0].update(name='Start\x00'),
            lambda d: d['schritte'][0].update(name='Start\u202e'),
            lambda d: d['schritte'][0]['fragen'][0].update(text='Raucher\u2028?'),
            lambda d: d['schritte'][0]['uebergaenge'].append(
                _uebergang('neu_9', 'neu_2', knopf_text='Weiter\u2066')),
            lambda d: d['schritte'][0]['fragen'][0].update(typ='auswahl', optionen=['a\x1b']),
            lambda d: d['einwaende'].append(
                {'id': 'neu_8', 'name': 'Zeit\x07', 'antwort': '', 'sprung_id': False}),
            # NUL und andere C0-Steuerzeichen auch in HTML-Texten (sonst Datenbankfehler)
            lambda d: d['schritte'][0].update(text='<p>Hallo\x00</p>'),
            lambda d: d['schritte'][0].update(text='<p>Hallo\x1b</p>'),
            lambda d: d['einwaende'].append(
                {'id': 'neu_8', 'name': 'Zeit', 'antwort': '<p>\x00</p>', 'sprung_id': False}),
            lambda d: d.update(schritte='alles'),
            lambda d: d.update(einwaende=[{'id': 'neu_7', 'name': 'x', 'antwort': '',
                                           'sprung_id': 99999999}]),
            lambda d: d.update(start_schritt_id=True),
        ]:
            daten = self._zwei_schritte()
            aenderung(daten)
            faelle.append(daten)
        for daten in faelle:
            with self.subTest(daten=daten), self.assertRaises(UserError):
                self._speichern(fassung, daten)
        self.assertFalse(fassung.schritt_ids)
        with self.assertRaises(UserError):
            self._speichern(fassung, 'kaputt')
        # Gültige Auswahl mit Optionen wird angenommen; HTML mit Tab und Zeilenumbruch auch
        daten = self._zwei_schritte()
        daten['schritte'][0]['fragen'][0].update(typ='auswahl', optionen=['ja', 'nein'])
        daten['schritte'][0]['text'] = '<p>Hallo\n\tWelt</p>'
        self._speichern(fassung, daten)
        self.assertEqual(fassung.schritt_ids.frage_ids.optionen, ['ja', 'nein'])

    def test_editor_konflikt_eigene_ausnahme(self):
        """Only outdated drafts raise ``EditorKonflikt`` (the editor offers "Reload" just then)."""
        _skript, fassung = self._skript()
        stand = self._stand(fassung)
        self._speichern(fassung, dict(self._zwei_schritte(), stand=stand))
        with self.assertRaises(EditorKonflikt):
            self._speichern(fassung, dict(self._zwei_schritte(), stand=stand))
        daten = self._zwei_schritte()
        daten['schritte'][0]['name'] = ''
        with self.assertRaises(UserError) as fehler:
            self._speichern(fassung, daten)
        self.assertNotIsInstance(fehler.exception, EditorKonflikt)
        # Inzwischen veröffentlicht: ebenfalls veraltet
        stand = self._stand(fassung)
        fassung.with_user(self.editor).action_veroeffentlichen()
        with self.assertRaises(EditorKonflikt):
            self._speichern(fassung, dict(self._zwei_schritte(), stand=stand))

    def test_editor_ids_je_art(self):
        """Ids of steps, questions, transitions and objections overlap; each kind is checked alone."""
        _skript, fassung = self._skript()
        cr = self.env.cr
        tabellen = ['wb_voip_skript_schritt', 'wb_voip_skript_frage', 'wb_voip_skript_uebergang',
                    'wb_voip_skript_einwand']
        hoechste = 0
        for tabelle in tabellen:
            cr.execute(f"SELECT last_value FROM {tabelle}_id_seq")  # noqa: S608 (feste Namen)
            hoechste = max(hoechste, cr.fetchone()[0])
        for tabelle in tabellen:
            cr.execute("SELECT setval(%s, %s)", [f'{tabelle}_id_seq', hoechste + 10])
        ende = self._schritt(fassung, 'Ende', ist_ende=True)
        start = self._schritt(fassung, 'Start', standard_nachfolger_id=ende.id)
        fassung.start_schritt_id = start
        # Gleiche Ids in allen Arten
        cr.execute("SELECT setval(%s, %s)", ['wb_voip_skript_frage_id_seq', start.id - 1])
        frage = self._frage(start, 'raucher', typ='janein')
        cr.execute("SELECT setval(%s, %s)", ['wb_voip_skript_uebergang_id_seq', start.id - 1])
        uebergang = self._uebergang(start, ende, None, knopf_text='Ende')
        cr.execute("SELECT setval(%s, %s)", ['wb_voip_skript_einwand_id_seq', start.id - 1])
        einwand = self.env['wb.voip.skript.einwand'].with_user(self.editor).create(
            {'fassung_id': fassung.id, 'name': 'Keine Zeit'})
        self.assertEqual({frage.id, uebergang.id, einwand.id}, {start.id})
        daten = fassung.with_user(self.editor).wb_voip_skript_editor_laden()
        payload = {key: daten['fassung'][key] for key in ('stand', 'start_schritt_id')}
        payload.update(schritte=daten['schritte'], einwaende=daten['einwaende'])
        self._speichern(fassung, payload)
        self.assertTrue(frage.exists() and uebergang.exists() and einwand.exists())
        # Frage weglassen: nur sie wird gelöscht
        daten = fassung.with_user(self.editor).wb_voip_skript_editor_laden()
        for schritt in daten['schritte']:
            schritt['fragen'] = []
        payload = {key: daten['fassung'][key] for key in ('stand', 'start_schritt_id')}
        payload.update(schritte=daten['schritte'], einwaende=daten['einwaende'])
        self._speichern(fassung, payload)
        self.assertFalse(frage.exists())
        self.assertTrue(uebergang.exists() and einwand.exists() and start.exists())

    def test_editor_uebergang_umhaengen_und_ziel_loeschen(self):
        _skript, fassung, start, ende = self._einfach()
        mitte = self._schritt(fassung, 'Mitte', standard_nachfolger_id=ende.id)
        uebergang = self._uebergang(start, mitte, None, knopf_text='Weiter')
        daten = fassung.with_user(self.editor).wb_voip_skript_editor_laden()
        schritte = [s for s in daten['schritte'] if s['id'] != mitte.id]
        for s in schritte:
            for u in s['uebergaenge']:
                u['ziel_id'] = ende.id
        self._speichern(fassung, {'stand': daten['fassung']['stand'],
                                  'start_schritt_id': start.id, 'schritte': schritte,
                                  'einwaende': []})
        self.assertFalse(mitte.exists())
        self.assertTrue(uebergang.exists())
        self.assertEqual(uebergang.ziel_id, ende)

    def test_editor_optimistische_sperre(self):
        _skript, fassung = self._skript()
        stand = self._stand(fassung)
        self._speichern(fassung, dict(self._zwei_schritte(), stand=stand))
        # Zweites Fenster mit dem alten Stand: abgelehnt, nichts geändert
        daten = self._zwei_schritte()
        daten['schritte'][0]['name'] = 'Anders'
        with self.assertRaisesRegex(UserError, 'changed in the meantime'):
            self._speichern(fassung, dict(daten, stand=stand))
        self.assertNotIn('Anders', fassung.schritt_ids.mapped('name'))
        # Auch eine Änderung außerhalb des Editors ändert den Stand
        stand = self._stand(fassung)
        fassung.schritt_ids[:1].with_user(self.editor).write({'name': 'Von Hand'})
        with self.assertRaises(UserError):
            self._speichern(fassung, dict(self._zwei_schritte(), stand=stand))
        with self.assertRaises(UserError):
            self._speichern(fassung, dict(self._zwei_schritte(), stand=None))

    def test_editor_feldzuordnung_erlaubt(self):
        _skript, fassung = self._skript()
        daten = self._zwei_schritte()
        daten['schritte'][0]['fragen'].append(
            _frage('neu_8', 'funktion', ziel_modell='res.partner', ziel_feld='function'))
        self._speichern(fassung, daten)
        frage = fassung.schritt_ids.frage_ids.filtered(lambda f: f.key == 'funktion')
        self.assertEqual((frage.ziel_modell, frage.ziel_feld), ('res.partner', 'function'))
        felder = fassung.with_user(self.editor).wb_voip_skript_editor_laden()['felder']
        self.assertIn('function', [f['name'] for f in felder['res.partner']])
        self.assertNotIn('user_id', [f['name'] for f in felder['crm.lead']])

    def test_editor_befunde_mit_schritt(self):
        _skript, fassung = self._skript()
        sackgasse = self._schritt(fassung, 'Sackgasse')
        start = self._schritt(fassung, 'Start', standard_nachfolger_id=sackgasse.id)
        fassung.start_schritt_id = start
        befunde = fassung.with_user(self.editor).wb_voip_skript_editor_laden()['befunde']
        self.assertIn(sackgasse.id, [b['schritt_id'] for b in befunde])
        self.assertTrue(any('Sackgasse' in b['text'] for b in befunde))

    def test_ablauf_bearbeiten_oeffnet_editor_am_entwurf(self):
        skript, fassung, _start, _ende = self._einfach()
        fassung.with_user(self.editor).action_veroeffentlichen()
        aktion = skript.with_user(self.editor).action_ablauf_bearbeiten()
        self.assertEqual(aktion['tag'], 'wb_voip_skript.editor')
        self.assertEqual(aktion['params']['fassung_id'], skript.entwurf_id.id)
        self.assertNotEqual(skript.entwurf_id, fassung)
        with self.assertRaises(AccessError):
            skript.with_user(self.user_a).action_ablauf_bearbeiten()


class TestVorschau(FassungCase):

    def setUp(self):
        super().setUp()
        _skript, self.fassung, self.start, self.ende = self._einfach()
        self.mitte = self._schritt(self.fassung, 'Mitte', standard_nachfolger_id=self.ende.id)
        self._frage(self.mitte, 'menge', typ='zahl', pflicht=True)
        self.start.frage_ids.pflicht = True
        self.knopf = self._uebergang(self.start, self.mitte, None, knopf_text='Weiter zur Menge')
        self.einwand = self.env['wb.voip.skript.einwand'].with_user(self.editor).create({
            'fassung_id': self.fassung.id, 'name': 'Keine Zeit', 'sprung_id': self.ende.id})
        self.Vorschau = self.fassung.with_user(self.editor)

    def _zaehlen(self):
        return (self.env['wb.voip.skript.lauf'].sudo().search_count([]),
                self.env['wb.voip.skript.antwort'].sudo().search_count([]))

    def test_vorschau_schreibt_nichts(self):
        vorher = self._zaehlen()
        zustand = self.Vorschau.wb_voip_skript_vorschau(False, {})
        self.assertEqual(zustand['schritt']['id'], self.start.id)
        self.assertFalse(zustand['lauf_id'])
        self.assertEqual({e['id']: e['sprung_id'] for e in zustand['einwaende']},
                         {self.einwand.id: self.ende.id})
        # Pflichtfrage offen → Meldung, Knopf führt weiter
        with self.assertRaises(UserError):
            self.Vorschau.wb_voip_skript_vorschau(self.start.id, {}, False, True)
        zustand = self.Vorschau.wb_voip_skript_vorschau(
            self.start.id, {'raucher': True}, self.knopf.id, True)
        self.assertEqual(zustand['schritt']['id'], self.mitte.id)
        self.assertEqual(zustand['vorschau']['antworten'], {'raucher': True})
        zustand = self.Vorschau.wb_voip_skript_vorschau(
            self.mitte.id, {'raucher': True, 'menge': 3}, False, True)
        self.assertEqual(zustand['schritt']['id'], self.ende.id)
        self.assertFalse(zustand['beendet'])
        zustand = self.Vorschau.wb_voip_skript_vorschau(
            self.ende.id, zustand['vorschau']['antworten'], False, True)
        self.assertTrue(zustand['beendet'])
        self.assertEqual(zustand['vorschau']['antworten'], {'raucher': True, 'menge': 3})
        self.assertEqual(self._zaehlen(), vorher)
        # Veröffentlichte Fassung: auch Agenten dürfen testen, ebenfalls ohne Spuren
        self.fassung.with_user(self.editor).action_veroeffentlichen()
        zustand = self.fassung.with_user(self.user_a).wb_voip_skript_vorschau(
            self.start.id, {'raucher': False}, False, True)
        self.assertEqual(zustand['schritt']['id'], self.ende.id)
        self.assertEqual(self._zaehlen(), vorher)

    def test_vorschau_prueft_eingaben_und_rechte(self):
        # Entwürfe nur für Editoren
        with self.assertRaises(AccessError):
            self.fassung.with_user(self.user_a).wb_voip_skript_vorschau(False, {})
        _skript2, fremd, fremd_start, _fremd_ende = self._einfach()
        for argumente in [
            (fremd_start.id, {}),
            ('1', {}),
            (False, []),
            (False, {'gibtsnicht': 1}),
            (False, {'raucher': 'ja'}),
            (self.start.id, {}, 999999, True),
            (self.start.id, {'raucher': True}, False, 'ja'),
        ]:
            with self.subTest(argumente=argumente), self.assertRaises(UserError):
                self.Vorschau.wb_voip_skript_vorschau(*argumente)
