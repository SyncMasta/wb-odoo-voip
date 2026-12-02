"""Short sessions with the Asterisk Manager Interface (AMI).

Pure Python (``socket``, ``ssl``, ``hashlib``, ``secrets``) without Odoo, so it can be tested in
isolation. A session connects to one of the already checked addresses (``netz.adressen_pruefen``),
never to the host name again, checks the banner, logs in with the MD5 challenge and
``Events: off``, runs a few actions and logs off.

Only the actions in ``ERLAUBTE_AKTIONEN`` are ever sent; anything else is a programming error
(``ValueError``). ``Setvar`` is limited to the device states of the FreePBX lamps. The secret only
enters the MD5 key, never the wire, a log line, an error text or a ``repr``. Error texts and log
lines name only the action, the kind of error and the exception type.
"""
import hashlib
import logging
import re
import secrets
import socket
import ssl
import time

_logger = logging.getLogger(__name__)

# Zeitgrenzen (Sekunden): Verbindung und jedes Lesen/Schreiben, ganze Sitzung
AMI_TIMEOUT = 5
AMI_GESAMT = 15
# Grenzen je Antwort: Bytes und Blöcke (Antwort plus Ereignisse, auch fremde)
AMI_MAX_BYTES = 2_000_000
AMI_MAX_EREIGNISSE = 10_000
# Positivliste (Entscheidung 01.12.2026): nie eine andere Aktion senden
ERLAUBTE_AKTIONEN = (
    'Challenge', 'Login', 'Logoff', 'Ping', 'DBGet', 'DBPut', 'DBDel', 'PJSIPShowEndpoints', 'Setvar',
)
# Diese Aktionen führt nur die Sitzung selbst aus
SITZUNGS_AKTIONEN = ('Challenge', 'Login', 'Logoff')
FELD_MAX = 256
BANNER = 'Asterisk Call Manager/'
BANNER_MAX = 1024
ENDE = b'\r\n\r\n'
# Feldnamen: Buchstaben, Ziffern, Bindestrich, Unterstrich; Action/ActionID setzt nur die Sitzung
FELDNAME = re.compile(r'[A-Za-z][A-Za-z0-9_-]{0,63}')
RESERVIERT = {'action', 'actionid'}
# Setvar nur für die Lampen am Tischtelefon (FreePBX Custom:DND<Nst>/Custom:CF<Nst>), nur global,
# Nebenstelle nur Ziffern (sonst träfe z. B. Custom:CFB1001 eine fremde Lampe)
SETVAR_VARIABLE = re.compile(r'DEVICE_STATE\(Custom:(DND|CF)[0-9]{1,20}\)')
SETVAR_WERTE = {'BUSY', 'NOT_INUSE', 'UNAVAILABLE'}
CHALLENGE = re.compile(r'[A-Za-z0-9]{1,64}')
# Fehlermeldungen der Anlage (db.c, pjsip_configuration.c, manager.c)
MELDUNG_NICHT_GEFUNDEN = ('database entry not found', 'no endpoints found')

# 'tls': Zertifikat oder Handshake beim Verbinden gescheitert (kein Netzfehler, ein neuer Versuch hilft nicht)
ARTEN = {'netz', 'tls', 'anmeldung', 'abgelehnt', 'form', 'zu_gross', 'nicht_gefunden'}
# Nach diesen Fehlern ist der Datenstrom nicht mehr verlässlich: kein Logoff, nur schließen
ARTEN_KAPUTT = {'netz', 'tls', 'form', 'zu_gross'}


class AmiFehler(Exception):
    """AMI error of kind ``art``; the text is only the kind (no host, user, secret or answer)."""

    def __init__(self, art):
        if art not in ARTEN:
            raise ValueError("unknown AMI error kind")
        super().__init__(art)
        self.art = art

    def __str__(self):
        return self.art


def _feld_pruefen(name, wert):
    """Return ``(name, value)`` as text; raise ``AmiFehler('form')`` for unsafe names or values."""
    if not isinstance(name, str) or not FELDNAME.fullmatch(name):
        raise AmiFehler('form')
    if isinstance(wert, int) and not isinstance(wert, bool):
        wert = str(wert)
    if not isinstance(wert, str) or len(wert) > FELD_MAX:
        raise AmiFehler('form')
    # nur sichtbare Zeichen und Leerzeichen: kein CR/LF (zweite Zeile, zweite Aktion), kein NUL
    if not all(zeichen == ' ' or (zeichen.isprintable() and zeichen not in '\r\n') for zeichen in wert):
        raise AmiFehler('form')
    return name, wert


def _setvar_pruefen(felder):
    """``Setvar`` only as global device state of a lamp (no channel, known state)."""
    if set(felder) != {'Variable', 'Value'}:
        raise ValueError("Setvar needs exactly Variable and Value")
    if not isinstance(felder['Variable'], str) or not SETVAR_VARIABLE.fullmatch(felder['Variable']):
        raise ValueError("Setvar only for DEVICE_STATE(Custom:DND|CF<ext>)")
    if felder['Value'] not in SETVAR_WERTE:
        raise ValueError("Setvar value is no allowed device state")


class AmiSitzung:
    """One short AMI session (context manager).

    ``adressen`` is the checked list ``[(family, ip)]`` from ``netz.adressen_pruefen``; the session
    connects to the first reachable one. ``host_name`` serves only the TLS server name and
    hostname check. ``tls_ca`` is an optional PEM text with the trusted CA certificates (else the
    system store). ``geraetestatus`` must be True (lamps switched on at the PBX) for ``Setvar``.
    """

    def __init__(self, adressen, port, host_name, tls, tls_ca, benutzer, secret, *, geraetestatus=False):
        if not adressen:
            raise ValueError("no addresses")
        self._adressen = list(adressen)
        self._port = port
        self._host_name = host_name
        self._tls = bool(tls)
        self._tls_ca = tls_ca or None
        self._geraetestatus = geraetestatus is True
        # Benutzer geht als Feld auf die Leitung, also dieselbe Prüfung wie jedes Feld
        _feld_pruefen('Username', benutzer)
        self._benutzer = benutzer
        if not isinstance(secret, str) or not secret:
            raise AmiFehler('anmeldung')
        self._secret = secret
        self._sock = None
        self._puffer = bytearray()
        self._frist = None
        self._kaputt = False

    def __repr__(self):
        return '<AmiSitzung>'

    # --- Fehler ---

    def _fehler(self, aktion, art, ursache=None):
        """Log (action, kind, exception type) and return the error to raise outside ``except``."""
        if art in ARTEN_KAPUTT:
            self._kaputt = True
        # Fehlender Schlüssel ist Alltag; ein abgelehntes Setvar (Lampe ohne write=call) meldet der Adapter
        # selbst einmal je Worker und Anlage, sonst stünde bei jedem Tastendruck eine Warnung im Log
        alltag = art == 'nicht_gefunden' or (aktion == 'Setvar' and art == 'abgelehnt')
        stufe = logging.DEBUG if alltag else logging.WARNING
        if isinstance(ursache, _Tls) and ursache.args:
            typ = ursache.args[0]
        else:
            typ = type(ursache).__name__ if ursache is not None else 'Response'
        _logger.log(stufe, "[wb_voip_asterisk] AMI %s: %s (%s)", aktion, art, typ)
        return AmiFehler(art)

    # --- Netz ---

    def _rest(self):
        """Seconds left for the next network step: ``AMI_TIMEOUT``, at most until the overall limit."""
        rest = self._frist - time.monotonic()
        if rest <= 0:
            raise TimeoutError()
        return min(AMI_TIMEOUT, rest)

    def _verbinden(self):
        sock = None
        for familie, ip in self._adressen:
            versuch = socket.socket(familie, socket.SOCK_STREAM)
            try:
                versuch.settimeout(self._rest())
                versuch.connect((ip, self._port))
                sock = versuch
                break
            except OSError:
                # nächste geprüfte Adresse; Adresse und Fehlertext bleiben hier
                versuch.close()
            except BaseException:
                # auch bei jeder anderen Ausnahme keinen offenen Socket zurücklassen
                versuch.close()
                raise
        if sock is None:
            raise ConnectionError()
        if self._tls:
            tls_fehler = None
            try:
                kontext = ssl.create_default_context(cadata=self._tls_ca)
                kontext.check_hostname = True
                kontext.verify_mode = ssl.CERT_REQUIRED
                kontext.minimum_version = ssl.TLSVersion.TLSv1_2
                sock.settimeout(self._rest())
                sock = kontext.wrap_socket(sock, server_hostname=self._host_name)
            except ssl.SSLError as exc:
                # Zertifikat ungültig, Name falsch oder kein TLS auf dem Port (auch SSLCertVerificationError);
                # ein Zeitlimit im Handshake ist kein SSLError und bleibt 'netz'
                sock.close()
                tls_fehler = exc
            except BaseException:
                sock.close()
                raise
            if tls_fehler is not None:
                # außerhalb des except-Blocks: nur der Typ geht weiter (Log), nie der Text
                raise _Tls(type(tls_fehler).__name__)
        self._sock = sock

    def _schicken(self, daten):
        self._sock.settimeout(self._rest())
        self._sock.sendall(daten)

    def _empfangen(self, zaehler):
        self._sock.settimeout(self._rest())
        daten = self._sock.recv(65536)
        if not daten:
            raise ConnectionError()
        zaehler['bytes'] += len(daten)
        if zaehler['bytes'] > AMI_MAX_BYTES:
            raise _ZuGross()
        self._puffer += daten

    def _banner_lesen(self):
        zaehler = {'bytes': 0, 'bloecke': 0}
        while b'\r\n' not in self._puffer:
            if len(self._puffer) > BANNER_MAX:
                raise _Form()
            self._empfangen(zaehler)
        zeile, _, rest = bytes(self._puffer).partition(b'\r\n')
        self._puffer = bytearray(rest)
        if not zeile.decode('ascii', 'replace').startswith(BANNER):
            raise _Form()

    def _block_lesen(self, zaehler):
        """Return the next block as dict (first value wins for repeated keys)."""
        while True:
            start = 0
            while True:
                stelle = self._puffer.find(ENDE, start)
                if stelle >= 0:
                    break
                # nur das neue Ende durchsuchen (Antwort byteweise)
                start = max(0, len(self._puffer) - len(ENDE) + 1)
                self._empfangen(zaehler)
            roh = bytes(self._puffer[:stelle])
            del self._puffer[:stelle + len(ENDE)]
            zaehler['bloecke'] += 1
            if zaehler['bloecke'] > AMI_MAX_EREIGNISSE:
                raise _ZuGross()
            block = {}
            for zeile in roh.decode('utf-8', 'replace').split('\r\n'):
                name, trenner, wert = zeile.partition(':')
                if trenner:
                    block.setdefault(name.strip(), wert.strip())
            if block:
                return block

    # --- Aktionen ---

    def _ausfuehren(self, name, felder, ende=None, max_ereignisse=None):
        """Send one action and collect its answer (and the events up to ``ende``).

        With ``max_ereignisse`` the list also ends after that many events (the end event is then
        not awaited; a late one carries this ActionID and the next action skips it as foreign).
        Blocks with another or without ``ActionID`` are skipped. Returns ``(antwort, ereignisse)``.
        """
        if self._sock is None:
            raise RuntimeError("AMI session not open")
        if self._kaputt:
            raise AmiFehler('netz')
        if name not in ERLAUBTE_AKTIONEN:
            raise ValueError("AMI action not allowed")
        if any(not isinstance(feld, str) or feld.lower() in RESERVIERT for feld in felder):
            raise ValueError("Action and ActionID are set by the session")
        if name == 'Setvar':
            # Lampen sind je Anlage standardmäßig aus (braucht write=call): ohne Freigabe nie senden
            if not self._geraetestatus:
                raise ValueError("Setvar only with device state lamps switched on")
            _setvar_pruefen(felder)
        zeilen = [_feld_pruefen(feld, wert) for feld, wert in felder.items()]
        aid = secrets.token_hex(8)
        text = f'Action: {name}\r\nActionID: {aid}\r\n' + ''.join(f'{feld}: {wert}\r\n' for feld, wert in zeilen)
        zaehler = {'bytes': 0, 'bloecke': 0}
        art = ursache = None
        try:
            self._schicken(text.encode() + b'\r\n')
            antwort = None
            while antwort is None:
                block = self._block_lesen(zaehler)
                if block.get('ActionID') == aid and 'Response' in block:
                    antwort = block
            ereignisse = []
            if ende is not None and antwort.get('Response') == 'Success':
                while True:
                    block = self._block_lesen(zaehler)
                    if block.get('ActionID') != aid or 'Event' not in block:
                        continue
                    if block['Event'] == ende:
                        break
                    ereignisse.append(block)
                    if max_ereignisse is not None and len(ereignisse) >= max_ereignisse:
                        break
        except _ZuGross as exc:
            art, ursache = 'zu_gross', exc
        except _Form as exc:
            art, ursache = 'form', exc
        except OSError as exc:
            # OSError umfasst Zeitlimit, Verbindungsabbruch und TLS-Fehler
            art, ursache = 'netz', exc
        if art:
            # außerhalb des except-Blocks: keine verkettete Ausnahme mit Adresse oder Fehlertext
            raise self._fehler(name, art, ursache)
        if antwort.get('Response') == 'Error':
            meldung = antwort.get('Message', '').strip().lower()
            if meldung in MELDUNG_NICHT_GEFUNDEN:
                raise self._fehler(name, 'nicht_gefunden')
            raise self._fehler(name, 'anmeldung' if name in ('Challenge', 'Login') else 'abgelehnt')
        return antwort, ereignisse

    def aktion(self, name, **felder):
        """Run one action and return its answer block (``Response: Success``)."""
        if name in SITZUNGS_AKTIONEN:
            raise ValueError("session actions are run by the session itself")
        return self._ausfuehren(name, felder)[0]

    def liste(self, name, ende, max_ereignisse=None, **felder):
        """Run one list action and return its events up to (without) the event ``ende``.

        ``max_ereignisse`` (keyword, AMI fields are capitalised): stop after that many events
        without waiting for ``ende``. ``DBGet`` uses 1, because Asterisk 16/18 (FreePBX 15/16)
        may send ``DBGetResponse`` without a following ``DBGetComplete``.
        """
        if name in SITZUNGS_AKTIONEN:
            raise ValueError("session actions are run by the session itself")
        if max_ereignisse is not None and (not isinstance(max_ereignisse, int) or isinstance(max_ereignisse, bool)
                                           or max_ereignisse < 1):
            raise ValueError("max_ereignisse must be a positive integer")
        return self._ausfuehren(name, felder, ende=ende, max_ereignisse=max_ereignisse)[1]

    # --- Sitzung ---

    def __enter__(self):
        if self._secret is None:
            # das Geheimnis wird nach der Anmeldung verworfen: je Anfrage eine neue Sitzung
            raise RuntimeError("an AMI session can be opened only once")
        self._frist = time.monotonic() + AMI_GESAMT
        self._kaputt = False
        art = ursache = None
        try:
            self._verbinden()
            self._banner_lesen()
        except _ZuGross as exc:
            art, ursache = 'zu_gross', exc
        except _Form as exc:
            art, ursache = 'form', exc
        except _Tls as exc:
            art, ursache = 'tls', exc
        except (OSError, ValueError) as exc:
            art, ursache = 'netz', exc
        if art:
            self._schliessen()
            raise self._fehler('Connect', art, ursache)
        try:
            antwort = self._ausfuehren('Challenge', {'AuthType': 'MD5'})[0]
            challenge = antwort.get('Challenge', '')
            if not CHALLENGE.fullmatch(challenge):
                raise self._fehler('Challenge', 'form')
            schluessel = hashlib.md5((challenge + self._secret).encode(), usedforsecurity=False).hexdigest()
            self._ausfuehren('Login', {'AuthType': 'MD5', 'Username': self._benutzer, 'Key': schluessel,
                                       'Events': 'off'})
        except AmiFehler:
            self._schliessen()
            raise
        finally:
            # nach dem Login (oder dem Fehlschlag) braucht die Sitzung das Geheimnis nicht mehr
            self._secret = None
        return self

    def __exit__(self, typ, wert, verlauf):
        try:
            if self._sock is not None and not self._kaputt:
                self._ausfuehren('Logoff', {})
        except (AmiFehler, OSError):
            # Abmelden ist Höflichkeit; die Verbindung wird ohnehin geschlossen
            pass
        finally:
            self._schliessen()
        return False

    def _schliessen(self):
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None


class _ZuGross(Exception):
    """Internal: answer exceeds ``AMI_MAX_BYTES`` or ``AMI_MAX_EREIGNISSE``."""


class _Form(Exception):
    """Internal: the peer does not speak AMI (banner, framing)."""


class _Tls(Exception):
    """Internal: TLS handshake or certificate check failed while connecting.

    The only argument is the type name of the ``ssl`` error (never its text: it can name the host).
    """
