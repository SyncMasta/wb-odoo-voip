"""Adapter for Asterisk and FreePBX PBXs (contract ``wb.voip.adapter``).

``_ami`` is the only place that opens an AMI session. States live in the AstDB under the keys
of the FreePBX feature codes (``CF/<ext>`` immediate forwarding, ``DND/<ext>`` do not disturb),
so the quick key, the feature code on the desk phone and the dial plan agree. Messages of the
errors never contain host, user or secret; the log names only action, kind and exception type.
``_cdr_verbinden`` is the only place that opens a connection to the CDR database (read-only).
"""
import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from odoo import models

from odoo.addons.wb_voip_anlagen.tools.adapter import (
    AdapterFehler, AdapterNichtErreichbar, AdapterZuVieleAnfragen)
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
            'abgelehnt': _("The AMI user lacks the permission class system (and call for lamps)."),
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
        """Return the AstDB value or ``None`` if the key does not exist (within a session)."""
        try:
            ereignisse = sitzung.liste('DBGet', 'DBGetComplete', Family=familie, Key=schluessel)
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
            'tls': _("The CDR database does not offer TLS."),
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
        (``zu_viele``) or ``AsteriskFehler`` with a fixed text.
        """
        art = None
        verbindung = None
        try:
            verbindung = self._cdr_verbinden(anlage)
            return arbeit(verbindung)
        except cdr_db.CdrFehler as exc:
            art = exc.art
        except ValueError as exc:
            # ungültige Tabelle, Spalten oder Zeitzone (die Felder prüfen das schon): nur der Typ ins Log
            _logger.warning("[wb_voip_asterisk] CDR: Einrichtung ungültig (%s)", type(exc).__name__)
            art = 'eingerichtet'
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
        """Log in, ``Ping`` and count the endpoints in one session; with a CDR database also read it.

        The CDR check runs the query with ``LIMIT 0`` (permission and columns). Raises
        ``AsteriskFehler`` on failure; the message never names host, user or password.
        """
        def arbeit(sitzung):
            sitzung.aktion('Ping')
            return len(self._endpunkte_lesen(sitzung))
        text = self.env._("AMI connected, %s endpoints.", self._ami(anlage, arbeit))
        if not self._cdr_konfiguriert(anlage):
            return text
        daten = anlage.sudo()
        typ, tabelle = daten.asterisk_cdr_typ, daten.asterisk_cdr_tabelle
        spalten = cdr_db.spalten_fuer(daten.asterisk_profil)
        fehler = None
        try:
            self._cdr(anlage, lambda verbindung: cdr_db.pruefen(verbindung, typ, tabelle, spalten))
        except AsteriskFehler as exc:
            fehler = exc
        if fehler is None:
            return self.env._("%s Call list readable.", text)
        raise type(fehler)(self.env._("%(ami)s Call list not readable: %(cdr)s", ami=text, cdr=str(fehler)))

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
        """Call list from the CDR database: the grouping of the rows (``_cdr_lesen``) is still missing."""
        raise AsteriskFehler(self._ami_texte()['eingerichtet'])
