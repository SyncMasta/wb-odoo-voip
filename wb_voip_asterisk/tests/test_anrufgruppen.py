import itertools
from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from odoo.exceptions import ConcurrencyError
from odoo.tests import tagged

from odoo.addons.wb_voip_anlagen.tools.adapter import WEITERLEITUNG, AdapterFehler
from odoo.addons.wb_voip_asterisk.models import asterisk_adapter

from .common import AsteriskCase

JETZT = datetime(2026, 11, 25, 10, 0, 0)  # UTC
BASIS = JETZT - timedelta(minutes=20)
LOGGER = 'odoo.addons.wb_voip_asterisk.models.asterisk_adapter'
# Fortlaufende ``sequence`` der Fake-Zeilen (Asterisk zählt je Kanal hoch)
_SEQUENZ = itertools.count(1)


# Rufnummern nur aus dem Bereich, den die Bundesnetzagentur für fiktive Nutzung bereitstellt:
# Berlin 030 23125 000 bis 030 23125 999.
def nummer(i):
    """Fictitious national number of customer ``i`` (030 23125 000-999, Bundesnetzagentur)."""
    return '03023125%03d' % (i % 1000)


# Weiterleitungsziel und eigene Rufnummer (DID), ebenfalls aus dem fiktiven Bereich
ZIEL = '03023125999'
DID = '03023125100'


def cdr(lid, zeit, dst, channel, dstchannel, disposition, src, billsec=0, duration=None, lastapp='Dial',
        sequence=None, did=''):
    """One CDR row as ``_cdr_lesen`` returns it (``zeit`` in naive UTC, numbers as integers)."""
    return {
        'calldate': zeit, 'src': src, 'dst': dst, 'dcontext': 'from-pstn', 'channel': channel,
        'dstchannel': dstchannel, 'lastapp': lastapp, 'disposition': disposition, 'billsec': billsec,
        'duration': billsec + 12 if duration is None else duration, 'uniqueid': f'{lid}.{zeit:%S}',
        'linkedid': lid, 'sequence': next(_SEQUENZ) if sequence is None else sequence, 'did': did,
        'zeit_utc': zeit, 'zeit_utc_alt': None,
    }


class AnrufgruppenCase(AsteriskCase):
    """``_cdr_lesen`` patched: the rows of ``self.zeilen`` whose time lies in the window."""

    def setUp(self):
        super().setUp()
        self.zeilen = []

        def lesen(_modell, _anlage, von, bis):
            return [dict(z) for z in self.zeilen
                    if von <= z['zeit_utc'] <= bis or (z['zeit_utc_alt'] and von <= z['zeit_utc_alt'] <= bis)]

        patcher = patch.object(type(self.api), '_cdr_lesen', lesen)
        patcher.start()
        self.addCleanup(patcher.stop)

    def gruppen(self, zeilen, von=JETZT - timedelta(hours=1), bis=JETZT):
        self.zeilen[:] = zeilen
        return {g['gruppe']: g for g in self.api._anrufgruppen(self.anlage, von, bis)}


@tagged('wb_voip_asterisk', 'post_install', '-at_install')
class TestKanal(AsteriskCase):
    """Channel names: technique, endpoint, device and trunk."""

    def test_kanal_endpunkt(self):
        ep = self.api._kanal_endpunkt
        self.assertEqual(ep('PJSIP/1001-0000001a'), ('PJSIP', '1001'))
        self.assertEqual(ep('PJSIP/mein-amt-0000001a'), ('PJSIP', 'mein-amt'))
        self.assertEqual(ep('SIP/TelA'), ('SIP', 'TelA'))
        self.assertEqual(ep('Local/1001@from-queue-0001;2'), ('Local', None))
        self.assertEqual(ep('DAHDI/1-1'), ('DAHDI', '1'))
        self.assertEqual(ep(''), ('', None))
        self.assertEqual(ep(None), ('', None))
        # IAX2-Trunk: Name vor dem Kanalzähler
        self.assertEqual(ep('IAX2/name-123'), ('IAX2', 'name'))
        # Müll ohne '/': Technik ist der ganze Text, kein Name (also nie Gerät und nie eingetragenes Amt)
        self.assertEqual(ep('kaputt'), ('kaputt', None))
        self.assertIsNone(self.api._kanal_geraet(self.anlage, 'kaputt'))
        self.assertFalse(self.api._ist_amt(self.anlage, 'kaputt'))

    def test_kanal_geraet(self):
        geraet = self.api._kanal_geraet
        self.assertEqual(geraet(self.anlage, 'PJSIP/1001-0000001a'), '1001')
        self.assertEqual(geraet(self.anlage, 'SIP/TelA-01'), 'TelA')
        self.assertEqual(geraet(self.anlage, 'Local/1001@from-queue-0001;2'), WEITERLEITUNG)
        for kanal in ('PJSIP/amt1-00000002', 'DAHDI/1-1', 'IAX2/amt2-1', 'Motif/x-1', '', None,
                      'PJSIP/', 'PJSIP/a b-01'):
            with self.subTest(kanal=kanal):
                self.assertIsNone(geraet(self.anlage, kanal))

    def test_ist_amt(self):
        ist_amt = self.api._ist_amt
        self.assertTrue(ist_amt(self.anlage, 'PJSIP/amt1-00000002'))
        self.assertTrue(ist_amt(self.anlage, 'DAHDI/1-1'))
        self.assertTrue(ist_amt(self.anlage, 'IAX2/irgendwas-1'))
        for kanal in ('PJSIP/1001-01', 'Local/amt1@x-1;1', '', None):
            with self.subTest(kanal=kanal):
                self.assertFalse(ist_amt(self.anlage, kanal))
        # vorab berechnete Amtsleitungen gehen vor (ein Lauf rechnet sie nur einmal)
        self.assertFalse(ist_amt(self.anlage, 'PJSIP/amt1-00000002', frozenset()))
        self.assertTrue(ist_amt(self.anlage, 'PJSIP/1001-01', frozenset({'1001'})))
        self.assertIsNone(self.api._kanal_geraet(self.anlage, 'PJSIP/1001-01', frozenset({'1001'})))


@tagged('wb_voip_asterisk', 'post_install', '-at_install')
class TestAnrufgruppen(AnrufgruppenCase):
    """``_anrufgruppen``: CDR rows of one ``linkedid`` -> call group of the adapter contract."""

    def test_vertragsform(self):
        g = self.gruppen([cdr('L1', BASIS, '1001', 'PJSIP/amt1-01', 'PJSIP/1001-02', 'NO ANSWER',
                              nummer(1))])['L1']
        self.assertEqual(g, {
            'gruppe': 'L1', 'beginn': BASIS, 'beginn_alt': None, 'ende': BASIS + timedelta(seconds=12),
            'richtung': 'eingehend', 'von': nummer(1), 'an': '1001', 'ziele': ['1001'], 'geraete': ['1001'],
            'annahmen': [], 'weiterleitung': False})

    def test_amtsleitungen_einmal_je_lauf(self):
        """The trunk set is computed once per ``_anrufgruppen`` run, not per channel check."""
        anlage_klasse = type(self.anlage)
        echt = anlage_klasse._asterisk_amt
        with patch.object(anlage_klasse, '_asterisk_amt', autospec=True, side_effect=echt) as amt:
            g = self.gruppen([
                cdr('L40', BASIS, '1001', 'PJSIP/amt1-40', 'PJSIP/1001-41', 'NO ANSWER', nummer(40)),
                cdr('L40', BASIS, '1002', 'PJSIP/amt1-40', 'PJSIP/1002-42', 'ANSWERED', nummer(40), billsec=30),
                cdr('L41', BASIS, ZIEL, 'PJSIP/1001-43', 'PJSIP/amt1-44', 'ANSWERED', '1001', billsec=10),
            ])
        self.assertEqual(amt.call_count, 1)
        self.assertEqual((g['L40']['richtung'], g['L40']['annahmen'][0]['geraet'], g['L41']['richtung']),
                         ('eingehend', '1002', 'ausgehend'))

    def test_dial_eigenes_softphone(self):
        g = self.gruppen([cdr('L6', BASIS, '1001', 'PJSIP/amt1-07', 'PJSIP/1001-08', 'ANSWERED', nummer(6),
                              billsec=60)])['L6']
        self.assertEqual(g['annahmen'], [{'geraet': '1001', 'dauer_s': 60, 'zeit': BASIS + timedelta(seconds=12)}])
        self.assertEqual(g['ende'], BASIS + timedelta(seconds=72))

    def test_dial_anderes_geraet(self):
        g = self.gruppen([
            cdr('L4', BASIS, '1001', 'PJSIP/amt1-04', 'PJSIP/1001-05', 'NO ANSWER', nummer(4)),
            cdr('L4', BASIS, '1002', 'PJSIP/amt1-04', 'PJSIP/1002-06', 'ANSWERED', nummer(4), billsec=240,
                duration=250),
        ])['L4']
        self.assertEqual(g['annahmen'], [{'geraet': '1002', 'dauer_s': 240, 'zeit': BASIS + timedelta(seconds=10)}])
        self.assertEqual((g['geraete'], g['ende'], g['weiterleitung']),
                         (['1001', '1002'], BASIS + timedelta(seconds=250), False))

    def test_warteschlange_mitglied_angenommen_freepbx(self):
        # FreePBX: die Warteschlange ruft ihre Mitglieder über Local/…;1 und Local/…;2 an
        g = self.gruppen([
            cdr('L30', BASIS, '600', 'PJSIP/amt1-30', 'Local/1001@from-queue-0001;1', 'ANSWERED', nummer(30),
                billsec=50, lastapp='Queue'),
            cdr('L30', BASIS, '1001', 'Local/1001@from-queue-0001;2', 'PJSIP/1001-31', 'NO ANSWER', nummer(30)),
            cdr('L30', BASIS, '1002', 'Local/1002@from-queue-0002;2', 'PJSIP/1002-32', 'ANSWERED', nummer(30),
                billsec=45),
        ])['L30']
        self.assertEqual(g['annahmen'], [{'geraet': '1002', 'dauer_s': 45, 'zeit': BASIS + timedelta(seconds=12)}])
        self.assertFalse(g['weiterleitung'])
        self.assertEqual((g['richtung'], g['an'], g['ziele'], g['geraete'], g['ende']),
                         ('eingehend', '600', ['1001', '1002', '600'], ['1001', '1002'],
                          BASIS + timedelta(seconds=62)))

    def test_warteschlange_niemand_dann_mailbox(self):
        g = self.gruppen([
            cdr('L31', BASIS, '600', 'PJSIP/amt1-33', '', 'ANSWERED', nummer(31), billsec=30, lastapp='Queue'),
            cdr('L31', BASIS, '1001', 'Local/1001@from-queue-0003;2', 'PJSIP/1001-34', 'NO ANSWER', nummer(31)),
            cdr('L31', BASIS + timedelta(seconds=30), '600', 'PJSIP/amt1-33', '', 'ANSWERED', nummer(31),
                billsec=20, lastapp='VoiceMail'),
        ])['L31']
        self.assertEqual((g['annahmen'], g['weiterleitung']), ([], False))
        self.assertEqual(g['ende'], BASIS + timedelta(seconds=62))

    def test_mailbox_ist_keine_annahme(self):
        g = self.gruppen([
            cdr('L16', BASIS, '1001', 'PJSIP/amt1-11', 'PJSIP/1001-12', 'NO ANSWER', nummer(16)),
            cdr('L16', BASIS + timedelta(seconds=20), '1001', 'PJSIP/amt1-11', '', 'ANSWERED', nummer(16),
                billsec=25, lastapp='VoiceMail'),
        ])['L16']
        self.assertEqual((g['annahmen'], g['geraete']), ([], ['1001']))
        self.assertEqual(g['ende'], BASIS + timedelta(seconds=57))

    def test_amtsleitung_ist_kein_geraet(self):
        g = self.gruppen([
            cdr('L18', BASIS, '1001', 'PJSIP/amt1-05', 'PJSIP/amt1-06', 'ANSWERED', nummer(18), billsec=0),
            cdr('L18', BASIS, ZIEL, 'PJSIP/1001-07', 'PJSIP/amt1-08', 'NO ANSWER', nummer(18)),
        ])['L18']
        self.assertEqual((g['annahmen'], g['weiterleitung'], g['geraete']), ([], False, []))

    def test_benannter_endpunkt_ist_geraet(self):
        # Kein Eintrag in den Amtsleitungen: ein benannter Endpunkt ist ein Gerät
        g = self.gruppen([cdr('L19', BASIS, '1001', 'PJSIP/amt1-01', 'PJSIP/TelA-02', 'ANSWERED', nummer(19),
                              billsec=30)])['L19']
        self.assertEqual(g['annahmen'][0]['geraet'], 'TelA')

    def test_weiterleitung_ueber_local(self):
        # Follow-me nach außen: Local/…;1 klingelt, Local/…;2 wählt aufs Amt
        g = self.gruppen([
            cdr('L12', BASIS, '1001', 'PJSIP/amt1-01', f'Local/{ZIEL}@from-internal-0001;1', 'NO ANSWER',
                nummer(12)),
            cdr('L12', BASIS, ZIEL, f'Local/{ZIEL}@from-internal-0001;2', 'PJSIP/amt1-02', 'ANSWERED', nummer(12),
                billsec=30),
        ])['L12']
        self.assertTrue(g['weiterleitung'])
        self.assertEqual(g['annahmen'], [{'geraet': WEITERLEITUNG, 'dauer_s': 30,
                                          'zeit': BASIS + timedelta(seconds=12)}])
        self.assertEqual((g['ziele'], g['geraete'], g['ende']), ([ZIEL, '1001'], [], BASIS + timedelta(seconds=42)))

    def test_weiterleitung_eingehend_auf_amt(self):
        g = self.gruppen([cdr('L13', BASIS, ZIEL, 'PJSIP/amt1-02', 'PJSIP/amt1-03', 'ANSWERED', nummer(13),
                              billsec=15)])['L13']
        self.assertTrue(g['weiterleitung'])
        self.assertEqual(g['annahmen'][0]['dauer_s'], 15)

    def test_weiterleitung_eingehend_auf_amt_zwei_zweige(self):
        # Zwei Zeilen derselben Gruppe: erster Versuch aufs Amt unbeantwortet, zweiter angenommen;
        # beide sind eingehende Zweige (Amt -> Amt), einer davon ist der angenommene Amt-Zweig
        erster = cdr('L17', BASIS, ZIEL, 'PJSIP/amt1-02', 'PJSIP/amt1-03', 'NO ANSWER', nummer(17))
        g = self.gruppen([
            erster,
            cdr('L17', BASIS + timedelta(seconds=20), ZIEL, 'PJSIP/amt1-02', 'PJSIP/amt1-04', 'ANSWERED',
                nummer(17), billsec=25),
        ])['L17']
        self.assertTrue(g['weiterleitung'])
        self.assertEqual(g['annahmen'], [{'geraet': WEITERLEITUNG, 'dauer_s': 25,
                                          'zeit': BASIS + timedelta(seconds=32)}])
        self.assertEqual((g['richtung'], g['geraete']), ('eingehend', []))
        # angenommen, aber ohne Gespräch (billsec 0): keine Annahme
        g = self.gruppen([
            erster,
            cdr('L17', BASIS + timedelta(seconds=20), ZIEL, 'PJSIP/amt1-02', 'PJSIP/amt1-04', 'ANSWERED',
                nummer(17), billsec=0),
        ])['L17']
        self.assertEqual((g['annahmen'], g['weiterleitung']), ([], False))

    def test_weiterleitung_ohne_gespraech(self):
        g = self.gruppen([
            cdr('L14', BASIS, '1001', 'PJSIP/amt1-01', f'Local/{ZIEL}@from-internal-0003;1', 'NO ANSWER',
                nummer(14)),
            cdr('L14', BASIS, ZIEL, f'Local/{ZIEL}@from-internal-0003;2', 'PJSIP/amt1-04', 'ANSWERED', nummer(14),
                billsec=0),
        ])['L14']
        self.assertEqual((g['annahmen'], g['weiterleitung']), ([], False))

    def test_local_ohne_amt(self):
        g = self.gruppen([cdr('L15', BASIS, '1001', 'PJSIP/amt1-01', 'Local/gruppe@ext-group-0004;1', 'ANSWERED',
                              nummer(15), billsec=20)])['L15']
        self.assertEqual((g['annahmen'], g['weiterleitung'], g['geraete']), ([], False, []))

    def test_nur_ausgehend(self):
        self.zeilen[:] = [cdr('L3', BASIS, nummer(3), 'PJSIP/1001-01', 'PJSIP/amt1-02', 'ANSWERED', '1001',
                              billsec=20)]
        with patch.object(type(self.api), '_annahme', side_effect=AssertionError('nicht aufrufen')):
            gruppen = self.api._anrufgruppen(self.anlage, JETZT - timedelta(hours=1), JETZT)
        self.assertEqual((gruppen[0]['richtung'], gruppen[0]['annahmen'], gruppen[0]['weiterleitung']),
                         ('ausgehend', [], False))

    def test_intern_nicht_eingehend(self):
        g = self.gruppen([cdr('L7', BASIS, '1001', 'PJSIP/1003-01', 'PJSIP/1001-02', 'ANSWERED', '1003',
                              billsec=20)])['L7']
        self.assertEqual((g['richtung'], g['annahmen']), ('ausgehend', []))

    def test_dahdi_ist_amt(self):
        for kanal in ('DAHDI/1-1', 'IAX2/provider-00000001'):
            with self.subTest(kanal=kanal):
                g = self.gruppen([cdr('L8', BASIS, '1001', kanal, 'PJSIP/1001-02', 'NO ANSWER', nummer(8))])['L8']
                self.assertEqual((g['richtung'], g['von'], g['geraete']), ('eingehend', nummer(8), ['1001']))

    def test_did_als_ziel_freepbx(self):
        zeile = cdr('L9', BASIS, 's', 'PJSIP/amt1-01', 'PJSIP/1001-02', 'NO ANSWER', nummer(9), did=DID)
        self.anlage.write({'asterisk_profil': 'freepbx'})
        g = self.gruppen([zeile])['L9']
        self.assertEqual((g['an'], g['ziele']), (DID, []))
        self.anlage.write({'asterisk_profil': 'asterisk'})
        g = self.gruppen([zeile])['L9']
        self.assertEqual((g['an'], g['ziele']), ('s', []))
        # FreePBX ohne DID: ``dst``
        self.anlage.write({'asterisk_profil': 'freepbx'})
        g = self.gruppen([dict(zeile, dst='1001', did='')])['L9']
        self.assertEqual((g['an'], g['ziele']), ('1001', ['1001']))

    def test_unterdrueckte_nummer(self):
        for src in ('anonymous', 'Unknown', 'RESTRICTED', '', None):
            with self.subTest(src=src):
                g = self.gruppen([cdr('L20', BASIS, '1001', 'PJSIP/amt1-01', 'PJSIP/1001-14', 'NO ANSWER',
                                      src)])['L20']
                self.assertEqual(g['von'], '')

    def test_reihenfolge_der_zweige(self):
        # Beginn = frühester Zweig (dann ``sequence``); Anrufer = erster eingehender Zweig
        spaet = cdr('L40', BASIS + timedelta(seconds=5), '1001', 'PJSIP/amt1-1', 'PJSIP/1001-2', 'NO ANSWER',
                    nummer(2), sequence=1)
        frueh_aus = cdr('L40', BASIS, ZIEL, 'PJSIP/1001-3', 'PJSIP/amt1-4', 'NO ANSWER', '1001', sequence=2)
        frueh_ein = cdr('L40', BASIS, '1001', 'PJSIP/amt1-5', 'PJSIP/1001-6', 'NO ANSWER', nummer(1), sequence=3)
        g = self.gruppen([spaet, frueh_ein, frueh_aus])['L40']
        self.assertEqual((g['beginn'], g['von'], g['richtung']), (BASIS, nummer(1), 'eingehend'))

    def test_gruppenkennung(self):
        lang = 'L' * 200
        gruppen = self.gruppen([
            cdr(lang, BASIS, '1001', 'PJSIP/amt1-1', 'PJSIP/1001-1', 'NO ANSWER', nummer(1)),
            cdr('', BASIS, '1001', 'PJSIP/amt1-2', 'PJSIP/1001-2', 'NO ANSWER', nummer(2)),
            cdr('  ', BASIS, '1001', 'PJSIP/amt1-3', 'PJSIP/1001-3', 'NO ANSWER', nummer(3)),
            cdr(None, BASIS, '1001', 'PJSIP/amt1-4', 'PJSIP/1001-4', 'NO ANSWER', nummer(4)),
            cdr(' L2 ', BASIS, '1001', 'PJSIP/amt1-5', 'PJSIP/1001-5', 'NO ANSWER', nummer(5)),
        ])
        self.assertEqual(sorted(gruppen), sorted(['L' * asterisk_adapter.MAX_LINKEDID, 'L2']))

    def test_rueckstellstunde(self):
        # 02:30:10 Ortszeit am 25.10.2026: 00:30:10 UTC (erstes Vorkommen) oder 01:30:10 UTC
        zeit, alt = self.api._cdr_zeiten(datetime(2026, 10, 25, 2, 30, 10), ZoneInfo('Europe/Berlin'))
        zeile = dict(cdr('D1', zeit, '1001', 'PJSIP/amt1-30', 'PJSIP/1001-31', 'NO ANSWER', nummer(26)),
                     zeit_utc_alt=alt)
        g = self.gruppen([zeile], datetime(2026, 10, 25, 0), datetime(2026, 10, 25, 2))['D1']
        self.assertEqual((g['beginn'], g['beginn_alt']),
                         (datetime(2026, 10, 25, 0, 30, 10), datetime(2026, 10, 25, 1, 30, 10)))

    def test_fehler_einer_gruppe_beim_deuten(self):
        original = type(self.api)._annahme

        # Signatur wie das Original (Amtsleitungen kommen einmal je Lauf mit)
        def annahme(modell, anlage, zweige, amt=None):
            if zweige[0]['linkedid'] == 'L1':
                raise TypeError(nummer(1))
            return original(modell, anlage, zweige, amt)

        zeilen = [cdr('L1', BASIS, '1001', 'PJSIP/amt1-01', 'PJSIP/1001-02', 'NO ANSWER', nummer(1)),
                  cdr('L2', BASIS, '1001', 'PJSIP/amt1-03', 'PJSIP/1001-04', 'NO ANSWER', nummer(2))]
        with patch.object(type(self.api), '_annahme', annahme), \
                self.assertLogs(LOGGER, level='WARNING') as logs:
            gruppen = self.gruppen(zeilen)
        self.assertEqual(list(gruppen), ['L2'])
        text = '\n'.join(logs.output)
        self.assertIn('TypeError', text)
        for geheim in (nummer(1), nummer(2)):
            self.assertNotIn(geheim, text)

    def test_vertragsfehler_beim_deuten_wird_weitergereicht(self):
        self.zeilen[:] = [cdr('L1', BASIS, '1001', 'PJSIP/amt1-01', 'PJSIP/1001-02', 'NO ANSWER', nummer(1))]
        for fehler in (AdapterFehler('x'), asterisk_adapter.AsteriskFehler('x'), ConcurrencyError('x')):
            with self.subTest(fehler=type(fehler).__name__), \
                    patch.object(type(self.api), '_annahme', side_effect=fehler), \
                    self.assertRaises(type(fehler)):
                self.api._anrufgruppen(self.anlage, JETZT - timedelta(hours=1), JETZT)

    def test_konstanten(self):
        self.assertEqual(asterisk_adapter.GERAETE_TECHNIK, ('PJSIP', 'SIP'))
        self.assertEqual(asterisk_adapter.AMT_TECHNIK, ('DAHDI', 'IAX2'))
        self.assertEqual(asterisk_adapter.ANNAHME_APPS, ('Dial', 'Queue'))
        self.assertEqual(asterisk_adapter.OHNE_NUMMER, ('anonymous', 'unknown', 'restricted'))
        self.assertEqual(asterisk_adapter.MAX_LINKEDID, 128)


@tagged('wb_voip_asterisk', 'post_install', '-at_install')
class TestLaborFaelle(AnrufgruppenCase):
    """Real CDR rows from the lab (Asterisk 22, profile ``asterisk``, 01.12.2026), anonymised.

    Same shape in MariaDB (``cdr_adaptive_odbc``) and PostgreSQL (``cdr_pgsql``): trunk
    -> ``amt1``, caller -> fictitious number, ``linkedid``/``uniqueid`` shortened.
    Differences to the other fakes: plain Asterisk queues ring the members directly
    (``dstchannel`` ``PJSIP/<ext>``, ``lastapp`` ``Queue``, no ``Local`` channels); a member
    leg not answered because another answered has ``duration`` 0; the mailbox is an own row
    without ``dstchannel`` that starts when the dial leg gives up.
    """

    def test_labor_rufgruppe(self):
        # exten 700: Dial(PJSIP/1001&PJSIP/1002,30), 1002 nimmt an
        g = self.gruppen([
            cdr('A7', BASIS, '700', 'PJSIP/amt1-00000002', 'PJSIP/1001-00000003', 'NO ANSWER', nummer(71),
                duration=0, sequence=2),
            cdr('A7', BASIS, '700', 'PJSIP/amt1-00000002', 'PJSIP/1002-00000004', 'ANSWERED', nummer(71),
                billsec=4, duration=4, sequence=5),
        ])['A7']
        self.assertEqual(g, {
            'gruppe': 'A7', 'beginn': BASIS, 'beginn_alt': None, 'ende': BASIS + timedelta(seconds=4),
            'richtung': 'eingehend', 'von': nummer(71), 'an': '700', 'ziele': ['700'], 'geraete': ['1001', '1002'],
            'annahmen': [{'geraet': '1002', 'dauer_s': 4, 'zeit': BASIS}], 'weiterleitung': False})

    def test_labor_mailbox_nach_klingeln(self):
        # exten 710: Dial(PJSIP/1001,15), dann VoiceMail(1001@default)
        g = self.gruppen([
            cdr('A8', BASIS, '710', 'PJSIP/amt1-00000005', 'PJSIP/1001-00000006', 'NO ANSWER', nummer(72),
                duration=15, sequence=6),
            cdr('A8', BASIS + timedelta(seconds=15), '710', 'PJSIP/amt1-00000005', '', 'ANSWERED', nummer(72),
                billsec=3, duration=3, lastapp='VoiceMail', sequence=8),
        ])['A8']
        self.assertEqual((g['annahmen'], g['weiterleitung'], g['geraete'], g['ziele']), ([], False, ['1001'], ['710']))
        self.assertEqual((g['beginn'], g['ende']), (BASIS, BASIS + timedelta(seconds=18)))

    def test_labor_warteschlange_direkt(self):
        # exten 720: Queue(queue1) mit Mitgliedern PJSIP/1001 und PJSIP/1002 (ringall), 1002 nimmt an
        g = self.gruppen([
            cdr('A9', BASIS, '720', 'PJSIP/amt1-00000007', 'PJSIP/1002-00000008', 'ANSWERED', nummer(73),
                billsec=4, duration=4, lastapp='Queue', sequence=9),
            cdr('A9', BASIS, '720', 'PJSIP/amt1-00000007', 'PJSIP/1001-00000009', 'NO ANSWER', nummer(73),
                duration=0, lastapp='Queue', sequence=12),
        ])['A9']
        self.assertEqual(g['annahmen'], [{'geraet': '1002', 'dauer_s': 4, 'zeit': BASIS}])
        self.assertEqual((g['richtung'], g['an'], g['ziele'], g['geraete'], g['ende'], g['weiterleitung']),
                         ('eingehend', '720', ['720'], ['1001', '1002'], BASIS + timedelta(seconds=4), False))

    def test_labor_besetzt_intern(self):
        # 1003 ruft 1001 mit „Nicht stören“: Busy() ohne Zielkanal; intern, also nicht eingehend
        g = self.gruppen([cdr('A1', BASIS, '1001', 'PJSIP/1003-00000000', '', 'BUSY', '1003', duration=0,
                              lastapp='Busy', sequence=0)])['A1']
        self.assertEqual((g['richtung'], g['annahmen'], g['geraete'], g['ziele']), ('ausgehend', [], [], ['1001']))


def freepbx(zeile, dcontext, uniqueid=None):
    """FreePBX row: ``dcontext`` as written by FreePBX, optional own ``uniqueid`` (``Local`` ``;2`` legs)."""
    return dict(zeile, dcontext=dcontext, uniqueid=uniqueid or zeile['uniqueid'])


@tagged('wb_voip_asterisk', 'post_install', '-at_install')
class TestFreepbxLabor(AnrufgruppenCase):
    """Real CDR rows of FreePBX 17 (Asterisk 22, MariaDB ``asteriskcdrdb.cdr``) from the lab, 01.12.2026, anonymised.

    Trunk -> ``amt1``, caller -> fictitious number, DIDs -> fictitious numbers (030 23125 xxx).
    Differences to the other fakes: the ``did`` column is set only on the legs of the trunk
    channel (``Local/...;2`` legs of a queue have an empty ``did``); ring groups dial the members
    directly (``PJSIP/<ext>``, no ``Local``); follow-me with the own extension only rings it from
    ``followme-check`` (no ``Local``), the no-answer leg lasts ring time plus set-up (22 s for 15 s);
    queue members are ``Local/<ext>@from-queue`` legs (``;1`` on the trunk channel with ``lastapp``
    ``Queue``, ``;2`` with ``Dial`` to the device) and the not answered member leg comes after the
    answered one (higher ``sequence``).
    """

    DID_700 = '493023125700'
    DID_710 = '493023125710'
    DID_720 = '493023125720'

    def setUp(self):
        super().setUp()
        self.anlage.write({'asterisk_profil': 'freepbx'})

    def test_freepbx_rufgruppe(self):
        # Rufgruppe 700 (ringall 1001, 1002) über die eingehende Route DID_700, 1002 nimmt an
        g = self.gruppen([
            freepbx(cdr('F7', BASIS, '700', 'PJSIP/amt1-00000003', 'PJSIP/1001-00000004', 'NO ANSWER', nummer(91),
                        duration=0, sequence=3, did=self.DID_700), 'ext-group'),
            freepbx(cdr('F7', BASIS, '700', 'PJSIP/amt1-00000003', 'PJSIP/1002-00000005', 'ANSWERED', nummer(91),
                        billsec=4, duration=4, sequence=6, did=self.DID_700), 'ext-group'),
        ])['F7']
        self.assertEqual(g, {
            'gruppe': 'F7', 'beginn': BASIS, 'beginn_alt': None, 'ende': BASIS + timedelta(seconds=4),
            'richtung': 'eingehend', 'von': nummer(91), 'an': self.DID_700, 'ziele': ['700'],
            'geraete': ['1001', '1002'], 'annahmen': [{'geraet': '1002', 'dauer_s': 4, 'zeit': BASIS}],
            'weiterleitung': False})

    def test_freepbx_followme_mailbox(self):
        # Follow-me 1001 (15 s) über DID_710, niemand nimmt an, danach Mailbox 1001
        g = self.gruppen([
            freepbx(cdr('F8', BASIS, '1001', 'PJSIP/amt1-00000006', 'PJSIP/1001-00000007', 'NO ANSWER', nummer(92),
                        duration=22, sequence=7, did=self.DID_710), 'followme-check'),
            freepbx(cdr('F8', BASIS + timedelta(seconds=22), '1001', 'PJSIP/amt1-00000006', '', 'ANSWERED',
                        nummer(92), billsec=3, duration=3, lastapp='VoiceMail', sequence=9, did=self.DID_710),
                    'followme-check'),
        ])['F8']
        self.assertEqual((g['richtung'], g['an'], g['annahmen'], g['weiterleitung'], g['geraete'], g['ziele']),
                         ('eingehend', self.DID_710, [], False, ['1001'], ['1001']))
        self.assertEqual((g['beginn'], g['ende']), (BASIS, BASIS + timedelta(seconds=25)))

    def test_freepbx_warteschlange(self):
        # Warteschlange 720 (ringall, Mitglieder Local/1001 und Local/1002 @from-queue) über DID_720, 1002 nimmt an
        g = self.gruppen([
            freepbx(cdr('F9', BASIS, '720', 'PJSIP/amt1-00000008', 'Local/1002@from-queue-00000000;1', 'ANSWERED',
                        nummer(93), billsec=4, duration=4, lastapp='Queue', sequence=10, did=self.DID_720),
                    'ext-queues'),
            freepbx(cdr('F9', BASIS, '1002', 'Local/1002@from-queue-00000000;2', 'PJSIP/1002-00000009', 'ANSWERED',
                        nummer(93), billsec=3, duration=3, sequence=12), 'from-internal', uniqueid='F9.17'),
            freepbx(cdr('F9', BASIS, '1001', 'Local/1001@from-queue-00000001;2', 'PJSIP/1001-0000000a', 'NO ANSWER',
                        nummer(93), duration=0, sequence=14), 'ext-local', uniqueid='F9.19'),
            freepbx(cdr('F9', BASIS, '720', 'PJSIP/amt1-00000008', 'Local/1001@from-queue-00000001;1', 'NO ANSWER',
                        nummer(93), duration=0, lastapp='Queue', sequence=15, did=self.DID_720), 'ext-queues'),
        ])['F9']
        self.assertEqual(g['annahmen'], [{'geraet': '1002', 'dauer_s': 3, 'zeit': BASIS}])
        self.assertEqual((g['richtung'], g['von'], g['an'], g['ziele'], g['geraete'], g['ende'], g['weiterleitung']),
                         ('eingehend', nummer(93), self.DID_720, ['1001', '1002', '720'], ['1001', '1002'],
                          BASIS + timedelta(seconds=4), False))
