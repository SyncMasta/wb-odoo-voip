"""Adapter for Asterisk and FreePBX PBXs (contract ``wb.voip.adapter``).

``_ami`` is the only place that opens an AMI session. States live in the AstDB under the keys
of the FreePBX feature codes (``CF/<ext>`` immediate forwarding, ``DND/<ext>`` do not disturb),
so the quick key, the feature code on the desk phone and the dial plan agree. Messages of the
errors never contain host, user or secret; the log names only action, kind and exception type.
``_cdr_verbinden`` is the only place that opens a connection to the CDR database (read-only).
``_anrufgruppen`` interprets the CDR rows; the direction comes from the trunk list of the PBX
(Asterisk has no ``direction`` column).
"""
import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from odoo import models

from odoo.addons.wb_voip_anlagen.tools.adapter import (
    WEITERLEITUNG, WIEDERHOLBAR, AdapterFehler, AdapterNichtErreichbar, AdapterZuVieleAnfragen)
from odoo.addons.wb_voip_anlagen.tools.cache import cache_setzen, peer_cache_holen

from ..tools import cdr_db
from ..tools.ami import AmiFehler, AmiSitzung
from ..tools.netz import ZielGesperrt, adressen_pruefen

_logger = logging.getLogger(__name__)

# Fähigkeiten über AMI; 'anrufbeantworter' nie (FreePBX hat dafür weder AstDB-Schlüssel noch Kennziffer)
FAEHIGKEITEN_AMI = frozenset({'weiterleitung', 'anrufschutz', 'geraete', 'intern'})
# Weiterleitungsziel in Wählform (Ziffern, *, #, +), so wie es der Wählplan aus CF/<Nst> wählt
WEITERLEITUNG_ZIEL = re.compile(r'[0-9*#+]{1,32}')
# Interne Nummer: 2 bis 6 Ziffern
INTERNE_NUMMER = re.compile(r'[0-9]{2,6}')
# Name eines PJSIP-Endpunkts (fremde Daten): nur diese Zeichen werden übernommen und als AstDB-Schlüssel genutzt
ENDPUNKT_NAME = re.compile(r'[A-Za-z0-9_.@+-]{1,80}')
# Lampen am Tischtelefon (FreePBX), Gerätestatus je Zustand
LAMPE_CF = {True: 'BUSY', False: 'NOT_INUSE'}
LAMPE_DND = {True: 'BUSY', False: 'UNAVAILABLE'}
DND_AN = 'YES'
# Lampe nur für Kennungen, die ``ami.SETVAR_VARIABLE`` annimmt (Custom:CF/DND + 1–20 Ziffern)
LAMPE_KENNUNG = re.compile(r'[0-9]{1,20}')
# (Datenbank, Anlagen-ID), für die eine abgelehnte Lampe schon gemeldet ist (je Worker)
_LAMPE_GEWARNT = set()

# --- Deutung der Anrufliste (CDR) ---
# Nur diese Kanaltechniken sind Geräte (Telefone) oder eingetragene Amtsleitungen
GERAETE_TECHNIK = ('PJSIP', 'SIP')
# Kanäle dieser Techniken sind immer Amt (ISDN/analog über DAHDI, IAX2-Trunks)
AMT_TECHNIK = ('DAHDI', 'IAX2')
# Anwendungen, mit denen ein Gerät einen Anruf annimmt: direkt (Dial) oder als Mitglied einer
# Warteschlange (Queue); der Antwortzweig der Warteschlange selbst hat keinen Gerätekanal
ANNAHME_APPS = ('Dial', 'Queue')
# Unterdrückte Rufnummer in der Anrufliste
OHNE_NUMMER = ('anonymous', 'unknown', 'restricted')
# Höchstlänge der ``linkedid`` (fremde Daten)
MAX_LINKEDID = 128
# Ziel ``s`` ist die Start-Extension eines Kontexts (FreePBX: eingehende Route), keine Rufnummer
ZIEL_START = 's'


class AsteriskFehler(AdapterFehler):
    """PBX not reachable or refuses; the message is safe to show (no host, user or secret)."""


class AsteriskNichtErreichbar(AsteriskFehler, AdapterNichtErreichbar):
    """PBX or CDR database not reachable (network error, time-out): further calls would only wait."""


class AsteriskZuVieleAnrufe(AsteriskFehler, AdapterZuVieleAnfragen):
    """The CDR database returns too many rows for the window (the caller shrinks it)."""


def _anlage_hash(anlage):
    """Short hash of the secret ciphertext and the write date (never the plain secret)."""
    anlage = anlage.sudo()
    roh = f'{anlage.asterisk_ami_secret_enc or ""}|{anlage.write_date or ""}'
    return hashlib.sha256(roh.encode()).hexdigest()[:16]


def _ganzzahl(wert):
    """Return a non-negative number of a CDR column; unreadable counts as 0."""
    try:
        return max(int(wert or 0), 0)
    except (TypeError, ValueError):
        return 0


def _text(wert):
    """Return a CDR column as stripped text (``None`` gives ``''``)."""
    return str(wert if wert is not None else '').strip()


def _zweig_ende(zweig):
    """End of a CDR leg (UTC): start plus total duration (Asterisk writes a leg when it hangs up)."""
    return zweig['zeit_utc'] + timedelta(seconds=_ganzzahl(zweig.get('duration')))


def _annahmezeit(zweig):
    """Answer time of a leg (UTC): start plus ringing time (``duration`` − ``billsec``)."""
    klingeln = max(_ganzzahl(zweig.get('duration')) - _ganzzahl(zweig.get('billsec')), 0)
    return zweig['zeit_utc'] + timedelta(seconds=klingeln)


def _angenommen(zweig):
    return _text(zweig.get('disposition')).upper() == 'ANSWERED'


class WbVoipAsterisk(models.AbstractModel):
    """Asterisk / FreePBX adapter; implements the adapter contract ``wb.voip.adapter``."""

    _name = 'wb.voip.asterisk'
    _inherit = ['wb.voip.adapter']
    _description = 'Asterisk / FreePBX adapter'

    # --- AMI ---

    def _ami_texte(self):
        _ = self.env._
        return {
            'netz': _("Asterisk is unreachable."),
            'anmeldung': _("Asterisk rejects the AMI login."),
            'tls': _("TLS to Asterisk failed (certificate not valid or TLS not offered on this port)."),
            'abgelehnt': _("Asterisk refused the action (check the permissions of the AMI user: class system, "
                           "and call for lamps)."),
            'form': _("Asterisk sent an unintelligible response."),
            'eingerichtet': _("Asterisk is not set up."),
            'gesperrt': _("The PBX address is not allowed."),
        }

    @staticmethod
    def _ami_bereit(anlage):
        """True if the interface is switched on and host, user and secret are stored (sudo)."""
        anlage = anlage.sudo()
        return bool(anlage._asterisk_aktiv() and anlage.asterisk_ami_host and anlage.asterisk_ami_benutzer
                    and anlage.asterisk_ami_secret_enc)

    @staticmethod
    def _ami_teilweise(anlage):
        """True if some, but not all of host, user and secret are stored (sudo)."""
        anlage = anlage.sudo()
        gesetzt = [bool(anlage.asterisk_ami_host), bool(anlage.asterisk_ami_benutzer),
                   bool(anlage.asterisk_ami_secret_enc)]
        return any(gesetzt) and not all(gesetzt)

    def _ami(self, anlage, arbeit):
        """Open one AMI session to ``anlage``, run ``arbeit(sitzung)`` and return its result.

        The only place with an AMI connection. ``AmiFehler`` and ``ZielGesperrt`` become
        ``AsteriskNichtErreichbar`` (network) or ``AsteriskFehler`` with fixed texts.
        """
        anlage = anlage.sudo()
        texte = self._ami_texte()
        if not self._ami_bereit(anlage):
            raise AsteriskFehler(texte['eingerichtet'])
        secret = anlage._asterisk_geheimnis('asterisk_ami_secret_enc')
        if not secret:
            raise AsteriskFehler(texte['eingerichtet'])
        host, port = anlage.asterisk_ami_host, anlage.asterisk_ami_port
        art = None
        try:
            adressen = adressen_pruefen(host, port, loopback_erlaubt=anlage._asterisk_loopback_erlaubt())
        except ZielGesperrt:
            art = 'gesperrt'
        except (OSError, UnicodeError) as exc:
            # Namensauflösung gescheitert; nur der Typ ins Log (der Text nennt den Host)
            _logger.warning("[wb_voip_asterisk] AMI: Name nicht aufgelöst (%s)", type(exc).__name__)
            art = 'netz'
        if art == 'gesperrt':
            _logger.warning("[wb_voip_asterisk] AMI: Ziel der Anlage %s gesperrt", anlage.id)
        if art:
            raise (AsteriskNichtErreichbar if art == 'netz' else AsteriskFehler)(texte[art])
        geraetestatus = anlage.asterisk_profil == 'freepbx' and anlage.asterisk_geraetestatus
        try:
            sitzung = AmiSitzung(adressen, port, host, anlage.asterisk_ami_tls, anlage.asterisk_ami_tls_ca,
                                 anlage.asterisk_ami_benutzer, secret, geraetestatus=bool(geraetestatus))
            with sitzung:
                return arbeit(sitzung)
        except AmiFehler as exc:
            art = exc.art
        # außerhalb des except-Blocks: keine verkettete Ausnahme
        if art == 'netz':
            raise AsteriskNichtErreichbar(texte['netz'])
        raise AsteriskFehler(texte.get(art) or texte['form'])

    @staticmethod
    def _db_get(sitzung, familie, schluessel):
        """Return the AstDB value or ``None`` if the key does not exist (within a session).

        Ends on the first ``DBGetResponse``: Asterisk 16/18 (FreePBX 15/16) may not send
        ``DBGetComplete``; a late one is skipped by the next action (other ActionID).
        """
        try:
            ereignisse = sitzung.liste('DBGet', 'DBGetComplete', max_ereignisse=1, Family=familie, Key=schluessel)
        except AmiFehler as exc:
            if exc.art == 'nicht_gefunden':
                return None
            raise
        return ereignisse[0].get('Val', '') if ereignisse else None

    @staticmethod
    def _db_del(sitzung, familie, schluessel):
        """Delete the AstDB key; a missing key counts as success (within a session)."""
        try:
            sitzung.aktion('DBDel', Family=familie, Key=schluessel)
        except AmiFehler as exc:
            if exc.art != 'nicht_gefunden':
                raise

    def _astdb_lesen(self, anlage, familie, schluessel):
        """Return the AstDB value ``familie/schluessel`` or ``None`` if it does not exist."""
        return self._ami(anlage, lambda sitzung: self._db_get(sitzung, familie, schluessel))

    def _astdb_setzen(self, anlage, familie, schluessel, wert):
        """Set the AstDB value ``familie/schluessel`` to ``wert``."""
        self._ami(anlage, lambda sitzung: sitzung.aktion('DBPut', Family=familie, Key=schluessel, Val=wert))

    def _astdb_loeschen(self, anlage, familie, schluessel):
        """Delete the AstDB key ``familie/schluessel``; a missing key counts as success."""
        self._ami(anlage, lambda sitzung: self._db_del(sitzung, familie, schluessel))

    def _lampe(self, anlage, sitzung, name, zustand):
        """Set the device state ``Custom:<name>`` of a desk phone lamp (FreePBX, lamps switched on only).

        The AstDB is authoritative: a refused ``Setvar`` (no ``write=call``) is no error, it only
        logs a warning once per worker and PBX.
        """
        anlage = anlage.sudo()
        if not (anlage.asterisk_profil == 'freepbx' and anlage.asterisk_geraetestatus):
            return
        try:
            sitzung.aktion('Setvar', Variable=f'DEVICE_STATE(Custom:{name})', Value=zustand)
        except AmiFehler as exc:
            if exc.art != 'abgelehnt':
                # Die AstDB ist schon geschrieben: die Taste gilt als geschaltet, nur die Lampe fehlt
                _logger.warning("[wb_voip_asterisk] Lampe der Anlage %s: Setvar gescheitert (%s)",
                                anlage.id, exc.art)
                return
            merker = (self.env.cr.dbname, anlage.id)
            if merker not in _LAMPE_GEWARNT:
                _LAMPE_GEWARNT.add(merker)
                _logger.warning("[wb_voip_asterisk] Lampe der Anlage %s: Setvar abgelehnt (write=call fehlt?)",
                                anlage.id)

    # --- CDR-Datenbank ---

    def _cdr_texte(self):
        _ = self.env._
        return {
            'netz': _("The CDR database is unreachable."),
            'anmeldung': _("The CDR database rejects the login."),
            'abfrage': _("The CDR table cannot be read (table, columns or SELECT permission)."),
            'treiber': _("The CDR database driver reports an error."),
            'zu_viele': _("The CDR database returns too many calls at once."),
            'eingerichtet': _("The CDR database is not set up."),
            'gesperrt': _("The CDR database address is not allowed."),
            'pymysql': _("Python package PyMySQL is missing on the server."),
            'zeitzone': _("The CDR time zone is unknown on the server."),
            'tls': _("TLS to the CDR database failed (not offered or certificate not valid)."),
        }

    @staticmethod
    def _cdr_konfiguriert(anlage):
        """True if the interface is switched on and every CDR field incl. password is set (sudo)."""
        anlage = anlage.sudo()
        return bool(anlage._asterisk_aktiv() and anlage.asterisk_cdr_typ in cdr_db.TYPEN
                    and anlage.asterisk_cdr_host and anlage.asterisk_cdr_port and anlage.asterisk_cdr_datenbank
                    and anlage.asterisk_cdr_tabelle and anlage.asterisk_cdr_benutzer
                    and anlage.asterisk_cdr_passwort_enc)

    def _cdr_verbinden(self, anlage):
        """Open a read-only connection to the CDR database of ``anlage`` (the tests replace this method).

        The host is checked with ``adressen_pruefen`` and the connection goes to a checked IP.
        Raises ``AsteriskFehler`` (not set up, driver missing, address blocked),
        ``AsteriskNichtErreichbar`` (name not resolved) or ``cdr_db.CdrFehler``.
        """
        anlage = anlage.sudo()
        texte = self._cdr_texte()
        if not self._cdr_konfiguriert(anlage):
            raise AsteriskFehler(texte['eingerichtet'])
        typ = anlage.asterisk_cdr_typ
        if not cdr_db.treiber_vorhanden(typ):
            raise AsteriskFehler(texte['pymysql'])
        passwort = anlage._asterisk_geheimnis('asterisk_cdr_passwort_enc')
        if not passwort:
            raise AsteriskFehler(texte['eingerichtet'])
        host, port = anlage.asterisk_cdr_host, anlage.asterisk_cdr_port
        art = None
        try:
            adressen = adressen_pruefen(host, port, loopback_erlaubt=anlage._asterisk_loopback_erlaubt())
        except ZielGesperrt:
            art = 'gesperrt'
        except (OSError, UnicodeError) as exc:
            # Namensauflösung gescheitert; nur der Typ ins Log (der Text nennt den Host)
            _logger.warning("[wb_voip_asterisk] CDR: Name nicht aufgelöst (%s)", type(exc).__name__)
            art = 'netz'
        if art == 'gesperrt':
            _logger.warning("[wb_voip_asterisk] CDR: Ziel der Anlage %s gesperrt", anlage.id)
        if art:
            raise (AsteriskNichtErreichbar if art == 'netz' else AsteriskFehler)(texte[art])
        for _familie, ip in adressen:
            try:
                return cdr_db.verbinden(
                    typ, ip, host, port, anlage.asterisk_cdr_datenbank, anlage.asterisk_cdr_benutzer, passwort,
                    anlage.asterisk_cdr_tls, anlage.asterisk_cdr_tls_ca or None, anlage.asterisk_tz or 'UTC')
            except cdr_db.CdrFehler as exc:
                if exc.art != 'netz':
                    raise
                # nächste Adresse des Namens versuchen (z. B. IPv6 gescheitert, IPv4 geht)
        raise cdr_db.CdrFehler('netz')

    def _cdr(self, anlage, arbeit):
        """Open one CDR connection, return ``arbeit(verbindung)`` and always close the connection.

        ``CdrFehler`` becomes ``AsteriskNichtErreichbar`` (``netz``), ``AsteriskZuVieleAnrufe``
        (``zu_viele``) or ``AsteriskFehler`` with a fixed text. A ``ValueError`` of the set-up
        (connection arguments, table, columns) becomes "not set up"; the query is built once before
        ``arbeit`` for that check. A ``ValueError`` raised by ``arbeit`` itself propagates (a bug in
        the processing must not look like a set-up problem).
        """
        art = None
        verbindung = None
        try:
            try:
                verbindung = self._cdr_verbinden(anlage)
                daten = anlage.sudo()
                cdr_db.abfrage(daten.asterisk_cdr_typ, daten.asterisk_cdr_tabelle,
                               cdr_db.spalten_fuer(daten.asterisk_profil))
            except ValueError as exc:
                # ungültige Tabelle, Spalten oder Zeitzone (die Felder prüfen das schon): nur der Typ ins Log
                _logger.warning("[wb_voip_asterisk] CDR: Einrichtung ungültig (%s)", type(exc).__name__)
                art = 'eingerichtet'
            if art is None:
                return arbeit(verbindung)
        except cdr_db.CdrFehler as exc:
            art = exc.art
        finally:
            if verbindung is not None:
                cdr_db.schliessen(verbindung)
        # außerhalb des except-Blocks: keine verkettete Ausnahme
        texte = self._cdr_texte()
        if art == 'netz':
            raise AsteriskNichtErreichbar(texte['netz'])
        if art == 'zu_viele':
            raise AsteriskZuVieleAnrufe(texte['zu_viele'])
        raise AsteriskFehler(texte.get(art) or texte['treiber'])

    @staticmethod
    def _cdr_zeiten(wert, zone):
        """Return ``(zeit_utc, zeit_utc_alt)`` (naive UTC) of a ``calldate`` value, ``None`` if unreadable.

        A value with zone (``timestamptz``) is converted; a naive value counts as local time of
        ``zone``. In the doubled autumn hour the first occurrence wins, the second (later) is
        ``zeit_utc_alt``; a time in the spring gap has no second occurrence.
        """
        if isinstance(wert, str):
            try:
                wert = datetime.fromisoformat(wert.strip())
            except ValueError:
                return None
        if not isinstance(wert, datetime):
            return None
        if wert.tzinfo is not None and wert.utcoffset() is not None:
            return wert.astimezone(timezone.utc).replace(tzinfo=None), None
        ortszeit = wert.replace(tzinfo=zone)
        erst = ortszeit.astimezone(timezone.utc).replace(tzinfo=None)
        alt = ortszeit.replace(fold=1).astimezone(timezone.utc).replace(tzinfo=None)
        # Frühjahrslücke: fold=1 liefert eine frühere Zeit, das ist kein zweites Vorkommen
        return erst, (alt if alt > erst else None)

    @staticmethod
    def _cdr_grenzen(zone, von_utc, bis_utc):
        """Return the window ``[von_utc, bis_utc]`` (naive UTC) as naive local time of ``zone``.

        If the clock goes back inside the window, both bounds widen by the jump: otherwise the
        local bounds could swap (window inside the doubled hour) and miss rows. The caller filters
        the rows by UTC again.
        """
        von = von_utc.replace(tzinfo=timezone.utc).astimezone(zone)
        bis = bis_utc.replace(tzinfo=timezone.utc).astimezone(zone)
        sprung = max(von.utcoffset() - bis.utcoffset(), timedelta(0))
        return von.replace(tzinfo=None) - sprung, bis.replace(tzinfo=None) + sprung

    def _cdr_lesen(self, anlage, von_utc, bis_utc):
        """Return all CDR rows of ``anlage`` with ``calldate`` in ``[von_utc, bis_utc]`` (naive UTC).

        Every row gets ``zeit_utc`` and ``zeit_utc_alt`` (second occurrence in the autumn hour or
        ``None``). The bounds go in as local time of ``asterisk_tz``; rows with unreadable times
        are skipped (the log names only their number). One connection, always closed.
        """
        anlage = anlage.sudo()
        texte = self._cdr_texte()
        try:
            zone = ZoneInfo(anlage.asterisk_tz or 'UTC')
        except (ZoneInfoNotFoundError, ValueError):
            zone = None
        if zone is None:
            raise AsteriskFehler(texte['zeitzone'])
        typ, tabelle = anlage.asterisk_cdr_typ, anlage.asterisk_cdr_tabelle
        spalten = cdr_db.spalten_fuer(anlage.asterisk_profil)
        von_lokal, bis_lokal = self._cdr_grenzen(zone, von_utc, bis_utc)
        roh = self._cdr(anlage, lambda verbindung: cdr_db.zeilen_lesen(
            verbindung, typ, tabelle, spalten, von_lokal, bis_lokal))
        zeilen = []
        unlesbar = 0
        for zeile in roh:
            zeiten = self._cdr_zeiten(zeile.get('calldate'), zone)
            if zeiten is None:
                unlesbar += 1
                continue
            zeit_utc, alt = zeiten
            if not (von_utc <= zeit_utc <= bis_utc or (alt is not None and von_utc <= alt <= bis_utc)):
                continue
            zeile['zeit_utc'], zeile['zeit_utc_alt'] = zeit_utc, alt
            zeilen.append(zeile)
        if unlesbar:
            _logger.warning("[wb_voip_asterisk] CDR: %s Zeilen mit unlesbarer Zeit übersprungen", unlesbar)
        _logger.debug("[wb_voip_asterisk] CDR: %s Zeilen", len(zeilen))
        return zeilen

    # --- Endpunkte ---

    @staticmethod
    def _endpunkte_lesen(sitzung):
        """Return the names of all PJSIP endpoints within a session (``PJSIPShowEndpoints``)."""
        try:
            ereignisse = sitzung.liste('PJSIPShowEndpoints', 'EndpointListComplete')
        except AmiFehler as exc:
            if exc.art == 'nicht_gefunden':
                return ()  # Anlage ohne Endpunkte
            raise
        namen = []
        kaputt = 0
        for ereignis in ereignisse:
            if ereignis.get('Event') != 'EndpointList':
                continue
            name = (ereignis.get('ObjectName') or '').strip()
            if not ENDPUNKT_NAME.fullmatch(name):
                kaputt += 1
                continue
            if name not in namen:
                namen.append(name)
        if kaputt:
            # nur die Anzahl, keine Werte
            _logger.warning("[wb_voip_asterisk] PJSIPShowEndpoints: %s unverständliche Einträge übersprungen", kaputt)
        return tuple(namen)

    def _endpunkte_abrufen(self, anlage):
        """Return the names of all PJSIP endpoints of ``anlage`` (one session, not cached)."""
        return self._ami(anlage, self._endpunkte_lesen)

    def _endpunkte(self, anlage):
        """Return the endpoint names of ``anlage``, cached per worker like the Ansitel peers.

        The key carries the hash of secret ciphertext and write date, the value only names.
        """
        anlage = anlage.sudo()
        schluessel = (self.env.cr.dbname, 'asterisk_endpunkte', anlage.id, anlage.asterisk_ami_host,
                      _anlage_hash(anlage))
        treffer = peer_cache_holen(schluessel)
        if treffer is not None:
            return treffer
        namen = self._endpunkte_abrufen(anlage)
        cache_setzen(schluessel, namen)
        return namen

    def _nebenstellen(self, anlage):
        """Return the endpoint names without the trunks."""
        amt = anlage._asterisk_amt()
        return tuple(name for name in self._endpunkte(anlage) if name not in amt)

    def _kennung_pruefen(self, kennung):
        """Raise ``AsteriskFehler`` unless ``kennung`` is a plain endpoint name (AstDB key)."""
        if not isinstance(kennung, str) or not ENDPUNKT_NAME.fullmatch(kennung):
            raise AsteriskFehler(self.env._("The extension does not exist on the PBX."))

    # --- Vertrag ``wb.voip.adapter`` ---

    def _faehigkeiten(self, anlage):
        """Forwarding, do not disturb, devices and internal targets once AMI is set up.

        ``anrufliste`` once the CDR database is set up, trunks are entered and the driver is
        installed (PyMySQL for MySQL/MariaDB). Never ``anrufbeantworter``. Asks the PBX nothing.
        """
        faehig = set(FAEHIGKEITEN_AMI) if self._ami_bereit(anlage) else set()
        if (self._cdr_konfiguriert(anlage) and anlage._asterisk_amt()
                and cdr_db.treiber_vorhanden(anlage.sudo().asterisk_cdr_typ)):
            faehig.add('anrufliste')
        return faehig

    def _verbindung_testen(self, anlage):
        """Test the AMI and, if set up, the CDR database; return the result of both parts.

        AMI: log in, ``Ping`` and count the endpoints in one session. CDR: run the query with
        ``LIMIT 0`` (permission and columns). The CDR part runs even if the AMI is not set up or
        fails, so a PBX used only for the call list can be tested too. Returns the text if every
        configured part works (an AMI that is not set up next to a readable call list counts as
        working); raises ``AsteriskFehler`` otherwise. Without CDR database the AMI error is raised
        unchanged. The message only ever contains the fixed texts, never host, user or password.
        """
        _ = self.env._
        cdr_eingerichtet = self._cdr_konfiguriert(anlage)
        ami_fehler = None
        if self._ami_bereit(anlage) or not cdr_eingerichtet:
            def arbeit(sitzung):
                sitzung.aktion('Ping')
                return len(self._endpunkte_lesen(sitzung))
            try:
                ami_text = _("AMI connected, %s endpoints.", self._ami(anlage, arbeit))
            except AsteriskFehler as exc:
                if not cdr_eingerichtet:
                    raise
                ami_fehler = exc
                ami_text = _("AMI: %s", str(exc))
        else:
            # Nur die Anrufliste eingerichtet: kein Fehler, der CDR-Teil entscheidet
            ami_text = _("AMI: %s", self._ami_texte()['eingerichtet'])
        if not cdr_eingerichtet:
            return ami_text
        daten = anlage.sudo()
        typ, tabelle = daten.asterisk_cdr_typ, daten.asterisk_cdr_tabelle
        spalten = cdr_db.spalten_fuer(daten.asterisk_profil)
        cdr_fehler = None
        try:
            self._cdr(anlage, lambda verbindung: cdr_db.pruefen(verbindung, typ, tabelle, spalten))
        except AsteriskFehler as exc:
            cdr_fehler = exc
        # außerhalb der except-Blöcke: keine verkettete Ausnahme
        if cdr_fehler is None:
            text = _("%s Call list readable.", ami_text)
            if ami_fehler is not None:
                raise type(ami_fehler)(text)
            return text
        raise type(ami_fehler or cdr_fehler)(
            _("%(ami)s Call list not readable: %(cdr)s", ami=ami_text, cdr=str(cdr_fehler)))

    def _nebenstelle_kennung(self, anlage, nebenstelle):
        """Return the endpoint name if it equals the extension and is no trunk, else ``None``.

        A named endpoint (``TelA``) without matching extension gives no identifier: the PBX never
        gets a guessed AstDB key.
        """
        nebenstelle = nebenstelle.strip() if isinstance(nebenstelle, str) else ''
        if not nebenstelle:
            return None
        return nebenstelle if nebenstelle in self._nebenstellen(anlage) else None

    def _interne_nummer(self, anlage, kennung):
        """Return the identifier itself if it is a number (digits only), else ``None``."""
        if isinstance(kennung, str) and kennung.isascii() and kennung.isdigit():
            return kennung
        return None

    def _ist_intern(self, anlage, nummer):
        """Return the stripped number if it has 2–6 digits and an endpoint (no trunk) has that name."""
        nummer = nummer.strip() if isinstance(nummer, str) else ''
        if not INTERNE_NUMMER.fullmatch(nummer):
            return None
        return nummer if nummer in self._nebenstellen(anlage) else None

    def _weiterleitung_lesen(self, anlage, kennung):
        """Return the immediate forwarding target (``CF/<ext>``) or ``None``."""
        self._kennung_pruefen(kennung)
        ziel = (self._astdb_lesen(anlage, 'CF', kennung) or '').strip()
        return ziel or None

    def _weiterleitung_setzen(self, anlage, kennung, ziel):
        """Set ``CF/<ext>`` to ``ziel`` (dialling form); ``None`` or empty deletes it. Lamp ``CF<ext>``."""
        self._kennung_pruefen(kennung)
        an = bool(ziel)
        if an and not (isinstance(ziel, str) and WEITERLEITUNG_ZIEL.fullmatch(ziel)):
            raise AsteriskFehler(self.env._("The call forwarding target is not valid for Asterisk."))

        def arbeit(sitzung):
            if an:
                sitzung.aktion('DBPut', Family='CF', Key=kennung, Val=ziel)
            else:
                self._db_del(sitzung, 'CF', kennung)
            if LAMPE_KENNUNG.fullmatch(kennung):
                self._lampe(anlage, sitzung, f'CF{kennung}', LAMPE_CF[an])
        self._ami(anlage, arbeit)

    def _anrufschutz_lesen(self, anlage, kennung):
        """Return True if ``DND/<ext>`` holds a value (FreePBX writes ``YES``)."""
        self._kennung_pruefen(kennung)
        return bool((self._astdb_lesen(anlage, 'DND', kennung) or '').strip())

    def _anrufschutz_setzen(self, anlage, kennung, an):
        """Set ``DND/<ext>`` to ``YES`` or delete it, and the lamp ``DND<ext>``, in one session."""
        self._kennung_pruefen(kennung)
        an = bool(an)

        def arbeit(sitzung):
            if an:
                sitzung.aktion('DBPut', Family='DND', Key=kennung, Val=DND_AN)
            else:
                self._db_del(sitzung, 'DND', kennung)
            if LAMPE_KENNUNG.fullmatch(kennung):
                self._lampe(anlage, sitzung, f'DND{kennung}', LAMPE_DND[an])
        self._ami(anlage, arbeit)

    def _ab_zugang(self, user):
        """No answering machine switch on Asterisk/FreePBX: always ``None``."""
        return None

    def _ab_nicht_moeglich(self):
        return AsteriskFehler(self.env._("The answering machine cannot be switched on Asterisk."))

    def _ab_lesen(self, anlage, zugang):
        raise self._ab_nicht_moeglich()

    def _ab_setzen(self, anlage, zugang, an, modus, sekunden, daten=None):
        raise self._ab_nicht_moeglich()

    def _geraete(self, anlage):
        """Return the endpoints without trunks as devices (not cached)."""
        amt = anlage._asterisk_amt()
        return [{'peer_name': name, 'name': name, 'nebenstelle': name if name.isdigit() else False}
                for name in self._endpunkte_abrufen(anlage) if name not in amt]

    def _anrufgruppen(self, anlage, von_utc, bis_utc):
        """Return the call groups (one per ``linkedid``) of the CDR rows in the window.

        An unexpected error in one group skips only that group (the log names only the
        exception type, the rows contain numbers); contract errors and retryable database
        errors propagate.
        """
        gruppen = {}
        # Amtsleitungen einmal je Lauf, nicht je Kanalprüfung
        amt = anlage._asterisk_amt()
        for zeile in self._cdr_lesen(anlage, von_utc, bis_utc):
            lid = _text(zeile.get('linkedid'))[:MAX_LINKEDID]
            if lid:
                gruppen.setdefault(lid, []).append(zeile)
        ergebnis = []
        for lid, zweige in gruppen.items():
            try:
                ergebnis.append(self._anrufgruppe(anlage, lid, zweige, amt))
            except (*WIEDERHOLBAR, AdapterFehler):
                raise
            except Exception as fehler:  # noqa: BLE001 - eine Gruppe hält den Abgleich nicht auf
                # nur der Typ: Zeilen und Fehlertext können Rufnummern enthalten
                _logger.warning("[wb_voip_asterisk] Anrufliste: Anruf der Anlage %s nicht gedeutet (%s)",
                                anlage.id, type(fehler).__name__)
        return ergebnis

    @staticmethod
    def _kanal_endpunkt(kanal):
        """Return ``(technique, endpoint name)`` of a channel: ``PJSIP/1001-0000001a`` -> ``('PJSIP', '1001')``.

        The name is the part before the last ``-`` (the channel counter); ``Local/...`` and an
        empty channel have no name (``None``).
        """
        kanal = _text(kanal)
        if not kanal:
            return '', None
        technik, _trenner, rest = kanal.partition('/')
        technik = technik.strip()
        if technik == 'Local':
            return technik, None
        name = rest.rsplit('-', 1)[0] if '-' in rest else rest
        return technik, name.strip() or None

    @staticmethod
    def _amt_von(anlage, amt):
        """Return ``amt`` if given (computed once per run), else the trunk names of ``anlage``."""
        return amt if amt is not None else anlage._asterisk_amt()

    def _ist_amt(self, anlage, kanal, amt=None):
        """True if the channel is a trunk: endpoint in the trunk list or technique in ``AMT_TECHNIK``.

        ``amt``: trunk names of ``anlage`` (frozenset), computed by the caller once per run.
        """
        technik, name = self._kanal_endpunkt(kanal)
        # Die eingetragenen Amtsleitungen gelten für jede Technik, nicht nur für GERAETE_TECHNIK: eine
        # Amtsleitung kann ein PJSIP-, chan_sip- oder IAX2-Trunk sein, und der Systemverwalter trägt nur
        # ihren Namen ein. Ein Gerät mit diesem Namen gibt es dann nicht (``_kanal_geraet`` schließt es aus).
        return technik in AMT_TECHNIK or (name is not None and name in self._amt_von(anlage, amt))

    def _kanal_geraet(self, anlage, kanal, amt=None):
        """Return the device (endpoint name) of a channel.

        ``Local/...`` gives ``WEITERLEITUNG``. Trunks, ``AMT_TECHNIK``, empty channels, other
        techniques and names that are no plain endpoint name give ``None``. ``amt`` as in ``_ist_amt``.
        """
        technik, name = self._kanal_endpunkt(kanal)
        if technik == 'Local':
            return WEITERLEITUNG
        if technik not in GERAETE_TECHNIK or not name or not ENDPUNKT_NAME.fullmatch(name):
            return None
        if name in self._amt_von(anlage, amt):
            return None
        return name

    def _anrufgruppe(self, anlage, lid, zweige, amt=None):
        """Interpret the legs of one ``linkedid`` as call group of the contract.

        A leg is incoming if its ``channel`` is a trunk; the group is ``'eingehend'`` if one leg
        is, else ``'ausgehend'`` (internal calls included; the core reconciles only incoming
        groups). Start: first leg by time and ``sequence``. Caller: ``src`` of the first incoming
        leg (suppressed numbers count as none). Called number: in profile ``freepbx`` the ``did``
        of that leg if set, else its ``dst``. Who answered: ``_annahme``. ``amt`` as in ``_ist_amt``.
        """
        amt = self._amt_von(anlage, amt)
        zweige = sorted(zweige, key=lambda z: (z['zeit_utc'], _ganzzahl(z.get('sequence'))))
        erster = zweige[0]
        # eingehende Zweige zuerst, sonst zeitlich (stabil sortiert)
        eingehend_je_zweig = [self._ist_amt(anlage, z.get('channel'), amt) for z in zweige]
        eingehend = any(eingehend_je_zweig)
        zweige = [z for _ein, z in sorted(zip(eingehend_je_zweig, zweige), key=lambda p: not p[0])]
        kopf = zweige[0]
        src = _text(kopf.get('src'))
        if src.lower() in OHNE_NUMMER:
            src = ''
        an = _text(kopf.get('dst'))
        if anlage.sudo().asterisk_profil == 'freepbx' and _text(kopf.get('did')):
            an = _text(kopf.get('did'))
        # Nur eingehende Gruppen gleicht der Kern ab: die Annahme sonst nicht deuten
        geraet, dauer, zeit = self._annahme(anlage, zweige, amt) if eingehend else (None, 0, None)
        return {
            'gruppe': lid,
            'beginn': erster['zeit_utc'],
            'beginn_alt': erster.get('zeit_utc_alt') or None,
            'ende': max(_zweig_ende(z) for z in zweige),
            'richtung': 'eingehend' if eingehend else 'ausgehend',
            'von': src,
            'an': an,
            'ziele': sorted({_text(z.get('dst')) for z in zweige} - {'', ZIEL_START}),
            'geraete': sorted({self._kanal_geraet(anlage, z.get('dstchannel'), amt) for z in zweige}
                              - {None, WEITERLEITUNG}),
            'annahmen': [{'geraet': geraet, 'dauer_s': dauer, 'zeit': zeit}] if geraet else [],
            'weiterleitung': geraet == WEITERLEITUNG,
        }

    def _annahme(self, anlage, zweige, amt=None):
        """Return ``(device, talk seconds, answer time)``; device ``WEITERLEITUNG`` or ``None``.

        Answer time (UTC) = start + (``duration`` − ``billsec``) of the answering leg.
        ``zweige``: incoming legs first. ``amt`` as in ``_ist_amt``.

        * Answered on a device: leg with ``ANSWERED``, ``lastapp`` in ``ANNAHME_APPS`` and a
          device as ``dstchannel`` (no trunk, no ``Local``). This covers FreePBX queues and ring
          groups that ring the members via ``Local/...;2`` -> ``PJSIP/<ext>``.
        * Forwarding: a ``Local/...`` leg or an incoming leg with a trunk as ``dstchannel``, and
          a leg to a trunk with ``ANSWERED`` and ``billsec`` > 0 in the same group. Unlike the
          Ansitel adapter, the incoming leg itself may be that answered trunk leg: Asterisk writes
          a direct forwarding (``Dial`` from the incoming route straight to the trunk) as a single
          CDR row; with two rows (e.g. a first attempt, then the answered dial) either may answer.
        * Otherwise (voicemail, queue nobody answered, ``Local`` without answered trunk leg):
          not answered. Known limit: a mobile mailbox behind a forwarding answers from the
          PBX's point of view and counts as forwarding.
        """
        amt = self._amt_von(anlage, amt)
        for zweig in zweige:
            geraet = self._kanal_geraet(anlage, zweig.get('dstchannel'), amt)
            if geraet and geraet != WEITERLEITUNG and _angenommen(zweig) \
                    and _text(zweig.get('lastapp')) in ANNAHME_APPS:
                return geraet, _ganzzahl(zweig.get('billsec')), _annahmezeit(zweig)

        def ist_local(kanal):
            return self._kanal_endpunkt(kanal)[0] == 'Local'

        umgeleitet = any(
            ist_local(z.get('channel')) or ist_local(z.get('dstchannel'))
            or (self._ist_amt(anlage, z.get('channel'), amt) and self._ist_amt(anlage, z.get('dstchannel'), amt))
            for z in zweige)
        if umgeleitet:
            for zweig in zweige:
                if self._ist_amt(anlage, zweig.get('dstchannel'), amt) and _angenommen(zweig) \
                        and _ganzzahl(zweig.get('billsec')) > 0:
                    return WEITERLEITUNG, _ganzzahl(zweig.get('billsec')), _annahmezeit(zweig)
        return None, 0, None
