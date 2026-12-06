"""Adapter for Mistral Voxtral (speech-to-text, spec 8).

``POST /v1/audio/transcriptions`` answers synchronously and has no job, so ``_senden`` only
returns a local ID and ``_ergebnis`` does the work: one call per track (format ``kanaele``),
the segments of both tracks are merged by start time. The audio stays available through
``auftrag._spuren()`` until the job is ``transkribiert``, so a temporary error just repeats the
calls with the backoff of the job. Nothing is stored at Mistral (no files API is used).
"""
import requests

from odoo import fields, models

from .adapter import TranskriptFehler

BASIS_URL = 'https://api.mistral.ai'
BASIS_URL_EU = 'https://api.eu.mistral.ai'
PFAD_TRANSKRIPTION = '/v1/audio/transcriptions'
PFAD_MODELLE = '/v1/models'
# Verbindungs- und Lesezeit (Sekunden), vorgegeben für alle Adapter
TIMEOUT = (5, 30)
# Die Transkription ist synchron: die Antwort kommt erst nach der Verarbeitung der ganzen Spur. Eine
# Spur bis 60 Minuten braucht länger als 30 s; ein Abbruch würde das Audio erneut senden und abrechnen.
# Mistral nennt keine Verarbeitungszeit, 600 s sind eine großzügige Obergrenze.
TIMEOUT_TRANSKRIPTION = (5, 600)
# Zusammenfassung (Claude, Mistral): nicht gestreamt, die Antwort kommt erst nach der ganzen Ausgabe
# (bei Claude samt Denken). Lange Gespräche brauchen mehr als 30 s; ein Abbruch würde neu abrechnen.
TIMEOUT_ZUSAMMENFASSUNG = (5, 120)
STANDARD_MODELL = 'voxtral-mini-transcribe-3'
# Die Dokumentation nennt 60 Minuten und 3 Stunden; es gilt die niedrigere Angabe
MAX_DAUER_MIN = 60
# context_bias: laut Dokumentation bis zu 100 Wörter oder Phrasen; längere Zeilen werden gekürzt,
# weil das gemeinsame Kontextfenster bei Überschreitung mit 400 endet
MAX_BEGRIFFE = 100
MAX_BEGRIFF_ZEICHEN = 100
REGION_EU = 'eu'


def _zahl(wert):
    return isinstance(wert, (int, float)) and not isinstance(wert, bool)


def _pruefen(antwort):
    """Return the JSON object of ``antwort`` or raise ``TranskriptFehler`` for its status.

    429, 408 and 5xx are temporary, all other errors are permanent. The text carries only the
    status, never the body (it could echo the key or content).
    """
    status = antwort.status_code
    if status in (408, 429) or status >= 500:
        raise TranskriptFehler('voruebergehend', 'HTTP %d' % status)
    if status >= 400 or status < 200:
        raise TranskriptFehler('dauerhaft', 'HTTP %d' % status)
    try:
        daten = antwort.json()
    except ValueError:
        raise TranskriptFehler('dauerhaft', 'Invalid response from the provider') from None
    if not isinstance(daten, dict):
        raise TranskriptFehler('dauerhaft', 'Invalid response from the provider')
    return daten


def _anfrage(methode, url, timeout=TIMEOUT, **kwargs):
    """Call ``requests.<methode>`` and map network errors to ``TranskriptFehler``.

    The exception is dropped (``from None``): its text may contain the request headers.
    """
    try:
        return getattr(requests, methode)(url, timeout=timeout, **kwargs)
    except requests.exceptions.Timeout:
        raise TranskriptFehler('voruebergehend', 'Timeout') from None
    except requests.exceptions.ConnectionError:
        raise TranskriptFehler('voruebergehend', 'Connection error') from None
    except requests.exceptions.RequestException:
        raise TranskriptFehler('dauerhaft', 'Request failed') from None


class WbVoipTranskriptAnbieterVoxtral(models.Model):
    _inherit = 'wb.voip.transkript.anbieter'

    code = fields.Selection(selection_add=[('voxtral', 'Mistral Voxtral')])

    def _adapter_modell(self):
        return dict(super()._adapter_modell(), voxtral='wb.voip.transkript.adapter.voxtral')


class WbVoipTranskriptAdapterVoxtral(models.AbstractModel):
    """Mistral Voxtral: synchronous transcription, one call per track."""

    _name = 'wb.voip.transkript.adapter.voxtral'
    _inherit = 'wb.voip.transkript.adapter'
    _description = 'WB VoIP Transcripts: Mistral Voxtral adapter'

    def _faehigkeiten(self, anbieter):
        # kein Webhook, kein Löschen: die Anfrage ist zustandslos, Dateien werden nicht abgelegt
        return frozenset({'kanaele', 'eu', 'woerterbuch'})

    def _aufnahmeformat(self, anbieter):
        # kein Kanal-Parameter dokumentiert, Diarisierung trennt Überlappung nicht: je Spur ein Aufruf
        return 'kanaele'

    def _max_dauer_min(self, anbieter):
        return MAX_DAUER_MIN

    def _laufzeit_s(self, auftrag, schritt):
        if schritt != 'abholen':
            return super()._laufzeit_s(auftrag, schritt)
        # je Spur eine synchrone Transkription mit langem Lese-Timeout
        return sum(TIMEOUT_TRANSKRIPTION) * max(auftrag.kanaele or 1, 1)

    def _basis(self, anbieter):
        """Return the base URL: the EU endpoint if the region of the provider is ``EU``."""
        return BASIS_URL_EU if (anbieter.region or '').strip().lower() == REGION_EU else BASIS_URL

    def _kopf(self, anbieter):
        return {'Authorization': 'Bearer ' + self._schluessel(anbieter)}

    def _verbindung_testen(self, anbieter):
        antwort = _anfrage('get', self._basis(anbieter) + PFAD_MODELLE, headers=self._kopf(anbieter))
        _pruefen(antwort)
        return self.env._("The connection to Mistral works.")

    def _senden(self, auftrag, spuren, mimetype):
        """Return a local ID; the transcription runs in ``_ergebnis`` (synchronous provider).

        Only the key is checked here so that a missing key fails the job early.
        """
        self._schluessel(auftrag.anbieter_id)
        return 'voxtral-%d' % auftrag.id

    def _status(self, auftrag):
        return 'fertig'

    def _begriffe(self, auftrag):
        """Return the vocabulary of the company as a list for ``context_bias``."""
        # sudo: das Feld ist nur für Transkript-Manager lesbar; der Server gibt die Begriffe der
        # Firma des Auftrags an den Anbieter weiter (Einstellung der Manager)
        text = auftrag.company_id.sudo().wb_voip_transkript_woerterbuch or ''
        begriffe = [zeile.strip()[:MAX_BEGRIFF_ZEICHEN] for zeile in text.splitlines() if zeile.strip()]
        return begriffe[:MAX_BEGRIFFE]

    def _ergebnis(self, auftrag):
        anbieter = auftrag.anbieter_id
        url = self._basis(anbieter) + PFAD_TRANSKRIPTION
        kopf = self._kopf(anbieter)
        daten = [('model', anbieter.modell or STANDARD_MODELL), ('timestamp_granularities', 'segment')]
        if anbieter.sprache:
            daten.append(('language', anbieter.sprache))
        daten += [('context_bias', begriff) for begriff in self._begriffe(auftrag)]
        segmente, sprache = [], None
        for spur, ton in auftrag._spuren():
            antwort = _anfrage('post', url, timeout=TIMEOUT_TRANSKRIPTION, headers=kopf, data=daten,
                               files={'file': ('spur-%s.webm' % spur, ton, 'audio/webm')})
            antwort = _pruefen(antwort)
            segmente += self._segmente(auftrag, spur, antwort)
            if not sprache and isinstance(antwort.get('language'), str):
                sprache = antwort['language']
        # nach Zeit gemischt; bei gleichem Beginn bleibt die Reihenfolge der Spuren
        segmente.sort(key=lambda segment: segment['start'])
        return {'sprache': sprache or anbieter.sprache or False, 'segmente': segmente,
                'text': ' '.join(segment['text'] for segment in segmente)}

    def _segmente(self, auftrag, spur, antwort):
        """Return the segments of one track from the answer, or one segment with the whole text
        if the answer has none."""
        rohe = antwort.get('segments')
        if rohe is None or rohe == []:
            text = antwort.get('text')
            if not isinstance(text, str):
                raise TranskriptFehler('dauerhaft', 'Invalid response from the provider')
            text = text.strip()
            return [{'spur': spur, 'start': 0.0, 'ende': float(auftrag.dauer_sek or 0), 'text': text}] if text else []
        if not isinstance(rohe, list):
            raise TranskriptFehler('dauerhaft', 'Invalid response from the provider')
        segmente = []
        for segment in rohe:
            if not (isinstance(segment, dict) and isinstance(segment.get('text'), str)
                    and _zahl(segment.get('start')) and _zahl(segment.get('end'))):
                raise TranskriptFehler('dauerhaft', 'Invalid response from the provider')
            text = segment['text'].strip()
            if text:
                segmente.append({'spur': spur, 'start': float(segment['start']),
                                 'ende': float(segment['end']), 'text': text})
        return segmente
