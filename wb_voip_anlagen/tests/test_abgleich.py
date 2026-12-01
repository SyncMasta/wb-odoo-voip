import logging
from datetime import datetime, timedelta
from unittest.mock import patch

import psycopg2

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import freeze_time, tagged
from odoo.tools import mute_logger

from ..tools.adapter import WEITERLEITUNG, AdapterNichtErreichbar, AdapterZuVieleAnfragen
from .common import TEST_TYP, FakeAdapterCase

LOGGER_ANLAGE = 'odoo.addons.wb_voip_anlagen.models.wb_voip_anlage'
_logger_test = logging.getLogger(LOGGER_ANLAGE)
JETZT = datetime(2026, 11, 25, 10, 0, 0)  # UTC
BASIS = JETZT - timedelta(minutes=20)
# Erfundene Amtsleitung (keine echte Anlage)
TRUNK = 'amt-test'


# Rufnummern nur aus dem Bereich, den die Bundesnetzagentur für fiktive Nutzung (Film, Funk,
# Fernsehen, Beispiele) bereitstellt: Berlin 030 23125 000 bis 030 23125 999.
def nummer(i):
    """Fictitious national number of customer ``i`` (030 23125 000-999, Bundesnetzagentur)."""
    return '03023125%03d' % (i % 1000)


def e164(i):
    return '+493023125%03d' % (i % 1000)


# Weiterleitungsziel, ebenfalls aus dem fiktiven Bereich
ZIEL = '03023125999'


def gruppe(lid, zeit, ziele, geraete, src, angenommen=None, billsec=0, klingeln=12, ende=None,
           weiterleitung=False, richtung='eingehend', beginn_alt=None):
    """One call group as the adapter delivers it (``zeit`` in UTC).

    ``angenommen``: answering device (or ``WEITERLEITUNG``); the answer comes ``klingeln`` seconds
    after the start and lasts ``billsec``; the group ends at ``ende`` (default: answer plus talk).
    """
    annahmen = []
    if angenommen:
        annahmen = [{'geraet': angenommen, 'dauer_s': billsec, 'zeit': zeit + timedelta(seconds=klingeln)}]
    return {
        'gruppe': lid, 'beginn': zeit, 'beginn_alt': beginn_alt,
        'ende': ende or zeit + timedelta(seconds=klingeln + billsec),
        'richtung': richtung, 'von': src, 'an': ziele[0] if ziele else '',
        'ziele': list(ziele), 'geraete': list(geraete), 'annahmen': annahmen,
        'weiterleitung': weiterleitung,
    }


def weitergeleitet(lid, zeit, src, billsec=30, ziele=('10',)):
    """Forwarded to the outside and answered there (``Local/`` leg plus trunk leg)."""
    return gruppe(lid, zeit, list(ziele) + [ZIEL], [TRUNK], src, angenommen=WEITERLEITUNG,
                  billsec=billsec, weiterleitung=True)


class AbgleichCase(FakeAdapterCase):
    """Users A and B on a PBX with the test adapter, softphone accounts, desk phones and call groups."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user_a.write({'wb_voip_sip_benutzer': 'TelA', 'wb_voip_nebenstelle': '10'})
        cls.user_b.write({'wb_voip_anlage_id': cls.anlage.id, 'wb_voip_sip_benutzer': 'TelB',
                          'wb_voip_sip_passwort': 'geheim', 'wb_voip_nebenstelle': '20'})
        Geraet = cls.env['wb.voip.geraet']
        for peer, name, user in [('TelA', 'TelA', cls.user_a), ('TischA', 'Tisch A', cls.user_a),
                                 ('TischB', 'Tisch B', cls.user_b), ('Empfang', 'Empfang', None)]:
            Geraet.create({'name': name, 'peer_name': peer, 'anlage_id': cls.anlage.id,
                           'user_id': user.id if user else False})
        cls.kunden = {i: cls.env['res.partner'].create({'name': f'Kunde {i}', 'phone': e164(i)})
                      for i in range(1, 34)}
        cls.Anruf = cls.env['wb.voip.anruf']
        cls.Protokoll = cls.env['wb.voip.protokoll']
        cls.typ = cls.env.ref('wb_voip.wb_voip_activity_type_rueckruf')

    def setUp(self):
        super().setUp()
        self._lizenz_gueltig()
        self._uhr = None
        self.addCleanup(lambda: self._uhr and self._uhr.stop())
        self.zeit_setzen(JETZT)
        self._nr = 0
        self.bus = []
        Users = type(self.env['res.users'])
        original = Users._bus_send
        meldungen = self.bus

        def mitschreiben(benutzer, typ, nutzlast, *args, **kwargs):
            meldungen.append((benutzer.id, typ))
            return original(benutzer, typ, nutzlast, *args, **kwargs)

        patcher = patch.object(Users, '_bus_send', mitschreiben)
        patcher.start()
        self.addCleanup(patcher.stop)

    def zeit_setzen(self, zeit):
        if self._uhr:
            self._uhr.stop()
        self._uhr = freeze_time(zeit)
        self._uhr.start()

    # --- Hilfen ---

    def lauf(self, gruppen=None):
        if gruppen is not None:
            self.fake.gruppen = gruppen
        self.fake.aufrufe.clear()
        self.anlage.sudo()._wb_voip_abgleich()
        self.env.flush_all()
        self.env.invalidate_all()

    def fenster(self):
        """``(von, bis)`` of the call-list reads of the last run."""
        return [(werte['von'], werte['bis']) for name, werte in self.fake.aufrufe if name == '_anrufgruppen']

    def softphone(self, user, kunde, zeit):
        """A call as the softphone would have created it, started at ``zeit``."""
        self._nr += 1
        Anruf = self.Anruf.with_user(user)
        daten = Anruf.wb_voip_beginnen('eingehend', e164(kunde), f'abgleich-{self._nr}', False, False)
        anruf = Anruf.browse(daten['id'])
        anruf.sudo().write({'beginn': zeit})
        return anruf

    def verpasst(self, user, kunde, zeit):
        anruf = self.softphone(user, kunde, zeit)
        self.assertEqual(anruf.wb_voip_beendet(False, '487')['zustand'], 'verpasst')
        return anruf

    def von_gruppe(self, lid, user=None):
        domain = [('wb_voip_abgleich_gruppe', '=', lid)]
        if user:
            domain.append(('user_id', '=', user.id))
        return self.Anruf.sudo().search(domain)

    def aktivitaeten(self, kunde):
        return self.env['mail.activity'].sudo().with_context(active_test=False).search([
            ('activity_type_id', '=', self.typ.id), ('res_model', '=', 'res.partner'),
            ('res_id', '=', self.kunden[kunde].id)])

    def zaehlen(self):
        """Counts that a second run over the same window must not change."""
        return (
            self.Anruf.sudo().search_count([]),
            self.env['mail.activity'].sudo().with_context(active_test=False).search_count(
                [('activity_type_id', '=', self.typ.id)]),
            self.Protokoll.sudo().search_count([]),
            self.env['mail.message'].sudo().search_count(
                [('model', '=', 'res.partner'), ('res_id', 'in', [k.id for k in self.kunden.values()])]),
        )

    def _stand_setzen(self, stand, ab):
        self.env.cr.execute(
            "UPDATE wb_voip_anlage SET abgleich_stand = %s, abgleich_ab = %s WHERE id = %s",
            [stand, ab, self.anlage.id])
        self.anlage.invalidate_recordset()


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestAbgleichFenster(AbgleichCase):
    """Window: first run, lower bound, overlap, quiescence, state written by SQL."""

    def test_erster_lauf_und_untergrenze(self):
        anlage = self.anlage.sudo()
        self.assertFalse(anlage.abgleich_stand)
        schreibdatum = anlage.write_date
        self.lauf([gruppe('L1', BASIS, ['10'], ['TelA'], nummer(1))])
        self.assertEqual(self.fenster(), [(JETZT - timedelta(minutes=30), JETZT - timedelta(seconds=60))])
        self.assertEqual(anlage.abgleich_stand, JETZT - timedelta(seconds=60))
        self.assertEqual(anlage.abgleich_ab, JETZT - timedelta(minutes=30))
        # Per SQL: Schreibdatum (Schlüssel der Zwischenspeicher) bleibt
        self.assertEqual(anlage.write_date, schreibdatum)
        # Zweiter Lauf 5 min später: Stand − 4 h, aber nie vor die Untergrenze
        self.zeit_setzen(JETZT + timedelta(minutes=5))
        self.lauf()
        self.assertEqual(self.fenster(), [(JETZT - timedelta(minutes=30),
                                           JETZT + timedelta(minutes=5) - timedelta(seconds=60))])
        # Später: Überlappung 4 h vor dem Stand, sobald das hinter der Untergrenze liegt
        self.zeit_setzen(JETZT + timedelta(hours=5))
        self.lauf()
        stand = JETZT + timedelta(hours=5) - timedelta(seconds=60)
        self.assertEqual(anlage.abgleich_stand, stand)
        self.zeit_setzen(JETZT + timedelta(hours=5, minutes=5))
        self.lauf()
        self.assertEqual(self.fenster()[0][0], stand - timedelta(hours=4))
        self.assertEqual(anlage.abgleich_ab, JETZT - timedelta(minutes=30))

    def test_erster_lauf_scheitert_ohne_untergrenze(self):
        self.fake.fehler = AdapterNichtErreichbar('The PBX is unreachable.')
        with mute_logger(LOGGER_ANLAGE):
            self.lauf([])
        anlage = self.anlage.sudo()
        self.assertFalse(anlage.abgleich_ab)
        self.assertFalse(anlage.abgleich_stand)
        self.fake.fehler = None
        self.zeit_setzen(JETZT + timedelta(hours=2))
        self.lauf()
        self.assertEqual(anlage.abgleich_ab, JETZT + timedelta(hours=2) - timedelta(minutes=30))

    def test_zu_viele_anrufe_fenster_halbiert(self):
        def gruppen(_anlage, von, bis):
            if bis - von > timedelta(minutes=15):
                raise AdapterZuVieleAnfragen('too many')
            return []

        self.lauf(gruppen)
        # 29 min -> 14,5 min: gelesen, Stand = Ende des kleineren Fensters
        von = JETZT - timedelta(minutes=30)
        bis = von + (JETZT - timedelta(seconds=60) - von) / 2
        self.assertEqual(self.anlage.sudo().abgleich_stand, bis)
        self.assertEqual(self.fenster()[-1][1], bis)

    def test_zu_viele_anrufe_auch_klein(self):
        def gruppen(_anlage, _von, _bis):
            raise AdapterZuVieleAnfragen('too many')

        with self.assertLogs(LOGGER_ANLAGE, level='ERROR') as logs:
            self.lauf(gruppen)
        self.assertEqual(len([z for z in logs.output if 'ERROR' in z]), 1)
        # aufgegeben bei 10 min, der Stand geht trotzdem weiter
        von = JETZT - timedelta(minutes=30)
        self.assertEqual(self.anlage.sudo().abgleich_stand, von + timedelta(minutes=10))
        self.assertFalse(self.von_gruppe('V'))

    def test_zu_viele_in_der_ueberlappung(self):
        # Stand 5 min alt; die Überlappung (4 h davor) ist voll, ab dem Stand ist es wenig
        stand = JETZT - timedelta(minutes=5)
        self._stand_setzen(stand, JETZT - timedelta(days=1))

        def gruppen(_anlage, von, _bis):
            if von < stand:
                raise AdapterZuVieleAnfragen('too many')
            return []

        self.lauf(gruppen)
        # zweiter Versuch ohne Überlappung, ganzes Fenster bis jetzt − 60 s
        self.assertEqual(self.fenster()[-1], (stand, JETZT - timedelta(seconds=60)))
        self.assertEqual(self.anlage.sudo().abgleich_stand, JETZT - timedelta(seconds=60))

    def test_zu_viele_stand_geht_nie_zurueck(self):
        # Stand 2 h alt, alles voll: nie unter den alten Stand, das kleinste Fenster wird übersprungen
        stand = JETZT - timedelta(hours=2)
        self._stand_setzen(stand, JETZT - timedelta(days=1))

        def gruppen(_anlage, _von, _bis):
            raise AdapterZuVieleAnfragen('too many')

        with self.assertLogs(LOGGER_ANLAGE, level='ERROR') as logs:
            self.lauf(gruppen)
        self.assertEqual(len(logs.output), 1)
        neu = self.anlage.sudo().abgleich_stand
        self.assertGreater(neu, stand)
        self.assertEqual(neu, stand + timedelta(minutes=10))
        # nächster Lauf beginnt wieder 4 h vor dem neuen Stand, rückt aber weiter vor
        with self.assertLogs(LOGGER_ANLAGE, level='ERROR'):
            self.lauf()
        self.assertEqual(self.anlage.sudo().abgleich_stand, neu + timedelta(minutes=10))

    def test_sql_nur_erlaubte_felder(self):
        with self.assertRaises(ValueError):
            self.anlage.sudo()._wb_voip_stand_setzen('name', 'x')

    def test_rueckstellstunde_findet_softphone_anruf(self):
        # 02:30 Ortszeit gibt es am 25.10.2026 zweimal: 00:30 UTC (Sommerzeit) und 01:30 UTC (Winterzeit)
        jetzt = datetime(2026, 10, 25, 1, 50, 0)
        self.zeit_setzen(jetzt)
        beginn = datetime(2026, 10, 25, 1, 30, 10)
        anruf = self.softphone(self.user_a, 26, beginn)
        erstes = datetime(2026, 10, 25, 0, 30, 10)

        def gruppen(_anlage, _von, _bis):
            # die Anlage liefert sie im Fenster (Ortszeit); der Beginn steht auf dem ersten Vorkommen
            return [dict(gruppe('D1', erstes, ['10'], ['TelA'], nummer(26), ende=beginn + timedelta(seconds=12)),
                         beginn=jetzt - timedelta(minutes=10), beginn_alt=beginn, beginn_erstes=erstes)]

        self.lauf(gruppen)
        self.assertEqual(self.von_gruppe('D1', self.user_a), anruf)
        self.assertEqual(anruf.zustand, 'verpasst')
        self.assertEqual(self.Anruf.sudo().search_count([('nummer_e164', '=', e164(26))]), 1)

    def test_rueckstellstunde_beide_zeiten_probiert(self):
        # Anruf im Softphone zum ersten Vorkommen, Gruppe mit zweitem Kandidaten: auch gefunden
        beginn = BASIS
        anruf = self.softphone(self.user_a, 25, beginn)
        self.lauf([gruppe('D2', beginn, ['10'], ['TelA'], nummer(25), beginn_alt=beginn + timedelta(hours=1))])
        self.assertEqual(self.von_gruppe('D2', self.user_a), anruf)

    def test_hoechstens_sechs_stunden(self):
        self._stand_setzen(JETZT - timedelta(days=2), JETZT - timedelta(days=3))
        self.lauf([])
        von = JETZT - timedelta(days=2) - timedelta(hours=4)
        self.assertEqual(self.fenster(), [(von, von + timedelta(hours=6))])
        self.assertEqual(self.anlage.sudo().abgleich_stand, von + timedelta(hours=6))

    def test_ruhe(self):
        # Gruppe endet erst 30 s vor jetzt: noch nicht abgeschlossen (Ruhe 60 s)
        beginn = JETZT - timedelta(seconds=72)
        self.lauf([gruppe('L2', beginn, ['10'], ['TelA'], nummer(2), ende=beginn + timedelta(seconds=42))])
        self.assertFalse(self.von_gruppe('L2'))
        self.zeit_setzen(JETZT + timedelta(minutes=5))
        self.lauf()
        self.assertEqual(self.von_gruppe('L2', self.user_a).zustand, 'verpasst')

    def test_nur_gruppen_mit_eingehendem_zweig(self):
        self.lauf([gruppe('L3', BASIS, [nummer(3)], [TRUNK], '10', angenommen=TRUNK, billsec=20,
                          richtung='ausgehend')])
        self.assertFalse(self.von_gruppe('L3'))

    def test_stand_nur_fuer_systemverwaltung(self):
        self.lauf([])
        with self.assertRaises(AccessError):
            self.anlage.with_user(self.user_manager).read(['abgleich_stand'])
        with self.assertRaises(AccessError):
            self.anlage.with_user(self.user_manager).read(['abgleich_ab'])

    def test_cron(self):
        cron = self.env.ref('wb_voip_anlagen.ir_cron_abgleich')
        self.assertEqual((cron.interval_number, cron.interval_type), (5, 'minutes'))
        self.assertEqual(cron.model_id.model, 'wb.voip.anlage')
        self.assertIn('_wb_voip_abgleich_alle', cron.code)
        self.assertTrue(hasattr(type(self.env['wb.voip.anlage']), '_wb_voip_abgleich_alle'))


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestAbgleichRobust(AbgleichCase):
    """One failing PBX does not stop the others; logs without numbers; no licence needed."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.anlage2 = cls.env['wb.voip.anlage'].create({
            'name': 'Zweite Anlage', 'modus': 'test', 'ws_url': 'wss://anlage2.test/ws',
            'sip_domain': 'anlage2.test', 'adapter_typ': TEST_TYP, 'adapter_aktiv': True})
        cls.user_b.wb_voip_anlage_id = cls.anlage2

    def test_fehler_einer_anlage(self):
        def gruppen(anlage, _von, _bis):
            if anlage == self.anlage:
                raise AdapterNichtErreichbar('The PBX is unreachable.')
            return [gruppe('L1', BASIS, ['20'], ['TelB'], nummer(1))]

        self.fake.gruppen = gruppen
        with self.assertLogs('odoo.addons.wb_voip_anlagen', level='DEBUG') as logs:
            self.env['wb.voip.anlage']._wb_voip_abgleich_alle()
        self.env.invalidate_all()
        # Anlage 1: Stand bleibt leer, Anlage 2 abgeglichen
        self.assertFalse(self.anlage.sudo().abgleich_stand)
        self.assertTrue(self.anlage2.sudo().abgleich_stand)
        self.assertEqual(self.von_gruppe('L1', self.user_b).zustand, 'verpasst')
        text = '\n'.join(logs.output)
        for geheim in (nummer(1), e164(1)):
            self.assertNotIn(geheim, text)

    def test_unerwartete_ausnahme_einer_anlage(self):
        original = type(self.env['wb.voip.anlage'])._wb_voip_abgleich

        def abgleich(anlagen):
            if anlagen == self.anlage:
                raise RuntimeError(f'kaputt {nummer(1)}')
            return original(anlagen)

        self.fake.gruppen = [gruppe('L1', BASIS, ['20'], ['TelB'], nummer(1))]
        with patch.object(type(self.env['wb.voip.anlage']), '_wb_voip_abgleich', abgleich), \
                self.assertLogs(LOGGER_ANLAGE, level='WARNING') as logs:
            self.env['wb.voip.anlage']._wb_voip_abgleich_alle()
        self.assertEqual(self.von_gruppe('L1', self.user_b).zustand, 'verpasst')
        self.assertNotIn(nummer(1), '\n'.join(logs.output))

    def test_inaktive_anlage_wird_nicht_gelesen(self):
        self.anlage2.sudo().adapter_aktiv = False
        self.env['wb.voip.anlage']._wb_voip_abgleich_alle()
        self.assertEqual({werte['anlage'] for name, werte in self.fake.aufrufe if name == '_anrufgruppen'},
                         {self.anlage.id})

    def test_ohne_faehigkeit_anrufliste_nicht_gelesen(self):
        self.fake.faehigkeiten = {'weiterleitung'}
        self.env['wb.voip.anlage']._wb_voip_abgleich_alle()
        self.assertEqual(self.fake.anzahl('_anrufgruppen'), 0)
        self.assertFalse(self.anlage.sudo().abgleich_stand)

    def test_ohne_lizenz(self):
        # Abgleichen liest nur und schreibt die Anrufliste; es schaltet nichts an der Anlage
        self._lizenz_fehlt()
        self.lauf([gruppe('L1', BASIS, ['10'], ['TelA'], nummer(1))])
        self.assertEqual(self.von_gruppe('L1', self.user_a).zustand, 'verpasst')

    def test_kaputte_gruppe_uebersprungen(self):
        # Adapter eines Dritten liefert eine Gruppe ohne Ende bzw. ohne Beginn: übersprungen, Stand rückt vor
        kaputt = gruppe('K1', BASIS, ['10'], ['TelA'], nummer(1))
        del kaputt['ende']
        ohne_beginn = gruppe('K2', BASIS, ['10'], ['TelA'], nummer(2))
        ohne_beginn['beginn'] = None

        def gruppen(_anlage, _von, _bis):
            return [kaputt, ohne_beginn, gruppe('L2', BASIS, ['10'], ['TelA'], nummer(3))]

        self.fake.gruppen = gruppen
        self.fake.aufrufe.clear()
        with self.assertLogs(LOGGER_ANLAGE, level='WARNING') as logs:
            self.anlage.sudo()._wb_voip_abgleich()
        self.env.invalidate_all()
        self.assertEqual(len(logs.output), 2)
        self.assertNotIn(nummer(1), '\n'.join(logs.output))
        self.assertFalse(self.von_gruppe('K1') or self.von_gruppe('K2'))
        self.assertEqual(self.von_gruppe('L2', self.user_a).zustand, 'verpasst')
        self.assertEqual(self.anlage.sudo().abgleich_stand, JETZT - timedelta(seconds=60))

    def test_fehler_einer_gruppe(self):
        original = type(self.Anruf)._wb_voip_abgleich_gruppe

        def abgleich_gruppe(modell, anlage, daten):
            if daten['gruppe'] == 'L1':
                raise ValueError('kaputt')
            return original(modell, anlage, daten)

        with patch.object(type(self.Anruf), '_wb_voip_abgleich_gruppe', abgleich_gruppe), \
                self.assertLogs(LOGGER_ANLAGE, level='WARNING'):
            self.lauf([gruppe('L1', BASIS, ['10'], ['TelA'], nummer(1)),
                       gruppe('L2', BASIS, ['10'], ['TelA'], nummer(2))])
        self.assertFalse(self.von_gruppe('L1'))
        self.assertTrue(self.von_gruppe('L2'))
        self.assertTrue(self.anlage.sudo().abgleich_stand)


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestOhneAdapter(AbgleichCase):
    """Review Focus 4: a PBX without adapter has grey keys with a hint, no reconciliation, no errors."""

    def setUp(self):
        super().setUp()
        self.env.cr.execute("UPDATE wb_voip_anlage SET adapter_typ = NULL WHERE id = %s", [self.anlage.id])
        self.anlage.invalidate_recordset()

    def test_tasten_grau_mit_hinweis(self):
        zustand = self.env['res.users'].with_user(self.user_a).wb_voip_tasten_zustand()
        self.assertTrue(zustand['verfuegbar'])
        self.assertTrue(zustand['tasten'])
        self.assertEqual({t['aktiv'] for t in zustand['tasten']}, {None})
        self.assertIn('interface', zustand['fehler'])
        self.assertFalse(self.fake.aufrufe)
        # Schalten tut nichts und meldet denselben Hinweis
        taste = self.env['wb.voip.taste'].search([('art', '=', 'anrufschutz')], limit=1)
        zustand = self.env['res.users'].with_user(self.user_a).wb_voip_taste_schalten(taste.id)
        self.assertIn('interface', zustand['fehler'])
        self.assertFalse(self.fake.aufrufe)

    def test_ohne_nebenstelle_keine_leiste(self):
        self.user_a.write({'wb_voip_nebenstelle': False})
        zustand = self.env['res.users'].with_user(self.user_a).wb_voip_tasten_zustand()
        self.assertFalse(zustand['verfuegbar'])

    def test_kein_abgleich_kein_fehler(self):
        self.fake.gruppen = [gruppe('L1', BASIS, ['10'], ['TelA'], nummer(1))]
        # Andere Anlagen der Datenbank (Bestand) dürfen loggen; diese nie
        with self.assertLogs(LOGGER_ANLAGE, level='DEBUG') as logs:
            _logger_test.debug('Beginn')
            self.env['wb.voip.anlage']._wb_voip_abgleich_alle()
            self.anlage.sudo()._wb_voip_abgleich()
        self.assertFalse([z for z in logs.output if f'Anlage {self.anlage.id} ' in z])
        self.assertFalse(self.fake.aufrufe)
        self.assertFalse(self.von_gruppe('L1'))
        self.assertFalse(self.anlage.sudo().abgleich_stand)

    def test_softphone_oeffnet(self):
        """Opening the softphone (status, access data, session) raises nothing without an adapter."""
        Users = self.env['res.users'].with_user(self.user_a)
        self.assertTrue(Users.wb_voip_status())
        Users.wb_voip_zugang_lesen()
        Users.wb_voip_ice_servers_lesen()
        self.assertTrue(Users._wb_voip_ohne_adapter())
        self.assertFalse(self.fake.aufrufe)


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestAbgleichRegeln(AbgleichCase):
    """Answer detection results and the transitions of the Phase-4 missed-call logic."""

    def test_odoo_zu_niemand_nimmt_an(self):
        self.lauf([gruppe('L1', BASIS, ['10'], ['TelA'], nummer(1))])
        anruf = self.von_gruppe('L1', self.user_a)
        self.assertEqual(len(anruf), 1)
        self.assertEqual((anruf.zustand, anruf.wb_voip_herkunft, anruf.beginn, anruf.richtung),
                         ('verpasst', 'anlage', BASIS, 'eingehend'))
        self.assertEqual((anruf.nummer, anruf.nummer_e164), (nummer(1), e164(1)))
        self.assertEqual(anruf.partner_id, self.kunden[1])
        self.assertEqual(anruf.company_id, self.user_a.company_id)
        self.assertEqual(anruf.ende, BASIS + timedelta(seconds=12))
        self.assertTrue(anruf.rueckruf_aktivitaet_id.active)
        self.assertEqual(anruf.rueckruf_aktivitaet_id.user_id, self.user_a)
        self.assertEqual((anruf.protokoll_id.ergebnis, anruf.protokoll_id.datum),
                         ('nicht_erreicht', BASIS))
        self.assertFalse(self.von_gruppe('L1', self.user_b))
        # Phase-4-Liste und Zähler
        Anruf = self.Anruf.with_user(self.user_a)
        self.assertEqual(Anruf.wb_voip_verpasst_zaehler(), 1)
        zeile = Anruf.wb_voip_verpasst_liste()[0]
        self.assertEqual((zeile['art'], zeile['anruf_id'], zeile['geraet']), ('verpasst', anruf.id, False))
        self.assertIn((self.user_a.id, 'wb_voip/verpasst'), self.bus)

    def test_softphone_verpasst_bleibt(self):
        anruf = self.verpasst(self.user_a, 2, BASIS)
        aktivitaet, protokoll = anruf.rueckruf_aktivitaet_id, anruf.protokoll_id
        self.lauf([gruppe('L2', BASIS + timedelta(seconds=1), ['10'], ['TelA'], nummer(2))])
        self.assertEqual(self.von_gruppe('L2', self.user_a), anruf)
        self.assertEqual(anruf.zustand, 'verpasst')
        self.assertEqual(anruf.wb_voip_herkunft, 'softphone')
        self.assertEqual((anruf.rueckruf_aktivitaet_id, anruf.protokoll_id), (aktivitaet, protokoll))

    def test_klingelt_ohne_tab_wird_verpasst(self):
        anruf = self.softphone(self.user_a, 3, BASIS)
        self.lauf([gruppe('L3', BASIS, ['10'], ['TelA'], nummer(3))])
        self.assertEqual(anruf.zustand, 'verpasst')
        self.assertTrue(anruf.rueckruf_aktivitaet_id)
        self.assertEqual(anruf.protokoll_id.ergebnis, 'nicht_erreicht')

    def test_eigenes_anderes_geraet(self):
        anruf = self.verpasst(self.user_a, 4, BASIS)
        aktivitaet, protokoll = anruf.rueckruf_aktivitaet_id, anruf.protokoll_id
        self.assertTrue(aktivitaet and protokoll)
        self.lauf([gruppe('L4', BASIS + timedelta(seconds=1), ['10'], ['TelA', 'TischA'], nummer(4),
                          angenommen='TischA', billsec=240)])
        self.assertEqual(self.von_gruppe('L4', self.user_a), anruf)
        self.assertEqual((anruf.zustand, anruf.wb_voip_geraet, anruf.dauer_sek),
                         ('anderswo', 'Tisch A', 240))
        self.assertFalse(aktivitaet.exists())
        self.assertFalse(protokoll.exists())
        self.assertFalse(anruf.angenommen_anruf_id)
        Anruf = self.Anruf.with_user(self.user_a)
        zeile = Anruf.wb_voip_verpasst_liste()[0]
        self.assertEqual((zeile['art'], zeile['geraet'], zeile['geraet_dauer_sek'], zeile['bemerkung_moeglich']),
                         ('anderswo', 'Tisch A', 240, True))
        self.assertEqual(Anruf.wb_voip_verpasst_zaehler(), 0)

    def test_eigenes_softphone_angenommen_unveraendert(self):
        anruf = self.softphone(self.user_a, 5, BASIS)
        anruf.wb_voip_angenommen()
        anruf.wb_voip_beendet('Gespräch', False)
        vorher = (anruf.zustand, anruf.annahme, anruf.ende, anruf.dauer_sek, anruf.protokoll_id)
        self.lauf([gruppe('L5', BASIS - timedelta(seconds=2), ['10'], ['TelA'], nummer(5),
                          angenommen='TelA', billsec=60)])
        self.assertEqual(self.von_gruppe('L5', self.user_a), anruf)
        self.assertEqual((anruf.zustand, anruf.annahme, anruf.ende, anruf.dauer_sek, anruf.protokoll_id),
                         vorher)
        self.assertFalse(anruf.wb_voip_geraet)

    def test_eigenes_softphone_klingelt_wird_beendet(self):
        anruf = self.softphone(self.user_a, 6, BASIS)
        # 12 s Klingeln, 60 s Gespräch: die Annahmezeit kommt vom Adapter
        self.lauf([gruppe('L6', BASIS, ['10'], ['TelA'], nummer(6), angenommen='TelA', billsec=60)])
        annahme = BASIS + timedelta(seconds=12)
        self.assertEqual((anruf.zustand, anruf.annahme, anruf.dauer_sek), ('beendet', annahme, 60))
        self.assertEqual(anruf.ende, annahme + timedelta(seconds=60))
        self.assertFalse(anruf.rueckruf_aktivitaet_id)
        self.assertEqual((anruf.protokoll_id.ergebnis, anruf.protokoll_id.dauer_sek), ('erreicht', 60))

    def test_eigenes_softphone_verpasst_wird_beendet(self):
        anruf = self.verpasst(self.user_a, 28, BASIS)
        aktivitaet, protokoll = anruf.rueckruf_aktivitaet_id, anruf.protokoll_id
        self.assertEqual(protokoll.ergebnis, 'nicht_erreicht')
        self.lauf([gruppe('L28', BASIS, ['10'], ['TelA'], nummer(28), angenommen='TelA', billsec=45, klingeln=5)])
        self.assertEqual((anruf.zustand, anruf.annahme, anruf.dauer_sek),
                         ('beendet', BASIS + timedelta(seconds=5), 45))
        # Verpasst-Folgen über den Kern zurückgenommen, neues Protokoll „erreicht“
        self.assertFalse(aktivitaet.exists())
        self.assertFalse(protokoll.exists())
        self.assertEqual((anruf.protokoll_id.ergebnis, anruf.protokoll_id.dauer_sek), ('erreicht', 45))
        self.assertEqual(self.Anruf.with_user(self.user_a).wb_voip_verpasst_liste(), [])

    def anderswo_vom_browser(self, user, kunde, zeit):
        """A call the browser ended with ``anderswo`` (CANCEL with Reason cause=200), unlinked."""
        anruf = self.softphone(user, kunde, zeit)
        self.assertEqual(anruf.wb_voip_beendet(False, 'anderswo')['zustand'], 'anderswo')
        self.assertFalse(anruf.angenommen_anruf_id or anruf.wb_voip_geraet or anruf.protokoll_id)
        return anruf

    def test_browser_anderswo_niemand_nimmt_an_wird_verpasst(self):
        anruf = self.anderswo_vom_browser(self.user_a, 20, BASIS)
        Anruf = self.Anruf.with_user(self.user_a)
        # vor dem Abgleich unsichtbar (weder Gerät noch Kollege)
        self.assertEqual(Anruf.wb_voip_verpasst_liste(), [])
        self.lauf([gruppe('L30', BASIS, ['10'], ['TelA'], nummer(20))])
        self.assertEqual(self.von_gruppe('L30', self.user_a), anruf)
        self.assertEqual((anruf.zustand, anruf.wb_voip_geraet, anruf.wb_voip_herkunft),
                         ('verpasst', False, 'softphone'))
        self.assertTrue(anruf.ende)
        self.assertTrue(anruf.rueckruf_aktivitaet_id.active)
        self.assertEqual(anruf.rueckruf_aktivitaet_id.user_id, self.user_a)
        self.assertEqual(len(self.aktivitaeten(20)), 1)
        self.assertEqual(anruf.protokoll_id.ergebnis, 'nicht_erreicht')
        self.assertEqual(Anruf.wb_voip_verpasst_zaehler(), 1)
        zeile = Anruf.wb_voip_verpasst_liste()[0]
        self.assertEqual((zeile['art'], zeile['anruf_id']), ('verpasst', anruf.id))
        self.assertIn((self.user_a.id, 'wb_voip/verpasst'), self.bus)

    def test_browser_anderswo_zweiter_lauf_ohne_wirkung(self):
        anruf = self.anderswo_vom_browser(self.user_a, 31, BASIS)
        gruppen = [gruppe('L31', BASIS, ['10'], ['TelA'], nummer(31))]
        self.lauf(gruppen)
        self.assertEqual(anruf.zustand, 'verpasst')
        aktivitaet, protokoll = anruf.rueckruf_aktivitaet_id, anruf.protokoll_id
        vorher = self.zaehlen()
        self.bus.clear()
        self.lauf(gruppen)
        self.assertEqual(self.zaehlen(), vorher)
        self.assertEqual((anruf.zustand, anruf.rueckruf_aktivitaet_id, anruf.protokoll_id),
                         ('verpasst', aktivitaet, protokoll))
        self.assertEqual(len(self.aktivitaeten(31)), 1)
        self.assertNotIn((self.user_a.id, 'wb_voip/verpasst'), self.bus)

    def test_browser_anderswo_kollege_laut_anrufliste(self):
        anruf_a = self.anderswo_vom_browser(self.user_a, 32, BASIS)
        self.lauf([gruppe('L32', BASIS, ['10', '20'], ['TelA', 'TischB'], nummer(32),
                          angenommen='TischB', billsec=70)])
        anruf_b = self.von_gruppe('L32', self.user_b)
        self.assertEqual((anruf_a.zustand, anruf_a.angenommen_anruf_id, anruf_a.wb_voip_geraet),
                         ('anderswo', anruf_b, 'Tisch B'))
        self.assertFalse(anruf_a.rueckruf_aktivitaet_id)
        self.assertFalse(anruf_a.protokoll_id)
        self.assertFalse(self.aktivitaeten(32))
        Anruf = self.Anruf.with_user(self.user_a)
        self.assertEqual(Anruf.wb_voip_verpasst_zaehler(), 0)
        zeile = Anruf.wb_voip_verpasst_liste()[0]
        self.assertEqual((zeile['art'], zeile['kollege']['name']), ('anderswo', self.user_b.name))

    def test_browser_anderswo_gemeinsames_geraet_laut_anrufliste(self):
        anruf = self.anderswo_vom_browser(self.user_a, 33, BASIS)
        self.lauf([gruppe('L33', BASIS, ['10', '30'], ['TelA', 'Empfang'], nummer(33),
                          angenommen='Empfang', billsec=40)])
        self.assertEqual((anruf.zustand, anruf.wb_voip_geraet, anruf.dauer_sek), ('anderswo', 'Empfang', 40))
        self.assertFalse(anruf.rueckruf_aktivitaet_id)
        self.assertFalse(self.aktivitaeten(33))

    def test_laeuft_nie_angefasst(self):
        anruf = self.softphone(self.user_a, 7, BASIS)
        anruf.wb_voip_angenommen()
        self.lauf([gruppe('L7', BASIS, ['10'], ['TischA'], nummer(7), angenommen='TischA', billsec=60)])
        self.assertEqual(anruf.zustand, 'laeuft')
        self.assertFalse(anruf.wb_voip_abgleich_gruppe)
        self.assertFalse(anruf.wb_voip_geraet)

    def test_kollege_nimmt_am_tischtelefon_an(self):
        anruf_a = self.verpasst(self.user_a, 8, BASIS)
        self.lauf([gruppe('L8', BASIS, ['10', '20'], ['TelA', 'TischB'], nummer(8),
                          angenommen='TischB', billsec=90)])
        anruf_b = self.von_gruppe('L8', self.user_b)
        self.assertEqual(len(anruf_b), 1)
        self.assertEqual((anruf_b.wb_voip_herkunft, anruf_b.zustand, anruf_b.wb_voip_geraet, anruf_b.beginn),
                         ('anlage', 'anderswo', 'Tisch B', BASIS))
        self.assertFalse(anruf_b.angenommen_anruf_id)
        self.assertEqual((anruf_a.zustand, anruf_a.angenommen_anruf_id, anruf_a.wb_voip_geraet),
                         ('anderswo', anruf_b, 'Tisch B'))
        self.assertFalse(anruf_a.rueckruf_aktivitaet_id)
        info = anruf_a.with_user(self.user_a)._wb_voip_angenommen_info()
        self.assertEqual((info['name'], info['geraet'], info['dauer_sek']), (self.user_b.name, 'Tisch B', 90))
        # A: Zeile nennt den Kollegen mit Gerät, nicht das Gerät allein; keine „Bemerkung“ (die schreibt B)
        zeile = self.Anruf.with_user(self.user_a).wb_voip_verpasst_liste()[0]
        self.assertEqual(zeile['kollege'], {'name': self.user_b.name, 'dauer_sek': 90, 'notiz': '',
                                            'geraet': 'Tisch B'})
        self.assertEqual((zeile['geraet'], zeile['geraet_dauer_sek'], zeile['bemerkung_moeglich']),
                         (False, False, False))
        zeile_b = self.Anruf.with_user(self.user_b).wb_voip_verpasst_liste()[0]
        self.assertTrue(zeile_b['bemerkung_moeglich'])

    def test_kollege_nimmt_im_softphone_konto_an(self):
        # B nimmt mit seinem Softphone-Konto an (z. B. anderes Gerät), Odoo hatte keinen Anruf
        anruf_a = self.verpasst(self.user_a, 9, BASIS)
        self.lauf([gruppe('L9', BASIS, ['10', '20'], ['TelA', 'TelB'], nummer(9), angenommen='TelB', billsec=30)])
        anruf_b = self.von_gruppe('L9', self.user_b)
        self.assertEqual((anruf_b.zustand, anruf_b.annahme, anruf_b.dauer_sek),
                         ('beendet', BASIS + timedelta(seconds=12), 30))
        self.assertEqual(anruf_b.protokoll_id.ergebnis, 'erreicht')
        self.assertEqual((anruf_a.zustand, anruf_a.angenommen_anruf_id, anruf_a.wb_voip_geraet),
                         ('anderswo', anruf_b, 'TelB'))
        # A sieht den Kollegen (ohne Gerät: sein Softphone), nicht „angenommen auf TelB“
        zeile = self.Anruf.with_user(self.user_a).wb_voip_verpasst_liste()[0]
        self.assertEqual(zeile['kollege'], {'name': self.user_b.name, 'dauer_sek': 30, 'notiz': ''})
        self.assertFalse(zeile['geraet'])

    def test_kollege_hat_im_odoo_softphone_angenommen(self):
        anruf_a = self.softphone(self.user_a, 10, BASIS)
        anruf_b = self.softphone(self.user_b, 10, BASIS + timedelta(seconds=1))
        anruf_b.wb_voip_angenommen()
        anruf_b.wb_voip_beendet(False, False)
        anruf_a.invalidate_recordset()
        vorher_b = (anruf_b.zustand, anruf_b.annahme, anruf_b.ende)
        self.lauf([gruppe('L10', BASIS, ['10', '20'], ['TelA', 'TelB'], nummer(10), angenommen='TelB', billsec=30)])
        self.assertEqual((anruf_b.zustand, anruf_b.annahme, anruf_b.ende), vorher_b)
        self.assertEqual(self.von_gruppe('L10', self.user_b), anruf_b)
        self.assertEqual((anruf_a.zustand, anruf_a.angenommen_anruf_id), ('anderswo', anruf_b))
        self.assertEqual(len(self.von_gruppe('L10')), 2)

    def test_gemeinsames_geraet_ohne_besitzer(self):
        alt = self.verpasst(self.user_b, 11, BASIS - timedelta(minutes=30))
        anruf = self.verpasst(self.user_a, 11, BASIS)
        self.lauf([gruppe('L11', BASIS, ['10', '30'], ['TelA', 'Empfang'], nummer(11),
                          angenommen='Empfang', billsec=50)])
        self.assertEqual((anruf.zustand, anruf.wb_voip_geraet, anruf.dauer_sek), ('anderswo', 'Empfang', 50))
        self.assertFalse(anruf.angenommen_anruf_id)
        # kein Besitzer: neutraler Text ohne Benutzernamen
        self.assertTrue(alt.erledigt)
        self.assertEqual(alt.erledigt_text, 'Answered on Empfang')
        self.assertFalse(self.von_gruppe('L11', self.user_b))

    def test_weiterleitung(self):
        self.lauf([weitergeleitet('L12', BASIS, nummer(12))])
        anruf = self.von_gruppe('L12', self.user_a)
        self.assertEqual((len(anruf), anruf.zustand, anruf.wb_voip_geraet, anruf.dauer_sek),
                         (1, 'anderswo', 'Call forwarding', 30))
        self.assertFalse(anruf.rueckruf_aktivitaet_id)
        self.assertFalse(anruf.protokoll_id)
        self.assertEqual(anruf.ende, BASIS + timedelta(seconds=42))

    def test_weiterleitung_erledigt_neutral(self):
        alt = self.verpasst(self.user_b, 29, BASIS - timedelta(minutes=30))
        self.lauf([weitergeleitet('L29', BASIS, nummer(29))])
        self.assertEqual(alt.erledigt_text, 'Answered on Call forwarding')

    def test_rueckruf_erledigt_dann_anderswo_oeffnet_wieder(self):
        anruf = self.verpasst(self.user_a, 27, BASIS)
        # Rückruf erreicht: Eintrag erledigt, Protokoll gemerkt
        Anruf = self.Anruf.with_user(self.user_a)
        daten = Anruf.wb_voip_beginnen('ausgehend', e164(27), 'rueckruf-27', False, False)
        rueckruf = Anruf.browse(daten['id'])
        rueckruf.wb_voip_angenommen()
        rueckruf.wb_voip_beendet(False, False)
        protokoll = rueckruf.sudo().protokoll_id
        self.assertTrue(anruf.erledigt)
        self.assertEqual(anruf.erledigt_durch_protokoll_id, protokoll)
        # Abgleich: in Wahrheit am Tischtelefon angenommen
        self.lauf([gruppe('L27', BASIS, ['10'], ['TischA'], nummer(27), angenommen='TischA', billsec=20)])
        self.assertEqual((anruf.zustand, anruf.erledigt), ('anderswo', True))
        aktivitaeten = self.aktivitaeten(27)
        # Rückruf-Ergebnis geändert: Eintrag wieder offen, ohne neue Rückruf-Aktivität
        protokoll.with_user(self.user_a).ergebnis = 'mailbox'
        self.assertFalse(anruf.erledigt)
        self.assertFalse(anruf.rueckruf_aktivitaet_id)
        self.assertEqual(self.aktivitaeten(27), aktivitaeten)
        zeile = Anruf.wb_voip_verpasst_liste()[0]
        self.assertEqual((zeile['anruf_id'], zeile['art'], zeile['geraet']), (anruf.id, 'anderswo', 'Tisch A'))
        # zurück auf „erreicht“: wieder erledigt, keine neue Aktivität
        protokoll.with_user(self.user_a).ergebnis = 'erreicht'
        self.assertTrue(anruf.erledigt)
        self.assertEqual(anruf.erledigt_durch_protokoll_id, protokoll)
        self.assertEqual(self.aktivitaeten(27), aktivitaeten)
        self.assertEqual(Anruf.wb_voip_verpasst_liste(), [])

    def test_weiterleitung_eingehend_auf_amt(self):
        self.lauf([weitergeleitet('L13', BASIS, nummer(13), billsec=15)])
        self.assertEqual(self.von_gruppe('L13', self.user_a).wb_voip_geraet, 'Call forwarding')

    def test_weiterleitung_ohne_gespraech_nicht_angenommen(self):
        self.lauf([gruppe('L14', BASIS, ['10', ZIEL], [TRUNK], nummer(14))])
        self.assertEqual(self.von_gruppe('L14', self.user_a).zustand, 'verpasst')

    def test_local_ohne_amt_nicht_angenommen(self):
        self.lauf([gruppe('L15', BASIS, ['10'], [], nummer(15), billsec=20)])
        self.assertEqual(self.von_gruppe('L15', self.user_a).zustand, 'verpasst')

    def test_anrufbeantworter_und_warteschlange_nicht_angenommen(self):
        alt = self.verpasst(self.user_b, 16, BASIS - timedelta(minutes=30))
        self.lauf([
            # Anrufbeantworter: kein Gerät hat angenommen
            gruppe('L16', BASIS, ['10'], ['TelA'], nummer(16), ende=BASIS + timedelta(seconds=57)),
            # Antwortzweig der Warteschlange selbst: kein Gerät
            gruppe('L17', BASIS, ['10'], [], nummer(17), billsec=25),
        ])
        anruf = self.von_gruppe('L16', self.user_a)
        self.assertEqual((anruf.zustand, anruf.wb_voip_geraet), ('verpasst', False))
        self.assertTrue(anruf.rueckruf_aktivitaet_id.active)
        self.assertFalse(alt.erledigt)
        self.assertEqual(self.von_gruppe('L17', self.user_a).zustand, 'verpasst')

    def test_warteschlange_von_mitglied_angenommen(self):
        # Warteschlange: A und B klingeln, B nimmt am Tischtelefon an
        self.lauf([gruppe('L30', BASIS, ['10'], ['TelA', 'TischB'], nummer(30), angenommen='TischB',
                          billsec=45, ende=BASIS + timedelta(seconds=62))])
        anruf = self.von_gruppe('L30', self.user_a)
        self.assertEqual((anruf.zustand, anruf.wb_voip_geraet, anruf.dauer_sek),
                         ('anderswo', 'Tisch B', 45))
        self.assertFalse(anruf.rueckruf_aktivitaet_id)
        self.assertFalse(self.aktivitaeten(30))
        self.assertFalse(self.Anruf.sudo().search(
            [('nummer_e164', '=', e164(30)), ('zustand', '=', 'verpasst')]))

    def test_warteschlange_nicht_angenommen(self):
        # Alle Mitglieder klingeln, der Anrufer legt auf bzw. landet auf dem Anrufbeantworter
        self.lauf([gruppe('L31', BASIS, ['10', '20'], ['TelA', 'TischB'], nummer(31),
                          ende=BASIS + timedelta(seconds=62))])
        for user in (self.user_a, self.user_b):
            anruf = self.von_gruppe('L31', user)
            self.assertEqual((anruf.zustand, anruf.wb_voip_geraet), ('verpasst', False))
        self.assertTrue(self.aktivitaeten(31))

    def test_amtsleitung_ist_kein_geraet(self):
        # Der Adapter meldet keine Annahme: die Amtsleitung allein nimmt nicht an
        self.lauf([gruppe('L18', BASIS, ['10', ZIEL], [TRUNK], nummer(18))])
        self.assertEqual(self.von_gruppe('L18', self.user_a).zustand, 'verpasst')

    def test_annahme_erledigt_offene_eintraege_bis_ende(self):
        frueher = self.verpasst(self.user_b, 19, BASIS - timedelta(minutes=30))
        spaeter = self.verpasst(self.user_b, 19, BASIS + timedelta(minutes=10))
        self.lauf([gruppe('L19', BASIS, ['10'], ['TischA'], nummer(19), angenommen='TischA', billsec=60)])
        anruf = self.von_gruppe('L19', self.user_a)
        self.assertEqual((anruf.zustand, anruf.wb_voip_geraet), ('anderswo', 'Tisch A'))
        self.assertTrue(frueher.erledigt)
        self.assertEqual(frueher.erledigt_text, f'Answered by {self.user_a.name}')
        self.assertFalse(spaeter.erledigt)
        # beide teilen sich die Rückruf-Aktivität am Kontakt; der offene Eintrag hält sie offen
        self.assertTrue(spaeter.rueckruf_aktivitaet_id.active)

    def test_unterdrueckte_nummer(self):
        mit_nummer = self.softphone(self.user_a, 20, BASIS)
        self.lauf([gruppe('L20', BASIS, ['10'], ['TelA'], '')])
        anruf = self.von_gruppe('L20', self.user_a)
        self.assertNotEqual(anruf, mit_nummer)
        self.assertEqual((anruf.zustand, anruf.nummer, anruf.nummer_e164), ('verpasst', False, False))
        self.assertFalse(anruf.rueckruf_aktivitaet_id)
        self.assertEqual(mit_nummer.zustand, 'klingelt')

    def test_unbeteiligte_und_fremde_anlage(self):
        anlage2 = self.env['wb.voip.anlage'].create({
            'name': 'Fremde Anlage', 'modus': 'test', 'ws_url': 'wss://anlage3.test/ws',
            'sip_domain': 'anlage3.test'})
        self.user_b.wb_voip_anlage_id = anlage2
        self.lauf([gruppe('L21', BASIS, ['20'], ['TelB'], nummer(21))])
        self.assertFalse(self.von_gruppe('L21'))

    def test_ohne_gruppenkennung_uebersprungen(self):
        self.lauf([gruppe('', BASIS, ['10'], ['TelA'], nummer(1)), gruppe('  ', BASIS, ['10'], ['TelA'], nummer(2))])
        self.assertFalse(self.Anruf.sudo().search([('wb_voip_herkunft', '=', 'anlage')]))

    def test_zweimal_dasselbe_fenster(self):
        """A second run over the same window changes nothing."""
        self.verpasst(self.user_a, 22, BASIS)
        self.verpasst(self.user_a, 23, BASIS + timedelta(minutes=1))
        self.verpasst(self.user_b, 25, BASIS - timedelta(minutes=10))
        gruppen = [
            gruppe('L22', BASIS, ['10'], ['TelA'], nummer(22)),
            gruppe('L23', BASIS + timedelta(minutes=1), ['10'], ['TischA'], nummer(23), angenommen='TischA',
                   billsec=40),
            gruppe('L24', BASIS + timedelta(minutes=2), ['10'], ['TelA'], nummer(24)),
            gruppe('L25', BASIS + timedelta(minutes=3), ['10', '20'], ['TelA', 'TischB'], nummer(25),
                   angenommen='TischB', billsec=70),
            weitergeleitet('L26', BASIS + timedelta(minutes=4), nummer(26), billsec=10),
        ]
        self.lauf(gruppen)
        vorher = self.zaehlen()
        zustaende = {a.id: (a.zustand, a.wb_voip_geraet, a.angenommen_anruf_id.id, a.erledigt, a.ende,
                            a.rueckruf_aktivitaet_id.id, a.protokoll_id.id)
                     for a in self.Anruf.sudo().search([])}
        self.bus.clear()
        for minuten in (0, 5):
            self.zeit_setzen(JETZT + timedelta(minutes=minuten))
            self.lauf()
            self.assertEqual(self.zaehlen(), vorher)
            self.assertEqual({a.id: (a.zustand, a.wb_voip_geraet, a.angenommen_anruf_id.id, a.erledigt, a.ende,
                                     a.rueckruf_aktivitaet_id.id, a.protokoll_id.id)
                              for a in self.Anruf.sudo().search([])}, zustaende)
            self.assertEqual(self.bus, [])
        # Bemerkung, dann noch ein Lauf: das Protokoll bleibt das eine
        eigener = self.von_gruppe('L23', self.user_a)
        eigener.with_user(self.user_a).wb_voip_bemerkung_speichern('Rückfrage geklärt')
        protokolle = self.Protokoll.sudo().search_count([])
        self.lauf()
        self.assertEqual(self.Protokoll.sudo().search_count([]), protokolle)
        self.assertEqual(eigener.zustand, 'anderswo')

    def test_linkedid_je_benutzer_eindeutig(self):
        werte = {'user_id': self.user_a.id, 'richtung': 'eingehend', 'zustand': 'verpasst',
                 'wb_voip_abgleich_gruppe': 'L99'}
        self.Anruf.sudo().create(werte)
        self.Anruf.sudo().create(dict(werte, user_id=self.user_b.id))
        with mute_logger('odoo.sql_db'), self.assertRaises(psycopg2.errors.UniqueViolation), \
                self.env.cr.savepoint():
            self.Anruf.sudo().create(werte)
            self.env.flush_all()

    def test_felder_nur_server(self):
        anruf = self.softphone(self.user_a, 27, BASIS)
        for feld, wert in [('wb_voip_geraet', 'X'), ('wb_voip_abgleich_gruppe', 'L'),
                           ('wb_voip_herkunft', 'anlage')]:
            with self.assertRaises(UserError):
                anruf.with_user(self.user_a).write({feld: wert})
            with self.assertRaises(UserError):
                self.Anruf.with_user(self.user_a).create(
                    {'richtung': 'eingehend', feld: wert})
        # auch über default_*-Kontext nicht (Kern entfernt default_<Serverfeld>)
        self.assertTrue({'wb_voip_geraet', 'wb_voip_abgleich_gruppe', 'wb_voip_herkunft'}
                        <= set(self.Anruf._wb_voip_nur_server()))


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestBemerkung(AbgleichCase):
    """„Bemerkung“ on a call answered on another own device."""

    def _anderswo(self, kunde=1, billsec=240):
        self.lauf([gruppe(f'B{kunde}', BASIS, ['10'], ['TischA'], nummer(kunde), angenommen='TischA',
                          billsec=billsec)])
        return self.von_gruppe(f'B{kunde}', self.user_a).with_user(self.user_a)

    def _kollege(self, lid, kunde):
        self.lauf([gruppe(lid, BASIS, ['10', '20'], ['TelA', 'TischB'], nummer(kunde), angenommen='TischB',
                          billsec=60)])

    def test_bemerkung_legt_einmal_protokoll_an(self):
        anruf = self._anderswo()
        self.assertFalse(anruf.protokoll_id)
        self.assertFalse(anruf.wb_voip_bemerkung_speichern(''))
        self.assertFalse(anruf.protokoll_id)
        self.assertTrue(anruf.wb_voip_bemerkung_speichern('  Angebot schicken  '))
        protokoll = anruf.sudo().protokoll_id
        self.assertEqual((protokoll.ergebnis, protokoll.dauer_sek, protokoll.richtung, protokoll.datum),
                         ('erreicht', 240, 'eingehend', BASIS))
        self.assertEqual(protokoll.partner_id, self.kunden[1])
        self.assertIn('Answered on Tisch A.', protokoll.beschreibung)
        self.assertIn('Angebot schicken', protokoll.beschreibung)
        self.assertEqual(anruf.notiz, 'Angebot schicken')
        # Zweites Speichern: dasselbe Protokoll, nur die Beschreibung
        anruf.wb_voip_bemerkung_speichern('Termin vereinbart')
        self.assertEqual(anruf.sudo().protokoll_id, protokoll)
        self.assertIn('Termin vereinbart', protokoll.beschreibung)
        self.assertNotIn('Angebot schicken', protokoll.beschreibung)
        self.assertEqual(self.Protokoll.sudo().search_count([('anruf_id', '=', anruf.id)]), 1)
        # Liste zeigt die Bemerkung
        zeile = self.Anruf.with_user(self.user_a).wb_voip_verpasst_liste()[0]
        self.assertEqual(zeile['bemerkung'], 'Termin vereinbart')
        # Leer: Bemerkung weg, Protokoll bleibt mit dem Gerät
        anruf.wb_voip_bemerkung_speichern('')
        self.assertTrue(protokoll.exists())
        self.assertIn('Answered on Tisch A.', protokoll.beschreibung)
        self.assertNotIn('Termin', protokoll.beschreibung)
        self.assertFalse(anruf.notiz)

    def test_von_hand_geaendert_wird_angehaengt(self):
        anruf = self._anderswo(2)
        anruf.wb_voip_bemerkung_speichern('Erster Text')
        protokoll = anruf.sudo().protokoll_id
        protokoll.with_user(self.user_a).write({'beschreibung': '<p>Eigene Zusammenfassung</p>'})
        anruf.wb_voip_bemerkung_speichern('Nachtrag')
        self.assertIn('Eigene Zusammenfassung', protokoll.beschreibung)
        self.assertIn('Nachtrag', protokoll.beschreibung)

    def test_mehrzeilig_und_von_hand_formatiert(self):
        anruf = self._anderswo(10)
        anruf.wb_voip_bemerkung_speichern('Zeile 1\nZeile 2')
        protokoll = anruf.sudo().protokoll_id
        anruf.wb_voip_bemerkung_speichern('Zeile 3\nZeile 4')
        # unverändert erkannt (Hash), also ersetzt statt angehängt
        self.assertIn('Zeile 3', protokoll.beschreibung)
        self.assertIn('Zeile 4', protokoll.beschreibung)
        self.assertNotIn('Zeile 1', protokoll.beschreibung)
        self.assertEqual(protokoll.beschreibung.count('Answered on Tisch A.'), 1)
        protokoll.with_user(self.user_a).write({'beschreibung': '<p><b>Wichtig</b></p>'})
        anruf.wb_voip_bemerkung_speichern('Nachtrag\nzweite Zeile')
        self.assertIn('<b>Wichtig</b>', protokoll.beschreibung)
        self.assertIn('Nachtrag', protokoll.beschreibung)
        self.assertIn('zweite Zeile', protokoll.beschreibung)
        # Hash nur Server: Benutzer kann ihn nicht setzen
        with self.assertRaises(UserError):
            anruf.write({'wb_voip_bemerkung_hash': 'x'})

    def test_geloeschtes_protokoll_wird_neu_angelegt(self):
        anruf = self._anderswo(3)
        anruf.wb_voip_bemerkung_speichern('Eins')
        anruf.sudo().protokoll_id.unlink()
        anruf.wb_voip_bemerkung_speichern('Zwei')
        self.assertIn('Zwei', anruf.sudo().protokoll_id.beschreibung)

    def test_kollege_sieht_rohtext(self):
        self._kollege('B4', 4)
        anruf_b = self.von_gruppe('B4', self.user_b).with_user(self.user_b)
        anruf_a = self.von_gruppe('B4', self.user_a)
        self.bus.clear()
        anruf_b.wb_voip_bemerkung_speichern('Vertrag besprochen')
        self.assertIn((self.user_a.id, 'wb_voip/verpasst'), self.bus)
        info = anruf_a.with_user(self.user_a)._wb_voip_angenommen_info()
        self.assertEqual(info['notiz'], 'Vertrag besprochen')

    def test_nur_eigener_anderswo_mit_geraet(self):
        anruf = self._anderswo(5)
        with self.assertRaises(UserError):  # AccessError ist ein UserError
            anruf.with_user(self.user_b).wb_voip_bemerkung_speichern('fremd')
        verpasst = self.verpasst(self.user_a, 6, BASIS)
        with self.assertRaises(UserError):
            verpasst.wb_voip_bemerkung_speichern('x')
        with self.assertRaises(UserError):
            anruf.wb_voip_bemerkung_speichern(['kein', 'text'])
        with self.assertRaises(UserError):
            anruf.wb_voip_bemerkung_speichern('x' * 20_000)
        # Anderswo mit Kollegen-Verknüpfung: Bemerkung schreibt der Kollege
        self._kollege('B7', 7)
        with self.assertRaises(UserError):
            self.von_gruppe('B7', self.user_a).with_user(self.user_a).wb_voip_bemerkung_speichern('x')

    def test_ohne_voip_gruppe(self):
        anruf = self._anderswo(8)
        self.user_a.group_ids = [(3, self.env.ref('wb_voip.group_wb_voip_user').id)]
        with self.assertRaises(AccessError):
            anruf.with_user(self.user_a).wb_voip_bemerkung_speichern('x')

    def test_erledigen_wirkt_auf_geraete_eintrag(self):
        anruf = self._anderswo(9)
        self.assertFalse(anruf.wb_voip_verpasst_erledigen('erledigt'))
        self.assertTrue(anruf.sudo().erledigt)
        self.assertEqual(self.Anruf.with_user(self.user_a).wb_voip_verpasst_liste(), [])


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestGeraete(AbgleichCase):
    """Device table: rights and checks."""

    def test_rechte(self):
        geraet = self.env['wb.voip.geraet'].search([('peer_name', '=', 'TischA')])
        als_manager = geraet.with_user(self.user_manager)
        self.assertEqual(als_manager.name, 'Tisch A')
        with self.assertRaises(AccessError):
            als_manager.write({'user_id': self.user_manager.id})
        with self.assertRaises(AccessError):
            self.env['wb.voip.geraet'].with_user(self.user_manager).create(
                {'name': 'x', 'peer_name': 'x', 'anlage_id': self.anlage.id})
        with self.assertRaises(AccessError):
            als_manager.unlink()
        with self.assertRaises(AccessError):
            geraet.with_user(self.user_a).read(['name'])

    def test_eindeutig_und_nicht_leer(self):
        Geraet = self.env['wb.voip.geraet']
        with mute_logger('odoo.sql_db'), self.assertRaises(Exception), self.env.cr.savepoint():
            Geraet.create({'name': 'Doppelt', 'peer_name': 'TischA', 'anlage_id': self.anlage.id})
            self.env.flush_all()
        with self.assertRaises(Exception), self.env.cr.savepoint():
            Geraet.create({'name': 'Leer', 'peer_name': '   ', 'anlage_id': self.anlage.id})
        neu = Geraet.create({'name': 'Neu', 'peer_name': ' Neu1 ', 'anlage_id': self.anlage.id})
        self.assertEqual(neu.peer_name, 'Neu1')


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestSpracheGespeichert(AbgleichCase):
    """The reconciliation runs as a cron (no ``lang``): stored texts use owner and company language."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['res.lang']._activate_lang('de_DE')
        cls.env['ir.module.module']._load_module_terms(
            ['wb_voip', 'wb_voip_anlagen'], ['de_DE'], overwrite=True)
        cls.user_a.lang = 'en_US'
        cls.user_b.lang = 'de_DE'
        cls.env.company.partner_id.lang = 'de_DE'

    def test_erledigt_text_in_besitzersprache(self):
        # (Besitzer des alten Eintrags, Beteiligter der Gruppe, Nebenstelle, Gerät des Beteiligten, Text)
        for besitzer, beteiligt, ext, peer, erwartet in (
                (self.user_b, self.user_a, '10', 'TelA', 'Angenommen auf Empfang'),
                (self.user_a, self.user_b, '20', 'TelB', 'Answered on Empfang')):
            with self.subTest(besitzer=besitzer.lang):
                kunde = 11 if besitzer == self.user_b else 12
                alt = self.verpasst(besitzer, kunde, BASIS - timedelta(minutes=30))
                self.verpasst(beteiligt, kunde, BASIS)
                self.lauf([gruppe(f'L{kunde}', BASIS, [ext, '30'], [peer, 'Empfang'], nummer(kunde),
                                  angenommen='Empfang', billsec=50)])
                self.assertEqual(alt.erledigt_text, erwartet)

    def test_weiterleitung_in_firmensprache(self):
        alt = self.verpasst(self.user_a, 29, BASIS - timedelta(minutes=30))
        self.lauf([weitergeleitet('L29', BASIS, nummer(29))])
        self.assertEqual(self.von_gruppe('L29', self.user_a).wb_voip_geraet, 'Weiterleitung')
        self.assertEqual(alt.erledigt_text, 'Answered on Weiterleitung')

    def test_weiterleitung_in_sprache_der_firma_des_anrufs(self):
        # B arbeitet in einer zweiten Firma (Englisch), die Hauptfirma ist deutsch: jeder Anruf der Gruppe
        # bekommt den Gerätenamen in der Sprache seiner Firma, nicht der des Serverlaufs
        firma_en = self.env['res.company'].create({'name': 'Second company EN'})
        firma_en.partner_id.lang = 'en_US'
        self.user_b.write({'company_ids': [(4, firma_en.id)], 'company_id': firma_en.id})
        self.lauf([weitergeleitet('L28', BASIS, nummer(28), ziele=('10', '20'))])
        anruf_a = self.von_gruppe('L28', self.user_a)
        anruf_b = self.von_gruppe('L28', self.user_b)
        self.assertEqual(anruf_b.company_id, firma_en)
        self.assertEqual(anruf_a.wb_voip_geraet, 'Weiterleitung')
        self.assertEqual(anruf_b.wb_voip_geraet, 'Call forwarding')


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestAnrufMengeAbgleich(FakeAdapterCase):
    """Calls created by the PBX reconciliation do not count towards the rate limit."""

    def test_importierte_zaehlen_nicht(self):
        Anruf = self.env['wb.voip.anruf']
        self._lizenz_gueltig()
        with freeze_time('2026-11-25 09:00:00'):
            for i in range(25):
                Anruf.sudo().create({
                    'user_id': self.user_a.id, 'richtung': 'eingehend', 'nummer': '100',
                    'sip_call_id': f'imp-{i}', 'zustand': 'neu', 'beginn': fields.Datetime.now(),
                    'wb_voip_herkunft': 'anlage', 'wb_voip_abgleich_gruppe': f'lid-{i}',
                    'company_id': self.env.company.id})
            for i in range(10):
                Anruf.with_user(self.user_a).wb_voip_beginnen(
                    'eingehend', '+49 30 23125 100', f'gem-{i}', False, False)



@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestWeiterleitungOhneGeraet(AbgleichCase):
    """Contract: ``weiterleitung`` decides, the answer may name no device."""

    def test_weiterleitung_ohne_annahme_eintrag(self):
        daten = dict(gruppe('W1', BASIS, ['10', ZIEL], [TRUNK], nummer(5)), weiterleitung=True)
        self.lauf([daten])
        anruf = self.von_gruppe('W1', self.user_a)
        self.assertEqual((anruf.zustand, anruf.wb_voip_geraet, anruf.dauer_sek), ('anderswo', 'Call forwarding', 0))

    def test_weiterleitung_mit_leerem_geraet(self):
        daten = gruppe('W2', BASIS, ['10', ZIEL], [TRUNK], nummer(6), angenommen='x', billsec=20, weiterleitung=True)
        daten['annahmen'][0]['geraet'] = ''
        self.lauf([daten])
        anruf = self.von_gruppe('W2', self.user_a)
        self.assertEqual((anruf.zustand, anruf.wb_voip_geraet, anruf.dauer_sek), ('anderswo', 'Call forwarding', 20))
