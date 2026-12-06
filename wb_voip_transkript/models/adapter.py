"""Contract of the transcription adapters (spec 8.1).

An adapter is an AbstractModel inheriting ``wb.voip.transkript.adapter`` (one per provider). It
adds its code to ``wb.voip.transkript.anbieter.code`` (``selection_add``) and to
``wb.voip.transkript.anbieter._adapter_modell``. The crons of the job (``auftrag_ablauf.py``) call
it; no adapter method is reachable by RPC (all start with ``_``).

Rules for every adapter:

- HTTP only through ``requests`` with ``timeout=(5, 30)``, never ``verify=False``.
- Errors only as ``TranskriptFehler``: ``voruebergehend`` (timeout, 429, 5xx; retried with backoff)
  or ``dauerhaft`` (key, format, 4xx; the job goes to ``fehler``). The text names the HTTP status or
  the kind of problem, never audio, transcript, API key or a phone number.
- The API key only through ``_schluessel(anbieter)``; a provider with an optional key (own Whisper
  server) passes ``pflicht=False``.
"""
from odoo import models
from odoo.exceptions import UserError

# Fähigkeiten, die ein Adapter melden kann (Teilmenge je Anbieter)
FAEHIGKEITEN = frozenset({'kanaele', 'mix', 'webhook', 'zusammenfassung', 'aufgaben', 'loeschen',
                          'woerterbuch', 'eu'})
FEHLER_ARTEN = ('voruebergehend', 'dauerhaft')
# Geschätzte Dauer eines Cron-Schritts mit Anbieteraufrufen (Sekunden), wenn der Adapter nichts
# Genaueres meldet: wenige kurze Anfragen mit timeout=(5, 30)
LAUFZEIT_STANDARD_S = 60


def schluessel(anbieter, pflicht=True):
    """Return the plain API key of ``anbieter`` for a request, ``None`` if there is none and
    ``pflicht`` is False.

    Raises ``TranskriptFehler`` (dauerhaft) with "API key missing", the message for a missing
    ``WB_VOIP_FERNET_KEY`` or "API key unreadable, please enter it again.". Never log or return
    the key.
    """
    if not anbieter.api_key_gesetzt:
        if pflicht:
            raise TranskriptFehler('dauerhaft', 'API key missing')
        return None
    try:
        return anbieter._api_key()
    except UserError as fehler:
        # feste Meldungen aus _api_key/geheimnis, nie mit dem Wert
        raise TranskriptFehler('dauerhaft', str(fehler)) from None


class TranskriptFehler(Exception):
    """Error of a provider call.

    ``art``: ``'voruebergehend'`` (retry with backoff) or ``'dauerhaft'`` (job fails).
    ``text``: short reason for the job and the managers, without any content or personal data.
    """

    def __init__(self, art, text):
        if art not in FEHLER_ARTEN:
            raise ValueError("art must be one of %s" % (FEHLER_ARTEN,))
        super().__init__(text)
        self.art = art
        self.text = text


class WbVoipTranskriptAdapter(models.AbstractModel):
    """Base of all transcription adapters; the defaults describe a provider that can do nothing."""

    _name = 'wb.voip.transkript.adapter'
    _description = 'WB VoIP Transcripts: Transcription adapter'

    def _faehigkeiten(self, anbieter):
        """Return the capabilities of ``anbieter`` (subset of ``FAEHIGKEITEN``)."""
        return frozenset()

    def _aufnahmeformat(self, anbieter):
        """Return ``'kanaele'`` (two mono tracks: ``'0'`` own microphone, ``'1'`` other party) or
        ``'mix'`` (one mixed track ``'m'``) for recordings sent to ``anbieter``."""
        return 'kanaele'

    def _max_dauer_min(self, anbieter):
        """Return the longest recording (minutes) the provider accepts, or ``None`` for no limit
        of its own (the company setting applies)."""
        return None

    def _laufzeit_s(self, auftrag, schritt):
        """Return the longest time in seconds that step ``schritt`` (``'senden'`` or
        ``'abholen'``) of ``auftrag`` may take with all its provider requests. The crons call the
        provider only if the remaining cron time allows it (``limit_time_real_cron``)."""
        return LAUFZEIT_STANDARD_S

    def _schluessel_pflicht(self, anbieter):
        """Return False if ``anbieter`` works without an API key (own Whisper server)."""
        return True

    def _verbindung_testen(self, anbieter):
        """Check access to the provider; return the text for the notification (without key)."""
        raise NotImplementedError

    def _senden(self, auftrag, spuren, mimetype):
        """Send the audio of ``auftrag`` and return its ID at the provider (``extern_id``).

        ``spuren``: ``[('0', bytes), ('1', bytes)]`` (format ``kanaele``) or ``[('m', bytes)]``
        (format ``mix``), each a complete file of type ``mimetype``. Providers that answer at
        once may return a local ID and transcribe in ``_ergebnis`` (the audio stays available
        through ``auftrag._spuren()`` until the job is ``transkribiert``). Adapters that use the
        webhook pass ``auftrag._webhook_url()`` to the provider.
        """
        raise NotImplementedError

    def _status(self, auftrag):
        """Return ``'wartet'`` or ``'fertig'`` for ``auftrag``; a failure at the provider raises
        ``TranskriptFehler``."""
        raise NotImplementedError

    def _ergebnis(self, auftrag):
        """Return the result of ``auftrag``:
        ``{'sprache', 'segmente': [{'spur', 'start', 'ende', 'text'}], 'text'}``, with capability
        ``zusammenfassung`` also ``'zusammenfassung_html'`` and ``'aufgaben'`` (format of spec
        8.3). ``start``/``ende`` in seconds; ``spur`` as sent, ``'?'`` if the provider separated
        the speakers itself."""
        raise NotImplementedError

    def _loeschen(self, auftrag):
        """Delete the data of ``auftrag`` at the provider (only with capability ``loeschen``)."""
        raise NotImplementedError

    def _webhook_pruefen(self, anbieter, anfrage):
        """Check a webhook call (``anfrage`` = ``odoo.http.request``, body at most
        ``WEBHOOK_MAX_BYTES``): return the ``extern_id`` it reports, or ``None`` if the call is
        not genuine. Never take results from the body: the webhook only triggers fetching.

        Providers with one webhook for the whole account register
        ``auftrag._webhook_url_anbieter(anbieter, token)`` and keep the token with
        ``anbieter._webhook_token_speichern``; the controller then finds the job by the returned
        ``extern_id`` within this provider (unknown → 200, only the fetch cron is woken)."""
        return None

    # --- Hilfen für die Adapter ---

    def _schluessel(self, anbieter, pflicht=True):
        """Return the plain API key of ``anbieter`` (see ``schluessel``)."""
        return schluessel(anbieter, pflicht)
