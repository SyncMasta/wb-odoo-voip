"""Fake Asterisk Manager Interface for the tests (never a real PBX).

A small TCP server on ``127.0.0.1:0`` that speaks the AMI framing (banner line, blocks of
``Key: Value`` lines ended by an empty line), checks the MD5 login like ``manager.c`` and
enforces the permission classes per action (``writeperm & authority``). The answers follow the
literal forms of ``main/db.c`` and ``res/res_pjsip/pjsip_configuration.c`` (Asterisk 22).
"""
import datetime
import hashlib
import os
import secrets
import socket
import socketserver
import ssl
import tempfile
import threading
import time

BANNER = b'Asterisk Call Manager/9.0.0\r\n'
# Klassen je Aktion wie in manager.c/db.c/pjsip_configuration.c; leer = ohne Klasse erlaubt
KLASSEN = {
    'Challenge': set(), 'Login': set(), 'Logoff': set(), 'Ping': set(),
    'DBGet': {'system', 'reporting'}, 'DBPut': {'system'}, 'DBDel': {'system'},
    'PJSIPShowEndpoints': {'system'}, 'Setvar': {'call'},
    'Command': {'command'}, 'Originate': {'originate'}, 'GetConfig': {'system', 'config'},
    'ModuleLoad': {'system'},
}
RIESIG_BYTES = 2_100_000


def _md5(text):
    return hashlib.md5(text.encode(), usedforsecurity=False).hexdigest()


def selbstsigniert(hostname):
    """Return ``(cert_pem, key_pem)`` of a fresh self-signed certificate for ``hostname``."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    schluessel = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostname)])
    jetzt = datetime.datetime.now(datetime.timezone.utc)
    zertifikat = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name)
        .public_key(schluessel.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(jetzt - datetime.timedelta(minutes=5))
        .not_valid_after(jetzt + datetime.timedelta(hours=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(hostname)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(schluessel, hashes.SHA256())
    )
    cert_pem = zertifikat.public_bytes(serialization.Encoding.PEM).decode()
    key_pem = schluessel.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    return cert_pem, key_pem


class _Verbindung(socketserver.BaseRequestHandler):
    """One AMI session of the fake."""

    def handle(self):
        fake = self.server.fake
        sock = self.request
        sock.settimeout(10)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            if 'tls' in fake.stoerungen:
                sock = fake.tls_kontext().wrap_socket(sock, server_side=True)
            self.sock = sock
            self.angemeldet = False
            self.challenge = None
            self._schicken(b'SSH-2.0-OpenSSH_9.6\r\n' if 'falsches_banner' in fake.stoerungen else BANNER)
            puffer = b''
            while True:
                daten = sock.recv(65536)
                if not daten:
                    return
                with fake.sperre:
                    fake.roh += daten
                puffer += daten
                while b'\r\n\r\n' in puffer:
                    roh, puffer = puffer.split(b'\r\n\r\n', 1)
                    block = self._zerlegen(roh)
                    if not block:
                        continue
                    with fake.sperre:
                        fake.aufrufe.append(block)
                    if 'haengt' in fake.stoerungen:
                        continue
                    if not self._bearbeiten(block):
                        return
        except OSError:
            # Abbruch durch den Client (Zeitlimit, TLS-Fehler) gehört zum Test, kein Fehlerbericht
            return

    @staticmethod
    def _zerlegen(roh):
        block = {}
        for zeile in roh.decode('utf-8', 'replace').split('\r\n'):
            name, trenner, wert = zeile.partition(':')
            if trenner:
                block.setdefault(name.strip(), wert.strip())
        return block

    def _schicken(self, daten):
        fake = self.server.fake
        if 'langsam' in fake.stoerungen and daten != BANNER:
            for i in range(len(daten)):
                self.sock.sendall(daten[i:i + 1])
                time.sleep(0.1)
        elif 'byteweise' in fake.stoerungen:
            for i in range(len(daten)):
                self.sock.sendall(daten[i:i + 1])
        else:
            self.sock.sendall(daten)

    def _block(self, *zeilen):
        self._schicken(''.join(f'{zeile}\r\n' for zeile in zeilen).encode() + b'\r\n')

    def _fremd(self):
        """Blocks that do not belong to the running action (other or no ActionID)."""
        if 'fremde_ereignisse' in self.server.fake.stoerungen:
            self._block('Event: FullyBooted', 'Privilege: system,all', 'Uptime: 12', 'Status: Fully Booted')
            self._block('Event: DBGetResponse', 'Family: CF', 'Key: 1001', 'Val: 0000', 'ActionID: fremd-1')
            self._block('Event: EndpointList', 'ActionID: fremd-2', 'ObjectType: endpoint', 'ObjectName: 9999')
            self._block('Response: Error', 'ActionID: fremd-3', 'Message: Permission denied')

    def _antwort(self, aid, status, *zeilen):
        kopf = [f'Response: {status}'] + ([f'ActionID: {aid}'] if aid is not None else [])
        self._block(*kopf, *zeilen)

    def _bearbeiten(self, block):
        """Answer one action block; return False to close the connection."""
        fake = self.server.fake
        aktion = block.get('Action', '')
        aid = block.get('ActionID')
        self._fremd()
        if aktion.lower() not in ('challenge', 'login') and not self.angemeldet:
            self._antwort(aid, 'Error', 'Message: Authentication Required')
            return True
        name = next((n for n in KLASSEN if n.lower() == aktion.lower()), None)
        if name is None:
            self._antwort(aid, 'Error', f'Message: Invalid/unknown command: {aktion}. '
                          'Use Action: ListCommands to show available commands.')
            return True
        klassen = KLASSEN[name]
        if klassen and not klassen & fake.rechte:
            self._antwort(aid, 'Error', 'Message: Permission denied')
            return True
        return getattr(self, f'_a_{name.lower()}')(block, aid)

    # --- Aktionen ---

    def _a_challenge(self, block, aid):
        if block.get('AuthType', '').lower() != 'md5':
            self._antwort(aid, 'Error', 'Message: Must specify AuthType')
            return True
        self.challenge = str(secrets.randbelow(10 ** 9))
        self._antwort(aid, 'Success', f'Challenge: {self.challenge}')
        return True

    def _a_login(self, block, aid):
        fake = self.server.fake
        gut = block.get('Username') == fake.benutzer and 'login_falsch' not in fake.stoerungen
        if block.get('AuthType', '').lower() == 'md5':
            gut = gut and self.challenge is not None and block.get('Key') == _md5(self.challenge + fake.secret)
        else:
            gut = gut and block.get('Secret') == fake.secret
        if not gut:
            self._antwort(aid, 'Error', 'Message: Authentication failed')
            return False
        self.angemeldet = True
        self._antwort(aid, 'Success', 'Message: Authentication accepted')
        if 'fremde_ereignisse' in fake.stoerungen:
            self._block('Event: FullyBooted', 'Privilege: system,all', 'Status: Fully Booted')
        return True

    def _a_logoff(self, block, aid):
        self._antwort(aid, 'Goodbye', 'Message: Thanks for all the fish.')
        return False

    def _a_ping(self, block, aid):
        self._antwort(aid, 'Success', 'Ping: Pong', 'Timestamp: 1764590000.000000')
        return True

    def _a_dbget(self, block, aid):
        fake = self.server.fake
        family, key = block.get('Family', ''), block.get('Key', '')
        if not family:
            self._antwort(aid, 'Error', 'Message: No family specified.')
            return True
        if (family, key) not in fake.astdb:
            self._antwort(aid, 'Error', 'Message: Database entry not found')
            return True
        if 'riesig' in fake.stoerungen:
            self._antwort(aid, 'Success', 'EventList: start', 'Message: Result will follow')
            self._schicken(b'Event: DBGetResponse\r\nVal: ' + b'x' * RIESIG_BYTES + b'\r\n\r\n')
            return True
        self._antwort(aid, 'Success', 'EventList: start', 'Message: Result will follow')
        self._fremd()
        self._block('Event: DBGetResponse', f'Family: {family}', f'Key: {key}', f'Val: {fake.astdb[family, key]}',
                    *([f'ActionID: {aid}'] if aid is not None else []))
        if 'ohne_dbgetcomplete' in fake.stoerungen:
            # ältere Asterisk-Versionen (16/18, FreePBX 15/16) beenden DBGet ohne DBGetComplete
            return True
        if 'dbgetcomplete_spaet' in fake.stoerungen:
            # DBGetComplete erst kurz nach der Antwort: der Client wartet nicht darauf, die nächste Aktion
            # überspringt den Block mit der alten ActionID
            time.sleep(0.2)
        self._block('Event: DBGetComplete', *([f'ActionID: {aid}'] if aid is not None else []),
                    'EventList: Complete', 'ListItems: 1')
        return True

    def _a_dbput(self, block, aid):
        family, key = block.get('Family', ''), block.get('Key', '')
        if not family:
            self._antwort(aid, 'Error', 'Message: No family specified')
            return True
        if not key:
            self._antwort(aid, 'Error', 'Message: No key specified')
            return True
        self.server.fake.astdb[family, key] = block.get('Val', '')
        self._antwort(aid, 'Success', 'Message: Updated database successfully')
        return True

    def _a_dbdel(self, block, aid):
        family, key = block.get('Family', ''), block.get('Key', '')
        if self.server.fake.astdb.pop((family, key), None) is None:
            self._antwort(aid, 'Error', 'Message: Database entry not found')
        else:
            self._antwort(aid, 'Success', 'Message: Key deleted successfully')
        return True

    def _a_pjsipshowendpoints(self, block, aid):
        endpunkte = self.server.fake.endpunkte
        if not endpunkte:
            self._antwort(aid, 'Error', 'Message: No endpoints found')
            return True
        self._antwort(aid, 'Success', 'EventList: start',
                      'Message: A listing of Endpoints follows, presented as EndpointList events')
        for name in endpunkte:
            self._fremd()
            self._block('Event: EndpointList', f'ActionID: {aid}', 'ObjectType: endpoint', f'ObjectName: {name}',
                        'Transport: ', f'Aor: {name}', f'Auths: {name}', 'OutboundAuths: ',
                        f'Contacts: {name}/sip:{name}@192.0.2.10:5060,', 'DeviceState: Not in use',
                        'ActiveChannels: ')
        self._block('Event: EndpointListComplete', f'ActionID: {aid}', 'EventList: Complete',
                    f'ListItems: {len(endpunkte)}')
        return True

    def _a_setvar(self, block, aid):
        if not block.get('Variable'):
            self._antwort(aid, 'Error', 'Message: No variable specified')
            return True
        self.server.fake.globale[block['Variable']] = block.get('Value', '')
        self._antwort(aid, 'Success', 'Message: Variable Set')
        return True

    def _a_command(self, block, aid):
        self._antwort(aid, 'Follows', 'Output: unexpected')
        return True

    _a_originate = _a_getconfig = _a_moduleload = _a_command


class FakeAmi:
    """Threaded fake AMI server on ``127.0.0.1:0``.

    ``astdb`` maps ``(family, key)`` to values, ``endpunkte`` lists PJSIP endpoint names,
    ``rechte`` holds the write classes of the AMI user, ``aufrufe`` records every received
    block, ``roh`` every received byte. ``stoerungen`` switches faults on: ``byteweise``,
    ``fremde_ereignisse``, ``falsches_banner``, ``login_falsch``, ``haengt``, ``riesig``, ``tls``,
    ``langsam`` (one byte every 0.1 s, for the overall time limit), ``ohne_dbgetcomplete`` (DBGet
    ends with ``DBGetResponse`` only, like Asterisk 16/18) and ``dbgetcomplete_spaet``
    (``DBGetComplete`` 0.2 s after the response).
    """

    def __init__(self, benutzer, secret):
        self.benutzer = benutzer
        self.secret = secret
        self.astdb = {}
        self.endpunkte = []
        self.rechte = {'system', 'call'}
        self.aufrufe = []
        self.roh = b''
        self.globale = {}
        self.stoerungen = set()
        self.sperre = threading.Lock()
        self.tls_cert_pem = None
        self.tls_key_pem = None
        self._server = None
        self._thread = None
        self.port = None

    def tls_kontext(self):
        """Server TLS context from ``tls_cert_pem``/``tls_key_pem`` (files only for the load)."""
        kontext = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        with tempfile.TemporaryDirectory() as ordner:
            cert, key = os.path.join(ordner, 'cert.pem'), os.path.join(ordner, 'key.pem')
            with open(cert, 'w') as datei:
                datei.write(self.tls_cert_pem)
            with open(key, 'w') as datei:
                datei.write(self.tls_key_pem)
            kontext.load_cert_chain(cert, key)
        return kontext

    def aktionen(self):
        with self.sperre:
            return [block.get('Action') for block in self.aufrufe]

    def start(self):
        server = socketserver.ThreadingTCPServer(('127.0.0.1', 0), _Verbindung, bind_and_activate=False)
        server.daemon_threads = True
        server.block_on_close = False
        server.allow_reuse_address = True
        server.server_bind()
        server.server_activate()
        server.fake = self
        self._server = server
        self.port = server.server_address[1]
        self._thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._thread.join(timeout=5)
            self._server = None
