from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from odoo.exceptions import AccessError, UserError
from odoo.tests import freeze_time, tagged
from odoo.tools import mute_logger

from odoo.addons.wb_voip_anlagen.tools.adapter import WEITERLEITUNG
from odoo.addons.wb_voip_ansitel.models import ansitel_api

from .common import TOKEN, URL, AnsitelCase, antwort

JETZT = datetime(2026, 11, 25, 10, 0, 0)  # UTC
BASIS = JETZT - timedelta(minutes=20)
BERLIN = ZoneInfo('Europe/Berlin')
UTC = ZoneInfo('UTC')
# Erfundene Geräte und Amtsleitung (keine echte Anlage)
TRUNK = 'amt-test'


def lokal(zeit, zone=BERLIN):
    """UTC (naive) -> local time text as the PBX writes it."""
    return zeit.replace(tzinfo=UTC).astimezone(zone).strftime('%Y-%m-%d %H:%M:%S')


# Rufnummern nur aus dem Bereich, den die Bundesnetzagentur für fiktive Nutzung (Film, Funk,
# Fernsehen, Beispiele) bereitstellt: Berlin 030 23125 000 bis 030 23125 999.
def nummer(i):
    """Fictitious national number of customer ``i`` (030 23125 000-999, Bundesnetzagentur)."""
    return '03023125%03d' % (i % 1000)


def e164(i):
    return '+493023125%03d' % (i % 1000)


# Weiterleitungsziel, ebenfalls aus dem fiktiven Bereich
ZIEL = '03023125999'


def cdr(lid, zeit, dst, kanal, disp, src, billsec=0, direction='incoming', duration=None,
        lastapp='Dial'):
    """One fake CDR leg (``zeit`` in UTC)."""
    return {
        'calldate': lokal(zeit), 'src': src, 'dst': dst, 'dstchannel': kanal,
        'disposition': disp, 'linkedid': lid, 'billsec': str(billsec),
        'duration': str(billsec + 12 if duration is None else duration),
        'direction': direction, 'sequence': '1', 'lastapp': lastapp,
    }


class FakeCdr:
    """Fake PBX: ``getcdr`` returns the stored legs whose ``calldate`` lies in the window."""

    def __init__(self):
        self.zeilen = []
        self.aufrufe = []
        self.fehler_code = None
        self.peers = []

    def __call__(self, _sitzung, url, json=None, **_kwargs):
        self.aufrufe.append(dict(json, url=url))
        aktion = json['action']
        if aktion == 'getpeer':
            return antwort({'status': 200, 'data': self.peers})
        if aktion == 'getcdr':
            if self.fehler_code:
                return antwort({'status': self.fehler_code}, self.fehler_code)
            treffer = [z for z in self.zeilen
                       if json['datetimefrom'] <= z['calldate'] <= json['datetimeto']]
            return antwort({'status': 200, 'data': treffer})
        return antwort({'status': 200, 'data': None})

    def getcdr(self):
        return [a for a in self.aufrufe if a['action'] == 'getcdr']


@tagged('wb_voip_ansitel', 'post_install', '-at_install')
class TestCdrLesen(AnsitelCase):
    """Reading the call detail records: paging, time zone, errors, channel names."""

    def _zeile(self, i, calldate='2026-11-21 11:14:35'):
        return {'calldate': calldate, 'src': nummer(i), 'dst': '10',
                'dstchannel': 'PJSIP/Tel51-%06x' % i, 'disposition': 'ANSWERED',
                'linkedid': 'L%d' % i}

    def test_blaettern_und_ortszeit(self):
        def seiten(_s, _url, json=None, **_kw):
            if json['linepos'] == '0':
                return antwort({'status': 200, 'resultcount': 1001,
                                'data': [self._zeile(i) for i in range(1000)]})
            return antwort({'status': 200, 'resultcount': 1001, 'data': [self._zeile(1000)]})

        post = self._post(side_effect=seiten)
        zeilen = self.api._cdr_lesen(
            self.anlage, datetime(2026, 11, 21, 10, 0, 0), datetime(2026, 11, 21, 11, 0, 0))
        self.assertEqual(len(zeilen), 1001)
        aufrufe = [c.kwargs['json'] for c in post.call_args_list]
        self.assertEqual([a['linepos'] for a in aufrufe], ['0', '1000'])
        self.assertEqual({a['action'] for a in aufrufe}, {'getcdr'})
        # Fenster in Ortszeit (Winter: UTC+1)
        self.assertEqual((aufrufe[0]['datetimefrom'], aufrufe[0]['datetimeto']),
                         ('2026-11-21 11:00:00', '2026-11-21 12:00:00'))
        self.assertEqual(zeilen[0]['zeit_utc'], datetime(2026, 11, 21, 10, 14, 35))
        self.assertEqual(zeilen[0]['linkedid'], 'L0')

    def test_sommerzeit(self):
        self._post(antwort({'status': 200, 'resultcount': 1,
                            'data': [self._zeile(1, '2026-07-01 12:00:00')]}))
        zeilen = self.api._cdr_lesen(self.anlage, datetime(2026, 7, 1, 9), datetime(2026, 7, 1, 11))
        self.assertEqual(zeilen[0]['zeit_utc'], datetime(2026, 7, 1, 10, 0, 0))

    def test_rueckstellstunde(self):
        # 25.10.2026, 02:30 Ortszeit gibt es zweimal (Sommerzeit endet um 03:00)
        self._post(antwort({'status': 200, 'data': [self._zeile(1, '2026-10-25 02:30:10'),
                                                    self._zeile(2, '2026-10-25 04:00:00')]}))
        zeilen = self.api._cdr_lesen(self.anlage, datetime(2026, 10, 25, 0), datetime(2026, 10, 25, 3))
        self.assertEqual(zeilen[0]['zeit_utc'], datetime(2026, 10, 25, 0, 30, 10))
        self.assertEqual(zeilen[0]['zeit_utc_alt'], datetime(2026, 10, 25, 1, 30, 10))
        self.assertIsNone(zeilen[1]['zeit_utc_alt'])

    def test_zeitzone_einstellbar(self):
        self.anlage.ansitel_tz = 'UTC'
        post = self._post(antwort({'status': 200, 'data': [self._zeile(1, '2026-11-21 11:14:35')]}))
        zeilen = self.api._cdr_lesen(self.anlage, datetime(2026, 11, 21, 10), datetime(2026, 11, 21, 12))
        self.assertEqual(post.call_args.kwargs['json']['datetimefrom'], '2026-11-21 10:00:00')
        self.assertEqual(zeilen[0]['zeit_utc'], datetime(2026, 11, 21, 11, 14, 35))

    def test_antwortformen(self):
        von, bis = datetime(2026, 11, 21, 9), datetime(2026, 11, 21, 11)
        self._post(antwort({'status': 200, 'data': {'cdr': [self._zeile(2)], 'resultcount': 1}}))
        self.assertEqual(len(self.api._cdr_lesen(self.anlage, von, bis)), 1)
        self._post(antwort({'status': 200, 'data': [self._zeile(3), self._zeile(4)]}))
        self.assertEqual(len(self.api._cdr_lesen(self.anlage, von, bis)), 2)
        self._post(antwort({'status': 200, 'resultcount': 0, 'data': []}))
        self.assertEqual(self.api._cdr_lesen(self.anlage, von, bis), [])
        self._post(antwort({'status': 200, 'data': None}))
        self.assertEqual(self.api._cdr_lesen(self.anlage, von, bis), [])

    def test_ohne_resultcount_weiterblaettern(self):
        def seiten(_s, _url, json=None, **_kw):
            if json['linepos'] == '0':
                return antwort({'status': 200, 'data': [self._zeile(i) for i in range(1000)]})
            return antwort({'status': 200, 'data': [self._zeile(1000)]})

        self._post(side_effect=seiten)
        self.assertEqual(len(self.api._cdr_lesen(
            self.anlage, datetime(2026, 11, 21, 9), datetime(2026, 11, 21, 11))), 1001)

    @mute_logger('odoo.addons.wb_voip_ansitel.models.ansitel_api')
    def test_seitenobergrenze(self):
        post = self._post(side_effect=lambda *_a, **_kw: antwort(
            {'status': 200, 'data': [self._zeile(i) for i in range(1000)]}))
        with self.assertRaises(ansitel_api.AnsitelFehler):
            self.api._cdr_lesen(self.anlage, datetime(2026, 11, 21, 9), datetime(2026, 11, 21, 11))
        self.assertEqual(post.call_count, ansitel_api.CDR_MAX_SEITEN)

    @mute_logger('odoo.addons.wb_voip_ansitel.models.ansitel_api')
    def test_fehler(self):
        von, bis = datetime(2026, 11, 21, 9), datetime(2026, 11, 21, 11)
        self._post(antwort({'status': 400}, 400))
        with self.assertRaises(ansitel_api.AnsitelFehler) as fang:
            self.api._cdr_lesen(self.anlage, von, bis)
        self.assertNotIn(TOKEN, str(fang.exception))
        for kaputt in ([{'calldate': 'kaputt'}], [{'src': '1'}], ['keine Zeile'], 'text'):
            self._post(antwort({'status': 200, 'data': kaputt}))
            with self.assertRaises(ansitel_api.AnsitelFehler) as fang:
                self.api._cdr_lesen(self.anlage, von, bis)
            self.assertEqual(str(fang.exception), 'Ansitel sent an unintelligible response.')
            self.assertIsNone(fang.exception.__cause__)

    def test_kanal_geraet(self):
        for kanal, soll in [('PJSIP/Tel51-000000a1', 'Tel51'), ('SIP/Tel52-0001', 'Tel52'),
                            ('Local/03023125999@default-000a;1', ansitel_api.WEITERLEITUNG),
                            ('PJSIP/amt-test-0000', 'amt-test'), ('PJSIP/ohnenummer', 'ohnenummer'),
                            ('IAX2/Tel53-0001', None), ('DAHDI/1-1', None), ('PJSIP', None),
                            ('', None), (None, None), ('  ', None)]:
            self.assertEqual(self.api._kanal_geraet(kanal), soll, kanal)


class AbgleichCase(AnsitelCase):
    """Users A and B on the Ansitel PBX with softphone accounts, desk phones and a fake CDR.

    End-to-end: CDR rows over REST, interpreted by ``_anrufgruppen`` and reconciled by ``wb_voip_anlagen``
    (whose own tests cover every rule against the test adapter).
    """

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
        self.fake = FakeCdr()
        self._post(side_effect=self.fake)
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

    def lauf(self, zeilen=None):
        if zeilen is not None:
            self.fake.zeilen[:] = zeilen
        self.fake.aufrufe.clear()
        self.anlage.sudo()._wb_voip_abgleich()
        self.env.flush_all()
        self.env.invalidate_all()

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


@tagged('wb_voip_ansitel', 'post_install', '-at_install')
class TestAbgleichFenster(AbgleichCase):
    """Window: first run, lower bound, overlap, quiescence, state written by SQL."""

    def test_erster_lauf_und_untergrenze(self):
        anlage = self.anlage.sudo()
        self.assertFalse(anlage.abgleich_stand)
        schreibdatum = anlage.write_date
        self.lauf([cdr('L1', BASIS, '10', 'PJSIP/TelA-000001', 'NO ANSWER', nummer(1))])
        aufruf = self.fake.getcdr()[0]
        self.assertEqual((aufruf['datetimefrom'], aufruf['datetimeto']),
                         (lokal(JETZT - timedelta(minutes=30)), lokal(JETZT - timedelta(seconds=60))))
        self.assertEqual(anlage.abgleich_stand, JETZT - timedelta(seconds=60))
        self.assertEqual(anlage.abgleich_ab, JETZT - timedelta(minutes=30))
        # Per SQL: Schreibdatum (Schlüssel des Peer-Caches) bleibt
        self.assertEqual(anlage.write_date, schreibdatum)
        # Zweiter Lauf 5 min später: Stand − 4 h, aber nie vor die Untergrenze
        self.zeit_setzen(JETZT + timedelta(minutes=5))
        self.lauf()
        aufruf = self.fake.getcdr()[0]
        self.assertEqual((aufruf['datetimefrom'], aufruf['datetimeto']),
                         (lokal(JETZT - timedelta(minutes=30)),
                          lokal(JETZT + timedelta(minutes=5) - timedelta(seconds=60))))
        # Später: Überlappung 4 h vor dem Stand, sobald das hinter der Untergrenze liegt
        self.zeit_setzen(JETZT + timedelta(hours=5))
        self.lauf()
        stand = JETZT + timedelta(hours=5) - timedelta(seconds=60)
        self.assertEqual(anlage.abgleich_stand, stand)
        self.zeit_setzen(JETZT + timedelta(hours=5, minutes=5))
        self.lauf()
        aufruf = self.fake.getcdr()[0]
        self.assertEqual(aufruf['datetimefrom'], lokal(stand - timedelta(hours=4)))
        self.assertEqual(anlage.abgleich_ab, JETZT - timedelta(minutes=30))

    def test_zu_viele_anrufe_fenster_halbiert(self):
        def post(_s, _url, json=None, **_kw):
            von = datetime.strptime(json['datetimefrom'], '%Y-%m-%d %H:%M:%S')
            bis = datetime.strptime(json['datetimeto'], '%Y-%m-%d %H:%M:%S')
            self.fake.aufrufe.append(dict(json))
            if bis - von > timedelta(minutes=15):
                return antwort({'status': 200, 'data': VOLL})  # immer volle Seiten
            return antwort({'status': 200, 'data': []})

        VOLL = [cdr('V', BASIS, '10', 'PJSIP/TelA-1', 'NO ANSWER', nummer(1))] * 1000
        self._post(side_effect=post)
        self.lauf()
        # 29 min -> 14,5 min: gelesen, Stand = Ende des kleineren Fensters
        von = JETZT - timedelta(minutes=30)
        bis = von + (JETZT - timedelta(seconds=60) - von) / 2
        self.assertEqual(self.anlage.sudo().abgleich_stand, bis)
        self.assertEqual(self.fake.aufrufe[-1]['datetimeto'], lokal(bis))

    def _stand_setzen(self, stand, ab):
        self.env.cr.execute(
            "UPDATE wb_voip_anlage SET abgleich_stand = %s, abgleich_ab = %s WHERE id = %s",
            [stand, ab, self.anlage.id])
        self.anlage.invalidate_recordset()

    def test_rueckstellstunde_findet_softphone_anruf(self):
        # Zweites Vorkommen von 02:30 Ortszeit = 01:30 UTC (Winterzeit)
        jetzt = datetime(2026, 10, 25, 1, 50, 0)
        self.zeit_setzen(jetzt)
        beginn = datetime(2026, 10, 25, 1, 30, 10)
        anruf = self.softphone(self.user_a, 26, beginn)
        self.lauf([dict(cdr('D1', beginn, '10', 'PJSIP/TelA-000030', 'NO ANSWER', nummer(26)),
                        calldate='2026-10-25 02:30:10')])
        self.assertEqual(self.von_gruppe('D1', self.user_a), anruf)
        self.assertEqual(anruf.zustand, 'verpasst')
        self.assertEqual(self.Anruf.sudo().search_count([('nummer_e164', '=', e164(26))]), 1)


@tagged('wb_voip_ansitel', 'post_install', '-at_install')
class TestAbgleichRobust(AbgleichCase):
    """One failing PBX does not stop the others; logs without secrets; no licence needed."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.anlage2 = cls.env['wb.voip.anlage'].create({
            'name': 'Zweite Anlage', 'modus': 'test', 'ws_url': 'wss://anlage2.test/ws',
            'sip_domain': 'anlage2.test', 'adapter_typ': 'ansitel', 'adapter_aktiv': True,
            'ansitel_api_url': 'https://pbx2.example.invalid/awi/api/rest', 'ansitel_token': TOKEN})
        cls.user_b.wb_voip_anlage_id = cls.anlage2

    def test_fehler_einer_anlage(self):
        zeilen = [cdr('L1', BASIS, '20', 'PJSIP/TelB-000001', 'NO ANSWER', nummer(1))]
        self.fake.zeilen[:] = zeilen

        def post(sitzung, url, json=None, **kw):
            if url == URL and json['action'] == 'getcdr':
                return antwort({'status': 500}, 500)
            return self.fake(sitzung, url, json=json, **kw)

        self._post(side_effect=post)
        with self.assertLogs('odoo.addons', level='DEBUG') as logs:
            self.env['wb.voip.anlage']._wb_voip_abgleich_alle()
        self.env.invalidate_all()
        # Anlage 1: Stand bleibt leer, Anlage 2 abgeglichen
        self.assertFalse(self.anlage.sudo().abgleich_stand)
        self.assertTrue(self.anlage2.sudo().abgleich_stand)
        self.assertEqual(self.von_gruppe('L1', self.user_b).zustand, 'verpasst')
        text = '\n'.join(logs.output)
        for geheim in (TOKEN, URL, 'pbx2.example.invalid', nummer(1), e164(1)):
            self.assertNotIn(geheim, text)

    def test_inaktive_anlage_wird_nicht_gelesen(self):
        self.anlage2.sudo().adapter_aktiv = False
        self.env['wb.voip.anlage']._wb_voip_abgleich_alle()
        self.assertEqual({a['url'] for a in self.fake.getcdr()}, {URL})


@tagged('wb_voip_ansitel', 'post_install', '-at_install')
class TestAbgleichRegeln(AbgleichCase):
    """Answer detection and the transitions of the Phase-4 missed-call logic."""

    def test_odoo_zu_niemand_nimmt_an(self):
        self.lauf([cdr('L1', BASIS, '10', 'PJSIP/TelA-000001', 'NO ANSWER', nummer(1))])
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

    def test_eigenes_anderes_geraet(self):
        anruf = self.verpasst(self.user_a, 4, BASIS)
        aktivitaet, protokoll = anruf.rueckruf_aktivitaet_id, anruf.protokoll_id
        self.assertTrue(aktivitaet and protokoll)
        self.lauf([cdr('L4', BASIS + timedelta(seconds=1), '10', 'PJSIP/TelA-000004', 'NO ANSWER', nummer(4)),
                   cdr('L4', BASIS + timedelta(seconds=1), '10', 'PJSIP/TischA-000005', 'ANSWERED',
                       nummer(4), billsec=240)])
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

    def anderswo_vom_browser(self, user, kunde, zeit):
        """A call the browser ended with ``anderswo`` (CANCEL with Reason cause=200), unlinked."""
        anruf = self.softphone(user, kunde, zeit)
        self.assertEqual(anruf.wb_voip_beendet(False, 'anderswo')['zustand'], 'anderswo')
        self.assertFalse(anruf.angenommen_anruf_id or anruf.wb_voip_geraet or anruf.protokoll_id)
        return anruf

    def test_weiterleitung(self):
        self.lauf([cdr('L12', BASIS, '10', 'Local/03023125999@default-0001;1', 'NO ANSWER', nummer(12)),
                   cdr('L12', BASIS, ZIEL, f'PJSIP/{TRUNK}-000001', 'ANSWERED', nummer(12),
                       billsec=30, direction='outgoing')])
        anruf = self.von_gruppe('L12', self.user_a)
        self.assertEqual((len(anruf), anruf.zustand, anruf.wb_voip_geraet, anruf.dauer_sek),
                         (1, 'anderswo', 'Call forwarding', 30))
        self.assertFalse(anruf.rueckruf_aktivitaet_id)
        self.assertFalse(anruf.protokoll_id)
        self.assertEqual(anruf.ende, BASIS + timedelta(seconds=42))

    def test_anrufbeantworter_und_warteschlange_nicht_angenommen(self):
        alt = self.verpasst(self.user_b, 16, BASIS - timedelta(minutes=30))
        self.lauf([
            cdr('L16', BASIS, '10', 'PJSIP/TelA-000011', 'NO ANSWER', nummer(16)),
            cdr('L16', BASIS + timedelta(seconds=20), '10', 'Local/vm-10@default-0005;1', 'ANSWERED',
                nummer(16), billsec=25, lastapp='VoiceMail'),
            # Antwortzweig der Warteschlange selbst: ANSWERED, aber ohne Zielkanal
            cdr('L17', BASIS, '10', '', 'ANSWERED', nummer(17), billsec=25, lastapp='Queue'),
        ])
        anruf = self.von_gruppe('L16', self.user_a)
        self.assertEqual((anruf.zustand, anruf.wb_voip_geraet), ('verpasst', False))
        self.assertTrue(anruf.rueckruf_aktivitaet_id.active)
        self.assertFalse(alt.erledigt)
        self.assertEqual(self.von_gruppe('L17', self.user_a).zustand, 'verpasst')

    def test_warteschlange_von_mitglied_angenommen(self):
        # Warteschlange: A und B klingeln, B nimmt am Tischtelefon an
        self.lauf([
            cdr('L30', BASIS, '10', '', 'ANSWERED', nummer(30), billsec=50, lastapp='Queue'),
            cdr('L30', BASIS, '10', 'PJSIP/TelA-000030', 'NO ANSWER', nummer(30), lastapp='Queue'),
            cdr('L30', BASIS, '20', 'PJSIP/TischB-000031', 'ANSWERED', nummer(30), billsec=45,
                lastapp='Queue'),
        ])
        anruf = self.von_gruppe('L30', self.user_a)
        self.assertEqual((anruf.zustand, anruf.wb_voip_geraet, anruf.dauer_sek),
                         ('anderswo', 'Tisch B', 45))
        self.assertFalse(anruf.rueckruf_aktivitaet_id)
        self.assertFalse(self.aktivitaeten(30))
        self.assertFalse(self.Anruf.sudo().search(
            [('nummer_e164', '=', e164(30)), ('zustand', '=', 'verpasst')]))

    def test_unterdrueckte_nummer(self):
        mit_nummer = self.softphone(self.user_a, 20, BASIS)
        self.lauf([cdr('L20', BASIS, '10', 'PJSIP/TelA-000014', 'NO ANSWER', 'anonymous')])
        anruf = self.von_gruppe('L20', self.user_a)
        self.assertNotEqual(anruf, mit_nummer)
        self.assertEqual((anruf.zustand, anruf.nummer, anruf.nummer_e164), ('verpasst', False, False))
        self.assertFalse(anruf.rueckruf_aktivitaet_id)
        self.assertEqual(mit_nummer.zustand, 'klingelt')

    def test_zweimal_dasselbe_fenster(self):
        """Review Focus 4: a second run over the same window changes nothing."""
        self.verpasst(self.user_a, 22, BASIS)
        self.verpasst(self.user_a, 23, BASIS + timedelta(minutes=1))
        self.verpasst(self.user_b, 25, BASIS - timedelta(minutes=10))
        zeilen = [
            cdr('L22', BASIS, '10', 'PJSIP/TelA-000016', 'NO ANSWER', nummer(22)),
            cdr('L23', BASIS + timedelta(minutes=1), '10', 'PJSIP/TischA-000017', 'ANSWERED', nummer(23), billsec=40),
            cdr('L24', BASIS + timedelta(minutes=2), '10', 'PJSIP/TelA-000018', 'NO ANSWER', nummer(24)),
            cdr('L25', BASIS + timedelta(minutes=3), '10', 'PJSIP/TelA-000019', 'NO ANSWER', nummer(25)),
            cdr('L25', BASIS + timedelta(minutes=3), '20', 'PJSIP/TischB-00001a', 'ANSWERED', nummer(25), billsec=70),
            cdr('L26', BASIS + timedelta(minutes=4), '10', 'Local/03023125999@default-0006;1', 'NO ANSWER', nummer(26)),
            cdr('L26', BASIS + timedelta(minutes=4), ZIEL, f'PJSIP/{TRUNK}-000007', 'ANSWERED', nummer(26),
                billsec=10, direction='outgoing'),
        ]
        self.lauf(zeilen)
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


@tagged('wb_voip_ansitel', 'post_install', '-at_install')
class TestBemerkung(AbgleichCase):
    """„Bemerkung“ on a call answered on another own device."""

    def _anderswo(self, kunde=1, billsec=240):
        self.lauf([cdr(f'B{kunde}', BASIS, '10', 'PJSIP/TischA-000001', 'ANSWERED', nummer(kunde),
                       billsec=billsec)])
        return self.von_gruppe(f'B{kunde}', self.user_a).with_user(self.user_a)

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


@tagged('wb_voip_ansitel', 'post_install', '-at_install')
class TestGeraete(AbgleichCase):
    """Device table: load from the PBX (getpeer), rights."""

    def test_laden(self):
        self.env['wb.voip.geraet'].search([]).unlink()
        self.fake.peers = [
            {'pk_peerId': '1', 'peerName': 'TelA', 'peerInternalCallerId': '11', 'peerDisplayName': 'Softphone A'},
            {'pk_peerId': '2', 'peerName': 'Tisch20', 'peerInternalCallerId': '20'},
            {'pk_peerId': '3', 'peerName': 'Lager', 'peerInternalCallerId': '99'},
            {'pk_peerId': '4', 'peerName': '  '},
            'kaputt',
        ]
        ergebnis = self.anlage.action_wb_voip_ansitel_geraete_laden()
        self.assertEqual(ergebnis['params']['type'], 'success')
        geraete = self.env['wb.voip.geraet'].search([('anlage_id', '=', self.anlage.id)])
        nach_peer = {g.peer_name: g for g in geraete}
        self.assertEqual(sorted(nach_peer), ['Lager', 'TelA', 'Tisch20'])
        self.assertEqual(nach_peer['TelA'].name, 'Softphone A')
        self.assertEqual(nach_peer['TelA'].user_id, self.user_a)  # über den SIP-Benutzer
        self.assertEqual(nach_peer['Tisch20'].user_id, self.user_b)  # über die Nebenstelle
        self.assertEqual(nach_peer['Tisch20'].nebenstelle, '20')
        self.assertFalse(nach_peer['Lager'].user_id)
        self.anlage.action_wb_voip_ansitel_geraete_laden()
        self.assertEqual(self.env['wb.voip.geraet'].search_count([('anlage_id', '=', self.anlage.id)]), 3)
        for aufruf in self.fake.aufrufe:
            self.assertFalse(any(TOKEN in str(v) for k, v in aufruf.items() if k != 'token'))

    @mute_logger('odoo.addons.wb_voip_ansitel.models.ansitel_api')
    def test_laden_fehler(self):
        self._post(antwort({'status': 500}, 500))
        with self.assertRaises(UserError) as fang:
            self.anlage.action_wb_voip_ansitel_geraete_laden()
        self.assertEqual(str(fang.exception), 'Ansitel is unreachable.')
        self._post(antwort({'status': 200, 'data': 'text'}))
        with self.assertRaises(UserError):
            self.anlage.action_wb_voip_ansitel_geraete_laden()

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
        with self.assertRaises(AccessError):
            self.anlage.with_user(self.user_manager).action_wb_voip_ansitel_geraete_laden()
        self.assertFalse(self.fake.aufrufe)


@tagged('wb_voip_ansitel', 'post_install', '-at_install')
class TestAnrufgruppen(AbgleichCase):
    """``_anrufgruppen``: CDR legs of one ``linkedid`` -> call group of the adapter contract."""

    def gruppen(self, zeilen, von=JETZT - timedelta(hours=1), bis=JETZT):
        self.fake.zeilen[:] = zeilen
        return {g['gruppe']: g for g in self.api._anrufgruppen(self.anlage, von, bis)}

    def test_vertragsform(self):
        g = self.gruppen([cdr('L1', BASIS, '10', 'PJSIP/TelA-000001', 'NO ANSWER', nummer(1))])['L1']
        self.assertEqual(g, {
            'gruppe': 'L1', 'beginn': BASIS, 'beginn_alt': None, 'ende': BASIS + timedelta(seconds=12),
            'richtung': 'eingehend', 'von': nummer(1), 'an': '10', 'ziele': ['10'], 'geraete': ['TelA'],
            'annahmen': [], 'weiterleitung': False})

    def test_dial_eigenes_softphone(self):
        g = self.gruppen([cdr('L6', BASIS, '10', 'PJSIP/TelA-000007', 'ANSWERED', nummer(6), billsec=60)])['L6']
        self.assertEqual(g['annahmen'], [{'geraet': 'TelA', 'dauer_s': 60, 'zeit': BASIS + timedelta(seconds=12)}])
        self.assertEqual(g['ende'], BASIS + timedelta(seconds=72))

    def test_dial_anderes_geraet(self):
        g = self.gruppen([cdr('L4', BASIS, '10', 'PJSIP/TelA-000004', 'NO ANSWER', nummer(4)),
                          cdr('L4', BASIS, '10', 'SIP/TischA-000005', 'ANSWERED', nummer(4), billsec=240,
                              duration=250)])['L4']
        self.assertEqual(g['annahmen'], [{'geraet': 'TischA', 'dauer_s': 240, 'zeit': BASIS + timedelta(seconds=10)}])
        self.assertEqual((g['geraete'], g['ende']), (['TelA', 'TischA'], BASIS + timedelta(seconds=250)))

    def test_warteschlange_mitglied_angenommen(self):
        g = self.gruppen([
            cdr('L30', BASIS, '10', '', 'ANSWERED', nummer(30), billsec=50, lastapp='Queue'),
            cdr('L30', BASIS, '10', 'PJSIP/TelA-000030', 'NO ANSWER', nummer(30), lastapp='Queue'),
            cdr('L30', BASIS, '20', 'PJSIP/TischB-000031', 'ANSWERED', nummer(30), billsec=45, lastapp='Queue'),
        ])['L30']
        self.assertEqual(g['annahmen'], [{'geraet': 'TischB', 'dauer_s': 45, 'zeit': BASIS + timedelta(seconds=12)}])
        self.assertEqual((g['ziele'], g['geraete'], g['ende']),
                         (['10', '20'], ['TelA', 'TischB'], BASIS + timedelta(seconds=62)))

    def test_warteschlange_niemand_dann_mailbox(self):
        g = self.gruppen([
            cdr('L31', BASIS, '10', '', 'ANSWERED', nummer(31), billsec=30, lastapp='Queue'),
            cdr('L31', BASIS, '10', 'PJSIP/TelA-000032', 'NO ANSWER', nummer(31), lastapp='Queue'),
            cdr('L31', BASIS + timedelta(seconds=30), '10', 'Local/vm-10@default-0031;1', 'ANSWERED',
                nummer(31), billsec=20, lastapp='VoiceMail'),
        ])['L31']
        self.assertEqual((g['annahmen'], g['weiterleitung']), ([], False))
        self.assertEqual(g['ende'], BASIS + timedelta(seconds=62))

    def test_mailbox_ist_keine_annahme(self):
        g = self.gruppen([
            cdr('L16', BASIS, '10', 'PJSIP/TelA-000011', 'NO ANSWER', nummer(16)),
            cdr('L16', BASIS + timedelta(seconds=20), '10', 'Local/vm-10@default-0005;1', 'ANSWERED',
                nummer(16), billsec=25, lastapp='VoiceMail'),
        ])['L16']
        self.assertEqual((g['annahmen'], g['geraete']), ([], ['TelA']))
        self.assertEqual(g['ende'], BASIS + timedelta(seconds=57))

    def test_amtsleitung_ist_kein_geraet(self):
        g = self.gruppen([cdr('L18', BASIS, '10', f'PJSIP/{TRUNK}-000005', 'ANSWERED', nummer(18), billsec=0),
                          cdr('L18', BASIS, ZIEL, f'PJSIP/{TRUNK}-000006', 'NO ANSWER', nummer(18),
                              direction='outgoing')])['L18']
        self.assertEqual((g['annahmen'], g['weiterleitung'], g['geraete']), ([], False, [TRUNK]))

    def test_bekanntes_geraet_ist_keine_amtsleitung(self):
        # Ausgehender Zweig auf einem Gerät der Tabelle: kein Amt, ein Dial darauf ist eine Annahme
        g = self.gruppen([cdr('L19', BASIS, '10', 'PJSIP/TischA-000001', 'ANSWERED', nummer(19), billsec=30),
                          cdr('L19', BASIS, '11', 'PJSIP/TischA-000002', 'NO ANSWER', nummer(19),
                              direction='outgoing')])['L19']
        self.assertEqual(g['annahmen'][0]['geraet'], 'TischA')

    def test_weiterleitung_ueber_local(self):
        g = self.gruppen([cdr('L12', BASIS, '10', 'Local/03023125999@default-0001;1', 'NO ANSWER', nummer(12)),
                          cdr('L12', BASIS, ZIEL, f'PJSIP/{TRUNK}-000001', 'ANSWERED', nummer(12),
                              billsec=30, direction='outgoing')])['L12']
        self.assertTrue(g['weiterleitung'])
        self.assertEqual(g['annahmen'], [{'geraet': WEITERLEITUNG, 'dauer_s': 30,
                                          'zeit': BASIS + timedelta(seconds=12)}])
        self.assertEqual((g['ziele'], g['geraete'], g['ende']),
                         ([ZIEL, '10'], [TRUNK], BASIS + timedelta(seconds=42)))

    def test_weiterleitung_eingehend_auf_amt(self):
        g = self.gruppen([cdr('L13', BASIS, '10', f'PJSIP/{TRUNK}-000002', 'NO ANSWER', nummer(13)),
                          cdr('L13', BASIS, ZIEL, f'PJSIP/{TRUNK}-000003', 'ANSWERED', nummer(13),
                              billsec=15, direction='outgoing')])['L13']
        self.assertTrue(g['weiterleitung'])
        self.assertEqual(g['annahmen'][0]['dauer_s'], 15)

    def test_weiterleitung_ohne_gespraech(self):
        g = self.gruppen([cdr('L14', BASIS, '10', 'Local/03023125999@default-0003;1', 'NO ANSWER', nummer(14)),
                          cdr('L14', BASIS, ZIEL, f'PJSIP/{TRUNK}-000004', 'ANSWERED', nummer(14),
                              billsec=0, direction='outgoing')])['L14']
        self.assertEqual((g['annahmen'], g['weiterleitung']), ([], False))

    def test_local_ohne_amt(self):
        g = self.gruppen([cdr('L15', BASIS, '10', 'Local/gruppe@default-0004;1', 'ANSWERED', nummer(15),
                              billsec=20)])['L15']
        self.assertEqual((g['annahmen'], g['weiterleitung'], g['geraete']), ([], False, []))

    def test_nur_ausgehend(self):
        g = self.gruppen([cdr('L3', BASIS, nummer(3), f'PJSIP/{TRUNK}-01', 'ANSWERED', '10',
                              billsec=20, direction='outgoing')])['L3']
        self.assertEqual(g['richtung'], 'ausgehend')

    def test_rueckstellstunde(self):
        # 02:30:10 Ortszeit am 25.10.2026: 00:30:10 UTC (erstes Vorkommen) oder 01:30:10 UTC
        zeile = dict(cdr('D1', BASIS, '10', 'PJSIP/TelA-000030', 'NO ANSWER', nummer(26)),
                     calldate='2026-10-25 02:30:10')
        g = self.gruppen([zeile], datetime(2026, 10, 25, 0), datetime(2026, 10, 25, 2))['D1']
        self.assertEqual((g['beginn'], g['beginn_alt']),
                         (datetime(2026, 10, 25, 0, 30, 10), datetime(2026, 10, 25, 1, 30, 10)))

    def test_unterdrueckte_nummer(self):
        for src in ('anonymous', 'Unknown', 'RESTRICTED', ''):
            with self.subTest(src=src):
                g = self.gruppen([cdr('L20', BASIS, '10', 'PJSIP/TelA-000014', 'NO ANSWER', src)])['L20']
                self.assertEqual(g['von'], '')

    def test_reihenfolge_der_zweige(self):
        # Beginn = frühester Zweig (dann ``sequence``); Anrufer = erster eingehender Zweig
        spaet = dict(cdr('L40', BASIS + timedelta(seconds=5), '10', 'PJSIP/TelA-1', 'NO ANSWER', nummer(2)),
                     sequence='1')
        frueh_aus = dict(cdr('L40', BASIS, ZIEL, f'PJSIP/{TRUNK}-2', 'NO ANSWER', '10', direction='outgoing'),
                         sequence='2')
        frueh_ein = dict(cdr('L40', BASIS, '10', 'PJSIP/TelA-3', 'NO ANSWER', nummer(1)), sequence='3')
        g = self.gruppen([spaet, frueh_aus, frueh_ein])['L40']
        self.assertEqual((g['beginn'], g['von']), (BASIS, nummer(1)))

    def test_gruppenkennung(self):
        lang = 'L' * 200
        gruppen = self.gruppen([cdr(lang, BASIS, '10', 'PJSIP/TelA-1', 'NO ANSWER', nummer(1)),
                                cdr('', BASIS, '10', 'PJSIP/TelA-2', 'NO ANSWER', nummer(2)),
                                cdr('  ', BASIS, '10', 'PJSIP/TelA-3', 'NO ANSWER', nummer(3))])
        self.assertEqual(list(gruppen), ['L' * ansitel_api.MAX_LINKEDID])

    def test_zu_viele_als_vertragsfehler(self):
        from odoo.addons.wb_voip_anlagen.tools.adapter import AdapterZuVieleAnfragen
        self._post(side_effect=lambda *_a, **_kw: antwort(
            {'status': 200, 'data': [cdr('V', BASIS, '10', 'PJSIP/TelA-1', 'NO ANSWER', nummer(1))] * 1000}))
        with mute_logger('odoo.addons.wb_voip_ansitel.models.ansitel_api'), \
                self.assertRaises(AdapterZuVieleAnfragen):
            self.api._anrufgruppen(self.anlage, JETZT - timedelta(hours=1), JETZT)


@tagged('wb_voip_ansitel', 'post_install', '-at_install')
class TestVertrag(AnsitelCase):
    """``wb.voip.ansitel`` implements the adapter contract of ``wb_voip_anlagen``."""

    def test_adapter_der_anlage(self):
        self.assertEqual(self.anlage.adapter_typ, 'ansitel')
        self.assertEqual(self.anlage._wb_voip_adapter()._name, 'wb.voip.ansitel')
        self.assertIn('wb.voip.adapter', self.env['wb.voip.ansitel']._inherit)

    def test_faehigkeiten_nur_eingerichtet(self):
        self.assertEqual(self.api._faehigkeiten(self.anlage), set(ansitel_api.FAEHIGKEITEN))
        self.anlage.write({'ansitel_token': False})
        self.assertEqual(self.api._faehigkeiten(self.anlage), set())
        self.anlage.write({'ansitel_token': TOKEN, 'adapter_aktiv': False})
        self.assertEqual(self.api._faehigkeiten(self.anlage), set())

    def test_fehler_sind_vertragsfehler(self):
        from odoo.addons.wb_voip_anlagen.tools import adapter
        self.assertTrue(issubclass(ansitel_api.AnsitelFehler, adapter.AdapterFehler))
        self.assertTrue(issubclass(ansitel_api.AnsitelNichtErreichbar, adapter.AdapterNichtErreichbar))
        self.assertTrue(issubclass(ansitel_api.AnsitelZuVieleAnrufe, adapter.AdapterZuVieleAnfragen))

    def test_ab_lesen_neutral(self):
        self._post(antwort({'status': 200, 'data': {
            'id': '5', 'active': '1', 'option_immediately_check': '0', 'option_ringtime_check': '1',
            'option_ringtime_seconds': '25'}}))
        daten = self.api._ab_lesen(self.anlage, 'zugang')
        self.assertEqual({k: daten[k] for k in ('an', 'sofort', 'nach_rufzeit', 'sekunden')},
                         {'an': True, 'sofort': False, 'nach_rufzeit': True, 'sekunden': '25'})

    def test_ist_intern_und_interne_nummer(self):
        from .common import PEERS
        self._post(antwort(PEERS))
        self.assertEqual(self.api._ist_intern(self.anlage, ' 101 '), '101')
        self.assertIsNone(self.api._ist_intern(self.anlage, 'Tel101'))
        self.assertEqual(self.api._nebenstelle_kennung(self.anlage, 'Tel101'), 8)
        self.assertEqual(self.api._interne_nummer(self.anlage, 8), '101')

    def test_geraete(self):
        self._post(antwort({'status': 200, 'data': [
            {'pk_peerId': '1', 'peerName': 'TelA', 'peerInternalCallerId': '11', 'peerDisplayName': 'Softphone A'},
            {'pk_peerId': '2', 'peerName': '  '}, 'kaputt']}))
        self.assertEqual(self.api._geraete(self.anlage),
                         [{'peer_name': 'TelA', 'nebenstelle': '11', 'name': 'Softphone A'}])


@tagged('wb_voip_ansitel', 'post_install', '-at_install')
class TestDeutungRobust(AbgleichCase):
    """An unexpected error while interpreting one ``linkedid`` skips only that group."""

    def test_fehler_einer_gruppe_beim_deuten(self):
        original = type(self.api)._annahme

        def annahme(modell, anlage, zweige):
            if zweige[0]['linkedid'] == 'L1':
                raise TypeError('kaputt')
            return original(modell, anlage, zweige)

        zeilen = [cdr('L1', BASIS, '10', 'PJSIP/TelA-000001', 'NO ANSWER', nummer(1)),
                  cdr('L2', BASIS, '10', 'PJSIP/TelA-000002', 'NO ANSWER', nummer(2))]
        with patch.object(type(self.api), '_annahme', annahme), \
                self.assertLogs('odoo.addons.wb_voip_ansitel.models.ansitel_api', level='WARNING') as logs:
            self.lauf(zeilen)
        self.assertFalse(self.von_gruppe('L1'))
        self.assertEqual(self.von_gruppe('L2', self.user_a).zustand, 'verpasst')
        self.assertEqual(self.anlage.sudo().abgleich_stand, JETZT - timedelta(seconds=60))
        text = '\n'.join(logs.output)
        self.assertIn('TypeError', text)
        for geheim in (nummer(1), TOKEN, URL):
            self.assertNotIn(geheim, text)

    def test_vertragsfehler_beim_deuten_wird_weitergereicht(self):
        from odoo.addons.wb_voip_anlagen.tools.adapter import AdapterFehler
        self.fake.zeilen[:] = [cdr('L1', BASIS, '10', 'PJSIP/TelA-000001', 'NO ANSWER', nummer(1))]
        with patch.object(type(self.api), '_annahme', side_effect=AdapterFehler('x')), \
                self.assertRaises(AdapterFehler):
            self.api._anrufgruppen(self.anlage, JETZT - timedelta(hours=1), JETZT)

    def test_ausgehend_ohne_annahme_deutung(self):
        self.fake.zeilen[:] = [cdr('L3', BASIS, nummer(3), f'PJSIP/{TRUNK}-01', 'ANSWERED', '10',
                                   billsec=20, direction='outgoing')]
        with patch.object(type(self.api), '_annahme', side_effect=AssertionError('nicht aufrufen')):
            gruppen = self.api._anrufgruppen(self.anlage, JETZT - timedelta(hours=1), JETZT)
        self.assertEqual((gruppen[0]['richtung'], gruppen[0]['annahmen']), ('ausgehend', []))
