"""Summary adapter for Mistral chat completions (spec 8.3).

``POST /v1/chat/completions`` with ``response_format`` ``json_object``; the schema is part of
``SYSTEM_PROMPT`` (Mistral asks for the JSON instruction in the prompt) and the base checks the
answer against ``SCHEMA``. Base URL and region as in the Voxtral adapter (region ``EU`` → EU
endpoint).
"""
from odoo import fields, models

from .adapter_voxtral import (BASIS_URL, BASIS_URL_EU, PFAD_MODELLE, REGION_EU, TIMEOUT_ZUSAMMENFASSUNG, _anfrage,
                             _pruefen)
from .zusammenfasser import MAX_AUSGABE_TOKENS, SYSTEM_PROMPT, UngueltigeAntwort

CODE = 'mistral_chat'
PFAD_CHAT = '/v1/chat/completions'


class WbVoipTranskriptAnbieterMistralChat(models.Model):
    _inherit = 'wb.voip.transkript.anbieter'

    code = fields.Selection(selection_add=[(CODE, 'Mistral (chat)')])

    def _adapter_modell(self):
        return dict(super()._adapter_modell(), **{CODE: 'wb.voip.zusammenfassung.adapter.mistral'})

    def _codes_mit_modell_pflicht(self):
        return super()._codes_mit_modell_pflicht() | {CODE}


def _text(inhalt):
    """Return the text of ``message.content`` (string or list of chunks), or ``None``."""
    if isinstance(inhalt, str):
        return inhalt
    if isinstance(inhalt, list):
        return ''.join(teil['text'] for teil in inhalt
                       if isinstance(teil, dict) and teil.get('type') == 'text'
                       and isinstance(teil.get('text'), str))
    return None


class WbVoipZusammenfassungAdapterMistral(models.AbstractModel):
    """Mistral chat completions with JSON output."""

    _name = 'wb.voip.zusammenfassung.adapter.mistral'
    _inherit = 'wb.voip.zusammenfassung.adapter'
    _description = 'WB VoIP Transcripts: Mistral summary adapter'

    def _basis(self, anbieter):
        # gleiche Regionswahl wie bei der Transkription über Voxtral
        return BASIS_URL_EU if (anbieter.region or '').strip().lower() == REGION_EU else BASIS_URL

    def _kopf(self, anbieter):
        return {'Authorization': 'Bearer ' + self._schluessel(anbieter)}

    def _anfragen(self, anbieter, modell, nachricht):
        koerper = {
            'model': modell,
            'max_tokens': MAX_AUSGABE_TOKENS,
            'messages': [{'role': 'system', 'content': SYSTEM_PROMPT},
                         {'role': 'user', 'content': nachricht}],
            'response_format': {'type': 'json_object'},
        }
        antwort = _pruefen(_anfrage('post', self._basis(anbieter) + PFAD_CHAT, timeout=TIMEOUT_ZUSAMMENFASSUNG,
                                    headers=self._kopf(anbieter), json=koerper))
        auswahl = antwort.get('choices')
        if not (isinstance(auswahl, list) and auswahl and isinstance(auswahl[0], dict)):
            raise UngueltigeAntwort()
        # abgeschnitten (length) oder anders beendet: Antwort nicht verwenden
        if auswahl[0].get('finish_reason') not in (None, 'stop'):
            raise UngueltigeAntwort()
        nachricht_antwort = auswahl[0].get('message')
        text = _text(nachricht_antwort.get('content')) if isinstance(nachricht_antwort, dict) else None
        if not (text and text.strip()):
            raise UngueltigeAntwort()
        return text

    def _verbindung_testen(self, anbieter):
        self._modell(anbieter, pruefung=True)
        _pruefen(_anfrage('get', self._basis(anbieter) + PFAD_MODELLE, headers=self._kopf(anbieter)))
        return self.env._("The connection to Mistral works.")
