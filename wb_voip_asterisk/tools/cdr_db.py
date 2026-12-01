"""Read-only access to the CDR database of an Asterisk/FreePBX PBX (MySQL/MariaDB or PostgreSQL).

Only ``SELECT`` with parameters; identifiers (table, optionally with schema) are checked
against a strict pattern and quoted. The session is read-only (``default_transaction_read_only``
or ``SET SESSION TRANSACTION READ ONLY``) with short time limits. ``psycopg2`` comes with
Odoo; ``pymysql`` is optional and imported only when a MySQL connection is opened, never when
this module loads. Driver error texts name user, host and database: they never leave this
module, only the kind (``CdrFehler.art``) and the exception type (log).
"""
import contextlib
import importlib
import logging
import os
import re
import ssl
import sys
import tempfile
from datetime import datetime
from importlib.util import find_spec

import psycopg2
import psycopg2.errors
import pytz
from psycopg2 import sql

_logger = logging.getLogger(__name__)

SPALTEN = ('calldate', 'src', 'dst', 'dcontext', 'channel', 'dstchannel', 'lastapp', 'disposition', 'duration',
           'billsec', 'uniqueid', 'linkedid', 'sequence')
# FreePBX schreibt zusätzlich die gewählte Rufnummer (DID) des Amts
SPALTEN_FREEPBX = SPALTEN + ('did',)
CDR_MAX_ZEILEN = 50_000
CDR_TIMEOUT = 15
VERBINDEN_TIMEOUT = 5
TYPEN = ('mysql', 'postgresql')
ARTEN = frozenset({'netz', 'anmeldung', 'abfrage', 'treiber', 'zu_viele'})
# Tabelle, höchstens mit einem Schema bzw. einer Datenbank davor
BEZEICHNER = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,62}(\.[A-Za-z_][A-Za-z0-9_]{0,62})?$')
# Zeitpunkt für die Prüfabfrage (LIMIT 0): liefert nie Zeilen, prüft nur Recht und Spalten
PRUEF_ZEIT = datetime(2000, 1, 1)
# MySQL-Fehlernummern: Anmeldung (Zugriff, Datenbank, Plugin) und Abfrage (Recht, Tabelle, Spalte, Syntax)
MYSQL_ANMELDUNG = frozenset({1044, 1045, 1049, 1251, 1698})
MYSQL_ABFRAGE = frozenset({1054, 1064, 1142, 1143, 1146})
# Wörter einer libpq-Meldung beim Verbinden, die auf die Anmeldung (nicht das Netz) zeigen; Englisch und Deutsch
PG_ANMELDUNG = ('authentication', 'authentifizierung', 'password', 'passwort', 'pg_hba', 'role ', 'rolle ',
                'database ', 'datenbank ')


class CdrFehler(Exception):
    """CDR database error of kind ``art`` (``netz``, ``anmeldung``, ``abfrage``, ``treiber``, ``zu_viele``).

    Carries no driver text.
    """

    def __init__(self, art):
        if art not in ARTEN:
            raise ValueError(art)
        super().__init__(art)
        self.art = art


def spalten_fuer(profil):
    """Return the columns read for the profile (``freepbx`` with ``did``)."""
    return SPALTEN_FREEPBX if profil == 'freepbx' else SPALTEN


def treiber_vorhanden(typ):
    """Return True if the driver for ``typ`` is installed (``pymysql`` is looked up, not imported)."""
    if typ == 'postgresql':
        return True
    if typ != 'mysql':
        return False
    try:
        return find_spec('pymysql') is not None
    except (ImportError, ValueError):
        return False


def _typ_pruefen(typ):
    if typ not in TYPEN:
        raise ValueError("unknown CDR database type")


def _tabelle_teile(tabelle):
    """Return the parts of ``tabelle`` (``[schema, ]table``); raises ``ValueError`` if it is no identifier."""
    if not isinstance(tabelle, str) or not BEZEICHNER.fullmatch(tabelle):
        raise ValueError("invalid table name")
    return tabelle.split('.')


def _spalten_pruefen(spalten):
    spalten = tuple(spalten)
    if not spalten or not set(spalten) <= set(SPALTEN_FREEPBX) or len(set(spalten)) != len(spalten):
        raise ValueError("invalid columns")
    return spalten


def abfrage(typ, tabelle, spalten):
    """Return the query for the window ``[%s, %s]`` with ``LIMIT %s``.

    PostgreSQL: ``psycopg2.sql.Composed`` with ``Identifier``; MySQL: text with backticks.
    Raises ``ValueError`` for an unknown type, an invalid table or columns outside ``SPALTEN_FREEPBX``.
    """
    _typ_pruefen(typ)
    teile = _tabelle_teile(tabelle)
    spalten = _spalten_pruefen(spalten)
    if typ == 'postgresql':
        return sql.SQL('SELECT {spalten} FROM {tabelle} WHERE {calldate} >= %s AND {calldate} <= %s '
                       'ORDER BY {calldate}, {sequence} LIMIT %s').format(
            spalten=sql.SQL(', ').join(sql.Identifier(spalte) for spalte in spalten),
            tabelle=sql.Identifier(*teile), calldate=sql.Identifier('calldate'),
            sequence=sql.Identifier('sequence'))
    # Backticks sind erlaubt, weil Bezeichner und Spalten nur [A-Za-z0-9_] enthalten
    liste = ', '.join(f'`{spalte}`' for spalte in spalten)
    ziel = '.'.join(f'`{teil}`' for teil in teile)
    return (f'SELECT {liste} FROM {ziel} WHERE `calldate` >= %s AND `calldate` <= %s '
            'ORDER BY `calldate`, `sequence` LIMIT %s')


# --- Verbindung ---

def _system_ca():
    """Return the path of the system CA bundle (TLS without own CA)."""
    pfade = ssl.get_default_verify_paths()
    for pfad in (pfade.cafile, pfade.openssl_cafile):
        if pfad and os.path.isfile(pfad):
            return pfad
    _logger.warning("[wb_voip_asterisk] CDR: keine System-CA gefunden")
    raise CdrFehler('treiber')


@contextlib.contextmanager
def _ca_datei(tls_ca):
    """Yield the path of the CA: own PEM in a temporary file (0600, deleted afterwards), else the system CAs."""
    if not tls_ca:
        yield _system_ca()
        return
    deskriptor, pfad = tempfile.mkstemp(prefix='wb_voip_cdr_ca_', suffix='.pem')
    try:
        with os.fdopen(deskriptor, 'w', encoding='utf-8') as datei:
            datei.write(tls_ca)
        yield pfad
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(pfad)


def _fehlerklassen(typ):
    """Driver exceptions that this module turns into ``CdrFehler`` (programming errors propagate)."""
    if typ == 'postgresql':
        return (psycopg2.Error, OSError)
    modul = sys.modules.get('pymysql')
    basis = getattr(modul, 'MySQLError', None) if modul else None
    return (basis, OSError) if isinstance(basis, type) else (OSError,)


def _art(typ, exc, beim_verbinden):
    """Kind of a driver exception; reads its text only to tell login from network (libpq), never outputs it."""
    if typ == 'postgresql':
        if isinstance(exc, psycopg2.errors.QueryCanceled):
            return 'netz'  # statement_timeout
        if isinstance(exc, psycopg2.OperationalError):
            if beim_verbinden and any(wort in str(exc).lower() for wort in PG_ANMELDUNG):
                return 'anmeldung'
            return 'netz'
        if isinstance(exc, (psycopg2.ProgrammingError, psycopg2.DataError, psycopg2.InternalError,
                            psycopg2.NotSupportedError, psycopg2.IntegrityError)):
            return 'abfrage'
        return 'netz' if isinstance(exc, OSError) else 'treiber'
    nummer = exc.args[0] if exc.args and isinstance(exc.args[0], int) else None
    if nummer in MYSQL_ANMELDUNG:
        return 'anmeldung'
    if nummer in MYSQL_ABFRAGE:
        return 'abfrage'
    if isinstance(exc, OSError):
        return 'netz'
    modul = sys.modules.get('pymysql')
    if modul and isinstance(exc, getattr(modul, 'OperationalError', ())):
        return 'netz'
    abfrage_klassen = tuple(klasse for klasse in (getattr(modul, name, None) for name in (
        'ProgrammingError', 'DataError', 'InternalError', 'NotSupportedError', 'IntegrityError'))
        if isinstance(klasse, type))
    if abfrage_klassen and isinstance(exc, abfrage_klassen):
        return 'abfrage'
    return 'treiber'


def _melden(schritt, art, exc):
    # nur Schritt, Art und Typ: der Text des Treibers nennt Benutzer, Host und Datenbank
    _logger.warning("[wb_voip_asterisk] CDR %s: %s (%s)", schritt, art, type(exc).__name__)


def verbinden(typ, adresse, host_name, port, datenbank, benutzer, passwort, tls, tls_ca, zeitzone):
    """Open a read-only DB-API connection to the checked address ``adresse``.

    ``host_name`` is the entered name (TLS host name check). ``zeitzone`` must be a name from
    ``pytz.all_timezones``. Raises ``CdrFehler`` (``netz``, ``anmeldung``, ``treiber``) and
    ``ValueError`` for invalid arguments.
    """
    _typ_pruefen(typ)
    if not isinstance(zeitzone, str) or zeitzone not in pytz.all_timezones_set:
        raise ValueError("invalid time zone")
    art = None
    try:
        if typ == 'postgresql':
            return _pg_verbinden(adresse, host_name, port, datenbank, benutzer, passwort, tls, tls_ca, zeitzone)
        return _mysql_verbinden(adresse, host_name, port, datenbank, benutzer, passwort, tls, tls_ca)
    except _fehlerklassen(typ) as exc:
        art = _art(typ, exc, beim_verbinden=True)
        _melden('Verbindung', art, exc)
    # außerhalb des except-Blocks: keine verkettete Ausnahme mit dem Text des Treibers
    raise CdrFehler(art)


def _pg_verbinden(adresse, host_name, port, datenbank, benutzer, passwort, tls, tls_ca, zeitzone):
    optionen = (f'-c default_transaction_read_only=on -c statement_timeout={CDR_TIMEOUT * 1000} '
                f'-c TimeZone={zeitzone}')
    werte = {
        # hostaddr: mit der geprüften IP verbinden (kein zweites DNS); host: Namensprüfung bei TLS
        'hostaddr': adresse, 'host': host_name, 'port': port, 'dbname': datenbank, 'user': benutzer,
        'password': passwort, 'connect_timeout': VERBINDEN_TIMEOUT, 'options': optionen,
        'application_name': 'wb_voip_asterisk',
    }
    if not tls:
        verbindung = psycopg2.connect(sslmode='disable', **werte)
    else:
        with _ca_datei(tls_ca) as ca:
            verbindung = psycopg2.connect(sslmode='verify-full', sslrootcert=ca, **werte)
    verbindung.set_session(readonly=True)
    return verbindung


def _mysql_verbinden(adresse, host_name, port, datenbank, benutzer, passwort, tls, tls_ca):
    try:
        pymysql = importlib.import_module('pymysql')
    except ImportError:
        pymysql = None
    if pymysql is None:
        _logger.warning("[wb_voip_asterisk] CDR: Python-Paket PyMySQL fehlt")
        raise CdrFehler('treiber')
    werte = {
        'port': port, 'user': benutzer, 'password': passwort, 'database': datenbank,
        'connect_timeout': VERBINDEN_TIMEOUT, 'read_timeout': CDR_TIMEOUT, 'write_timeout': VERBINDEN_TIMEOUT,
        'autocommit': True, 'charset': 'utf8mb4', 'init_command': 'SET SESSION TRANSACTION READ ONLY',
    }
    if not tls:
        # ohne TLS mit der geprüften IP verbinden (kein zweites DNS)
        return pymysql.connect(host=adresse, ssl=None, **werte)
    # PyMySQL prüft den Namen nur gegen ``host``: hier wird der Name erneut aufgelöst (Rebinding-Fenster,
    # bekannte Grenze). ``verify_mode`` ausdrücklich, damit das Zertifikat immer geprüft wird
    with _ca_datei(tls_ca) as ca:
        return pymysql.connect(host=host_name, ssl={'ca': ca, 'check_hostname': True,
                                                    'verify_mode': True}, **werte)


def schliessen(verbindung):
    """Close ``verbindung``; an error while closing is logged (type only), not raised."""
    try:
        verbindung.close()
    except Exception as exc:  # noqa: BLE001 - beim Aufräumen nie die eigentliche Ausnahme verdecken
        _logger.warning("[wb_voip_asterisk] CDR: Schließen gescheitert (%s)", type(exc).__name__)


# --- Lesen ---

def _ausfuehren(verbindung, typ, text, parameter):
    """Run ``text`` with ``parameter`` (tuple, never formatted into the text) and return all rows."""
    art = None
    try:
        cursor = verbindung.cursor()
        try:
            cursor.execute(text, parameter)
            return list(cursor.fetchall())
        finally:
            cursor.close()
    except _fehlerklassen(typ) as exc:
        art = _art(typ, exc, beim_verbinden=False)
        _melden('Abfrage', art, exc)
    raise CdrFehler(art)


def zeilen_lesen(verbindung, typ, tabelle, spalten, von_lokal, bis_lokal):
    """Return the CDR rows with ``calldate`` in ``[von_lokal, bis_lokal]`` (naive local time) as dicts.

    Sorted by ``calldate`` and ``sequence``. More than ``CDR_MAX_ZEILEN`` rows raise
    ``CdrFehler('zu_viele')`` (the caller shrinks the window).
    """
    text = abfrage(typ, tabelle, spalten)
    spalten = tuple(spalten)
    roh = _ausfuehren(verbindung, typ, text, (von_lokal, bis_lokal, CDR_MAX_ZEILEN + 1))
    if len(roh) > CDR_MAX_ZEILEN:
        raise CdrFehler('zu_viele')
    zeilen = []
    for zeile in roh:
        if len(zeile) != len(spalten):
            _logger.warning("[wb_voip_asterisk] CDR: Zeile mit %s statt %s Spalten", len(zeile), len(spalten))
            raise CdrFehler('abfrage')
        zeilen.append(dict(zip(spalten, zeile)))
    return zeilen


def pruefen(verbindung, typ, tabelle, spalten):
    """Run the query with ``LIMIT 0``: checks the SELECT permission and the columns, reads no row."""
    _ausfuehren(verbindung, typ, abfrage(typ, tabelle, spalten), (PRUEF_ZEIT, PRUEF_ZEIT, 0))
