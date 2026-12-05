"""Public webhook of a call list: ``POST /wb_voip/kampagne/eingang/<secret>`` (spec 7.8).

Answers only ``{"ok": true}`` / ``{"ok": false}`` with 200, 400, 404, 413, 429 or 500, never details.
Before the secret is verified nothing happens except the lookup of the list by hash. The log never
contains personal data or the IP: only list id, result and counts; the access log of werkzeug shows
the path with the secret masked (``_GeheimnisFilter``).
"""
import hmac
import json
import logging
import re
import threading
import time
from collections import deque

import psycopg2
from werkzeug.exceptions import RequestEntityTooLarge

from odoo import fields, http
from odoo.exceptions import ConcurrencyError
from odoo.http import request

from odoo.addons.wb_voip_kampagne.models.eingang import (
    FENSTER_S, GRENZE_IP, GRENZE_LISTE, MAX_FELDNAME, MAX_SCHLUESSEL, ROUTE, geheimnis_hash, ip_hash)

_logger = logging.getLogger(__name__)

MAX_KOERPER = 64 * 1024
# Höchstzahl Felder je Anfrage; der Rest wird ignoriert
MAX_FELDER = 200
# Geheimnis aus secrets.token_urlsafe(32): 43 Zeichen; andere Formen gar nicht erst suchen
GEHEIMNIS_MUSTER = re.compile(r'[A-Za-z0-9_-]{32,128}')
# Obergrenze gemerkter Schlüssel je Worker; darüber wird der Speicher geleert (die DB-Zählung bleibt)
MAX_SPEICHER = 10000
# C0-Steuerzeichen außer Tab, Zeilenvorschub und Wagenrücklauf: PostgreSQL lehnt NUL in Texten ab (sonst
# 500), die übrigen sind in Namen und Notizen nur Störung
STEUERZEICHEN = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]')
# Pfad des Webhooks mit Geheimnis im Access-Log von werkzeug
GEHEIMNIS_IM_PFAD = re.compile(re.escape(ROUTE) + r'[^\s?#"]+')
MASKE = ROUTE + '***'


class _GeheimnisFilter(logging.Filter):
    """Mask the secret of the webhook URL in werkzeug's access log (``"POST /…/eingang/<secret> …"``).

    The secret is the only authentication of the webhook; a log line would hand it to anyone who
    reads the server logs. werkzeug logs the request line as an argument of the record, so message
    and string arguments are masked.
    """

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
    """Sliding window per key in this worker; the DB count covers the other workers."""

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
            # Abgelehnte zählen mit: wer weiter sendet, bleibt begrenzt (maxlen hält den Speicher klein)
            fenster.append(jetzt)
            return not voll

    def zuruecksetzen(self):
        with self._sperre:
            self._fenster.clear()


_BEGRENZER = _Ratenbegrenzer()


def ratenbegrenzer_zuruecksetzen():
    """Forget all counted requests of this worker (tests)."""
    _BEGRENZER.zuruecksetzen()


def _antwort(ok, status):
    return request.make_json_response({'ok': ok}, status=status)


def _ohne_steuerzeichen(text):
    """Return ``text`` without C0 control characters other than tab and line breaks, and without lone
    UTF-16 surrogates (``json.loads`` keeps them, PostgreSQL rejects them; valid pairs are already one
    character after decoding).

    Stripped, not rejected: form tools pass such characters on from copy and paste, and a lead must
    not get lost over an invisible character.
    """
    return STEUERZEICHEN.sub('', text)


def _felder(roh):
    """Return the scalar request fields as ``{name: text}`` (at most ``MAX_FELDER``)."""
    felder = {}
    for name, wert in roh.items():
        if len(felder) >= MAX_FELDER:
            break
        if not isinstance(name, str):
            continue
        name = _ohne_steuerzeichen(name)
        if not name or len(name) > MAX_FELDNAME:
            continue
        if isinstance(wert, bool) or not isinstance(wert, (str, int, float)):
            continue
        felder[name] = _ohne_steuerzeichen(str(wert))
    return felder


def _koerper_lesen():
    """Return the request fields (JSON object or form), ``None`` if invalid, ``'zu_gross'`` if too large."""
    httprequest = request.httprequest
    if httprequest.mimetype == 'application/json':
        try:
            # cache: Odoo wiederholt die Anfrage bei Nebenläufigkeit (K56), der Körper muss dann noch da sein
            roh = httprequest.get_data(cache=True)
        except RequestEntityTooLarge:
            return 'zu_gross'
        if len(roh) > MAX_KOERPER:
            return 'zu_gross'
        try:
            daten = json.loads(roh)
        except (ValueError, RecursionError):
            return None
        return _felder(daten) if isinstance(daten, dict) else None
    if httprequest.mimetype == 'application/x-www-form-urlencoded':
        # Nur der Körper, nicht die Query-Parameter der URL
        return _felder(httprequest.form.to_dict())
    return None


class KampagneEingang(http.Controller):

    @http.route(ROUTE + '<string:geheimnis>', type='http', auth='none', methods=['POST'], csrf=False,
                save_session=False, readonly=False, max_content_length=MAX_KOERPER)
    def eingang(self, geheimnis, **_formular):
        if not GEHEIMNIS_MUSTER.fullmatch(geheimnis):
            return _antwort(False, 404)
        gesucht = geheimnis_hash(geheimnis)
        # sudo: öffentlicher Aufruf ohne Benutzer; bis zur Geheimnisprüfung nur diese Suche
        liste = request.env['wb.voip.kampagne.liste'].sudo().search(
            [('webhook_hash', '=', gesucht), ('webhook_aktiv', '=', True)], limit=1)
        if not liste or not hmac.compare_digest(liste.webhook_hash or '', gesucht):
            return _antwort(False, 404)

        jetzt = fields.Datetime.now()
        ip = ip_hash(request.env, request.httprequest.remote_addr)
        # sudo: Protokoll und Zählung des Servers; Leserecht haben nur Manager
        Eingang = request.env['wb.voip.kampagne.eingang'].sudo()
        liste_frei = _BEGRENZER.erlaubt(('liste', liste.id), GRENZE_LISTE)
        ip_frei = _BEGRENZER.erlaubt(('ip', ip), GRENZE_IP)
        if not (liste_frei and ip_frei) or Eingang._zu_viele(liste, ip, jetzt):
            Eingang._protokollieren(liste, 'abgelehnt', ip, jetzt)
            _logger.info("Webhook Liste %s: Rate-Limit erreicht", liste.id)
            return _antwort(False, 429)

        daten = _koerper_lesen()
        schluessel = request.httprequest.headers.get('Idempotency-Key') or (
            daten.get('id') if isinstance(daten, dict) else None)
        schluessel = _ohne_steuerzeichen(schluessel or '').strip() or None
        if not isinstance(daten, dict) or (schluessel and len(schluessel) > MAX_SCHLUESSEL):
            Eingang._protokollieren(liste, 'abgelehnt', ip, jetzt)
            _logger.info("Webhook Liste %s: abgelehnt (ungültiger Körper)", liste.id)
            return _antwort(False, 413 if daten == 'zu_gross' else 400)

        # Ab hier läuft die Anfrage als technischer Benutzer: auch das Flushen und Neuberechnen am
        # Savepoint und am Ende der Transaktion (sonst ohne Benutzer, wie auth='none' es setzt)
        technik = liste._webhook_benutzer()
        request.update_env(user=technik.id)
        request.env.transaction.default_env = request.env
        # sudo: Konfiguration der Liste (Zuordnung, Standard) liest der Server; angelegt wird mit
        # with_user(technischer Benutzer), siehe _webhook_annehmen
        liste = liste.with_env(request.env).sudo()
        try:
            with request.env.cr.savepoint():
                ergebnis = liste._webhook_annehmen(daten, schluessel, ip, jetzt)
        except (psycopg2.OperationalError, psycopg2.errors.ReadOnlySqlTransaction, ConcurrencyError):
            # Nebenläufigkeit (Serialisierung, Sperre, belegter Eingang derselben Person, K56) und
            # Nur-Lese-Cursor: weiterreichen, Odoo (service.model.retrying) wiederholt die ganze Anfrage
            raise
        except Exception as fehler:  # noqa: BLE001 - nie Details nach außen, nie Personendaten ins Log
            Eingang._protokollieren(liste, 'abgelehnt', ip, jetzt)
            _logger.warning("Webhook Liste %s: Verarbeitung fehlgeschlagen (%s)", liste.id, type(fehler).__name__)
            return _antwort(False, 500)
        if ergebnis == 'ungueltig':
            Eingang._protokollieren(liste, 'abgelehnt', ip, jetzt)
            _logger.info("Webhook Liste %s: abgelehnt (keine Nummer und keine E-Mail)", liste.id)
            return _antwort(False, 400)
        _logger.info("Webhook Liste %s: %s", liste.id, ergebnis)
        return _antwort(True, 200)
