"""Adapter for Sally.io (public API v1.0): transcription, summary and tasks by the provider.

Built only from Sally's public documentation, retrieved 2026-12-05:
https://help.sally.io/api (guides "Upload a recording", "Receive events") and the OpenAPI
specification https://api.sally.io/docs-json (version 1.0, marked by Sally as not yet frozen).

Flow (asynchronous): ``POST /directories/{id}/recordings/uploads`` returns an upload ticket, the
bytes go by ``PUT`` to its ``uploadUrl`` (Azure blob storage, without our API key), then
``POST …/uploads/{uploadId}/finalize`` starts the transcription and returns the ``recordingId``
(= ``extern_id``). ``_status`` polls ``GET …/recordings/{recordingId}`` and the summaries;
``_ergebnis`` reads the transcript and the summary with its section items (tasks).

What the documentation does not offer, and therefore this adapter does not either:
- no channels: one mixed track, Sally separates the speakers itself (``spur`` ``'?'``);
- no API to delete a recording: no capability ``loeschen``, managers delete in Sally by hand;
- no webhook signature: the webhook (one per account, ``summary.ready``) is accepted only through
  a secret token in its URL, and it only names the recording; results are always fetched.
"""
import hmac
import json
import logging
import re
import secrets
from datetime import date
from urllib.parse import quote, urlsplit

import requests
from markupsafe import Markup, escape

from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import SQL, html_sanitize

from odoo.addons.wb_voip.tools import geheimnis

from .adapter import TranskriptFehler
from .anbieter import WEBHOOK_ANGEMELDET_PARAMETER
from .zusammenfasser import MAX_AUFGABEN, MAX_FAELLIG_TAGE, MAX_NOTIZ, MAX_TITEL

_logger = logging.getLogger(__name__)

BASIS_URL = 'https://api.sally.io/v1.0'
# Verbindungs- und Lesezeit (Sekunden), vorgegeben für alle Adapter
TIMEOUT = (5, 30)
# Kennungen von Sally sind UUIDs; strenger als nötig, damit nichts in Pfade gelangt
KENNUNG = re.compile(r'[A-Za-z0-9-]{1,64}')
# IETF-Sprachkennung (de, de-DE)
SPRACHE = re.compile(r'[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8}){0,2}')
# Die Upload-Adresse ist laut Doku eine Azure-SAS-URL; nur dorthin gehen Tondaten
UPLOAD_HOST_ENDUNG = '.blob.core.windows.net'
# Kopfzeilen, die die Upload-Anweisung nicht setzen darf
VERBOTENE_KOEPFE = frozenset({'authorization', 'host', 'cookie', 'proxy-authorization'})
# Ein Telefonat: zwei Sprecher für die Diarisierung
SPRECHER_ANZAHL = 2
# Bleibt die Zusammenfassung nach fertigem Transkript so lange aus, gilt der Auftrag ohne sie als fertig
ZUSAMMENFASSUNG_WARTEN_MIN = 60
# Aufgabe ohne Fälligkeit bei Sally: heute fällig
OHNE_FAELLIGKEIT_TAGE = 0
# dokumentierte Gründe für das Ende der Transkription; alles andere wird zu „unknown“
GRUENDE = frozenset({'succeeded', 'noSpokenAudio', 'fileEmpty', 'languageNotDetected', 'error',
                     'quotaExceeded', 'unknown'})
# Abschnitte mit Text für die Zusammenfassung (Aufgaben, Termine, E-Mails, Tabellen nicht)
TEXT_ABSCHNITTE = ('summary', 'topics', 'decisions', 'customList', 'freeText')
WEBHOOK_EREIGNIS = 'summary.ready'
WEBHOOK_NAME = 'WB VoIP'
# Schlüssel der Advisory-Sperre für die Anmeldung (zweiter Teil: ID des Anbieters)
WEBHOOK_SPERRE = 0x57425654


def _zahl(wert):
    return isinstance(wert, (int, float)) and not isinstance(wert, bool)


def _ungueltig():
    return TranskriptFehler('dauerhaft', 'Invalid response from the provider')


def _anfrage(methode, url, **kwargs):
    """Call ``requests.request`` without following redirects and map network errors to
    ``TranskriptFehler``. The exception is dropped (``from None``): its text may contain headers."""
    try:
        return requests.request(methode, url, timeout=TIMEOUT, allow_redirects=False, **kwargs)
    except requests.exceptions.Timeout:
        raise TranskriptFehler('voruebergehend', 'Timeout') from None
    except requests.exceptions.ConnectionError:
        raise TranskriptFehler('voruebergehend', 'Connection error') from None
    except requests.exceptions.RequestException:
        raise TranskriptFehler('dauerhaft', 'Request failed') from None


def _status_pruefen(antwort):
    """Raise ``TranskriptFehler`` unless ``antwort`` is 2xx: 408, 429 and 5xx are temporary
    (Sally answers 429 also for quota and concurrent transcriptions). The text carries only the
    status, never the body."""
    status = antwort.status_code
    if status in (408, 429) or status >= 500:
        raise TranskriptFehler('voruebergehend', 'HTTP %d' % status)
    if not 200 <= status < 300:
        raise TranskriptFehler('dauerhaft', 'HTTP %d' % status)
    return antwort


def _json(antwort, art=dict):
    """Return the JSON body of the successful ``antwort`` if it is of type ``art``."""
    _status_pruefen(antwort)
    try:
        daten = antwort.json()
    except ValueError:
        raise _ungueltig() from None
    if not isinstance(daten, art):
        raise _ungueltig()
    return daten


def _kennung(wert):
    """Return ``wert`` if it is a plausible Sally ID, else ``None``."""
    return wert if isinstance(wert, str) and KENNUNG.fullmatch(wert) else None


def _absaetze(text):
    """Return plain ``text`` as escaped HTML paragraphs."""
    teile = [teil.strip() for teil in re.split(r'\n\s*\n', text) if teil.strip()]
    return Markup('').join(Markup('<p>%s</p>') % Markup('<br/>').join(escape(zeile) for zeile in teil.splitlines())
                           for teil in teile)


class WbVoipTranskriptAnbieterSally(models.Model):
    _inherit = 'wb.voip.transkript.anbieter'

    code = fields.Selection(selection_add=[('sally', 'Sally.io')])
    sally_verzeichnis = fields.Char(
        string='Sally directory ID',
        help='Only needed if the API key has access to several Sally company accounts.')

    @api.constrains('sally_verzeichnis')
    def _check_sally_verzeichnis(self):
        for anbieter in self:
            if anbieter.sally_verzeichnis and not _kennung(anbieter.sally_verzeichnis):
                raise ValidationError(self.env._("The Sally directory ID is not valid."))

    def _adapter_modell(self):
        return dict(super()._adapter_modell(), sally='wb.voip.transkript.adapter.sally')


class WbVoipTranskriptAdapterSally(models.AbstractModel):
    """Sally.io: asynchronous upload, transcript, summary and tasks from the provider."""

    _name = 'wb.voip.transkript.adapter.sally'
    _inherit = 'wb.voip.transkript.adapter'
    _description = 'WB VoIP Transcripts: Sally.io adapter'

    def _faehigkeiten(self, anbieter):
        # kein „kanaele“ (nicht dokumentiert), kein „loeschen“ (kein Lösch-Endpunkt für Aufnahmen),
        # „eu“: Inhalte laut Datenschutzseite nur in deutschen Rechenzentren
        return frozenset({'mix', 'zusammenfassung', 'aufgaben', 'webhook', 'eu'})

    def _aufnahmeformat(self, anbieter):
        return 'mix'

    def _kopf(self, anbieter):
        return {'Authorization': 'Bearer ' + self._schluessel(anbieter)}

    # --- Verzeichnis (Firmenkonto bei Sally) ---

    def _mitgliedschaften(self, kopf):
        """Return the IDs of the directories the key may use (not blocked)."""
        liste = _json(_anfrage('get', BASIS_URL + '/me/directories/memberships', headers=kopf), list)
        return [eintrag['directoryId'] for eintrag in liste
                if isinstance(eintrag, dict) and eintrag.get('isBlocked') is not True
                and _kennung(eintrag.get('directoryId'))]

    def _verzeichnis_aus(self, anbieter, verzeichnisse):
        if anbieter.sally_verzeichnis:
            if anbieter.sally_verzeichnis not in verzeichnisse:
                raise TranskriptFehler('dauerhaft', 'Sally directory not accessible with this API key')
            return anbieter.sally_verzeichnis
        if not verzeichnisse:
            raise TranskriptFehler('dauerhaft', 'No Sally directory for this API key')
        if len(verzeichnisse) > 1:
            raise TranskriptFehler('dauerhaft', 'Several Sally directories, please enter the directory ID')
        return verzeichnisse[0]

    def _verzeichnis(self, anbieter, kopf):
        """Return the directory ID: the entered one, else the only one of the key."""
        if anbieter.sally_verzeichnis:
            if not _kennung(anbieter.sally_verzeichnis):
                raise TranskriptFehler('dauerhaft', 'Invalid Sally directory ID')
            return anbieter.sally_verzeichnis
        return self._verzeichnis_aus(anbieter, self._mitgliedschaften(kopf))

    def _verbindung_testen(self, anbieter):
        try:
            kopf = self._kopf(anbieter)
            self._verzeichnis_aus(anbieter, self._mitgliedschaften(kopf))
        except TranskriptFehler as fehler:
            raise UserError(self.env._("The connection to Sally failed: %s", fehler.text)) from None
        return self.env._("The connection to Sally works.")

    # --- Senden ---

    def _senden(self, auftrag, spuren, mimetype):
        if len(spuren) != 1:
            raise TranskriptFehler('dauerhaft', 'Invalid recording format')
        _spur, ton = spuren[0]
        anbieter = auftrag.anbieter_id
        kopf = self._kopf(anbieter)
        verzeichnis = self._verzeichnis(anbieter, kopf)
        basis = '%s/directories/%s/recordings' % (BASIS_URL, verzeichnis)
        # Dateiname ohne Kontakt, Nummer oder Datum: nur die Auftragsnummer
        ticket = _json(_anfrage('post', basis + '/uploads', headers=kopf, json={
            'fileName': 'wb-voip-%d.webm' % auftrag.id, 'mimeType': mimetype, 'sizeBytes': len(ton)}))
        upload_id, ziel, koepfe = self._ticket_pruefen(ticket, len(ton))
        _status_pruefen(_anfrage('put', ziel, headers=dict(koepfe), data=ton))
        abschluss = {'speakerCount': SPRECHER_ANZAHL}
        if anbieter.sprache and SPRACHE.fullmatch(anbieter.sprache):
            abschluss['languageCode'] = anbieter.sprache
        aufnahme = _json(_anfrage('post', '%s/uploads/%s/finalize' % (basis, quote(upload_id, safe='')),
                                  headers=kopf, json=abschluss))
        recording_id = _kennung(aufnahme.get('recordingId'))
        if not recording_id:
            raise _ungueltig()
        if anbieter.nutzt_webhook:
            try:
                self._webhook_einrichten(anbieter, kopf, verzeichnis)
            except Exception as fehler:  # noqa: BLE001 - die Aufnahme liegt schon bei Sally: nie erneut hochladen
                _logger.warning("[wb_voip_transkript] Auftrag %s, Anbieter %s: Webhook-Anmeldung fehlgeschlagen (%s)",
                                auftrag.id, anbieter.code, type(fehler).__name__)
        return recording_id

    def _ticket_pruefen(self, ticket, groesse):
        """Return ``(uploadId, uploadUrl, headers)`` of the upload ticket or raise
        ``TranskriptFehler``: the audio only goes by https to Azure blob storage."""
        upload_id, ziel, koepfe = ticket.get('uploadId'), ticket.get('uploadUrl'), ticket.get('requiredHeaders')
        if not (isinstance(upload_id, str) and 0 < len(upload_id) <= 256 and isinstance(ziel, str)):
            raise _ungueltig()
        if not isinstance(koepfe, dict) or not all(
                isinstance(name, str) and isinstance(wert, str) and name.lower() not in VERBOTENE_KOEPFE
                for name, wert in koepfe.items()):
            raise _ungueltig()
        try:
            teile = urlsplit(ziel)
            host = (teile.hostname or '').lower()
            port = teile.port
        except ValueError:
            raise TranskriptFehler('dauerhaft', 'Invalid upload address') from None
        if (teile.scheme != 'https' or teile.username or teile.password or port not in (None, 443)
                or not host.endswith(UPLOAD_HOST_ENDUNG)):
            raise TranskriptFehler('dauerhaft', 'Invalid upload address')
        hoechstens = ticket.get('maxBytes')
        if _zahl(hoechstens) and groesse > hoechstens:
            raise TranskriptFehler('dauerhaft', 'Recording too large for the provider')
        return upload_id, ziel, koepfe

    # --- Status und Ergebnis ---

    def _basis_aufnahme(self, auftrag, kopf):
        recording_id = _kennung(auftrag.extern_id)
        if not recording_id:
            raise TranskriptFehler('dauerhaft', 'Invalid ID from the provider')
        verzeichnis = self._verzeichnis(auftrag.anbieter_id, kopf)
        return '%s/directories/%s/recordings/%s' % (BASIS_URL, verzeichnis, recording_id)

    def _zusammenfassungen(self, url, kopf, details):
        params = {'includeDetails': 'true' if details else 'false'}
        liste = _json(_anfrage('get', url + '/summaries', headers=kopf, params=params), list)
        if not all(isinstance(eintrag, dict) for eintrag in liste):
            raise _ungueltig()
        return liste

    def _status(self, auftrag):
        kopf = self._kopf(auftrag.anbieter_id)
        url = self._basis_aufnahme(auftrag, kopf)
        aufnahme = _json(_anfrage('get', url, headers=kopf, params={
            'fields': 'isTranscriptionCompleted,isTranscriptionSucceeded,transcriptionCompletionReason'}))
        if aufnahme.get('isTranscriptionCompleted') is not True:
            return 'wartet'
        if aufnahme.get('isTranscriptionSucceeded') is not True:
            grund = aufnahme.get('transcriptionCompletionReason')
            grund = grund if grund in GRUENDE else 'unknown'
            raise TranskriptFehler('dauerhaft', 'Transcription failed at the provider (%s)' % grund)
        # Der Webhook meldet erst die fertige Zusammenfassung: auch beim Abfragen auf sie warten
        if any(z.get('isSummarizationCompleted') is True for z in self._zusammenfassungen(url, kopf, False)):
            return 'fertig'
        seit = auftrag.zustand_seit
        if seit and (fields.Datetime.now() - seit).total_seconds() >= ZUSAMMENFASSUNG_WARTEN_MIN * 60:
            return 'fertig'
        return 'wartet'

    def _ergebnis(self, auftrag):
        anbieter = auftrag.anbieter_id
        kopf = self._kopf(anbieter)
        url = self._basis_aufnahme(auftrag, kopf)
        transkript = _json(_anfrage('get', url + '/transcription', headers=kopf))
        segmente = self._segmente(transkript)
        wahl = self._zusammenfassung_waehlen(self._zusammenfassungen(url, kopf, True), anbieter.sprache)
        sprache = wahl.get('languageCode') if wahl else None
        ergebnis = {'sprache': sprache if isinstance(sprache, str) else (anbieter.sprache or False),
                    'segmente': segmente, 'text': ' '.join(segment['text'] for segment in segmente)}
        if wahl:
            ergebnis['zusammenfassung_html'] = self._html(wahl)
            ergebnis['aufgaben'] = self._aufgaben(wahl)
        return ergebnis

    def _segmente(self, transkript):
        """Return the segments in time order; Sally's speakers are not mapped (``spur`` ``'?'``)."""
        rohe = transkript.get('segments')
        if not isinstance(rohe, list):
            raise _ungueltig()
        segmente = []
        for segment in rohe:
            if not (isinstance(segment, dict) and _zahl(segment.get('startTime')) and _zahl(segment.get('endTime'))
                    and (segment.get('text') is None or isinstance(segment.get('text'), str))):
                raise _ungueltig()
            text = (segment.get('text') or '').strip()
            if text:
                segmente.append({'spur': '?', 'start': float(segment['startTime']),
                                 'ende': float(segment['endTime']), 'text': text})
        segmente.sort(key=lambda segment: segment['start'])
        return segmente

    def _zusammenfassung_waehlen(self, liste, sprache):
        """Return the finished summary in the provider's language, else the first finished one."""
        fertig = [z for z in liste if z.get('isSummarizationSucceeded') is True]
        wunsch = (sprache or '').split('-')[0].lower()
        for zusammenfassung in fertig:
            code = zusammenfassung.get('languageCode')
            if wunsch and isinstance(code, str) and code.split('-')[0].lower() == wunsch:
                return zusammenfassung
        return fertig[0] if fertig else None

    def _abschnitte(self, zusammenfassung):
        eintraege = zusammenfassung.get('sectionItems') or []
        if not isinstance(eintraege, list):
            raise _ungueltig()
        eintraege = [eintrag for eintrag in eintraege if isinstance(eintrag, dict)]
        return sorted(eintraege, key=lambda e: e['sortOrder'] if _zahl(e.get('sortOrder')) else 0)

    def _html(self, zusammenfassung):
        """Return the summary text and the text sections as sanitised HTML."""
        teile = []
        if isinstance(zusammenfassung.get('summary'), str):
            teile.append(_absaetze(zusammenfassung['summary']))
        for eintrag in self._abschnitte(zusammenfassung):
            inhalt = eintrag.get('content')
            if eintrag.get('sectionType') not in TEXT_ABSCHNITTE or not isinstance(inhalt, str) or not inhalt.strip():
                continue
            if isinstance(eintrag.get('title'), str) and eintrag['title'].strip():
                teile.append(Markup('<h3>%s</h3>') % eintrag['title'].strip())
            # HTML von Sally gilt als fremd: bereinigt; Markdown und Unbekanntes als Text
            teile.append(Markup(html_sanitize(inhalt)) if eintrag.get('outputFormat') == 'html' else _absaetze(inhalt))
        return html_sanitize(Markup('').join(teile)) or ''

    def _aufgaben(self, zusammenfassung):
        """Return the task items in the format of spec 8.3 (always for the employee, ``'ich'``)."""
        aufgaben = []
        for eintrag in self._abschnitte(zusammenfassung):
            if eintrag.get('sectionType') != 'tasks':
                continue
            titel = next((wert.strip() for wert in (eintrag.get('subject'), eintrag.get('title'))
                          if isinstance(wert, str) and wert.strip()), '')
            if not titel:
                continue
            notiz = eintrag.get('description')
            aufgaben.append({'titel': titel[:MAX_TITEL],
                             'notiz': notiz.strip()[:MAX_NOTIZ] if isinstance(notiz, str) else '',
                             'faellig_in_tagen': self._tage(eintrag.get('dueDate')), 'fuer': 'ich'})
            if len(aufgaben) >= MAX_AUFGABEN:
                break
        return aufgaben

    def _tage(self, faellig):
        """Return the days from today until ``faellig`` (ISO date, UTC), within 0 and the maximum."""
        if not isinstance(faellig, str):
            return OHNE_FAELLIGKEIT_TAGE
        try:
            datum = date.fromisoformat(faellig[:10])
        except ValueError:
            return OHNE_FAELLIGKEIT_TAGE
        return min(max((datum - fields.Date.today()).days, 0), MAX_FAELLIG_TAGE)

    # --- Löschen ---

    def _loeschen(self, auftrag):
        # Sally dokumentiert kein Löschen von Aufnahmen; ohne Fähigkeit „loeschen“ ruft der Kern
        # dies nie auf, Transkript-Manager werden zum Löschen von Hand aufgefordert
        raise TranskriptFehler('dauerhaft', 'Deleting is not supported by the provider')

    # --- Webhook ---

    def _webhook_einrichten(self, anbieter, kopf, verzeichnis):
        """Register the account webhook at Sally once (personal: fires for the recordings of the
        key's user, which are all uploads of this provider). Errors only cost the webhook: the
        job is still fetched by polling, and the next send tries again.

        Idempotent: token and marker live in a cursor of their own that is committed whatever
        happens to the send (a rollback there never forgets a registration), and an advisory lock
        per provider keeps two workers from registering at the same time. The token is stored
        before the request, so a retry registers the same URL again, never a second one."""
        if anbieter._webhook_angemeldet() and anbieter._webhook_token():
            return
        try:
            # ohne WB_VOIP_FERNET_KEY nichts anmelden, was sich nicht speichern ließe
            geheimnis.pruefen(self.env)
        except UserError:
            _logger.warning("[wb_voip_transkript] Anbieter %s: Webhook nicht eingerichtet (UserError)", anbieter.code)
            return
        registry = self.env.registry
        try:
            with registry.cursor() as cr:
                # eigene Transaktion: Token und Merker bleiben, auch wenn das Senden zurückgerollt wird
                self._webhook_anmelden(cr, anbieter, kopf, verzeichnis)
        finally:
            # get_param ist ein Cache je Worker (``stable``): leeren und den anderen Workern melden,
            # gleich wie das Senden ausgeht (dessen Rollback meldet nichts)
            registry.clear_cache('stable')
            registry.signal_changes()

    def _webhook_anmelden(self, cr, anbieter, kopf, verzeichnis):
        """Register the webhook in the separate cursor ``cr`` under the provider's lock; token and
        marker are read straight from the database (never from the worker's parameter cache)."""
        env = api.Environment(cr, SUPERUSER_ID, {})
        cr.execute(SQL("SELECT pg_try_advisory_xact_lock(%s, %s)", WEBHOOK_SPERRE, anbieter.id))
        if not cr.fetchone()[0]:
            # ein anderer Worker meldet gerade an
            return
        eigener = env['wb.voip.transkript.anbieter'].browse(anbieter.id)
        token_schluessel = eigener._webhook_parameter()
        merker_schluessel = WEBHOOK_ANGEMELDET_PARAMETER % anbieter.id
        cr.execute(SQL("SELECT key, value FROM ir_config_parameter WHERE key IN %s",
                       (token_schluessel, merker_schluessel)))
        werte = dict(cr.fetchall())
        token = None
        if werte.get(token_schluessel):
            try:
                token = geheimnis.entschluesseln(env, werte[token_schluessel])
            except UserError:
                # unlesbar (Fernet-Schlüssel gewechselt): neues Token, neue Adresse
                token = None
        if werte.get(merker_schluessel) == '1' and token:
            return
        if not token:
            token = secrets.token_urlsafe(32)
            eigener._webhook_token_speichern(token)
            eigener._webhook_angemeldet_setzen(False)
        # Adresse aus dem Datensatz des Aufrufers: der eigene Cursor sieht dessen ungeschriebene Werte nicht
        url = self.env['wb.voip.transkript.auftrag']._webhook_url_anbieter(anbieter, token)
        try:
            # nur der Status zählt: Sally antwortet je nach Version mit oder ohne Körper
            _status_pruefen(_anfrage('post', '%s/directories/%s/webhooks' % (BASIS_URL, verzeichnis),
                                     headers=kopf, json={'url': url, 'event': WEBHOOK_EREIGNIS,
                                                         'name': WEBHOOK_NAME, 'directoryWide': False}))
        except TranskriptFehler as fehler:
            # Token bleibt gespeichert (Commit beim Verlassen): der nächste Versuch nutzt dieselbe Adresse
            _logger.warning("[wb_voip_transkript] Anbieter %s: Webhook nicht eingerichtet (%s)",
                            anbieter.code, fehler.text)
            return
        eigener._webhook_angemeldet_setzen(True)

    def _webhook_pruefen(self, anbieter, anfrage):
        """Return the recording ID named by a genuine Sally webhook, else ``None``.

        Genuine means: the token in the URL is this provider's token (Sally signs nothing).
        Only the ID is read from the body; without ``recordingId`` the ``recordingSummaryId`` is
        looked up at Sally (the webhook guide shows bodies without ``recordingId``).
        """
        token = anfrage.httprequest.path.rstrip('/').rsplit('/', 1)[-1]
        gespeichert = anbieter._webhook_token()
        if not (gespeichert and hmac.compare_digest(gespeichert.encode(), token.encode())):
            return None
        try:
            daten = json.loads(anfrage.httprequest.get_data(cache=True) or b'')
        except (ValueError, UnicodeDecodeError):
            return None
        if not isinstance(daten, dict):
            return None
        recording_id = _kennung(daten.get('recordingId'))
        if recording_id:
            return recording_id
        summary_id = _kennung(daten.get('recordingSummaryId'))
        if not summary_id:
            return None
        kopf = self._kopf(anbieter)
        verzeichnis = self._verzeichnis(anbieter, kopf)
        zusammenfassung = _json(_anfrage('get', '%s/directories/%s/summaries/%s' % (BASIS_URL, verzeichnis, summary_id),
                                         headers=kopf, params={'fields': 'recordingId'}))
        return _kennung(zusammenfassung.get('recordingId'))
