from unittest.mock import patch

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from ..tools import cache
from ..tools.adapter import AdapterFehler, AdapterNichtErreichbar
from .common import FakeAdapterCase

ZUGANG_A = 'zugang-a'
HINWEIS_HANDY = 'Please enter your mobile phone under My Preferences › Telephony.'
HINWEIS_AB = 'Voicemail needs personal PBX access or approval – please ask an administrator.'
NICHT_ERREICHBAR = 'The PBX is unreachable.'
LOGGER_USERS = 'odoo.addons.wb_voip_anlagen.models.res_users_tasten'
# Weiterleitungs- und Rufnummern aus dem Bereich, den die Bundesnetzagentur für fiktive Nutzung bereitstellt
# (Berlin 030 23125 000 bis 999), dazu die Handynummern der bisherigen Tests


class TastenCase(FakeAdapterCase):
    """Users A (extension 100) and B (101) on a PBX with the test adapter, own test keys."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user_a.write({'wb_voip_nebenstelle': '100'})
        cls.user_b.write({'wb_voip_anlage_id': cls.anlage.id, 'wb_voip_sip_benutzer': '101',
                          'wb_voip_nebenstelle': '101'})
        Taste = cls.env['wb.voip.taste']
        Taste.search([]).write({'active': False})
        cls.taste_handy = Taste.create({
            'name': '→ Handy', 'art': 'weiterleitung', 'ziel': '+49 152 28817386', 'sequence': 1})
        cls.taste_mein = Taste.create({
            'name': '→ Mein Handy', 'art': 'weiterleitung', 'ziel_art': 'handy', 'sequence': 2})
        cls.taste_dnd = Taste.create({'name': 'Nicht stören', 'art': 'anrufschutz', 'sequence': 3})
        cls.taste_ab = Taste.create({'name': 'AB', 'art': 'anrufbeantworter', 'sequence': 4})

    def setUp(self):
        super().setUp()
        # Zugang zum AB nur für A (wie der zentrale Token mit genau einer Nebenstelle)
        self.fake.zugaenge = {self.user_a.id: ZUGANG_A}
        self._lizenz_gueltig()
        # Zwischenspeicher aus: die Tests ändern die Anlage zwischen zwei Abfragen (eigene Tests unten)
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

    def _verwalter(self):
        """User administrator and VoIP manager without system rights."""
        verwalter = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Benutzerverwaltung', 'login': 'wb_voip_anlagen_verwalter',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id, self.env.ref('base.group_erp_manager').id,
                                  self.env.ref('wb_voip.group_wb_voip_manager').id])]})
        self.assertFalse(verwalter._is_system())
        return verwalter

    def als(self, benutzer):
        return self.env['res.users'].with_user(benutzer)

    @staticmethod
    def aktiv(zustand):
        return {t['name']: t['aktiv'] for t in zustand['tasten']}

    def zustand(self, benutzer=None):
        return self.als(benutzer or self.user_a).wb_voip_tasten_zustand()

    def schalten(self, taste, an=None, benutzer=None):
        return self.als(benutzer or self.user_a).wb_voip_taste_schalten(taste.id, an)

    def kennungen(self):
        """Extension identifiers the adapter was asked about (forwarding, DND)."""
        return {werte['kennung'] for _name, werte in self.fake.aufrufe if 'kennung' in werte}


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestTastenFelder(TastenCase):
    """Extension and own mobile: rights and checks."""

    def test_nebenstelle_nur_systemverwaltung(self):
        verwalter = self._verwalter()
        for benutzer in (self.user_manager, verwalter):
            for werte in ({'wb_voip_nebenstelle': '101'}, {'wb_voip_nebenstelle': False}):
                with self.subTest(benutzer=benutzer.login, werte=werte), self.assertRaises(AccessError), \
                        self.env.cr.savepoint():
                    self.user_a.with_user(benutzer).write(werte)
        with self.assertRaises(AccessError) as fehler:
            self.user_a.with_user(verwalter).write({'wb_voip_nebenstelle': '102'})
        self.assertIn('system administrators', str(fehler.exception))
        with self.assertRaises(AccessError):
            self.env['res.users'].with_user(verwalter).with_context(no_reset_password=True).create({
                'name': 'Neu', 'login': 'wb_voip_anlagen_neu', 'wb_voip_anlage_id': self.anlage.id,
                'wb_voip_nebenstelle': '102'})
        # Unveränderter Wert und andere Felder bleiben erlaubt
        self.user_a.with_user(verwalter).write({'wb_voip_nebenstelle': '100'})
        self.assertEqual(self.user_a.wb_voip_nebenstelle, '100')
        with self.assertLogs('odoo.addons.wb_voip_anlagen.models.res_users', 'INFO') as logs:
            self.user_a.write({'wb_voip_nebenstelle': '102'})
        self.assertEqual(self.user_a.wb_voip_nebenstelle, '102')
        text = ' '.join(logs.output)
        for muster in ("'102'", ' 102 ', ' 102,', '[102]', '"102"'):
            self.assertNotIn(muster, text)

    def test_benutzer_liest_und_schreibt_nebenstelle_nicht(self):
        for ziel in (self.user_a, self.user_b):
            with self.subTest(ziel=ziel.login), self.assertRaises(AccessError):
                ziel.with_user(self.user_a).read(['wb_voip_nebenstelle'])
        with self.assertRaises(AccessError):
            self.user_a.with_user(self.user_a).write({'wb_voip_nebenstelle': '999'})
        self.assertEqual(self.user_a.with_user(self.user_manager).wb_voip_nebenstelle, '100')

    def test_anlagenwechsel_ohne_systemrecht_loescht_nebenstelle(self):
        verwalter = self._verwalter()
        zweite = self.env['wb.voip.anlage'].create({
            'name': 'Zweite', 'ws_url': 'wss://zweite.test/ws', 'sip_domain': 'zweite.test',
            'adapter_typ': 'test', 'adapter_aktiv': True})
        user_c = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'VoIP Benutzer C', 'login': 'wb_voip_anlagen_c', 'wb_voip_anlage_id': zweite.id,
            'wb_voip_nebenstelle': '100',
            'group_ids': [(6, 0, [self.env.ref('wb_voip.group_wb_voip_user').id])]})
        self.env.flush_all()
        with self.assertLogs('odoo.addons.wb_voip_anlagen.models.res_users', 'INFO') as logs:
            self.user_a.with_user(verwalter).write({'wb_voip_anlage_id': zweite.id})
        self.assertEqual(self.user_a.wb_voip_anlage_id, zweite)
        self.assertFalse(self.user_a.wb_voip_nebenstelle)
        self.assertEqual(user_c.wb_voip_nebenstelle, '100')
        self.assertIn(str(self.user_a.id), ' '.join(logs.output))
        # A schaltet dort nichts: ohne Nebenstelle keine Tasten
        self.assertFalse(self.zustand()['verfuegbar'])
        self.assertFalse(self.fake.aufrufe)
        # Systemverwaltung behält die Nebenstelle beim Wechsel
        self.user_b.write({'wb_voip_anlage_id': zweite.id})
        self.assertEqual(self.user_b.wb_voip_nebenstelle, '101')

    def test_nebenstelle_je_anlage_eindeutig(self):
        self.assertEqual(self.user_b.wb_voip_nebenstelle, '101')
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.user_b.write({'wb_voip_nebenstelle': ' 100 '})
        andere = self.env['wb.voip.anlage'].create({
            'name': 'Zweite', 'ws_url': 'wss://zweite.test/ws', 'sip_domain': 'zweite.test'})
        self.user_b.write({'wb_voip_anlage_id': andere.id, 'wb_voip_nebenstelle': ' 100 '})
        self.assertEqual(self.user_b.wb_voip_nebenstelle, '100')
        self.user_b.write({'wb_voip_nebenstelle': '  '})
        self.assertFalse(self.user_b.wb_voip_nebenstelle)

    def test_unique_index_in_der_datenbank(self):
        self.env.cr.execute(
            "SELECT indexdef FROM pg_indexes WHERE tablename = 'res_users'"
            " AND indexdef ILIKE '%%(wb_voip_anlage_id, wb_voip_nebenstelle)%%' AND indexdef ILIKE '%%UNIQUE%%'")
        self.assertTrue(self.env.cr.fetchall())

    def test_handy_nur_selbst(self):
        self.user_a.with_user(self.user_a).write({'wb_voip_handy': ' +49 152 28817387 '})
        self.assertEqual(self.user_a.with_user(self.user_a).read(['wb_voip_handy'])[0]['wb_voip_handy'],
                         '+4915228817387')  # gespeichert in Normalform
        with self.assertRaises(AccessError):
            self.user_a.with_user(self.user_b).read(['wb_voip_handy'])
        with self.assertRaises(AccessError):
            self.user_a.with_user(self.user_b).write({'wb_voip_handy': '+49 152 28817390'})
        with self.assertRaises(AccessError):
            self.user_a.with_user(self.user_manager).read(['wb_voip_handy'])
        self.assertEqual(self.user_a.sudo().wb_voip_handy, '+4915228817387')

    def test_handy_mehrere_benutzer_je_land_der_anlage(self):
        """Ein Schreiben auf mehrere Benutzer normalisiert je Datensatz mit dem Land der eigenen Anlage."""
        Anlage = self.env['wb.voip.anlage']
        at = Anlage.create({
            'name': 'Wien', 'ws_url': 'wss://wien.test/ws', 'sip_domain': 'wien.test',
            'country_id': self.env.ref('base.at').id})
        self.user_b.write({'wb_voip_anlage_id': at.id, 'wb_voip_nebenstelle': '101'})
        (self.user_a + self.user_b).sudo().write({'wb_voip_handy': ' 0664 1234567 '})
        self.assertEqual(self.user_b.sudo().wb_voip_handy, '+436641234567')
        self.assertEqual(self.user_a.sudo().wb_voip_handy,
                         self.env['wb.voip.taste']._ziel_e164('0664 1234567', 'DE'))
        self.assertNotEqual(self.user_a.sudo().wb_voip_handy, self.user_b.sudo().wb_voip_handy)

    def test_handy_wird_geprueft(self):
        for falsch in ('abc', '12', '+49 abc 123', '1; DROP', '++49 170 1'):
            with self.subTest(falsch=falsch), self.assertRaises(ValidationError), self.env.cr.savepoint():
                self.user_a.with_user(self.user_a).write({'wb_voip_handy': falsch})
        for richtig in ('+49 152 28817386', '0152 28817386', '004915228817386', '0152/288-17386'):
            with self.subTest(richtig=richtig):
                self.user_a.with_user(self.user_a).write({'wb_voip_handy': richtig})
        self.user_a.with_user(self.user_a).write({'wb_voip_handy': ''})
        self.assertFalse(self.user_a.sudo().wb_voip_handy)


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestTasteModell(TastenCase):
    """Key model: checks, target per user, dialling form, standard keys."""

    def test_standardtasten(self):
        ab = self.env.ref('wb_voip_anlagen.taste_ab')
        handy = self.env.ref('wb_voip_anlagen.taste_handy')
        dnd = self.env.ref('wb_voip_anlagen.taste_dnd')
        self.assertEqual((ab.art, handy.art, handy.ziel_art, dnd.art),
                         ('anrufbeantworter', 'weiterleitung', 'handy', 'anrufschutz'))
        daten = self.env['ir.model.data'].search([
            ('module', '=', 'wb_voip_anlagen'), ('model', '=', 'wb.voip.taste')])
        self.assertEqual(len(daten), 3)
        self.assertTrue(all(daten.mapped('noupdate')))

    def test_ziel_pruefung(self):
        with self.assertRaises(ValidationError):
            self.taste_handy.write({'ziel': 'abc'})
        with self.assertRaises(ValidationError):
            self.taste_ab.write({'ab_sekunden': 0})
        with self.assertRaises(ValidationError):
            self.taste_ab.write({'ab_sekunden': 601})

    def test_ziel_fuer_und_senden(self):
        self.user_a.sudo().wb_voip_handy = '+49 152 28817387'
        self.assertEqual(self.taste_mein._ziel_fuer(self.user_a), '+4915228817387')
        self.assertEqual(self.taste_handy._ziel_fuer(self.user_a), '+4915228817386')
        Taste = self.env['wb.voip.taste']
        self.assertEqual(Taste._ziel_senden('+49 (152) 288-17 386'), '004915228817386')
        self.assertEqual(Taste._ziel_senden('0152 28817386'), '015228817386')
        self.assertTrue(Taste._ziel_gleich('0049 152 28817386', '+4915228817386', 'DE'))
        self.assertTrue(Taste._ziel_gleich('0152 28817386', '+4915228817386', 'DE'))
        self.assertFalse(Taste._ziel_gleich('0152 28817391', '+4915228817386', 'DE'))
        self.assertFalse(Taste._ziel_gleich('', '', 'DE'))

    def test_benutzer_darf_tasten_nicht_aendern(self):
        with self.assertRaises(AccessError):
            self.taste_handy.with_user(self.user_a).write({'ziel': '+49 152 28817389'})
        with self.assertRaises(AccessError):
            self.env['wb.voip.taste'].with_user(self.user_a).create({'name': 'X', 'art': 'anrufschutz'})
        self.taste_handy.with_user(self.user_manager).write({'name': 'Handy'})

    def test_festes_ziel_nur_systemverwaltung(self):
        manager = self.taste_handy.with_user(self.user_manager)
        with self.assertRaises(AccessError) as fehler:
            manager.write({'ziel': '+49 152 28817389'})
        self.assertIn('system administrators', str(fehler.exception))
        with self.assertRaises(AccessError):
            self.env['wb.voip.taste'].with_user(self.user_manager).create({
                'name': 'X', 'art': 'weiterleitung', 'ziel': '+49 152 28817389'})
        self.env['wb.voip.taste'].with_user(self.user_manager).create({'name': 'X', 'art': 'anrufschutz'})
        self.taste_handy.write({'ziel': '+49 152 28817389'})
        self.assertEqual(self.taste_handy.ziel, '+4915228817389')


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestWeiterleitungsziele(TastenCase):
    """Toll fraud: premium, service, emergency, short and foreign targets are refused."""

    GESPERRT = (
        # Mehrwert- und Servicenummern
        '0900 1234567', '+49 900 1234567', '0049 900 1234567', '0137 1234567', '0138 1234567',
        '0180 5123456', '01805 123456', '0190 1234567', '0191 1234567', '0192 1234567', '0193 1234567',
        '0194 1234567', '0700 12345678',
        # Auskunft, Notruf, Kurzwahl
        '11833', '118 80', '110', '112', '115', '116116', '116 117', '12345',
        # Umgehung über „(0)“ bzw. führende 0 nach der Ländervorwahl
        '+49 (0) 900 1234567', '0049 (0)137 1234567', '+49 0 118 80', '+49 0 116 116', '+49 (0)180 5123456',
        # weitere deutsche Sonderbereiche
        '0181 1234567', '0185 1234567', '0189 1234567', '012 3456789', '0123 456789', '031 1234567',
        # Satelliten- und globale Dienste
        '+881 612345678', '+882 1234567890', '+883 1234567890',
        # nur ASCII-Ziffern
        '٠٩٠٠١٢٣٤٥٦٧', '０９００１２３４５６７', '0170 12345６7',
    )

    def test_gesperrte_ziele(self):
        Taste = self.env['wb.voip.taste']
        for ziel in self.GESPERRT:
            with self.subTest(ziel=ziel):
                self.assertTrue(Taste._ziel_pruefen(ziel, 'DE'))
                with self.assertRaises(ValidationError), self.env.cr.savepoint():
                    self.user_a.with_user(self.user_a).write({'wb_voip_handy': ziel})
                with self.assertRaises(ValidationError), self.env.cr.savepoint():
                    self.taste_handy.write({'ziel': ziel})

    def test_erlaubte_ziele(self):
        Taste = self.env['wb.voip.taste']
        for ziel in ('+49 152 28817386', '0152 28817386', '004915228817386', '030 12345678', '+49 30 12345678'):
            with self.subTest(ziel=ziel):
                self.assertFalse(Taste._ziel_pruefen(ziel, 'DE'))

    def test_unicode_ziffern(self):
        Taste = self.env['wb.voip.taste']
        for ziel in ('٠١٧٠١٢٣٤٥٦٧', '０１７０１２３４５６７', '0170 12345６7', '+٤٩ 170 1234567'):
            with self.subTest(ziel=ziel):
                self.assertIn('0–9', Taste._ziel_pruefen(ziel, 'DE'))

    def test_oesterreich_und_schweiz(self):
        Taste = self.env['wb.voip.taste']
        for land, ziele in (('AT', ('0900 123456', '+43 901 123456', '0930 123456', '0939 123456')),
                            ('CH', ('0900 123 456', '0901 123 456', '+41 906 123 456'))):
            for ziel in ziele:
                with self.subTest(land=land, ziel=ziel):
                    self.assertIn('premium-rate', Taste._ziel_pruefen(ziel, land))
        self.assertFalse(Taste._ziel_pruefen('0660 1234567', 'AT'))
        self.assertFalse(Taste._ziel_pruefen('079 123 45 67', 'CH'))

    def test_satellit_auch_mit_auslandsfreigabe(self):
        Taste = self.env['wb.voip.taste']
        self.env['ir.config_parameter'].sudo().set_param('wb_voip_anlagen.ausland_erlaubt', '1')
        for ziel in ('+881 612345678', '00882 1234567890', '+883 1234567890'):
            with self.subTest(ziel=ziel):
                self.assertTrue(Taste._ziel_pruefen(ziel, 'DE'))
        # Sondernummern im Ausland bleiben gesperrt
        self.assertIn('premium-rate', Taste._ziel_pruefen('+43 900 123456', 'DE'))
        self.assertFalse(Taste._ziel_pruefen('+43 660 1234567', 'DE'))

    def test_gewaehlt_wird_die_normalform(self):
        self.user_a.with_user(self.user_a).write({'wb_voip_handy': '+49 (0) 152 288-17387'})
        self.assertEqual(self.user_a.sudo().wb_voip_handy, '+4915228817387')
        self.schalten(self.taste_mein)
        self.assertEqual(self.fake.letzte('_weiterleitung_setzen')['ziel'], '004915228817387')
        # auch ein am ORM vorbei gespeichertes Ziel wird vor dem Wählen normalisiert
        self.env.cr.execute("UPDATE wb_voip_taste SET ziel = '+49 (0) 152 288 17386' WHERE id = %s",
                            [self.taste_handy.id])
        self.taste_handy.invalidate_recordset(['ziel'])
        self.schalten(self.taste_handy)
        self.assertEqual(self.fake.letzte('_weiterleitung_setzen')['ziel'], '004915228817386')

    def test_meldungen(self):
        Taste = self.env['wb.voip.taste']
        self.assertIn('premium-rate', Taste._ziel_pruefen('0900 1234567', 'DE'))
        self.assertIn('Emergency', Taste._ziel_pruefen('112', 'DE'))
        self.assertIn('abroad', Taste._ziel_pruefen('+43 660 1234567', 'DE'))

    def test_ausland_nur_mit_freigabe(self):
        Taste = self.env['wb.voip.taste']
        ziel = '+43 660 1234567'
        self.assertTrue(Taste._ziel_pruefen(ziel, 'DE'))
        self.assertTrue(Taste._ziel_pruefen('0043 660 1234567', 'DE'))
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.user_a.with_user(self.user_a).write({'wb_voip_handy': ziel})
        self.env['ir.config_parameter'].sudo().set_param('wb_voip_anlagen.ausland_erlaubt', '1')
        self.assertFalse(Taste._ziel_pruefen(ziel, 'DE'))
        self.user_a.with_user(self.user_a).write({'wb_voip_handy': ziel})
        self.taste_handy.write({'ziel': ziel})
        zustand = self.schalten(self.taste_handy)
        self.assertEqual(self.fake.fw[7], '00436601234567')
        self.assertTrue(self.aktiv(zustand)['→ Handy'])

    def test_altes_ziel_wird_beim_schalten_geprueft(self):
        # Vor der Regel gespeichert (am ORM vorbei): darf nicht gewählt werden
        self.env.cr.execute("UPDATE wb_voip_taste SET ziel = '0900 1234567' WHERE id = %s", [self.taste_handy.id])
        self.taste_handy.invalidate_recordset(['ziel'])
        zustand = self.schalten(self.taste_handy)
        self.assertIn('premium-rate', zustand['fehler'])
        self.assertEqual(self.fake.anzahl('_weiterleitung_setzen'), 0)
        self.assertIsNone(self.aktiv(zustand)['→ Handy'])

    def test_altes_handy_wird_beim_schalten_geprueft(self):
        self.env.cr.execute("UPDATE res_users SET wb_voip_handy = '0137 1234567' WHERE id = %s", [self.user_a.id])
        self.user_a.invalidate_recordset(['wb_voip_handy'])
        zustand = self.schalten(self.taste_mein)
        self.assertIn('premium-rate', zustand['fehler'])
        self.assertEqual(self.fake.anzahl('_weiterleitung_setzen'), 0)
        self.assertIsNone(self.aktiv(zustand)['→ Mein Handy'])


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestTastenZwischenspeicher(TastenCase):
    """The state is kept for 10 s per user and PBX; switching drops it."""

    def setUp(self):
        super().setUp()
        patcher = patch.object(cache, 'TASTEN_CACHE_SEKUNDEN', 10)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_zweite_abfrage_ohne_anlage(self):
        erster = self.zustand()
        aufrufe = len(self.fake.aufrufe)
        self.assertTrue(aufrufe)
        self.assertEqual(self.zustand(), erster)
        self.assertEqual(len(self.fake.aufrufe), aufrufe)

    def test_kopie_nicht_geteilt(self):
        erster = self.zustand()
        erster['tasten'].clear()
        self.assertTrue(self.zustand()['tasten'])

    def test_ablauf(self):
        self.zustand()
        aufrufe = len(self.fake.aufrufe)
        with patch.object(cache.time, 'monotonic', return_value=cache.time.monotonic() + 11):
            self.zustand()
        self.assertGreater(len(self.fake.aufrufe), aufrufe)

    def test_je_benutzer(self):
        self.zustand()
        aufrufe = len(self.fake.aufrufe)
        self.zustand(self.user_b)
        self.assertGreater(len(self.fake.aufrufe), aufrufe)

    def test_schalten_leert(self):
        self.assertFalse(self.aktiv(self.zustand())['Nicht stören'])  # jetzt im Zwischenspeicher
        self.schalten(self.taste_dnd, True)
        self.fake.dnd[7] = False  # von außen zurückgenommen
        self.assertFalse(self.aktiv(self.zustand())['Nicht stören'])
        self.fake.dnd[7] = True
        # ohne Schalten bliebe der Stand 10 s stehen
        self.assertFalse(self.aktiv(self.zustand())['Nicht stören'])

    def test_schluessel_mit_schreibdatum_der_anlage(self):
        schluessel = self.als(self.user_a)._wb_voip_tasten_cache_schluessel()
        self.assertEqual(schluessel, (self.env.cr.dbname, self.user_a.id, self.anlage.id, self.anlage.write_date))
        self.assertFalse(self.als(self.user_a)._wb_voip_tasten_cache_schluessel() is None)


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestTastenZustand(TastenCase):
    """Reading the state: grey on errors, only own extension, no secrets."""

    def test_grundzustand(self):
        zustand = self.zustand()
        self.assertTrue(zustand['verfuegbar'])
        self.assertEqual(self.aktiv(zustand), {
            '→ Handy': False, '→ Mein Handy': None, 'Nicht stören': False, 'AB': False})
        # „Mein Handy“ ohne Nummer grau mit Hinweis; AB-Zugang vorhanden
        self.assertEqual(zustand['fehler'], HINWEIS_HANDY)
        self.assertFalse(zustand['umgeleitet'])
        self.assertEqual(set(zustand), {'verfuegbar', 'fehler', 'tasten', 'fremde_weiterleitung', 'umgeleitet', 'hinweis'})
        self.assertEqual(set(zustand['tasten'][0]), {'id', 'name', 'icon', 'art', 'aktiv'})

    def test_nur_voip_benutzer(self):
        fremd = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Ohne VoIP', 'login': 'wb_voip_anlagen_ohne'})
        for methode, args in (('wb_voip_tasten_zustand', ()), ('wb_voip_taste_schalten', (self.taste_dnd.id,)),
                              ('wb_voip_weiterleitung_aus', ())):
            with self.subTest(methode=methode), self.assertRaises(AccessError):
                getattr(self.als(fremd), methode)(*args)
        self.assertFalse(self.fake.aufrufe)

    def test_ohne_lizenz_grau_ohne_anlage(self):
        self._lizenz_fehlt()
        zustand = self.zustand()
        self.assertTrue(zustand['verfuegbar'])
        self.assertEqual(set(self.aktiv(zustand).values()), {None})
        # Meldung kommt aus wb_license_client (nicht aus diesem Modul)
        self.assertEqual(zustand['fehler'], 'Lizenz fehlt oder abgelaufen')
        self.assertFalse(self.fake.aufrufe)

    def test_paket_zu_klein_grau(self):
        self._pakete({'VOIP': 5}, anzahl=6)
        zustand = self.zustand()
        self.assertEqual(set(self.aktiv(zustand).values()), {None})
        self.assertEqual(
            zustand['fehler'],
            'Your WB VoIP licence package is too small. Please inform your administrator.')
        self.assertFalse(self.fake.aufrufe)

    def test_ohne_nebenstelle_keine_tasten(self):
        self.user_a.write({'wb_voip_nebenstelle': False})
        zustand = self.zustand()
        self.assertFalse(zustand['verfuegbar'])
        self.assertEqual(zustand['tasten'], [])
        self.assertFalse(self.fake.aufrufe)

    def test_schnittstelle_aus_keine_tasten(self):
        self.anlage.write({'adapter_aktiv': False})
        self.assertFalse(self.zustand()['verfuegbar'])
        self.assertFalse(self.fake.aufrufe)

    def test_adapter_ohne_faehigkeiten_keine_tasten(self):
        # z. B. Adapter ohne Zugangsdaten: meldet keine Fähigkeiten
        self.fake.faehigkeiten = set()
        self.assertFalse(self.zustand()['verfuegbar'])
        self.assertFalse(self.fake.aufrufe)

    def test_nebenstelle_unbekannt(self):
        self.user_a.write({'wb_voip_nebenstelle': '555'})
        self.assertFalse(self.zustand()['verfuegbar'])

    def test_weiterleitung_erkannt_und_fremde(self):
        self.fake.fw[7] = '004915228817386'
        zustand = self.zustand()
        self.assertTrue(self.aktiv(zustand)['→ Handy'])
        self.assertFalse(zustand['fremde_weiterleitung'])
        self.assertTrue(zustand['umgeleitet'])
        self.fake.fw[7] = '015228817388'
        zustand = self.zustand()
        self.assertFalse(self.aktiv(zustand)['→ Handy'])
        self.assertEqual(zustand['fremde_weiterleitung'], '015228817388')
        self.assertTrue(zustand['umgeleitet'])

    def test_nur_eigene_nebenstelle(self):
        self.fake.dnd[8] = True
        self.assertFalse(self.aktiv(self.zustand())['Nicht stören'])
        kennungen_a = self.kennungen()
        self.fake.aufrufe.clear()
        self.assertTrue(self.aktiv(self.zustand(self.user_b))['Nicht stören'])
        self.assertEqual((kennungen_a, self.kennungen()), ({7}, {8}))

    def test_nicht_erreichbar_grau_ein_aufruf(self):
        self.fake.fehler = AdapterNichtErreichbar(NICHT_ERREICHBAR)
        zustand = self.zustand()
        self.assertTrue(zustand['verfuegbar'])
        self.assertEqual(zustand['fehler'], NICHT_ERREICHBAR)
        self.assertEqual(set(self.aktiv(zustand).values()), {None})
        self.assertEqual(len(self.fake.aufrufe), 1)  # nach „nicht erreichbar“ kein weiterer Versuch

    def test_abgelehnt_grau_mit_meldung(self):
        # Ein abgelehnter Teil macht nur seine Tasten grau, die anderen werden weiter gelesen
        self.fake.fehler = AdapterFehler('The PBX rejects the request.')
        self.fake.fehler_bei = {'_anrufschutz_lesen'}
        zustand = self.zustand()
        self.assertEqual(zustand['fehler'], 'The PBX rejects the request.')
        self.assertIsNone(self.aktiv(zustand)['Nicht stören'])
        self.assertIs(self.aktiv(zustand)['→ Handy'], False)
        self.assertIs(self.aktiv(zustand)['AB'], False)

    def test_unerwarteter_fehler_grau(self):
        with patch.object(type(self.env['res.users']), '_wb_voip_tasten_lesen', side_effect=RuntimeError('x')), \
                mute_logger(LOGGER_USERS):
            zustand = self.zustand()
        self.assertTrue(zustand['verfuegbar'])
        self.assertEqual(zustand['fehler'], 'Quick keys are currently unavailable.')

    def test_bus_nur_zustand(self):
        zustand = self.zustand()
        self.assertEqual(self.bus, [(self.user_a.id, 'wb_voip/tasten', zustand)])
        # Zugang zum AB und Nebenstelle gehen nie an den Browser
        text = repr(self.bus)
        for geheim in (ZUGANG_A, "'100'"):
            self.assertNotIn(geheim, text)

    def test_ab_nach_rufzeit_zaehlt_nicht_als_umgeleitet(self):
        self.fake.ab_fuer(ZUGANG_A).update({'an': True, 'sofort': False, 'nach_rufzeit': True, 'sekunden': '20'})
        zustand = self.zustand()
        self.assertFalse(self.aktiv(zustand)['AB'])  # Taste „sofort“ passt nicht
        self.assertFalse(zustand['umgeleitet'])
        self.fake.ab_fuer(ZUGANG_A).update({'sofort': True, 'nach_rufzeit': False})
        zustand = self.zustand()
        self.assertTrue(self.aktiv(zustand)['AB'])
        self.assertTrue(zustand['umgeleitet'])

    def test_ab_ohne_zugang_grau_mit_hinweis(self):
        self.user_a.sudo().wb_voip_handy = '+49 152 28817387'  # sonst steht der Handy-Hinweis vorn
        self.fake.zugaenge = {}
        zustand = self.zustand()
        self.assertIsNone(self.aktiv(zustand)['AB'])
        self.assertEqual(zustand['fehler'], HINWEIS_AB)
        self.assertEqual(self.fake.anzahl('_ab_lesen'), 0)
        zustand = self.schalten(self.taste_ab)
        self.assertEqual(zustand['fehler'], HINWEIS_AB)
        self.assertEqual(self.fake.anzahl('_ab_setzen'), 0)


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestTastenSchalten(TastenCase):
    """Switching: licence, wish state, mutual exclusion."""

    def test_ohne_lizenz_kein_schalten(self):
        self._lizenz_fehlt()
        with self.assertRaises(UserError):
            self.schalten(self.taste_dnd)
        with self.assertRaises(UserError):
            self.als(self.user_a).wb_voip_weiterleitung_aus()
        self.assertFalse(self.fake.aufrufe)

    def test_paket_zu_klein_kein_schalten(self):
        self._pakete({'VOIP': 5}, anzahl=6)
        with self.assertRaisesRegex(UserError, 'too small'):
            self.schalten(self.taste_dnd)
        with self.assertRaisesRegex(UserError, 'too small'):
            self.als(self.user_a).wb_voip_weiterleitung_aus()
        self.assertFalse(self.fake.aufrufe)

    def test_umschalten(self):
        zustand = self.schalten(self.taste_dnd)
        self.assertIs(self.fake.dnd[7], True)
        self.assertTrue(self.aktiv(zustand)['Nicht stören'])
        self.assertTrue(zustand['umgeleitet'])
        self.assertEqual(self.bus[-1], (self.user_a.id, 'wb_voip/tasten', zustand))
        zustand = self.schalten(self.taste_dnd)
        self.assertIs(self.fake.dnd[7], False)
        self.assertFalse(self.aktiv(zustand)['Nicht stören'])

    def test_wunschzustand_zwei_tabs(self):
        # Beide Tabs sahen „aus“ und wollen „an“: nur ein Schaltaufruf, Taste bleibt an
        self.schalten(self.taste_dnd, an=True)
        zustand = self.schalten(self.taste_dnd, an=True)
        self.assertIs(self.fake.dnd[7], True)
        self.assertEqual(self.fake.anzahl('_anrufschutz_setzen'), 1)
        self.assertTrue(self.aktiv(zustand)['Nicht stören'])
        self.schalten(self.taste_dnd, an=False)
        self.schalten(self.taste_dnd, an=False)
        self.assertIs(self.fake.dnd[7], False)
        self.assertEqual(self.fake.anzahl('_anrufschutz_setzen'), 2)

    def test_wunschzustand_weiterleitung_und_ab(self):
        self.schalten(self.taste_handy, an=True)
        self.schalten(self.taste_handy, an=True)
        self.assertEqual(self.fake.anzahl('_weiterleitung_setzen'), 1)
        self.schalten(self.taste_ab, an=True)
        self.schalten(self.taste_ab, an=True)
        self.assertEqual(self.fake.anzahl('_ab_setzen'), 1)
        self.schalten(self.taste_ab, an=False)
        self.schalten(self.taste_ab, an=False)
        self.assertEqual(self.fake.anzahl('_ab_setzen'), 2)
        self.assertIs(self.fake.ab_fuer(ZUGANG_A)['an'], False)

    def test_ungueltiger_wunschzustand(self):
        for falsch in ('ja', 1, 0, [True]):
            with self.subTest(falsch=falsch):
                zustand = self.schalten(self.taste_dnd, an=falsch)
                self.assertEqual(zustand['fehler'], 'Invalid requested state.')
        self.assertEqual(self.fake.anzahl('_anrufschutz_setzen'), 0)

    def test_ungueltige_taste(self):
        for falsch in (0, -1, 999999, 'x', None, True):
            with self.subTest(falsch=falsch):
                zustand = self.als(self.user_a).wb_voip_taste_schalten(falsch)
                self.assertEqual(zustand['fehler'], 'This key no longer exists.')
        self.taste_dnd.active = False
        self.assertEqual(self.schalten(self.taste_dnd)['fehler'], 'This key no longer exists.')
        self.assertFalse(any(name.endswith('_setzen') for name, _werte in self.fake.aufrufe))

    def test_weiterleitung_fest(self):
        zustand = self.schalten(self.taste_handy)
        self.assertEqual(self.fake.letzte('_weiterleitung_setzen'), {'kennung': 7, 'ziel': '004915228817386'})
        self.assertTrue(self.aktiv(zustand)['→ Handy'])
        zustand = self.schalten(self.taste_handy)
        self.assertIsNone(self.fake.fw[7])
        self.assertIsNone(self.fake.letzte('_weiterleitung_setzen')['ziel'])
        self.assertFalse(self.aktiv(zustand)['→ Handy'])

    def test_weiterleitung_eigenes_handy(self):
        zustand = self.schalten(self.taste_mein)
        self.assertEqual(zustand['fehler'], HINWEIS_HANDY)
        self.assertEqual(self.fake.anzahl('_weiterleitung_setzen'), 0)
        self.user_a.with_user(self.user_a).write({'wb_voip_handy': '0152 28817387'})
        zustand = self.schalten(self.taste_mein)
        self.assertEqual(self.fake.fw[7], '004915228817387')
        self.assertTrue(self.aktiv(zustand)['→ Mein Handy'])
        self.assertFalse(self.aktiv(zustand)['→ Handy'])
        self.assertFalse(zustand['fremde_weiterleitung'])

    def test_feste_taste_ohne_ziel_ausgeblendet(self):
        self.taste_handy.write({'ziel': False})
        namen = [t['name'] for t in self.zustand()['tasten']]
        self.assertNotIn('→ Handy', namen)
        self.assertIn('→ Mein Handy', namen)

    def test_nur_eigene_nebenstelle_geschaltet(self):
        self.user_b.with_user(self.user_b).write({'wb_voip_handy': '+49 152 28817387'})
        for taste in (self.taste_dnd, self.taste_handy, self.taste_mein):
            self.schalten(taste, benutzer=self.user_b)
        # DND an, dann Weiterleitungen: der Ausschluss hat DND wieder aus- und nur B geschaltet
        self.assertEqual(self.fake.anzahl('_anrufschutz_setzen'), 2)
        self.assertEqual(self.fake.dnd, {7: False, 8: False})
        self.assertIsNone(self.fake.fw[7])
        self.assertEqual(self.kennungen(), {8})
        self.assertEqual(self.fake.fw[8], '004915228817387')  # Handy-Taste hat wirklich geschaltet
        self.assertEqual(self.bus[-1][0], self.user_b.id)

    def test_gegenseitiger_ausschluss(self):
        self.schalten(self.taste_dnd)
        zustand = self.schalten(self.taste_handy)
        self.assertEqual((self.fake.dnd[7], self.fake.fw[7]), (False, '004915228817386'))
        self.assertEqual(self.aktiv(zustand)['Nicht stören'], False)
        zustand = self.schalten(self.taste_ab)
        self.assertEqual((self.fake.ab_fuer(ZUGANG_A)['an'], self.fake.fw[7]), (True, None))
        self.assertTrue(self.aktiv(zustand)['AB'])
        zustand = self.schalten(self.taste_dnd)
        self.assertEqual((self.fake.ab_fuer(ZUGANG_A)['an'], self.fake.dnd[7]), (False, True))
        self.assertEqual(self.aktiv(zustand), {
            '→ Handy': False, '→ Mein Handy': None, 'Nicht stören': True, 'AB': False})

    def test_ausschalten_schaltet_andere_nicht(self):
        self.schalten(self.taste_dnd)
        self.fake.fw[7] = '015228817388'
        self.schalten(self.taste_dnd, an=False)
        self.assertEqual(self.fake.fw[7], '015228817388')

    def test_ausschluss_ohne_ab_zugang(self):
        self.fake.zugaenge = {}
        self.fake.ab_fuer(ZUGANG_A)['an'] = True
        self.schalten(self.taste_dnd)
        self.assertIs(self.fake.dnd[7], True)
        self.assertEqual(self.fake.anzahl('_ab_setzen'), 0)

    def test_weiterleitung_aus(self):
        self.fake.fw[7] = '015228817388'
        zustand = self.als(self.user_a).wb_voip_weiterleitung_aus()
        self.assertIsNone(self.fake.fw[7])
        self.assertFalse(zustand['fremde_weiterleitung'])
        self.assertFalse(zustand['umgeleitet'])

    def test_nicht_erreichbar_beim_schalten(self):
        self.fake.fehler = AdapterNichtErreichbar(NICHT_ERREICHBAR)
        zustand = self.schalten(self.taste_dnd)
        self.assertEqual(zustand['fehler'], NICHT_ERREICHBAR)
        self.assertTrue(zustand['verfuegbar'])
        self.assertEqual(set(self.aktiv(zustand).values()), {None})
        self.assertEqual(len(self.fake.aufrufe), 1)  # kein erneutes Lesen nach dem Fehler

    def test_abgelehnt_beim_schalten_liest_neu(self):
        self.fake.fehler = AdapterFehler('The PBX rejects the request.')
        self.fake.fehler_bei = {'_anrufschutz_setzen'}
        zustand = self.schalten(self.taste_dnd)
        self.assertEqual(zustand['fehler'], 'The PBX rejects the request.')
        self.assertFalse(self.aktiv(zustand)['Nicht stören'])

    def test_ab_setzen_im_modus_der_taste(self):
        self.taste_ab.write({'ab_modus': 'nach_rufzeit', 'ab_sekunden': 25})
        zustand = self.schalten(self.taste_ab)
        self.assertEqual(self.fake.letzte('_ab_setzen'),
                         {'zugang': ZUGANG_A, 'an': True, 'modus': 'nach_rufzeit', 'sekunden': 25})
        self.assertTrue(self.aktiv(zustand)['AB'])
        self.assertFalse(zustand['umgeleitet'])
        # Ausschalten gleich in welchem Modus; Umschalten bei anderem Modus schaltet den Modus der Taste ein
        self.schalten(self.taste_ab, an=False)
        self.assertIs(self.fake.ab_fuer(ZUGANG_A)['an'], False)
        self.fake.ab_fuer(ZUGANG_A).update({'an': True, 'sofort': True, 'nach_rufzeit': False})
        self.schalten(self.taste_ab)
        self.assertEqual(self.fake.letzte('_ab_setzen')['modus'], 'nach_rufzeit')


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestFaehigkeiten(TastenCase):
    """Keys follow the capabilities of the adapter."""

    def test_ohne_anrufbeantworter_keine_ab_taste(self):
        self.fake.faehigkeiten = {'weiterleitung', 'anrufschutz'}
        zustand = self.zustand()
        self.assertNotIn('AB', self.aktiv(zustand))
        self.assertEqual(self.fake.anzahl('_ab_zugang'), 0)
        self.assertEqual(self.schalten(self.taste_ab)['fehler'], 'This key no longer exists.')
        self.assertEqual(self.fake.anzahl('_ab_setzen'), 0)
        # der Ausschluss fragt den AB nicht
        self.schalten(self.taste_dnd)
        self.assertEqual(self.fake.anzahl('_ab_zugang'), 0)

    def test_ohne_weiterleitung_nur_anrufschutz(self):
        self.fake.faehigkeiten = {'anrufschutz'}
        zustand = self.zustand()
        self.assertEqual(set(self.aktiv(zustand)), {'Nicht stören'})
        self.assertEqual(self.fake.anzahl('_weiterleitung_lesen'), 0)
        self.assertFalse(self.als(self.user_a).wb_voip_weiterleitung_aus()['fehler'])
        self.assertEqual(self.fake.anzahl('_weiterleitung_setzen'), 0)


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestTastenleisteSession(TastenCase):
    """Bar placement handed to the browser session (key ``wb_voip_tastenleiste``)."""

    def test_session_wert_nur_fuer_aktive_benutzer(self):
        self.user_a.write({'wb_voip_tastenleiste': 'beide'})
        self.assertEqual(self.user_a.with_user(self.user_a)._wb_voip_session_wert(), 'beide')
        # Benutzer ohne Telefon-Einrichtung: kein Wert (die Leiste gibt es dort nicht)
        self.user_a.write({'wb_voip_anlage_id': False})
        self.assertFalse(self.user_a.with_user(self.user_a)._wb_voip_session_wert())
