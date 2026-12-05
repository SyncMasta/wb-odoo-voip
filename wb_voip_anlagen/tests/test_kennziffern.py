from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged

from odoo.addons.wb_voip.tests.common import WbVoipCase

from ..tools import cache
from ..tools.adapter import AdapterFehler

# Fiktive Rufnummern aus dem Bereich der Bundesnetzagentur (Berlin 030 23125 000 bis 999)
ZIEL_FEST = '+49 30 23125 100'
ZIEL_HANDY_B = '+49 30 23125 101'
NICHT_BESTAETIGT = 'Not confirmed by the PBX'
NICHT_VERBUNDEN = 'The feature code call did not connect.'
UNGUELTIG = 'This switching order is no longer valid.'
NOCH_OFFEN = 'A feature code is still being dialled – please wait a moment.'


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class KennziffernCase(WbVoipCase):
    """Users A (extension 100) and B (101) on a PBX with the built-in adapter "feature codes"."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.anlage.write({
            'adapter_typ': 'kennziffern', 'adapter_aktiv': True,
            'kz_weiterleitung_an': '*72{ziel}', 'kz_weiterleitung_aus': '*73',
            'kz_anrufschutz_an': '*78', 'kz_anrufschutz_aus': '*79',
            'kz_ab_an': '*98', 'kz_ab_aus': '*99',
        })
        cls.user_a.write({'wb_voip_nebenstelle': '100'})
        cls.user_b.write({'wb_voip_anlage_id': cls.anlage.id, 'wb_voip_sip_benutzer': '101',
                          'wb_voip_nebenstelle': '101', 'wb_voip_handy': ZIEL_HANDY_B})
        Taste = cls.env['wb.voip.taste']
        Taste.search([]).write({'active': False})
        cls.taste_fest = Taste.create({'name': '→ Büro', 'art': 'weiterleitung', 'ziel': ZIEL_FEST,
                                       'sequence': 1})
        cls.taste_mein = Taste.create({'name': '→ Mein Handy', 'art': 'weiterleitung', 'ziel_art': 'handy',
                                       'sequence': 2})
        cls.taste_dnd = Taste.create({'name': 'Nicht stören', 'art': 'anrufschutz', 'sequence': 3})
        cls.taste_ab = Taste.create({'name': 'AB', 'art': 'anrufbeantworter', 'sequence': 4})

    def setUp(self):
        super().setUp()
        self._lizenz_gueltig()
        cache.cache_leeren()
        self.addCleanup(cache.cache_leeren)
        patcher = patch.object(cache, 'TASTEN_CACHE_SEKUNDEN', 0)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.bus = []
        Users = type(self.env['res.users'])
        original = Users._bus_send

        def mitschreiben(benutzer, kanal, nachricht, **kwargs):
            if str(kanal).startswith('wb_voip/tasten'):
                self.bus.append((benutzer.id, kanal, nachricht))
            return original(benutzer, kanal, nachricht, **kwargs)
        patcher = patch.object(Users, '_bus_send', mitschreiben)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _als(self, user):
        return self.env['res.users'].with_user(user)

    @staticmethod
    def _aktiv(zustand, taste):
        return next(t['aktiv'] for t in zustand['tasten'] if t['id'] == taste.id)

    def _schalten_und_bestaetigen(self, user, taste, an=True, gewaehlt=None):
        antwort = self._als(user).wb_voip_taste_schalten(taste.id, an)
        auftrag = antwort['waehlen']
        anzahl = len(auftrag['nummern']) if gewaehlt is None else gewaehlt
        return antwort, self._als(user).wb_voip_waehlauftrag_ergebnis(auftrag['auftrag'], anzahl)


class TestVorlagenUndMuster(KennziffernCase):

    def test_vorlagen_mit_quelle(self):
        for xmlid in ('kz_vorlage_asterisk', 'kz_vorlage_auerswald', 'kz_vorlage_fritzbox'):
            vorlage = self.env.ref(f'wb_voip_anlagen.{xmlid}')
            self.assertTrue(vorlage.quelle.startswith('https://'), xmlid)
            self.assertIn('{ziel}', vorlage.kz_weiterleitung_an)

    def test_vorlage_fuellt_codes(self):
        anlage = self.env['wb.voip.anlage'].create({
            'name': 'Neu', 'ws_url': 'wss://neu.test/ws', 'sip_domain': 'neu.test'})
        with Form(anlage) as form:
            form.adapter_typ = 'kennziffern'
            form.kz_vorlage_id = self.env.ref('wb_voip_anlagen.kz_vorlage_asterisk')
        self.assertEqual(anlage.kz_weiterleitung_an, '*72{ziel}')
        self.assertEqual(anlage.kz_weiterleitung_aus, '*73')
        self.assertEqual(anlage.kz_anrufschutz_an, '*78')
        self.assertEqual(anlage.kz_anrufschutz_aus, '*79')
        self.assertFalse(anlage.kz_ab_an)
        with Form(anlage) as form:
            form.kz_vorlage_id = self.env.ref('wb_voip_anlagen.kz_vorlage_fritzbox')
        self.assertEqual(anlage.kz_weiterleitung_an, '*21*{ziel}*#')
        self.assertEqual(anlage.kz_weiterleitung_aus, '*21**#')
        self.assertFalse(anlage.kz_anrufschutz_an)

    def test_muster_lehnt_ab(self):
        for feld, wert in (
                ('kz_weiterleitung_an', '*21*{ziel}{ziel}#'),
                ('kz_weiterleitung_an', '*21*abc#'),
                ('kz_weiterleitung_an', '*72'),  # Platzhalter fehlt
                ('kz_weiterleitung_an', '0900{ziel}'),  # beginnt nicht mit * oder #
                ('kz_weiterleitung_aus', '*73{ziel}'),
                ('kz_anrufschutz_an', '*7 8'),
                ('kz_ab_aus', '*' + '9' * 32),
                ('kz_anrufschutz_aus', '0900123'),
        ):
            with self.subTest(feld=feld, wert=wert), self.assertRaises(ValidationError):
                with self.env.cr.savepoint():
                    self.anlage.write({feld: wert})

    def test_muster_nimmt_an(self):
        self.anlage.write({'kz_weiterleitung_an': '*21*{ziel}*#', 'kz_anrufschutz_an': '##8*211#',
                           'kz_anrufschutz_aus': '##8*210#', 'kz_ab_an': False})
        self.assertEqual(self.anlage.kz_anrufschutz_an, '##8*211#')

    def test_codes_nur_systemverwaltung(self):
        verwalter = self.user_manager
        with self.assertRaises(AccessError):
            self.anlage.with_user(verwalter).write({'kz_anrufschutz_an': '*76'})
        with self.assertRaises(AccessError):
            self.env['wb.voip.kennziffern.zustand'].with_user(self.user_a).search([])

    def test_faehigkeiten(self):
        adapter = self.anlage._wb_voip_adapter()
        self.assertEqual(adapter._name, 'wb.voip.adapter.kennziffern')
        self.assertEqual(adapter._faehigkeiten(self.anlage), {'weiterleitung', 'anrufschutz', 'anrufbeantworter'})
        self.anlage.write({'kz_ab_aus': False, 'kz_anrufschutz_an': False})
        self.assertEqual(adapter._faehigkeiten(self.anlage), {'weiterleitung'})
        self.anlage.write({'kz_weiterleitung_aus': False})
        self.assertEqual(adapter._faehigkeiten(self.anlage), set())
        zustand = self._als(self.user_a).wb_voip_tasten_zustand()
        self.assertFalse(zustand['verfuegbar'])


class TestSchalten(KennziffernCase):

    def test_schalten_liefert_waehlstring(self):
        Anruf = self.env['wb.voip.anruf'].sudo()
        vorher = Anruf.search_count([])
        antwort = self._als(self.user_a).wb_voip_taste_schalten(self.taste_fest.id, True)
        self.assertEqual(antwort['waehlen']['nummern'], ['*7200493023125100'])
        self.assertTrue(antwort['waehlen']['auftrag'])
        # gespeichert wird erst nach dem Wählen
        self.assertIs(self._aktiv(antwort, self.taste_fest), False)
        self.assertEqual(antwort['hinweis'], NICHT_BESTAETIGT)
        self.assertTrue(self.bus)
        for _uid, _kanal, nachricht in self.bus:
            self.assertNotIn('waehlen', nachricht)
        self.assertEqual(Anruf.search_count([]), vorher, "feature codes create no call record")

    def test_ergebnis_speichert_zustand(self):
        _antwort, zustand = self._schalten_und_bestaetigen(self.user_a, self.taste_fest)
        self.assertIs(self._aktiv(zustand, self.taste_fest), True)
        self.assertTrue(zustand['umgeleitet'])
        self.assertEqual(zustand['hinweis'], NICHT_BESTAETIGT)
        # einziger Hinweis: A hat kein Handy (Taste „Mein Handy“ grau)
        self.assertNotIn(zustand['fehler'], (NICHT_VERBUNDEN, UNGUELTIG))
        self.assertNotIn('waehlen', zustand)
        self.assertEqual(self.bus[-1][2], zustand)
        # erneutes Lesen: gespeicherter Zustand
        self.assertIs(self._aktiv(self._als(self.user_a).wb_voip_tasten_zustand(), self.taste_fest), True)
        # ausschalten wählt den Aus-Code
        antwort = self._als(self.user_a).wb_voip_taste_schalten(self.taste_fest.id, False)
        self.assertEqual(antwort['waehlen']['nummern'], ['*73'])

    def test_auftrag_nur_einmal(self):
        antwort = self._als(self.user_a).wb_voip_taste_schalten(self.taste_dnd.id, True)
        auftrag = antwort['waehlen']['auftrag']
        self._als(self.user_a).wb_voip_waehlauftrag_ergebnis(auftrag, 1)
        zweites = self._als(self.user_a).wb_voip_waehlauftrag_ergebnis(auftrag, 1)
        self.assertEqual(zweites['fehler'], UNGUELTIG)

    def test_nicht_verbunden(self):
        _antwort, zustand = self._schalten_und_bestaetigen(self.user_a, self.taste_dnd, gewaehlt=0)
        self.assertIs(self._aktiv(zustand, self.taste_dnd), False)
        self.assertEqual(zustand['fehler'], NICHT_VERBUNDEN)

    def test_ausschluss_mit_aus_codes(self):
        self._schalten_und_bestaetigen(self.user_a, self.taste_dnd)
        antwort, zustand = self._schalten_und_bestaetigen(self.user_a, self.taste_fest)
        self.assertEqual(antwort['waehlen']['nummern'], ['*79', '*7200493023125100'])
        self.assertIs(self._aktiv(zustand, self.taste_dnd), False)
        self.assertIs(self._aktiv(zustand, self.taste_fest), True)
        # AB an: Weiterleitung aus, dann AB an
        antwort, zustand = self._schalten_und_bestaetigen(self.user_a, self.taste_ab)
        self.assertEqual(antwort['waehlen']['nummern'], ['*73', '*98'])
        self.assertIs(self._aktiv(zustand, self.taste_fest), False)
        self.assertIs(self._aktiv(zustand, self.taste_ab), True)

    def test_teilweise_gewaehlt(self):
        self._schalten_und_bestaetigen(self.user_a, self.taste_dnd)
        _antwort, zustand = self._schalten_und_bestaetigen(self.user_a, self.taste_fest, gewaehlt=1)
        # nur der erste Code (DND aus) kam durch
        self.assertIs(self._aktiv(zustand, self.taste_dnd), False)
        self.assertIs(self._aktiv(zustand, self.taste_fest), False)
        self.assertEqual(zustand['fehler'], NICHT_VERBUNDEN)

    def test_gebuehrenschutz_vor_dem_waehlen(self):
        self.env.cr.execute("UPDATE wb_voip_taste SET ziel = '0900 1234567' WHERE id = %s", [self.taste_fest.id])
        self.taste_fest.invalidate_recordset(['ziel'])
        antwort = self._als(self.user_a).wb_voip_taste_schalten(self.taste_fest.id, True)
        self.assertNotIn('waehlen', antwort)
        self.assertIn('premium-rate', antwort['fehler'])
        self.env.cr.execute("UPDATE wb_voip_taste SET ziel = '+43 1 23125100' WHERE id = %s",
                            [self.taste_fest.id])
        self.taste_fest.invalidate_recordset(['ziel'])
        antwort = self._als(self.user_a).wb_voip_taste_schalten(self.taste_fest.id, True)
        self.assertNotIn('waehlen', antwort)
        self.assertIn('abroad', antwort['fehler'])

    def test_waehlstring_nur_fuer_eigenen_benutzer(self):
        antwort_b = self._als(self.user_b).wb_voip_taste_schalten(self.taste_mein.id, True)
        self.assertEqual(antwort_b['waehlen']['nummern'], ['*7200493023125101'])
        # A kann den Auftrag von B nicht bestätigen
        fremd = self._als(self.user_a).wb_voip_waehlauftrag_ergebnis(antwort_b['waehlen']['auftrag'], 1)
        self.assertEqual(fremd['fehler'], UNGUELTIG)
        zustand_b = self._als(self.user_b).wb_voip_tasten_zustand()
        self.assertIs(self._aktiv(zustand_b, self.taste_mein), False)
        # A hat kein Handy: kein Wählstring, nur der Hinweis
        antwort_a = self._als(self.user_a).wb_voip_taste_schalten(self.taste_mein.id, True)
        self.assertNotIn('waehlen', antwort_a)
        # Zustand je Benutzer
        self._als(self.user_b).wb_voip_waehlauftrag_ergebnis(antwort_b['waehlen']['auftrag'], 1)
        self.assertIs(self._aktiv(self._als(self.user_b).wb_voip_tasten_zustand(), self.taste_mein), True)
        self.assertIs(self._aktiv(self._als(self.user_a).wb_voip_tasten_zustand(), self.taste_mein), None)

    def test_auftrag_verfaellt(self):
        antwort = self._als(self.user_a).wb_voip_taste_schalten(self.taste_dnd.id, True)
        zustand = self.env['wb.voip.kennziffern.zustand'].sudo().search([('user_id', '=', self.user_a.id)])
        zustand.auftrag_zeit = fields.Datetime.now() - timedelta(minutes=10)
        ergebnis = self._als(self.user_a).wb_voip_waehlauftrag_ergebnis(antwort['waehlen']['auftrag'], 1)
        self.assertEqual(ergebnis['fehler'], UNGUELTIG)
        self.assertIs(self._aktiv(ergebnis, self.taste_dnd), False)

    def test_ungueltige_eingaben(self):
        antwort = self._als(self.user_a).wb_voip_taste_schalten(self.taste_dnd.id, True)
        auftrag = antwort['waehlen']['auftrag']
        for args in ((auftrag, '1'), (auftrag, -1), (auftrag, 5), (None, 1), ('x' * 200, 1), (auftrag, True)):
            with self.subTest(args=args):
                ergebnis = self._als(self.user_a).wb_voip_waehlauftrag_ergebnis(*args)
                self.assertTrue(ergebnis['fehler'])
                self.assertIs(self._aktiv(ergebnis, self.taste_dnd), False)

    def test_nationales_waehlformat(self):
        self.anlage.write({'waehlformat': 'national', 'amtsholung': '0'})
        antwort = self._als(self.user_a).wb_voip_taste_schalten(self.taste_fest.id, True)
        self.assertEqual(antwort['waehlen']['nummern'], ['*72003023125100'])

    def test_fremde_weiterleitung_aus(self):
        self._schalten_und_bestaetigen(self.user_b, self.taste_mein)
        # B ändert sein Handy: die alte Weiterleitung gilt als fremd
        self.user_b.sudo().write({'wb_voip_handy': '+49 30 23125 102'})
        zustand = self._als(self.user_b).wb_voip_tasten_zustand()
        self.assertEqual(zustand['fremde_weiterleitung'], '00493023125101')
        antwort = self._als(self.user_b).wb_voip_weiterleitung_aus()
        self.assertEqual(antwort['waehlen']['nummern'], ['*73'])

    def test_ohne_lizenz_kein_waehlstring(self):
        self._lizenz_fehlt()
        with self.assertRaises(Exception):
            self._als(self.user_a).wb_voip_taste_schalten(self.taste_dnd.id, True)

    def test_waehlauftrag_ergebnis_paket_zu_klein(self):
        # Rückmeldung zu einem schon gewählten Auftrag ist Begonnenes: erlaubt, Schalten nicht
        antwort = self._als(self.user_a).wb_voip_taste_schalten(self.taste_dnd.id, True)
        auftrag = antwort['waehlen']
        self._pakete({'VOIP': 5}, anzahl=6)
        with self.assertRaisesRegex(UserError, 'too small'):
            self._als(self.user_a).wb_voip_taste_schalten(self.taste_dnd.id, False)
        zustand = self._als(self.user_a).wb_voip_waehlauftrag_ergebnis(
            auftrag['auftrag'], len(auftrag['nummern']))
        self.assertIn('tasten', zustand)
        self._lizenz_fehlt()
        with self.assertRaises(UserError):
            self._als(self.user_a).wb_voip_waehlauftrag_ergebnis(auftrag['auftrag'], 0)

    def test_waehlstring_serverseitig_geprueft(self):
        adapter = self.anlage._wb_voip_adapter()
        for nummer in ('0900123456', '*72' + '1' * 62, '*72+4930', '*72 1', '', None):
            with self.subTest(nummer=nummer), self.assertRaises(AdapterFehler):
                adapter.with_context(wb_voip_waehlauftrag=[])._auftrag_anhaengen('weiterleitung', nummer, '1')
        liste = []
        adapter.with_context(wb_voip_waehlauftrag=liste)._auftrag_anhaengen('anrufschutz', '##8*211#', True)
        self.assertEqual(liste, [{'nummer': '##8*211#', 'art': 'anrufschutz', 'wert': True}])
        # Ein zu langes Ziel ergibt keinen Wählstring: Fehler statt Auftrag
        self.env.cr.execute("UPDATE wb_voip_anlage SET kz_weiterleitung_an = %s WHERE id = %s",
                            ['*' * 55 + '{ziel}', self.anlage.id])
        self.anlage.invalidate_recordset()
        antwort = self._als(self.user_a).wb_voip_taste_schalten(self.taste_fest.id, True)
        self.assertNotIn('waehlen', antwort)
        self.assertEqual(antwort['fehler'], 'The feature code is not valid for dialling.')

    def test_zweiter_auftrag_waehrend_offenem_abgelehnt(self):
        erste = self._als(self.user_a).wb_voip_taste_schalten(self.taste_dnd.id, True)
        zweite = self._als(self.user_a).wb_voip_taste_schalten(self.taste_fest.id, True)
        self.assertNotIn('waehlen', zweite)
        self.assertEqual(zweite['fehler'], NOCH_OFFEN)
        # der erste Auftrag bleibt gültig
        zustand = self._als(self.user_a).wb_voip_waehlauftrag_ergebnis(erste['waehlen']['auftrag'], 1)
        self.assertIs(self._aktiv(zustand, self.taste_dnd), True)
        # danach geht ein neuer Auftrag
        self.assertIn('waehlen', self._als(self.user_a).wb_voip_taste_schalten(self.taste_fest.id, True))
        # ein abgelaufener offener Auftrag sperrt nicht mehr
        zustand = self.env['wb.voip.kennziffern.zustand'].sudo().search([('user_id', '=', self.user_a.id)])
        zustand.auftrag_zeit = fields.Datetime.now() - timedelta(minutes=10)
        self.assertIn('waehlen', self._als(self.user_a).wb_voip_taste_schalten(self.taste_fest.id, True))
        # andere Benutzer sind unabhängig
        self.assertIn('waehlen', self._als(self.user_b).wb_voip_taste_schalten(self.taste_dnd.id, True))
