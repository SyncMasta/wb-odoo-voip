"""Adapter for an own Whisper server with the OpenAI-compatible API (spec 8).

``POST {basis_url}/v1/audio/transcriptions`` answers synchronously, so ``_senden`` only checks
the configuration and returns a local ID; ``_ergebnis`` sends one request per track (format
``kanaele``) or one for the mixed track (``mix``). The audio stays available through
``auftrag._spuren()`` until the job is ``transkribiert``, so a temporary error repeats the
requests with the backoff of the job.

The base URL is entered by the system administration, but it must not reach services of the
Odoo host itself: only ``https://``, host checked with ``host_gueltig``, and before every request
``adressen_pruefen`` (no loopback, link-local, reserved addresses; private networks allowed).
The request then goes to the checked IP (the name stays Host header and TLS server name), so a
second DNS answer cannot switch to a blocked address, and redirects are never followed.
"""
import ipaddress
import re
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.wb_voip.tools.netz import ZielGesperrt, adressen_pruefen, host_gueltig

from .adapter import TranskriptFehler
from .adapter_voxtral import _pruefen

PFAD_TRANSKRIPTION = '/v1/audio/transcriptions'
PFAD_MODELLE = '/v1/models'
# Verbindungs- und Lesezeit (Sekunden), vorgegeben für alle Adapter
TIMEOUT = (5, 30)
# Lokale Erkennung braucht für eine ganze Spur deutlich länger als 30 s (läuft nur im Cron)
TIMEOUT_TRANSKRIPTION = (5, 300)
# Name des Modells in der OpenAI-API; eigene Server erwarten meist ihren Modellnamen (Feld „Model“)
STANDARD_MODELL = 'whisper-1'
HTTPS_PORT = 443
# Pfad der Basisadresse: nur einfache Teile (kein Prozent-Escape, keine Leerzeichen)
BASIS_PFAD = re.compile(r'(/[A-Za-z0-9._~-]+)*/?')


def ziel(basis_url):
    """Split ``basis_url`` into ``(host, port, pfad)``.

    Raises ``ZielGesperrt`` unless it is ``https://host[:port][/path]`` with a plain host name or
    IP (``host_gueltig``), without user info, query or fragment. ``pfad`` has no trailing slash.
    """
    if not isinstance(basis_url, str) or not basis_url:
        raise ZielGesperrt("no base URL")
    # nur sichtbare ASCII-Zeichen: urlsplit entfernt Tabs und Zeilenumbrüche stillschweigend
    if not all('!' <= zeichen <= '~' for zeichen in basis_url):
        raise ZielGesperrt("invalid base URL")
    teile = urlsplit(basis_url)
    try:
        port = teile.port
    except ValueError:
        raise ZielGesperrt("invalid port") from None
    if teile.scheme != 'https' or '@' in teile.netloc or teile.query or teile.fragment \
            or basis_url.endswith(('?', '#')):
        raise ZielGesperrt("invalid base URL")
    host = teile.hostname
    if not host or not host_gueltig(host) or not BASIS_PFAD.fullmatch(teile.path):
        raise ZielGesperrt("invalid base URL")
    if port is None:
        port = HTTPS_PORT
    if not 1 <= port <= 65535:
        raise ZielGesperrt("invalid port")
    return host, port, teile.path.rstrip('/')


def _ist_ip(host):
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _in_url(host):
    """Return ``host`` as it appears in a URL or Host header (IPv6 in brackets)."""
    return '[%s]' % host if ':' in host else host


class _FesteAdresse(HTTPAdapter):
    """Transport adapter for one checked target.

    The URL carries the checked IP; TLS sends ``host`` as server name (SNI) and checks the
    certificate against ``host``, so the certificate check stays as strict as with the name.
    No retries of its own: the job backoff repeats.
    """

    def __init__(self, host):
        self._host = host
        super().__init__(max_retries=0)

    def init_poolmanager(self, *args, **kwargs):
        kwargs['server_hostname'] = self._host
        kwargs['assert_hostname'] = self._host
        super().init_poolmanager(*args, **kwargs)


def _anfrage(methode, basis_url, pfad, timeout=TIMEOUT, headers=None, **kwargs):
    """Check the target and send one request to its checked IP; map errors to ``TranskriptFehler``.

    Every call resolves the name once (``adressen_pruefen``) and connects to the first address of
    that answer. Redirects are not followed. Exceptions are dropped (``from None``): their text
    may contain request headers.
    """
    try:
        host, port, basis_pfad = ziel(basis_url)
        _familie, ip = adressen_pruefen(host, port, loopback_erlaubt=False)[0]
    except ZielGesperrt:
        raise TranskriptFehler('dauerhaft', 'Target address not allowed') from None
    except OSError:
        # DNS-Fehler (socket.gaierror) können vorübergehend sein
        raise TranskriptFehler('voruebergehend', 'Name resolution failed') from None
    kopf = dict(headers or {})
    kopf['Host'] = _in_url(host) if port == HTTPS_PORT else '%s:%d' % (_in_url(host), port)
    url = 'https://%s:%d%s%s' % (_in_url(ip.split('%', 1)[0]), port, basis_pfad, pfad)
    try:
        with requests.Session() as sitzung:
            sitzung.mount('https://', _FesteAdresse(host))
            return sitzung.request(methode, url, headers=kopf, timeout=timeout, allow_redirects=False, **kwargs)
    except requests.exceptions.Timeout:
        raise TranskriptFehler('voruebergehend', 'Timeout') from None
    except requests.exceptions.ConnectionError:
        raise TranskriptFehler('voruebergehend', 'Connection error') from None
    except requests.exceptions.RequestException:
        raise TranskriptFehler('dauerhaft', 'Request failed') from None


def _antwort_pruefen(antwort):
    """Like ``_pruefen`` of Voxtral, but a redirect (3xx) is an error: it is never followed."""
    if 300 <= antwort.status_code < 400:
        raise TranskriptFehler('dauerhaft', 'HTTP %d' % antwort.status_code)
    return _pruefen(antwort)


class WbVoipTranskriptAnbieterWhisper(models.Model):
    _inherit = 'wb.voip.transkript.anbieter'

    code = fields.Selection(selection_add=[('whisper', 'Whisper (own server)')])

    def _adapter_modell(self):
        return dict(super()._adapter_modell(), whisper='wb.voip.transkript.adapter.whisper')

    @api.constrains('code', 'basis_url')
    def _check_whisper_basis_url(self):
        # Beim Speichern ohne DNS: Form der Adresse, IP-Literale schon hier gegen gesperrte Netze;
        # Namen prüft der Adapter vor jeder Anfrage
        for anbieter in self.filtered(lambda a: a.code == 'whisper'):
            try:
                host, port, _pfad = ziel(anbieter.basis_url)
                if _ist_ip(host):
                    adressen_pruefen(host, port, loopback_erlaubt=False)
            except (ZielGesperrt, OSError):
                raise ValidationError(self.env._(
                    "The base URL of the Whisper server must look like https://host[:port][/path] "
                    "and must not point to the Odoo host itself (loopback, link-local or reserved "
                    "addresses).")) from None


class WbVoipTranskriptAdapterWhisper(models.AbstractModel):
    """Own Whisper server (OpenAI-compatible): synchronous, one request per track."""

    _name = 'wb.voip.transkript.adapter.whisper'
    _inherit = 'wb.voip.transkript.adapter'
    _description = 'WB VoIP Transcripts: Whisper server adapter'

    def _faehigkeiten(self, anbieter):
        # kein Webhook, kein Löschen: die Anfrage ist zustandslos
        return frozenset({'kanaele', 'mix'})

    def _aufnahmeformat(self, anbieter):
        # kein Kanal-Parameter: getrennte Spuren trennen die Sprecher exakt
        return 'kanaele'

    def _schluessel_pflicht(self, anbieter):
        return False

    def _laufzeit_s(self, auftrag, schritt):
        if schritt != 'abholen':
            return super()._laufzeit_s(auftrag, schritt)
        # je Spur eine synchrone Transkription mit langem Lese-Timeout
        return sum(TIMEOUT_TRANSKRIPTION) * max(auftrag.kanaele or 1, 1)

    def _kopf(self, anbieter):
        schluessel = self._schluessel(anbieter, pflicht=False)
        return {'Authorization': 'Bearer ' + schluessel} if schluessel else {}

    def _verbindung_testen(self, anbieter):
        """Ask the server for its models; a failure names the address and the HTTP status."""
        antwort = _anfrage('get', anbieter.basis_url, PFAD_MODELLE, headers=self._kopf(anbieter))
        try:
            _antwort_pruefen(antwort)
        except TranskriptFehler as fehler:
            # die Adresse trägt keine Geheimnisse (nur Administratoren pflegen sie)
            raise UserError(self.env._("Whisper server %(adresse)s: %(fehler)s",
                                       adresse=anbieter.basis_url, fehler=fehler.text)) from None
        return self.env._("The Whisper server %(adresse)s answers.", adresse=anbieter.basis_url)

    def _senden(self, auftrag, spuren, mimetype):
        """Return a local ID; the transcription runs in ``_ergebnis`` (synchronous server).

        Address and a saved key are checked here so that a wrong setup fails the job early.
        """
        anbieter = auftrag.anbieter_id
        try:
            ziel(anbieter.basis_url)
        except ZielGesperrt:
            raise TranskriptFehler('dauerhaft', 'Target address not allowed') from None
        self._schluessel(anbieter, pflicht=False)
        return 'sync-%d' % auftrag.id

    def _status(self, auftrag):
        return 'fertig'

    def _ergebnis(self, auftrag):
        anbieter = auftrag.anbieter_id
        kopf = self._kopf(anbieter)
        daten = [('model', anbieter.modell or STANDARD_MODELL), ('response_format', 'verbose_json')]
        if anbieter.sprache:
            daten.append(('language', anbieter.sprache))
        # gleiches Antwortformat wie Voxtral (OpenAI verbose_json): dieselbe Auswertung der Segmente
        voxtral = self.env['wb.voip.transkript.adapter.voxtral']
        segmente = []
        for spur, ton in auftrag._spuren():
            antwort = _anfrage('post', anbieter.basis_url, PFAD_TRANSKRIPTION, timeout=TIMEOUT_TRANSKRIPTION,
                               headers=kopf, data=daten, files={'file': ('spur-%s.webm' % spur, ton, 'audio/webm')})
            segmente += voxtral._segmente(auftrag, spur, _antwort_pruefen(antwort))
        # nach Zeit gemischt; bei gleichem Beginn bleibt die Reihenfolge der Spuren
        segmente.sort(key=lambda segment: segment['start'])
        # Whisper meldet die Sprache als Namen („german“), nicht als Code: die eingestellte gilt
        return {'sprache': anbieter.sprache or False, 'segmente': segmente,
                'text': ' '.join(segment['text'] for segment in segmente)}
