"""Contract of the summary adapters (spec 8.3).

A summary adapter is an AbstractModel inheriting ``wb.voip.zusammenfassung.adapter``, registered
like a transcription adapter (``code`` and ``_adapter_modell`` of ``wb.voip.transkript.anbieter``).
The rules of ``adapter.py`` apply (``requests`` with timeout, ``TranskriptFehler``, key only through
``_schluessel``).
"""
from odoo import models

from .adapter import TranskriptFehler, schluessel

# Grenzen der Antwort (die Ergebnisansicht kürzt zusätzlich)
MAX_AUFGABEN = 50
MAX_THEMEN = 50
MAX_TITEL = 200
MAX_NOTIZ = 2000
MAX_THEMA = 200
MAX_FAELLIG_TAGE = 365

# JSON-Schema der Antwort; der Prompt verlangt genau dieses Format. Geprüft wird ohne zusätzliches
# Paket in _antwort_pruefen, das Schema dient den Adaptern als Vorgabe für die Anfrage.
SCHEMA = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['zusammenfassung_html', 'aufgaben', 'themen'],
    'properties': {
        'zusammenfassung_html': {'type': 'string'},
        'aufgaben': {
            'type': 'array',
            'maxItems': MAX_AUFGABEN,
            'items': {
                'type': 'object',
                'additionalProperties': False,
                'required': ['titel', 'notiz', 'faellig_in_tagen', 'fuer'],
                'properties': {
                    'titel': {'type': 'string', 'minLength': 1, 'maxLength': MAX_TITEL},
                    'notiz': {'type': 'string', 'maxLength': MAX_NOTIZ},
                    'faellig_in_tagen': {'type': 'integer', 'minimum': 0, 'maximum': MAX_FAELLIG_TAGE},
                    'fuer': {'type': 'string', 'enum': ['ich', 'kollege']},
                },
            },
        },
        'themen': {
            'type': 'array',
            'maxItems': MAX_THEMEN,
            'items': {'type': 'string', 'maxLength': MAX_THEMA},
        },
    },
}


def _ungueltig():
    return TranskriptFehler('dauerhaft', 'Invalid summary')


def _text(wert, minimum=0, maximum=None):
    return isinstance(wert, str) and len(wert) >= minimum and (maximum is None or len(wert) <= maximum)


def _ganzzahl(wert, minimum, maximum):
    return isinstance(wert, int) and not isinstance(wert, bool) and minimum <= wert <= maximum


class WbVoipZusammenfassungAdapter(models.AbstractModel):
    """Base of all summary adapters."""

    _name = 'wb.voip.zusammenfassung.adapter'
    _description = 'WB VoIP Transcripts: Summary adapter'

    def _zusammenfassen(self, anbieter, text, kontext):
        """Summarise ``text`` (one line per segment, ``Speaker: text``) and return the answer
        checked by ``_antwort_pruefen``.

        ``kontext`` holds only ``firma``, ``kontakt``, ``richtung`` and ``datum`` (data
        minimisation). An invalid answer is asked again once; if it stays invalid, raise
        ``TranskriptFehler`` (dauerhaft) and the job keeps only the transcript.
        """
        raise NotImplementedError

    def _verbindung_testen(self, anbieter):
        """Check access to the provider; return the text for the notification (without key)."""
        raise NotImplementedError

    def _schluessel(self, anbieter, pflicht=True):
        """Return the plain API key of ``anbieter`` (see ``adapter.schluessel``)."""
        return schluessel(anbieter, pflicht)

    def _antwort_pruefen(self, daten):
        """Return ``daten`` if it matches ``SCHEMA``, else raise ``TranskriptFehler`` (dauerhaft,
        "Invalid summary"); the text never contains the answer."""
        felder = SCHEMA['required']
        if not isinstance(daten, dict) or set(daten) != set(felder):
            raise _ungueltig()
        if not _text(daten['zusammenfassung_html']):
            raise _ungueltig()
        aufgaben, themen = daten['aufgaben'], daten['themen']
        if not (isinstance(aufgaben, list) and len(aufgaben) <= MAX_AUFGABEN
                and isinstance(themen, list) and len(themen) <= MAX_THEMEN):
            raise _ungueltig()
        if not all(_text(thema, 0, MAX_THEMA) for thema in themen):
            raise _ungueltig()
        aufgaben_felder = {'titel', 'notiz', 'faellig_in_tagen', 'fuer'}
        for aufgabe in aufgaben:
            if not (isinstance(aufgabe, dict) and set(aufgabe) == aufgaben_felder
                    and _text(aufgabe['titel'], 1, MAX_TITEL)
                    and _text(aufgabe['notiz'], 0, MAX_NOTIZ)
                    and _ganzzahl(aufgabe['faellig_in_tagen'], 0, MAX_FAELLIG_TAGE)
                    and aufgabe['fuer'] in ('ich', 'kollege')):
                raise _ungueltig()
        return daten
