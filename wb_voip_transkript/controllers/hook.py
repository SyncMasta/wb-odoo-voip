"""Webhook of the transcription providers: ``POST /wb_voip_transkript/hook/<code>/<token>``.

The token is either the job's own token (``auftrag._webhook_url()``) or, for providers with one
webhook for the whole account, the provider's token (``anbieter._webhook_token()``); then the
adapter names the job by its ID at the provider.

Answers only ``{}``: 200 for a valid job token (whether or not the call is genuine) and for a
provider token that names a job of this provider, 404 for anything else, 413 if the body is too
large, 429 above the rate limit. The webhook only wakes the cron that fetches results; nothing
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


class TranskriptHook(http.Controller):

    @http.route(WEBHOOK_ROUTE + '<string:code>/<string:token>', type='http', auth='none', methods=['POST'],
                csrf=False, save_session=False, readonly=False, max_content_length=WEBHOOK_MAX_BYTES)
    def hook(self, code, token, **_formular):
        # Begrenzung vor jeder Datenbanksuche: auch Raten von Tokens kostet
        if not _BEGRENZER.erlaubt(_ip_hash(request.httprequest.remote_addr), WEBHOOK_GRENZE_IP):
            return _antwort(429)
        if not (CODE_MUSTER.fullmatch(code) and TOKEN_MUSTER.fullmatch(token)):
            return _antwort(404)
        Auftrag = request.env['wb.voip.transkript.auftrag']
        # Token je Auftrag; sonst Token des Anbieters (ein Webhook für das ganze Konto)
        auftrag = Auftrag._webhook_auftrag(code, token)
        anbieter = auftrag.anbieter_id if auftrag else Auftrag._webhook_anbieter(code, token)
        if not anbieter:
            return _antwort(404)
        # Anbieter-Token ohne passenden Auftrag: wie ein unbekanntes Token, nichts wird verraten
        unbekannt = 200 if auftrag else 404
        try:
            # cache: der Adapter liest den Körper danach selbst
            koerper = request.httprequest.get_data(cache=True)
        except RequestEntityTooLarge:
            return _antwort(413)
        if len(koerper) > WEBHOOK_MAX_BYTES:
            return _antwort(413)
        adapter = anbieter._adapter()
        if adapter is None:
            return _antwort(unbekannt)
        try:
            extern_id = adapter._webhook_pruefen(anbieter, request)
        except Exception as fehler:  # noqa: BLE001 - nie Details nach außen; der Cron fragt ohnehin nach
            _logger.warning("[wb_voip_transkript] Webhook Auftrag %s, Anbieter %s: Prüfung fehlgeschlagen (%s)",
                            auftrag.id or '-', code, type(fehler).__name__)
            return _antwort(unbekannt)
        if not auftrag:
            auftrag = Auftrag._webhook_auftrag_extern(anbieter, extern_id)
            if not auftrag:
                return _antwort(404)
        if auftrag._webhook_eingang(extern_id):
            _logger.info("[wb_voip_transkript] Webhook Auftrag %s: Abholen angestoßen", auftrag.id)
        return _antwort(200)
