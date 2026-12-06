"""Summary adapter for Claude (Anthropic Messages API, spec 8.3).

Raw HTTP through ``requests`` (no SDK: the module adds no packages). Routes by
``wb.voip.transkript.anbieter.claude_region``:

- ``bedrock_eu`` (default, spec 8.3): Messages API of Amazon Bedrock in Frankfurt
  (``bedrock-mantle``), long-term Bedrock API key as ``Authorization: Bearer``; the model ID carries
  the ``anthropic.`` prefix.
- ``anthropic``: ``https://api.anthropic.com/v1/messages``, header ``x-api-key`` (no EU option; only
  on the customer's explicit choice).
- ``vertex_eu``: selectable but not available in this version (needs Google OAuth tokens).

The answer is constrained with ``output_config.format`` (JSON schema) and checked again against the
full ``SCHEMA`` by the base. ``temperature``/``top_p``/``top_k``, ``thinking`` and an assistant
prefill are never sent (rejected by API version ``2026-10-21`` or current models).
"""
from odoo import fields, models
from odoo.exceptions import UserError

from .adapter import TranskriptFehler
from .adapter_voxtral import TIMEOUT, TIMEOUT_ZUSAMMENFASSUNG, _anfrage, _pruefen
from .zusammenfasser import MAX_AUSGABE_TOKENS, SCHEMA, SYSTEM_PROMPT, UngueltigeAntwort

CODE = 'claude'
API_VERSION = '2026-10-21'
URL_ANTHROPIC = 'https://api.anthropic.com/v1/messages'
URL_BEDROCK_EU = 'https://bedrock-mantle.eu-central-1.api.aws/anthropic/v1/messages'
REGION_ANTHROPIC = 'anthropic'
REGION_BEDROCK_EU = 'bedrock_eu'
REGION_VERTEX_EU = 'vertex_eu'
# Zusammenfassen ist eine einfache Aufgabe; niedriger Aufwand hält die Antwortzeit kurz
AUFWAND = 'low'
# Verbindungstest: kleinste sinnvolle Anfrage, nur der HTTP-Status zählt
TEST_TOKENS = 16
# Von Structured Outputs nicht unterstützte Schlüsselwörter; die Grenzen prüft _antwort_pruefen
NICHT_UNTERSTUETZT = frozenset({'minimum', 'maximum', 'multipleOf', 'minLength', 'maxLength',
                                'maxItems', 'minItems'})


def _schema_ohne_grenzen(schema):
    """Return a copy of ``schema`` without the keywords Structured Outputs rejects."""
    if isinstance(schema, dict):
        return {schluessel: _schema_ohne_grenzen(wert) for schluessel, wert in schema.items()
                if schluessel not in NICHT_UNTERSTUETZT}
    if isinstance(schema, list):
        return [_schema_ohne_grenzen(wert) for wert in schema]
    return schema


SCHEMA_ANFRAGE = _schema_ohne_grenzen(SCHEMA)


class WbVoipTranskriptAnbieterClaude(models.Model):
    _inherit = 'wb.voip.transkript.anbieter'

    code = fields.Selection(selection_add=[(CODE, 'Claude (Anthropic)')])
    claude_region = fields.Selection(
        [(REGION_ANTHROPIC, 'Anthropic API (global/US)'),
         (REGION_BEDROCK_EU, 'AWS Bedrock Frankfurt (EU)'),
         (REGION_VERTEX_EU, 'Google Vertex EU (not available in this version)')],
        string='Claude route', default=REGION_BEDROCK_EU,
        help='Where Claude runs. Default is AWS Bedrock Frankfurt (EU); choose the Anthropic API '
             '(outside the EU) only on purpose. AWS Bedrock needs a long-term Bedrock API key and a '
             'model ID with the prefix "anthropic.". Google Vertex needs OAuth and is not available yet.')

    def _adapter_modell(self):
        return dict(super()._adapter_modell(), **{CODE: 'wb.voip.zusammenfassung.adapter.claude'})

    def _codes_mit_modell_pflicht(self):
        return super()._codes_mit_modell_pflicht() | {CODE}

    def _ziel_felder(self):
        # die Route entscheidet, wohin der Schlüssel geht (Anthropic oder AWS)
        return super()._ziel_felder() | {'claude_region'}


class WbVoipZusammenfassungAdapterClaude(models.AbstractModel):
    """Claude through the Messages API of Anthropic or Amazon Bedrock (EU)."""

    _name = 'wb.voip.zusammenfassung.adapter.claude'
    _inherit = 'wb.voip.zusammenfassung.adapter'
    _description = 'WB VoIP Transcripts: Claude summary adapter'

    def _ziel(self, anbieter, pruefung=False):
        """Return ``(url, headers)`` for the route of ``anbieter``.

        Vertex is not available: ``UserError`` for the connection test (``pruefung``), else
        ``TranskriptFehler`` (dauerhaft).
        """
        # ohne Angabe die EU-Route, nie stillschweigend die globale API (Spec 8.3)
        region = anbieter.claude_region or REGION_BEDROCK_EU
        if region == REGION_VERTEX_EU:
            if pruefung:
                raise UserError(self.env._(
                    "Google Vertex is not available in this version. Please choose the Anthropic API "
                    "or AWS Bedrock Frankfurt (EU)."))
            raise TranskriptFehler('dauerhaft', 'Provider route not available')
        schluessel = self._schluessel(anbieter)
        kopf = {'anthropic-version': API_VERSION, 'content-type': 'application/json'}
        if region == REGION_BEDROCK_EU:
            return URL_BEDROCK_EU, dict(kopf, Authorization='Bearer ' + schluessel)
        return URL_ANTHROPIC, dict(kopf, **{'x-api-key': schluessel})

    def _anfragen(self, anbieter, modell, nachricht):
        url, kopf = self._ziel(anbieter)
        koerper = {
            'model': modell,
            'max_tokens': MAX_AUSGABE_TOKENS,
            'system': SYSTEM_PROMPT,
            'messages': [{'role': 'user', 'content': nachricht}],
            'output_config': {'effort': AUFWAND,
                              'format': {'type': 'json_schema', 'schema': SCHEMA_ANFRAGE}},
        }
        antwort = _pruefen(_anfrage('post', url, timeout=TIMEOUT_ZUSAMMENFASSUNG, headers=kopf, json=koerper))
        grund = antwort.get('stop_reason')
        if grund == 'refusal':
            # Ablehnung durch die Sicherheitsprüfung: eine Wiederholung ändert nichts
            raise TranskriptFehler('dauerhaft', 'Refused by the provider')
        if grund == 'max_tokens':
            raise UngueltigeAntwort()
        inhalt = antwort.get('content')
        if not isinstance(inhalt, list):
            raise UngueltigeAntwort()
        # thinking-Blöcke (leer) überspringen, nur Text zählt
        text = ''.join(block['text'] for block in inhalt
                       if isinstance(block, dict) and block.get('type') == 'text'
                       and isinstance(block.get('text'), str))
        if not text.strip():
            raise UngueltigeAntwort()
        return text

    def _verbindung_testen(self, anbieter):
        modell = self._modell(anbieter, pruefung=True)
        url, kopf = self._ziel(anbieter, pruefung=True)
        koerper = {'model': modell, 'max_tokens': TEST_TOKENS, 'output_config': {'effort': AUFWAND},
                   'messages': [{'role': 'user', 'content': 'Reply with OK.'}]}
        # Schlüssel, Modell-ID und Route gelten, wenn die Anfrage angenommen wird
        _pruefen(_anfrage('post', url, timeout=TIMEOUT, headers=kopf, json=koerper))
        return self.env._("The connection to Claude works.")
