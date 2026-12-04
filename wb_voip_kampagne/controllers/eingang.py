"""Public webhook of a call list: ``POST /wb_voip/kampagne/eingang/<secret>`` (spec 7.8).

Answers only ``{"ok": true}`` / ``{"ok": false}`` with 200, 400, 404, 413, 429 or 500, never details.
Before the secret is verified nothing happens except the lookup of the list by hash. The log never
contains personal data or the IP: only list id, result and counts.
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


def _felder(roh):
    """Return the scalar request fields as ``{name: text}`` (at most ``MAX_FELDER``)."""
    felder = {}
    for name, wert in roh.items():
        if len(felder) >= MAX_FELDER:
            break
        if not isinstance(name, str) or not name or len(name) > MAX_FELDNAME:
            continue
        if isinstance(wert, bool) or not isinstance(wert, (str, int, float)):
            continue
        felder[name] = str(wert)
    return felder


def _koerper_lesen():
    """Return the request fields (JSON object or form), ``None`` if invalid, ``'zu_gross'`` if too large."""
    httprequest = request.httprequest
    if httprequest.mimetype == 'application/json':
        try:
            roh = httprequest.get_data(cache=False)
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
        schluessel = (schluessel or '').strip() or None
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
        except (psycopg2.OperationalError, psycopg2.errors.ReadOnlySqlTransaction):
            # Nebenläufigkeit (Serialisierung, Sperre) und Nur-Lese-Cursor: Odoo wiederholt die Anfrage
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
