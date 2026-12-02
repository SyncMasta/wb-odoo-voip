import ast
import importlib.machinery
import importlib.util
import os
import socket
import ssl
import stat
import sys
import types
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import psycopg2
import psycopg2.errors
from psycopg2 import sql

import odoo
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.wb_voip_anlagen.tools.adapter import AdapterNichtErreichbar, AdapterZuVieleAnfragen
from odoo.addons.wb_voip_asterisk.models.asterisk_adapter import (
    AsteriskFehler, AsteriskZuVieleAnrufe, WbVoipAsterisk)
from odoo.addons.wb_voip_asterisk.tools import cdr_db

from .common import CDR_PASSWORT, AsteriskCase

LOGGER_MODUL = 'odoo.addons.wb_voip_asterisk'
MYSQL_TEXT = (
    'SELECT `calldate`, `src`, `dst`, `dcontext`, `channel`, `dstchannel`, `lastapp`, `disposition`, '
    '`duration`, `billsec`, `uniqueid`, `linkedid`, `sequence` FROM `asteriskcdrdb`.`cdr` '
    'WHERE `calldate` >= %s AND `calldate` <= %s ORDER BY `calldate`, `sequence` LIMIT %s')
PG_TEXT = (
    'SELECT "calldate", "src", "dst", "dcontext", "channel", "dstchannel", "lastapp", "disposition", '
    '"duration", "billsec", "uniqueid", "linkedid", "sequence" FROM "public"."cdr" '
    'WHERE "calldate" >= %s AND "calldate" <= %s ORDER BY "calldate", "sequence" LIMIT %s')
# Erfundene Zugangsdaten aus einer MySQL-Fehlermeldung: dürfen nie in Meldung oder Log landen
FREMD_BENUTZER = 'cdrleser'
FREMD_IP = '10.1.2.3'
ZUGRIFF_VERWEIGERT = f"Access denied for user '{FREMD_BENUTZER}'@'{FREMD_IP}' (using password: YES)"
CLIENT_SSL = 1 << 11
PEM = '-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n'
PG_SPALTEN = (
    'src varchar, dst varchar, dcontext varchar, channel varchar, dstchannel varchar, lastapp varchar, '
    'disposition varchar, duration int, billsec int, uniqueid varchar, linkedid varchar, sequence int, did varchar')


def zeile(calldate, **werte):
    """One CDR row as the driver returns it (tuple in column order of the FreePBX profile)."""
    return tuple(calldate if spalte == 'calldate' else werte.get(spalte, '') for spalte in cdr_db.SPALTEN_FREEPBX)


class FakeCursor:
    def __init__(self, verbindung):
        self.verbindung = verbindung

    def execute(self, text, parameter=None):
        self.verbindung.ausfuehrungen.append((text, parameter))
        ist_set = isinstance(text, str) and text.startswith('SET ')
        fehler = self.verbindung.fehler_bei_set if ist_set else self.verbindung.fehler_bei_abfrage
        if fehler:
            raise fehler

    def fetchall(self):
        return list(self.verbindung.zeilen)

    def close(self):
        pass


class FakeVerbindung:
    """DB-API connection with fixed rows; records queries and ``close``."""

    def __init__(self, zeilen=(), fehler_bei_abfrage=None, fehler_bei_set=None):
        self.zeilen = list(zeilen)
        self.fehler_bei_abfrage = fehler_bei_abfrage
        self.fehler_bei_set = fehler_bei_set
        self.fehler_bei_session = None
        self.ausfuehrungen = []
        self.cursor_aufrufe = 0
        self.geschlossen = 0

    def cursor(self):
        self.cursor_aufrufe += 1
        return FakeCursor(self)

    def close(self):
        self.geschlossen += 1

    def set_session(self, **kwargs):
        if self.fehler_bei_session:
            raise self.fehler_bei_session


class OhneSchliessen:
    """Real psycopg2 connection whose ``close`` only counts (the test closes it itself)."""

    def __init__(self, verbindung):
        self.verbindung = verbindung
        self.geschlossen = 0

    def cursor(self):
        return self.verbindung.cursor()

    def close(self):
        self.geschlossen += 1


def fake_pymysql(verbindung=None, fehler=None, mit_tls=True, server_version='10.11.6-MariaDB'):
    """Fake ``pymysql``: ``connections.Connection`` records its arguments (and the CA file mode).

    Like PyMySQL it reads the greeting (``server_capabilities``, ``server_version``) and then
    calls ``_request_authentication``, which records that login data was sent.
    """
    modul = types.ModuleType('pymysql')
    modul.__spec__ = importlib.machinery.ModuleSpec('pymysql', None)

    class MySQLError(Exception):
        pass

    for name in ('OperationalError', 'ProgrammingError', 'InterfaceError', 'InternalError', 'DataError',
                 'IntegrityError', 'NotSupportedError'):
        setattr(modul, name, type(name, (MySQLError,), {}))
    modul.MySQLError = MySQLError
    modul.aufrufe = []
    modul.anmeldungen = []
    modul.constants = types.SimpleNamespace(CLIENT=types.SimpleNamespace(SSL=CLIENT_SSL))
    ziel = verbindung or FakeVerbindung()

    class Connection:
        def __init__(self, **kwargs):
            ca = (kwargs.get('ssl') or {}).get('ca')
            modus = stat.S_IMODE(os.stat(ca).st_mode) if ca and os.path.exists(ca) else None
            modul.aufrufe.append((kwargs, ca, modus))
            if fehler:
                raise fehler(modul)
            self.ssl = bool(kwargs.get('ssl'))
            self.server_capabilities = CLIENT_SSL if mit_tls else 0
            self.server_version = server_version
            self._request_authentication()

        def _request_authentication(self):
            modul.anmeldungen.append({'ssl': self.ssl})

        def cursor(self):
            return ziel.cursor()

        def close(self):
            ziel.close()

    modul.connections = types.SimpleNamespace(Connection=Connection)
    return modul


@tagged('wb_voip_asterisk', 'post_install', '-at_install')
class TestCdrDb(AsteriskCase):
    """Call list from the CDR database: query text, read-only session, times, limits, secrets in errors."""

    def setUp(self):
        super().setUp()
        self.anlage.write({'asterisk_cdr_host': 'localhost', 'asterisk_tz': 'Europe/Berlin'})

    # --- Hilfen ---

    def _pg_test_verbindung(self, zeitzone):
        """Own psycopg2 connection to the test server (never the test cursor), closed after the test."""
        info = odoo.sql_db.connection_info_for(self.env.cr.dbname)[1]
        verbindung = psycopg2.connect(**info)
        self.addCleanup(verbindung.close)
        self.addCleanup(verbindung.rollback)
        with verbindung.cursor() as cursor:
            # wie ``cdr_db.verbinden``: Sitzung in der Zeitzone der Anlage
            cursor.execute('SET TimeZone = %s', (zeitzone,))
        return verbindung

    def _verbinden_durch(self, verbindung):
        return patch.object(WbVoipAsterisk, '_cdr_verbinden', autospec=True, return_value=verbindung)

    def _lesen(self, verbindung, von, bis):
        with self._verbinden_durch(verbindung):
            return self.api._cdr_lesen(self.anlage, von, bis)

    # --- Abfrage ---

    def test_abfrage_text(self):
        self.assertEqual(cdr_db.abfrage('mysql', 'asteriskcdrdb.cdr', cdr_db.SPALTEN), MYSQL_TEXT)
        pg = cdr_db.abfrage('postgresql', 'public.cdr', cdr_db.SPALTEN)
        self.assertIsInstance(pg, sql.Composed)
        verbindung = self._pg_test_verbindung('UTC')
        self.assertEqual(pg.as_string(verbindung), PG_TEXT)
        self.assertEqual(cdr_db.SPALTEN_FREEPBX, cdr_db.SPALTEN + ('did',))
        self.assertEqual(cdr_db.spalten_fuer('freepbx'), cdr_db.SPALTEN_FREEPBX)
        self.assertEqual(cdr_db.spalten_fuer('asterisk'), cdr_db.SPALTEN)
        self.assertEqual((cdr_db.CDR_MAX_ZEILEN, cdr_db.CDR_TIMEOUT, cdr_db.VERBINDEN_TIMEOUT), (50_000, 15, 5))
        # der Server bricht vor dem read_timeout des Clients ab (kein Wettlauf 2013 gegen 1969/3024)
        self.assertEqual(cdr_db.CDR_SERVER_LIMIT, 12)
        self.assertLess(cdr_db.CDR_SERVER_LIMIT, cdr_db.CDR_TIMEOUT)

    def test_bezeichner_abgelehnt(self):
        verbindung = FakeVerbindung()
        for tabelle in ('cdr`; drop', 'a.b.c', 'cdr\n', 'cdr"', '1cdr', '', None, 'a' * 64):
            for typ in ('mysql', 'postgresql'):
                with self.subTest(tabelle=tabelle, typ=typ):
                    with self.assertRaises(ValueError):
                        cdr_db.abfrage(typ, tabelle, cdr_db.SPALTEN)
                    with self.assertRaises(ValueError):
                        cdr_db.zeilen_lesen(verbindung, typ, tabelle, cdr_db.SPALTEN,
                                            datetime(2026, 7, 1), datetime(2026, 7, 2))
                    with self.assertRaises(ValueError):
                        cdr_db.pruefen(verbindung, typ, tabelle, cdr_db.SPALTEN)
        # Spalten nur aus der Positivliste, Typ nur mysql/postgresql
        with self.assertRaises(ValueError):
            cdr_db.abfrage('mysql', 'cdr', ('calldate', 'password'))
        with self.assertRaises(ValueError):
            cdr_db.abfrage('sqlite', 'cdr', cdr_db.SPALTEN)
        self.assertEqual(verbindung.cursor_aufrufe, 0)
        # Zeitzone nur aus der Liste: vor jeder Verbindung abgelehnt
        with patch.object(cdr_db, '_pg_connect', side_effect=AssertionError('keine Verbindung')):
            with self.assertRaises(ValueError):
                cdr_db.verbinden('postgresql', '127.0.0.1', 'localhost', 5432, 'cdr', 'x', 'y', False, None,
                                 'UTC -c default_transaction_read_only=off')

    # --- PostgreSQL echt (TEMP TABLE in eigener Verbindung) ---

    def test_pg_echt_mit_temp_table(self):
        self.anlage.write({'asterisk_cdr_typ': 'postgresql', 'asterisk_cdr_port': 5432})
        verbindung = self._pg_test_verbindung('Europe/Berlin')
        with verbindung.cursor() as cursor:
            cursor.execute(f'CREATE TEMP TABLE cdr (calldate timestamp, {PG_SPALTEN})')
            # Ortszeit Berlin (Sommer, +2 h), absichtlich unsortiert eingefügt
            for calldate, src, sequence in (('2026-07-01 10:30:00', '1002', 2), ('2026-07-01 11:30:00', '1003', 3),
                                            ('2026-07-01 10:00:00', '1001', 1)):
                cursor.execute('INSERT INTO cdr (calldate, src, linkedid, sequence, duration) VALUES (%s, %s, %s, %s, 5)',
                               (calldate, src, f'l{sequence}', sequence))
        huelle = OhneSchliessen(verbindung)
        zeilen = self._lesen(huelle, datetime(2026, 7, 1, 8, 0), datetime(2026, 7, 1, 9, 0))
        self.assertEqual([z['src'] for z in zeilen], ['1001', '1002'])
        self.assertEqual([z['zeit_utc'] for z in zeilen], [datetime(2026, 7, 1, 8, 0), datetime(2026, 7, 1, 8, 30)])
        self.assertEqual([z['zeit_utc_alt'] for z in zeilen], [None, None])
        self.assertEqual(zeilen[0]['duration'], 5)
        self.assertIn('did', zeilen[0])
        self.assertEqual(huelle.geschlossen, 1)

    def test_pg_timestamptz(self):
        """``timestamptz`` comes back with its zone: converted to UTC, neither shifted nor doubled."""
        self.anlage.write({'asterisk_cdr_typ': 'postgresql', 'asterisk_cdr_port': 5432})
        verbindung = self._pg_test_verbindung('Europe/Berlin')
        with verbindung.cursor() as cursor:
            cursor.execute(f'CREATE TEMP TABLE cdr (calldate timestamptz, {PG_SPALTEN})')
            for calldate, sequence in (('2026-07-01 10:00:00+02', 1), ('2026-07-01 09:59:59+02', 2),
                                       ('2026-07-01 11:00:01+02', 3)):
                cursor.execute('INSERT INTO cdr (calldate, sequence) VALUES (%s, %s)', (calldate, sequence))
        zeilen = self._lesen(OhneSchliessen(verbindung), datetime(2026, 7, 1, 8, 0), datetime(2026, 7, 1, 9, 0))
        self.assertEqual(len(zeilen), 1)
        self.assertEqual(zeilen[0]['zeit_utc'], datetime(2026, 7, 1, 8, 0))
        self.assertIsNone(zeilen[0]['zeit_utc_alt'])

    def test_pg_sitzung_nur_lesend(self):
        info = odoo.sql_db.connection_info_for(self.env.cr.dbname)[1]
        if not info.get('host'):
            self.skipTest("Test-Datenbank ohne TCP-Host")
        port = int(info.get('port') or 5432)
        adresse = socket.getaddrinfo(info['host'], port, type=socket.SOCK_STREAM)[0][4][0]
        verbindung = cdr_db.verbinden('postgresql', adresse, info['host'], port, info['database'], info['user'],
                                      info.get('password') or '', False, None, 'Europe/Berlin')
        self.addCleanup(cdr_db.schliessen, verbindung)
        with verbindung.cursor() as cursor:
            cursor.execute('SELECT 1')
            self.assertEqual(cursor.fetchone(), (1,))
            cursor.execute('SHOW TimeZone')
            self.assertEqual(cursor.fetchone(), ('Europe/Berlin',))
            cursor.execute('SHOW statement_timeout')
            self.assertEqual(cursor.fetchone(), ('15s',))
            cursor.execute('SHOW application_name')
            self.assertEqual(cursor.fetchone(), ('wb_voip_asterisk',))
            with self.assertRaises(psycopg2.errors.ReadOnlySqlTransaction):
                cursor.execute('CREATE TEMP TABLE x (a int)')

    # --- Zeit ---

    def test_naive_ortszeit(self):
        roh = [zeile(datetime(2026, 7, 1, 10, 0), src='1001')]
        zeilen = self._lesen(FakeVerbindung(roh), datetime(2026, 7, 1, 7, 0), datetime(2026, 7, 1, 11, 0))
        self.assertEqual(zeilen[0]['zeit_utc'], datetime(2026, 7, 1, 8, 0))
        self.assertIsNone(zeilen[0]['zeit_utc_alt'])
        self.anlage.write({'asterisk_tz': 'UTC'})
        verbindung = FakeVerbindung(roh)
        zeilen = self._lesen(verbindung, datetime(2026, 7, 1, 7, 0), datetime(2026, 7, 1, 11, 0))
        self.assertEqual(zeilen[0]['zeit_utc'], datetime(2026, 7, 1, 10, 0))
        # Fenstergrenzen gehen als naive Ortszeit hinein
        self.assertEqual(verbindung.ausfuehrungen[0][1][:2], (datetime(2026, 7, 1, 7, 0), datetime(2026, 7, 1, 11, 0)))
        self.anlage.write({'asterisk_tz': 'Europe/Berlin'})
        verbindung = FakeVerbindung(roh)
        self._lesen(verbindung, datetime(2026, 7, 1, 7, 0), datetime(2026, 7, 1, 11, 0))
        self.assertEqual(verbindung.ausfuehrungen[0][1][:2], (datetime(2026, 7, 1, 9, 0), datetime(2026, 7, 1, 13, 0)))
        # Zeilen außerhalb des UTC-Fensters fallen weg
        self.assertEqual(self._lesen(FakeVerbindung(roh), datetime(2026, 7, 1, 8, 0, 1), datetime(2026, 7, 1, 9)), [])

    def test_rueckstellstunde(self):
        roh = [zeile(datetime(2026, 10, 25, 2, 30, 10), src='1001')]
        verbindung = FakeVerbindung(roh)
        zeilen = self._lesen(verbindung, datetime(2026, 10, 25, 0, 0), datetime(2026, 10, 25, 2, 0))
        self.assertEqual(zeilen[0]['zeit_utc'], datetime(2026, 10, 25, 0, 30, 10))
        self.assertEqual(zeilen[0]['zeit_utc_alt'], datetime(2026, 10, 25, 1, 30, 10))
        von, bis = verbindung.ausfuehrungen[0][1][:2]
        self.assertLessEqual(von, datetime(2026, 10, 25, 2, 30, 10))
        self.assertGreaterEqual(bis, datetime(2026, 10, 25, 2, 30, 10))
        # Fenster ganz in der doppelten Stunde (02:45 Sommerzeit bis 02:15 Winterzeit): die Ortszeit-Grenzen
        # kehren sich nicht um, die Zeile aus dem zweiten Durchlauf kommt über ``zeit_utc_alt``
        roh = [zeile(datetime(2026, 10, 25, 2, 5), src='zweiter'), zeile(datetime(2026, 10, 25, 2, 50), src='erster')]
        verbindung = FakeVerbindung(roh)
        zeilen = self._lesen(verbindung, datetime(2026, 10, 25, 0, 45), datetime(2026, 10, 25, 1, 15))
        von, bis = verbindung.ausfuehrungen[0][1][:2]
        self.assertLessEqual(von, datetime(2026, 10, 25, 2, 0))
        self.assertGreaterEqual(bis, datetime(2026, 10, 25, 2, 59, 59))
        self.assertEqual({z['src'] for z in zeilen}, {'zweiter', 'erster'})
        zweiter = next(z for z in zeilen if z['src'] == 'zweiter')
        self.assertEqual(zweiter['zeit_utc_alt'], datetime(2026, 10, 25, 1, 5))

    # --- Grenzen und Fehler ---

    def test_zu_viele(self):
        roh = [zeile(datetime(2026, 7, 1, 10, 0))] * (cdr_db.CDR_MAX_ZEILEN + 1)
        verbindung = FakeVerbindung(roh)
        with self.assertRaises(AsteriskZuVieleAnrufe) as fehler:
            self._lesen(verbindung, datetime(2026, 7, 1, 7, 0), datetime(2026, 7, 1, 11, 0))
        self.assertIsInstance(fehler.exception, AdapterZuVieleAnfragen)
        self.assertEqual(verbindung.ausfuehrungen[0][1][2], cdr_db.CDR_MAX_ZEILEN + 1)
        self.assertEqual(verbindung.geschlossen, 1)
        # genau die Grenze geht
        verbindung = FakeVerbindung(roh[:cdr_db.CDR_MAX_ZEILEN])
        self.assertEqual(len(self._lesen(verbindung, datetime(2026, 7, 1, 7), datetime(2026, 7, 1, 11))),
                         cdr_db.CDR_MAX_ZEILEN)

    def test_ohne_pymysql(self):
        """PyMySQL missing: module loads, keys work, no call list, the connection test names the package."""
        with patch.object(cdr_db, 'find_spec', return_value=None), patch.dict(sys.modules, {'pymysql': None}):
            self.assertFalse(cdr_db.treiber_vorhanden('mysql'))
            self.assertTrue(cdr_db.treiber_vorhanden('postgresql'))
            faehig = self.api._faehigkeiten(self.anlage)
            self.assertNotIn('anrufliste', faehig)
            self.assertIn('weiterleitung', faehig)
            with self.assertRaises(AsteriskFehler) as fehler:
                self.api._verbindung_testen(self.anlage)
            self.assertIn('PyMySQL', str(fehler.exception))
            self.assertTrue(str(fehler.exception).startswith('AMI connected, 4 endpoints.'))
            with self.assertRaises(AsteriskFehler) as fehler:
                self.api._cdr_lesen(self.anlage, datetime(2026, 7, 1, 7), datetime(2026, 7, 1, 11))
            self.assertIn('PyMySQL', str(fehler.exception))
            # das Modul lädt ohne PyMySQL (eigene Kopie, ``import pymysql`` würde hier scheitern)
            spec = importlib.util.spec_from_file_location('wb_voip_asterisk_cdr_db_kopie', cdr_db.__file__)
            kopie = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(kopie)
            self.assertEqual(kopie.SPALTEN, cdr_db.SPALTEN)
        # kein Import von pymysql auf Modulebene
        with open(cdr_db.__file__, encoding='utf-8') as datei:
            baum = ast.parse(datei.read())
        for knoten in baum.body:
            if isinstance(knoten, ast.Import):
                self.assertNotIn('pymysql', [n.name for n in knoten.names])
            if isinstance(knoten, ast.ImportFrom):
                self.assertNotEqual(knoten.module, 'pymysql')
        # Fähigkeit nur mit Treiber, Konfiguration und Amtsleitungen
        self.anlage.write({'asterisk_cdr_typ': 'postgresql', 'asterisk_cdr_port': 5432,
                           'asterisk_cdr_passwort': CDR_PASSWORT})
        self.assertIn('anrufliste', self.api._faehigkeiten(self.anlage))
        self.anlage.write({'asterisk_amtsleitungen': False})
        self.assertNotIn('anrufliste', self.api._faehigkeiten(self.anlage))
        self.anlage.write({'asterisk_amtsleitungen': 'amt1', 'asterisk_cdr_passwort': False})
        self.assertNotIn('anrufliste', self.api._faehigkeiten(self.anlage))

    def test_mysql_parameter(self):
        self.anlage.write({'asterisk_cdr_tls': True, 'asterisk_cdr_tls_ca': PEM,
                           'asterisk_cdr_passwort': CDR_PASSWORT})
        roh = [zeile(datetime(2026, 7, 1, 10, 0), src='1001')]
        verbindung = FakeVerbindung(roh)
        modul = fake_pymysql(verbindung)
        with patch.dict(sys.modules, {'pymysql': modul}):
            self.assertIn('anrufliste', self.api._faehigkeiten(self.anlage))
            zeilen = self.api._cdr_lesen(self.anlage, datetime(2026, 7, 1, 7), datetime(2026, 7, 1, 11))
        self.assertEqual([z['src'] for z in zeilen], ['1001'])
        kwargs, ca, modus = modul.aufrufe[0]
        self.assertEqual(kwargs['init_command'], 'SET SESSION TRANSACTION READ ONLY')
        self.assertEqual((kwargs['connect_timeout'], kwargs['read_timeout'], kwargs['write_timeout']), (5, 15, 5))
        self.assertIs(kwargs['autocommit'], True)
        self.assertEqual(kwargs['charset'], 'utf8mb4')
        self.assertEqual(kwargs['database'], 'asteriskcdrdb')
        self.assertEqual(kwargs['password'], CDR_PASSWORT)
        self.assertIs(kwargs['ssl']['check_hostname'], True)
        # TLS prüft den Namen: verbunden wird über den Namen (bekannte Grenze: Rebinding-Fenster)
        self.assertEqual(kwargs['host'], 'localhost')
        # CA in einer Temp-Datei 0600, danach gelöscht
        self.assertEqual(modus, 0o600)
        self.assertFalse(os.path.exists(ca))
        self.assertEqual(verbindung.ausfuehrungen[0], ('SET SESSION max_statement_time = 12', None))
        self.assertEqual(modul.anmeldungen, [{'ssl': True}])
        text, parameter = verbindung.ausfuehrungen[1]
        self.assertIsInstance(parameter, tuple)
        self.assertEqual(text.count('%s'), 3)
        self.assertNotIn('2026', text)
        self.assertIn('FROM `cdr` WHERE', text)
        self.assertTrue(text.endswith('ORDER BY `calldate`, `sequence` LIMIT %s'))
        self.assertIn('`did`', text)
        self.assertEqual(parameter, (datetime(2026, 7, 1, 9), datetime(2026, 7, 1, 13), cdr_db.CDR_MAX_ZEILEN + 1))
        self.assertEqual(verbindung.geschlossen, 1)
        # ohne TLS: kein ssl, verbunden wird mit der geprüften IP
        self.anlage.write({'asterisk_cdr_tls': False, 'asterisk_cdr_tls_ca': False,
                           'asterisk_cdr_passwort': CDR_PASSWORT})
        modul = fake_pymysql(FakeVerbindung())
        with patch.dict(sys.modules, {'pymysql': modul}):
            meldung = self.api._verbindung_testen(self.anlage)
        self.assertEqual(meldung, 'AMI connected, 4 endpoints. Call list readable.')
        kwargs = modul.aufrufe[0][0]
        self.assertIsNone(kwargs['ssl'])
        self.assertIn(kwargs['host'], ('127.0.0.1', '::1'))

    def test_pruefen(self):
        verbindung = FakeVerbindung()
        self.assertIsNone(cdr_db.pruefen(verbindung, 'mysql', 'cdr', cdr_db.SPALTEN))
        text, parameter = verbindung.ausfuehrungen[0]
        self.assertTrue(text.startswith('SELECT `calldate`'))
        self.assertEqual(parameter[2], 0)
        # Prüfung über die echte PostgreSQL-Verbindung: fehlende Spalte ist ein Abfragefehler
        self.anlage.write({'asterisk_cdr_typ': 'postgresql', 'asterisk_cdr_port': 5432})
        pg = self._pg_test_verbindung('Europe/Berlin')
        with pg.cursor() as cursor:
            cursor.execute('CREATE TEMP TABLE cdr (calldate timestamp, src varchar)')
        with self.assertRaises(cdr_db.CdrFehler) as fehler:
            cdr_db.pruefen(pg, 'postgresql', 'cdr', cdr_db.SPALTEN)
        self.assertEqual(fehler.exception.art, 'abfrage')
        self.assertIsNone(fehler.exception.__context__)

    def test_db_fehler_ohne_geheimnis(self):
        """Driver texts name user and host: neither reaches the message nor the log."""
        self.anlage.write({'asterisk_cdr_benutzer': FREMD_BENUTZER, 'asterisk_cdr_passwort': CDR_PASSWORT})
        verboten = (FREMD_BENUTZER, FREMD_IP, CDR_PASSWORT, 'Access denied')

        def pruefe(fehler, protokoll, text):
            self.assertIsInstance(fehler, UserError)
            self.assertEqual(str(fehler), text)
            self.assertIsNone(fehler.__context__)
            self.assertIsNone(fehler.__cause__)
            for wert in verboten:
                self.assertNotIn(wert, str(fehler))
                self.assertNotIn(wert, '\n'.join(protokoll.output))

        # Anmeldung abgelehnt (MySQL 1045)
        modul = fake_pymysql(fehler=lambda m: m.OperationalError(1045, ZUGRIFF_VERWEIGERT))
        with patch.dict(sys.modules, {'pymysql': modul}), self.assertLogs(LOGGER_MODUL, 'WARNING') as protokoll, \
                self.assertRaises(AsteriskFehler) as fehler:
            self.api._cdr_lesen(self.anlage, datetime(2026, 7, 1, 7), datetime(2026, 7, 1, 11))
        pruefe(fehler.exception, protokoll, 'The CDR database rejects the login.')
        self.assertNotIsInstance(fehler.exception, AdapterNichtErreichbar)
        # Netz (MySQL 2003): nicht erreichbar
        modul = fake_pymysql(fehler=lambda m: m.OperationalError(
            2003, f"Can't connect to MySQL server on '{FREMD_IP}' ([Errno 111] Connection refused)"))
        with patch.dict(sys.modules, {'pymysql': modul}), self.assertLogs(LOGGER_MODUL, 'WARNING') as protokoll, \
                self.assertRaises(AdapterNichtErreichbar) as fehler:
            self.api._cdr_lesen(self.anlage, datetime(2026, 7, 1, 7), datetime(2026, 7, 1, 11))
        pruefe(fehler.exception, protokoll, 'The CDR database is unreachable.')
        # Abfrage abgelehnt (SELECT-Recht fehlt), Verbindung trotzdem geschlossen
        verbindung = FakeVerbindung()
        modul = fake_pymysql(verbindung)
        verbindung.fehler_bei_abfrage = modul.OperationalError(
            1142, f"SELECT command denied to user '{FREMD_BENUTZER}'@'{FREMD_IP}' for table 'cdr'")
        with patch.dict(sys.modules, {'pymysql': modul}), self.assertLogs(LOGGER_MODUL, 'WARNING') as protokoll, \
                self.assertRaises(AsteriskFehler) as fehler:
            self.api._cdr_lesen(self.anlage, datetime(2026, 7, 1, 7), datetime(2026, 7, 1, 11))
        pruefe(fehler.exception, protokoll,
               'The CDR table cannot be read (table, columns or SELECT permission).')
        self.assertEqual(verbindung.geschlossen, 1)
        # über „Verbindung testen“: Meldung ohne Benutzer, Host und Passwort
        modul = fake_pymysql(fehler=lambda m: m.OperationalError(1045, ZUGRIFF_VERWEIGERT))
        with patch.dict(sys.modules, {'pymysql': modul}), self.assertLogs(LOGGER_MODUL, 'WARNING') as protokoll:
            params = self.anlage.with_user(self.user_manager).action_asterisk_testen()['params']
        self.assertEqual(params['type'], 'danger')
        self.assertEqual(params['message'],
                         'AMI connected, 4 endpoints. Call list not readable: The CDR database rejects the login.')
        # PostgreSQL: Anmeldefehler aus libpq
        self.anlage.write({'asterisk_cdr_typ': 'postgresql', 'asterisk_cdr_port': 5432,
                           'asterisk_cdr_passwort': CDR_PASSWORT})
        pg_fehler = psycopg2.OperationalError(
            f'connection to server at "localhost" ({FREMD_IP}), port 5432 failed: FATAL:  password authentication '
            f'failed for user "{FREMD_BENUTZER}"')
        with patch.object(cdr_db, '_pg_connect', side_effect=pg_fehler), \
                self.assertLogs(LOGGER_MODUL, 'WARNING') as protokoll, self.assertRaises(AsteriskFehler) as fehler:
            self.api._cdr_lesen(self.anlage, datetime(2026, 7, 1, 7), datetime(2026, 7, 1, 11))
        verboten = (FREMD_BENUTZER, FREMD_IP, CDR_PASSWORT, 'password authentication')
        pruefe(fehler.exception, protokoll, 'The CDR database rejects the login.')

    def test_cdr_ziel_gesperrt(self):
        self.anlage.write({'asterisk_cdr_typ': 'postgresql', 'asterisk_cdr_host': '169.254.169.254',
                           'asterisk_cdr_passwort': CDR_PASSWORT})
        with patch.object(cdr_db, '_pg_connect', side_effect=AssertionError('keine Verbindung')), \
                self.assertRaises(AsteriskFehler) as fehler:
            self.api._cdr_lesen(self.anlage, datetime(2026, 7, 1, 7), datetime(2026, 7, 1, 11))
        self.assertEqual(str(fehler.exception), 'The CDR database address is not allowed.')
        self.assertNotIsInstance(fehler.exception, AdapterNichtErreichbar)

    # --- Nachbesserung Review 1 ---

    def test_mysql_tls_nicht_abschaltbar(self):
        """Greeting without CLIENT.SSL while TLS is required: error, no login data sent (no downgrade)."""
        self.anlage.write({'asterisk_cdr_tls': True, 'asterisk_cdr_tls_ca': PEM, 'asterisk_cdr_passwort': CDR_PASSWORT})
        verbindung = FakeVerbindung()
        modul = fake_pymysql(verbindung, mit_tls=False)
        with patch.dict(sys.modules, {'pymysql': modul}), self.assertLogs(LOGGER_MODUL, 'WARNING'), \
                self.assertRaises(AsteriskFehler) as fehler:
            self.api._cdr_lesen(self.anlage, datetime(2026, 7, 1, 7), datetime(2026, 7, 1, 11))
        self.assertEqual(str(fehler.exception), 'TLS to the CDR database failed (not offered or certificate not valid).')
        self.assertNotIsInstance(fehler.exception, AdapterNichtErreichbar)
        self.assertIsNone(fehler.exception.__context__)
        self.assertEqual(modul.anmeldungen, [])
        self.assertEqual(verbindung.ausfuehrungen, [])
        self.assertFalse(os.path.exists(modul.aufrufe[0][1]))
        # mit TLS-Angebot: angemeldet
        modul = fake_pymysql(FakeVerbindung(), mit_tls=True)
        with patch.dict(sys.modules, {'pymysql': modul}):
            self.api._cdr_lesen(self.anlage, datetime(2026, 7, 1, 7), datetime(2026, 7, 1, 11))
        self.assertEqual(modul.anmeldungen, [{'ssl': True}])
        # TLS aus: ein Server ohne TLS ist erlaubt
        self.anlage.write({'asterisk_cdr_tls': False, 'asterisk_cdr_tls_ca': False,
                           'asterisk_cdr_passwort': CDR_PASSWORT})
        modul = fake_pymysql(FakeVerbindung(), mit_tls=False)
        with patch.dict(sys.modules, {'pymysql': modul}):
            self.api._cdr_lesen(self.anlage, datetime(2026, 7, 1, 7), datetime(2026, 7, 1, 11))
        self.assertEqual(modul.anmeldungen, [{'ssl': False}])

    def test_mysql_tls_zertifikat_fehler(self):
        """Certificate/handshake failure inside PyMySQL's OperationalError: kind ``tls``, not ``netz``.

        Seen in the lab: CA not trusted gave "unreachable" (retryable). The text names no host.
        """
        self.anlage.write({'asterisk_cdr_tls': True, 'asterisk_cdr_tls_ca': PEM, 'asterisk_cdr_passwort': CDR_PASSWORT})
        zeitraum = (datetime(2026, 7, 1, 7), datetime(2026, 7, 1, 11))

        def mit_original(original):
            def fehler(modul):
                exc = modul.OperationalError(2003, f"Can't connect to MySQL server on '{FREMD_IP}' ({original})")
                exc.original_exception = original  # wie PyMySQL in ``connect``
                return exc
            return fehler

        def nur_kontext(modul):
            try:
                raise ssl.SSLError(1, '[SSL: WRONG_VERSION_NUMBER] wrong version number')
            except ssl.SSLError:
                return _aus_except(modul)

        def _aus_except(modul):
            try:
                raise modul.OperationalError(2003, f"Can't connect to MySQL server on '{FREMD_IP}'")
            except modul.OperationalError as exc:
                return exc

        for name, fehler in (
                ('zertifikat', mit_original(ssl.SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED]'))),
                ('handshake', mit_original(ssl.SSLError(1, '[SSL: SSLV3_ALERT_HANDSHAKE_FAILURE]'))),
                ('kontext', nur_kontext)):
            modul = fake_pymysql(fehler=fehler)
            with self.subTest(fall=name), patch.dict(sys.modules, {'pymysql': modul}), \
                    self.assertLogs(LOGGER_MODUL, 'WARNING') as logs, self.assertRaises(AsteriskFehler) as fehler_:
                self.api._cdr_lesen(self.anlage, *zeitraum)
            self.assertEqual(str(fehler_.exception),
                             'TLS to the CDR database failed (not offered or certificate not valid).')
            self.assertNotIsInstance(fehler_.exception, AdapterNichtErreichbar)
            self.assertIn('tls', '\n'.join(logs.output))
            self.assertNotIn(FREMD_IP, '\n'.join(logs.output))
        # ein gewöhnlicher Netzfehler bleibt ``netz``
        modul = fake_pymysql(fehler=mit_original(ConnectionRefusedError(111, 'Connection refused')))
        with patch.dict(sys.modules, {'pymysql': modul}), self.assertLogs(LOGGER_MODUL, 'WARNING'), \
                self.assertRaises(AdapterNichtErreichbar):
            self.api._cdr_lesen(self.anlage, *zeitraum)
        # beim Lesen (nach dem Verbinden) entscheidet ``_art`` nie auf ``tls``
        exc = modul.OperationalError(2013, 'Lost connection')
        exc.original_exception = ssl.SSLEOFError(8, 'EOF')
        with patch.dict(sys.modules, {'pymysql': modul}):
            self.assertEqual(cdr_db._art('mysql', exc, beim_verbinden=False), 'netz')
            self.assertEqual(cdr_db._art('mysql', exc, beim_verbinden=True), 'tls')

    def test_mysql_zeitlimit(self):
        zeitraum = (datetime(2026, 7, 1, 7), datetime(2026, 7, 1, 11))
        # MySQL: Millisekunden
        verbindung = FakeVerbindung()
        with patch.dict(sys.modules, {'pymysql': fake_pymysql(verbindung, server_version='8.0.36')}):
            self.api._cdr_lesen(self.anlage, *zeitraum)
        self.assertEqual(verbindung.ausfuehrungen[0], ('SET SESSION max_execution_time = 12000', None))
        # unbekannte Variable: ignoriert, die Abfrage läuft
        verbindung = FakeVerbindung([zeile(datetime(2026, 7, 1, 10), src='1001')])
        modul = fake_pymysql(verbindung)
        verbindung.fehler_bei_set = modul.OperationalError(1193, "Unknown system variable")
        with patch.dict(sys.modules, {'pymysql': modul}):
            self.assertEqual(len(self.api._cdr_lesen(self.anlage, *zeitraum)), 1)
        # anderer Fehler beim SET: Verbindung geschlossen, fester Text
        verbindung = FakeVerbindung()
        modul = fake_pymysql(verbindung)
        verbindung.fehler_bei_set = modul.OperationalError(2013, f"Lost connection to '{FREMD_IP}'")
        with patch.dict(sys.modules, {'pymysql': modul}), self.assertLogs(LOGGER_MODUL, 'WARNING'), \
                self.assertRaises(AdapterNichtErreichbar):
            self.api._cdr_lesen(self.anlage, *zeitraum)
        # netz: jede Adresse von localhost wird versucht, jede geöffnete Verbindung geschlossen
        self.assertEqual(verbindung.geschlossen, len(modul.aufrufe))
        self.assertGreaterEqual(verbindung.geschlossen, 1)
        # Server bricht die Abfrage ab (Zeitlimit): kleineres Fenster
        for nummer in (1969, 3024):
            verbindung = FakeVerbindung()
            modul = fake_pymysql(verbindung)
            verbindung.fehler_bei_abfrage = modul.OperationalError(nummer, "Query execution was interrupted")
            with self.subTest(nummer=nummer), patch.dict(sys.modules, {'pymysql': modul}), \
                    self.assertLogs(LOGGER_MODUL, 'WARNING'), self.assertRaises(AsteriskZuVieleAnrufe):
                self.api._cdr_lesen(self.anlage, *zeitraum)
        # Lesezeit überschritten (Verbindung verloren): nicht erreichbar, nicht halbieren
        verbindung = FakeVerbindung()
        modul = fake_pymysql(verbindung)
        verbindung.fehler_bei_abfrage = modul.OperationalError(2013, "Lost connection to MySQL server during query")
        with patch.dict(sys.modules, {'pymysql': modul}), self.assertLogs(LOGGER_MODUL, 'WARNING'), \
                self.assertRaises(AdapterNichtErreichbar) as fehler:
            self.api._cdr_lesen(self.anlage, *zeitraum)
        self.assertNotIsInstance(fehler.exception, AdapterZuVieleAnfragen)

    def test_pg_zeitlimit_halbiert(self):
        self.anlage.write({'asterisk_cdr_typ': 'postgresql', 'asterisk_cdr_port': 5432})
        verbindung = FakeVerbindung(fehler_bei_abfrage=psycopg2.errors.QueryCanceled('canceling statement'))
        with self.assertLogs(LOGGER_MODUL, 'WARNING'), self.assertRaises(AsteriskZuVieleAnrufe):
            self._lesen(verbindung, datetime(2026, 7, 1, 7), datetime(2026, 7, 1, 11))
        self.assertEqual(verbindung.geschlossen, 1)

    def test_pg_sqlstate(self):
        def fehler(code, text='x'):
            klasse = type('PgFehler', (psycopg2.OperationalError,), {'pgcode': code})
            return klasse(text)
        for code, art in (('28P01', 'anmeldung'), ('28000', 'anmeldung'), ('3D000', 'anmeldung'),
                          ('57P03', 'netz'), ('53300', 'netz'), ('57014', 'zu_viele'), ('42501', 'abfrage')):
            with self.subTest(code=code):
                # SQLSTATE vor den Wörtern der Meldung
                self.assertEqual(cdr_db._art('postgresql', fehler(code, 'password'), beim_verbinden=True), art)
        # ohne SQLSTATE: Wörter als Rückfall
        self.assertEqual(cdr_db._art('postgresql', fehler(None, 'password authentication failed'), True),
                         'anmeldung')
        self.assertEqual(cdr_db._art('postgresql', fehler(None, 'Connection refused'), True), 'netz')

    def test_pg_verbindungsparameter(self):
        verbindung = FakeVerbindung()
        aufrufe = []

        def connect(**werte):
            aufrufe.append(werte)
            return verbindung
        with patch.object(cdr_db, '_pg_connect', side_effect=connect):
            ergebnis = cdr_db.verbinden('postgresql', '192.0.2.10', 'cdr.example.invalid', 5432, 'asteriskcdrdb',
                                        'odoo_cdr', CDR_PASSWORT, False, None, 'Europe/Berlin')
        self.assertIs(ergebnis, verbindung)
        werte = aufrufe[0]
        self.assertEqual({k: werte[k] for k in cdr_db.PG_TCP},
                         {'tcp_user_timeout': 15000, 'keepalives': 1, 'keepalives_idle': 5,
                          'keepalives_interval': 5, 'keepalives_count': 2})
        self.assertEqual((werte['hostaddr'], werte['host'], werte['sslmode']),
                         ('192.0.2.10', 'cdr.example.invalid', 'disable'))
        # set_session scheitert: Verbindung geschlossen, Fehler weitergereicht
        verbindung = FakeVerbindung()
        verbindung.fehler_bei_session = psycopg2.OperationalError('server closed the connection')
        with patch.object(cdr_db, '_pg_connect', return_value=verbindung), self.assertLogs(LOGGER_MODUL, 'WARNING'), \
                self.assertRaises(cdr_db.CdrFehler) as fehler:
            cdr_db.verbinden('postgresql', '192.0.2.10', 'cdr.example.invalid', 5432, 'asteriskcdrdb',
                             'odoo_cdr', CDR_PASSWORT, False, None, 'Europe/Berlin')
        self.assertEqual(fehler.exception.art, 'netz')
        self.assertEqual(verbindung.geschlossen, 1)

    def test_fruehjahrsluecke(self):
        """A naive time in the spring gap has no second occurrence."""
        roh = [zeile(datetime(2026, 3, 29, 2, 30), src='luecke')]
        zeilen = self._lesen(FakeVerbindung(roh), datetime(2026, 3, 29, 0, 0), datetime(2026, 3, 29, 2, 0))
        self.assertEqual(len(zeilen), 1)
        self.assertIsNone(zeilen[0]['zeit_utc_alt'])
        zeit_utc, alt = WbVoipAsterisk._cdr_zeiten(datetime(2026, 3, 29, 2, 30), ZoneInfo('Europe/Berlin'))
        self.assertIsNone(alt)
        self.assertIn(zeit_utc, (datetime(2026, 3, 29, 0, 30), datetime(2026, 3, 29, 1, 30)))

    def test_ungueltige_einrichtung_fester_text(self):
        with patch.object(cdr_db, 'spalten_fuer', return_value=('calldate', 'password')), \
                self.assertLogs(LOGGER_MODUL, 'WARNING'), self.assertRaises(AsteriskFehler) as fehler:
            self._lesen(FakeVerbindung(), datetime(2026, 7, 1, 7), datetime(2026, 7, 1, 11))
        self.assertEqual(str(fehler.exception), 'The CDR database is not set up.')
        self.assertIsNone(fehler.exception.__context__)
        modul = fake_pymysql(FakeVerbindung())
        with patch.object(cdr_db, 'spalten_fuer', return_value=('calldate', 'password')), \
                patch.dict(sys.modules, {'pymysql': modul}), self.assertLogs(LOGGER_MODUL, 'WARNING'), \
                self.assertRaises(AsteriskFehler) as fehler:
            self.api._verbindung_testen(self.anlage)
        self.assertEqual(str(fehler.exception),
                         'AMI connected, 4 endpoints. Call list not readable: The CDR database is not set up.')

    # --- Verbindung testen: CDR-Teil auch ohne AMI ---

    def _cdr_scheitert(self):
        return patch.object(WbVoipAsterisk, '_cdr_verbinden', autospec=True,
                            side_effect=cdr_db.CdrFehler('anmeldung'))

    def test_testen_cdr_ohne_ami(self):
        """AMI not set up: the call list is still checked; readable counts as success."""
        self.anlage.write({'asterisk_ami_secret': False, 'asterisk_ami_host': False, 'asterisk_ami_benutzer': False})
        verbindung = FakeVerbindung()
        with self._verbinden_durch(verbindung):
            self.assertEqual(self.api._verbindung_testen(self.anlage),
                             'AMI: Asterisk is not set up. Call list readable.')
            params = self.anlage.with_user(self.user_manager).action_asterisk_testen()['params']
        self.assertEqual((params['type'], params['message']),
                         ('success', 'AMI: Asterisk is not set up. Call list readable.'))
        # Prüfabfrage mit LIMIT 0, Verbindung geschlossen; die Anlage bekam keine AMI-Aktion
        self.assertEqual(verbindung.ausfuehrungen[0][1][2], 0)
        self.assertEqual(verbindung.geschlossen, 2)
        self.assertEqual(self.aktionen(), [])
        # Anrufliste nicht lesbar: Fehler mit beiden Teilen
        with self._cdr_scheitert(), self.assertRaises(AsteriskFehler) as fehler:
            self.api._verbindung_testen(self.anlage)
        self.assertEqual(str(fehler.exception), 'AMI: Asterisk is not set up. Call list not readable: '
                                                'The CDR database rejects the login.')
        self.assertIsNone(fehler.exception.__context__)

    def test_testen_cdr_trotz_ami_fehler(self):
        """AMI fails: the call list is checked anyway and the message names both parts."""
        self.fake.stoerungen.add('login_falsch')
        with self._verbinden_durch(FakeVerbindung()):
            with self.assertRaises(AsteriskFehler) as fehler:
                self.api._verbindung_testen(self.anlage)
            self.assertEqual(str(fehler.exception), 'AMI: Asterisk rejects the AMI login. Call list readable.')
            self.assertIsNone(fehler.exception.__context__)
            params = self.anlage.with_user(self.user_manager).action_asterisk_testen()['params']
        self.assertEqual((params['type'], params['message']),
                         ('danger', 'AMI: Asterisk rejects the AMI login. Call list readable.'))
        with self._cdr_scheitert(), self.assertRaises(AsteriskFehler) as fehler:
            self.api._verbindung_testen(self.anlage)
        meldung = str(fehler.exception)
        self.assertEqual(meldung, 'AMI: Asterisk rejects the AMI login. Call list not readable: '
                                  'The CDR database rejects the login.')
        # feste Texte: weder Host noch Benutzer noch Geheimnis
        for wert in ('localhost', str(self.fake.port), 'odoo_cdr', CDR_PASSWORT, 'geheim'):
            self.assertNotIn(wert, meldung)

    def test_testen_ami_nicht_erreichbar_cdr_lesbar(self):
        """An unreachable AMI keeps its error class (retry semantics) next to a readable call list."""
        with socket.socket() as frei:
            frei.bind(('127.0.0.1', 0))
            port = frei.getsockname()[1]
        self.anlage.write({'asterisk_ami_port': port})
        with self._verbinden_durch(FakeVerbindung()), self.assertRaises(AdapterNichtErreichbar) as fehler:
            self.api._verbindung_testen(self.anlage)
        self.assertEqual(str(fehler.exception), 'AMI: Asterisk is unreachable. Call list readable.')

    def test_cdr_verarbeitungsfehler_nicht_verschluckt(self):
        """A ``ValueError`` of the processing (``arbeit``) propagates; only set-up errors become "not set up"."""
        verbindung = FakeVerbindung()

        def arbeit(_verbindung):
            raise ValueError('Fehler in der Verarbeitung')
        with self._verbinden_durch(verbindung), self.assertRaises(ValueError) as fehler:
            self.api._cdr(self.anlage, arbeit)
        self.assertEqual(str(fehler.exception), 'Fehler in der Verarbeitung')
        self.assertEqual(verbindung.geschlossen, 1)
        # ungültige Einrichtung (Spalten): weiterhin der feste Text, ``arbeit`` läuft nicht
        verbindung = FakeVerbindung()
        with patch.object(cdr_db, 'spalten_fuer', return_value=('calldate', 'password')), \
                self._verbinden_durch(verbindung), self.assertLogs(LOGGER_MODUL, 'WARNING'), \
                self.assertRaises(AsteriskFehler) as fehler:
            self.api._cdr(self.anlage, arbeit)
        self.assertEqual(str(fehler.exception), 'The CDR database is not set up.')
        self.assertEqual((verbindung.ausfuehrungen, verbindung.geschlossen), ([], 1))
        # ungültige Zeitzone beim Verbinden: ebenso
        with patch.object(cdr_db, 'verbinden', side_effect=ValueError('invalid time zone')), \
                patch.object(cdr_db, 'treiber_vorhanden', return_value=True), \
                self.assertLogs(LOGGER_MODUL, 'WARNING'), self.assertRaises(AsteriskFehler) as fehler:
            self.api._cdr(self.anlage, arbeit)
        self.assertEqual(str(fehler.exception), 'The CDR database is not set up.')

    def test_testen_ami_teilweise_warnung(self):
        """AMI fields partly filled (host and user, no secret) and call list readable: warning, not success."""
        self.anlage.write({'asterisk_ami_secret': False})
        self.assertTrue(self.api._ami_teilweise(self.anlage))
        with self._verbinden_durch(FakeVerbindung()):
            params = self.anlage.with_user(self.user_manager).action_asterisk_testen()['params']
        self.assertEqual((params['type'], params['message']),
                         ('warning', 'AMI: Asterisk is not set up. Call list readable.'))
        # nur der Host fehlt: ebenso
        self.anlage.write({'asterisk_ami_secret': 'x', 'asterisk_ami_host': False})
        self.assertTrue(self.api._ami_teilweise(self.anlage))
        # alles leer oder alles gesetzt: keine Teil-Einrichtung
        self.anlage.write({'asterisk_ami_secret': False, 'asterisk_ami_benutzer': False})
        self.assertFalse(self.api._ami_teilweise(self.anlage))
        self.anlage.write({'asterisk_ami_host': 'localhost', 'asterisk_ami_benutzer': 'odoo', 'asterisk_ami_secret': 'x'})
        self.assertFalse(self.api._ami_teilweise(self.anlage))
