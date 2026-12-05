"""Webhook of the transcription providers: ``POST /wb_voip_transkript/hook/<code>/<token>``.

The token is either the job's own token (``auftrag._webhook_url()``) or, for providers with one
webhook for the whole account, the provider's token (``anbieter._webhook_token()``); then the
adapter names the job by its ID at the provider.

Answers only ``{}``: 200 for a valid job token (whether or not the call is genuine; 413 if the
body is too large) and always 200 for a valid provider token (a call that names no known job of
this provider only wakes the fetching of its open jobs), 404 for an unknown token, 429 above the
rate limit. The webhook only wakes the cron that fetches results; nothing
from the body is stored. The log never contains the token, the IP or any
content; werkzeug's access log shows the path masked (``_GeheimnisFilter``).
"""
import hashlib
import hmac
import logging
import re
import threading
import time
from collections import deque

from werkzeug.exceptions import RequestEntityTooLarge

from odoo import http
from odoo.http import request

from ..models import FENSTER_S, WEBHOOK_GRENZE_IP, WEBHOOK_MAX_BYTES
from ..models.auftrag_ablauf import WEBHOOK_ROUTE

_logger = logging.getLogger(__name__)

# Token aus secrets.token_urlsafe(32): 43 Zeichen; andere Formen gar nicht erst suchen
TOKEN_MUSTER = re.compile(r'[A-Za-z0-9_-]{32,128}')
CODE_MUSTER = re.compile(r'[a-z0-9_]{1,32}')
# Obergrenze gemerkter Schlüssel je Worker; darüber wird der Speicher geleert
MAX_SPEICHER = 10000
# Grenze der Route: Odoo liest und parst Formulardaten vor dem Controller (vor Ratenbegrenzung und
# Tokenprüfung) und antwortet darüber selbst 413. Größer als WEBHOOK_MAX_BYTES, damit ein
# Anbieter-Token zwischen beiden Grenzen noch 200 bekommt (_koerper); darüber holt das Abfragen ab.
ROUTE_MAX_BYTES = 1024 * 1024
# Pfad mit Token im Access-Log von werkzeug
GEHEIMNIS_IM_PFAD = re.compile(re.escape(WEBHOOK_ROUTE) + r'[^\s?#"]+')
MASKE = WEBHOOK_ROUTE + '***'


class _GeheimnisFilter(logging.Filter):
    """Mask code and token of the webhook URL in werkzeug's access log (the token is the only
    authentication of the webhook)."""

    def filter(self, record):
        if isinstance(record.msg, str):
            record.msg = GEHEIMNIS_IM_PFAD.sub(MASKE, record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(GEHEIMNIS_IM_PFAD.sub(MASKE, arg) if isinstance(arg, str) else arg
                                for arg in record.args)
        return True


GEHEIMNIS_FILTER = _GeheimnisFilter()


def _filter_anmelden():
    """Add the mask to the ``werkzeug`` logger once per process (also on a module reload)."""
    logger = logging.getLogger('werkzeug')
    if not any(isinstance(f, _GeheimnisFilter) for f in logger.filters):
        logger.addFilter(GEHEIMNIS_FILTER)


_filter_anmelden()


class _Ratenbegrenzer:
    """Sliding window per key in this worker (pattern of the campaign webhook)."""

    def __init__(self):
        self._sperre = threading.Lock()
        self._fenster = {}

    def erlaubt(self, schluessel, grenze):
        """Count a request for ``schluessel``; return False if ``grenze`` was already reached."""
        jetzt = time.monotonic()
        with self._sperre:
            if len(self._fenster) > MAX_SPEICHER:
                self._fenster.clear()
            fenster = self._fenster.setdefault(schluessel, deque(maxlen=grenze))
            while fenster and fenster[0] <= jetzt - FENSTER_S:
                fenster.popleft()
            voll = len(fenster) >= grenze
            # Abgelehnte zählen mit: wer weiter sendet, bleibt begrenzt
            fenster.append(jetzt)
            return not voll

    def zuruecksetzen(self):
        with self._sperre:
            self._fenster.clear()


_BEGRENZER = _Ratenbegrenzer()


def ratenbegrenzer_zuruecksetzen():
    """Forget all counted requests of this worker (tests)."""
    _BEGRENZER.zuruecksetzen()


def _ip_hash(ip):
    """Return HMAC-SHA256 of the client IP keyed with ``database.secret``; the IP is never kept."""
    # sudo: Systemparameter liest nur der Server; der Schlüssel verlässt ihn nie
    schluessel = request.env['ir.config_parameter'].sudo().get_param('database.secret') or ''
    return hmac.new(schluessel.encode(), (ip or '').encode(), hashlib.sha256).hexdigest()


def _antwort(status):
    return request.make_json_response({}, status=status)


def _koerper():
    """Return the body (cached for the adapter), or ``None`` if it is larger than
    ``WEBHOOK_MAX_BYTES`` or of unknown length; then nothing of it is read.

    ``WEBHOOK_MAX_BYTES`` is checked here; the route only bounds what Odoo reads before the
    controller (``ROUTE_MAX_BYTES``, Odoo answers 413 above it). Between both limits a provider
    token still gets 200."""
    laenge = request.httprequest.content_length
    if laenge is None or laenge > WEBHOOK_MAX_BYTES:
        return None
    try:
        # werkzeug liest höchstens Content-Length Bytes; cache: der Adapter liest danach selbst
        koerper = request.httprequest.get_data(cache=True)
    except RequestEntityTooLarge:
        return None
    return koerper if len(koerper) <= WEBHOOK_MAX_BYTES else None


class TranskriptHook(http.Controller):

    @http.route(WEBHOOK_ROUTE + '<string:code>/<string:token>', type='http', auth='none', methods=['POST'],
                csrf=False, save_session=False, readonly=False, max_content_length=ROUTE_MAX_BYTES)
    def hook(self, code, token, **_formular):
        # Begrenzung vor jeder Datenbanksuche: auch Raten von Tokens kostet
        if not _BEGRENZER.erlaubt(_ip_hash(request.httprequest.remote_addr), WEBHOOK_GRENZE_IP):
            return _antwort(429)
        if not (CODE_MUSTER.fullmatch(code) and TOKEN_MUSTER.fullmatch(token)):
            return _antwort(404)
        Auftrag = request.env['wb.voip.transkript.auftrag']
        # Token je Auftrag; sonst Token des Anbieters (ein Webhook für das ganze Konto)
        auftrag = Auftrag._webhook_auftrag(code, token)
        if auftrag:
            return self._auftrag_hook(auftrag)
        anbieter = Auftrag._webhook_anbieter(code, token)
        if not anbieter:
            return _antwort(404)
        return self._anbieter_hook(Auftrag, anbieter)

    def _auftrag_hook(self, auftrag):
        """Webhook with the job's own token: 200, or 413 for a too large body."""
        if _koerper() is None:
            return _antwort(413)
        anbieter = auftrag.anbieter_id
        adapter = anbieter._adapter()
        if adapter is None:
            return _antwort(200)
        try:
            extern_id = adapter._webhook_pruefen(anbieter, request)
        except Exception as fehler:  # noqa: BLE001 - nie Details nach außen; der Cron fragt ohnehin nach
            _logger.warning("[wb_voip_transkript] Webhook Auftrag %s: Prüfung fehlgeschlagen (%s)",
                            auftrag.id, type(fehler).__name__)
            return _antwort(200)
        if auftrag._webhook_eingang(extern_id):
            _logger.info("[wb_voip_transkript] Webhook Auftrag %s: Abholen angestoßen", auftrag.id)
        return _antwort(200)

    def _anbieter_hook(self, Auftrag, anbieter):
        """Webhook with the provider's token: always 200. The webhook of such a provider fires
        for the whole account (also meetings outside Odoo), and error answers could make the
        provider switch it off. Whatever cannot be matched to a job only wakes the normal
        fetching of this provider's open jobs; nothing is taken from the body."""
        if _koerper() is None:
            return self._anbieter_abholen(Auftrag, anbieter)
        adapter = anbieter._adapter()
        if adapter is None:
            return _antwort(200)
        try:
            extern_id = adapter._webhook_pruefen(anbieter, request)
        except Exception as fehler:  # noqa: BLE001 - nie Details nach außen; der Cron fragt ohnehin nach
            _logger.warning("[wb_voip_transkript] Webhook Anbieter %s: Prüfung fehlgeschlagen (%s)",
                            anbieter.code, type(fehler).__name__)
            return self._anbieter_abholen(Auftrag, anbieter)
        auftrag = Auftrag._webhook_auftrag_extern(anbieter, extern_id)
        if not auftrag:
            return self._anbieter_abholen(Auftrag, anbieter)
        if auftrag._webhook_eingang(extern_id):
            _logger.info("[wb_voip_transkript] Webhook Auftrag %s: Abholen angestoßen", auftrag.id)
        return _antwort(200)

    def _anbieter_abholen(self, Auftrag, anbieter):
        Auftrag._webhook_anbieter_abholen(anbieter)
        return _antwort(200)
