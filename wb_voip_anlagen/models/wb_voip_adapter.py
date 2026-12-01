from odoo import models

# Fähigkeiten, die ein Adapter über ``_faehigkeiten`` melden darf
FAEHIGKEITEN = frozenset({'weiterleitung', 'anrufschutz', 'anrufbeantworter', 'geraete', 'anrufliste', 'intern'})


class WbVoipAdapter(models.AbstractModel):
    """Contract between the PBX-neutral layer and one PBX type.

    An adapter module inherits this model under its own name (e.g. ``wb.voip.meine_anlage``), implements the
    methods for the capabilities it reports and registers itself in ``wb.voip.anlage.adapter_typ``.
    Every method gets the PBX (``wb.voip.anlage`` record) first. Errors are raised as ``AdapterFehler``,
    ``AdapterNichtErreichbar`` or ``AdapterZuVieleAnfragen`` (``..tools.adapter``).
    """

    _name = 'wb.voip.adapter'
    _description = 'PBX adapter (contract)'

    def _faehigkeiten(self, anlage):
        """Return the capabilities of this adapter: a subset of ``FAEHIGKEITEN``."""
        raise NotImplementedError

    def _verbindung_testen(self, anlage):
        """Test the connection and return the text for the message."""
        raise NotImplementedError

    def _nebenstelle_kennung(self, anlage, nebenstelle):
        """Return the identifier of an extension on the PBX or ``None``."""
        raise NotImplementedError

    def _interne_nummer(self, anlage, kennung):
        """Return the internal number of the extension ``kennung`` or ``None``."""
        raise NotImplementedError

    def _ist_intern(self, anlage, nummer):
        """Return the normalised internal number if ``nummer`` is internal on this PBX, else ``None``."""
        raise NotImplementedError

    def _weiterleitung_lesen(self, anlage, kennung):
        """Return the forwarding target of the extension or ``None`` if not forwarded."""
        raise NotImplementedError

    def _weiterleitung_setzen(self, anlage, kennung, ziel):
        """Set the forwarding target (``None`` switches forwarding off)."""
        raise NotImplementedError

    def _anrufschutz_lesen(self, anlage, kennung):
        """Return whether do not disturb is on."""
        raise NotImplementedError

    def _anrufschutz_setzen(self, anlage, kennung, an):
        """Switch do not disturb on or off."""
        raise NotImplementedError

    def _ab_zugang(self, user):
        """Return the credentials object to switch the answering machine of ``user`` or ``None``."""
        raise NotImplementedError

    def _ab_lesen(self, anlage, zugang):
        """Return the state of the answering machine as dict.

        Keys: ``an`` (bool), ``sofort`` (picks up immediately), ``nach_rufzeit`` (picks up after the
        ring time) and ``sekunden`` (ring time); the adapter may add own keys for ``_ab_setzen``.
        """
        raise NotImplementedError

    def _ab_setzen(self, anlage, zugang, an, modus, sekunden, daten=None):
        """Switch the answering machine on or off."""
        raise NotImplementedError

    def _geraete(self, anlage):
        """Return the devices: ``[{'peer_name', 'name', 'nebenstelle'}]``."""
        raise NotImplementedError

    def _anrufgruppen(self, anlage, von_utc, bis_utc):
        """Return the call groups of the window as a list of dicts.

        Keys: ``gruppe`` (str), ``beginn`` and ``ende`` (datetime, UTC), ``richtung``
        (``'eingehend'`` or ``'ausgehend'``), ``von``, ``an`` (str), ``annahmen``
        (``[{'geraet': str, 'dauer_s': int, 'zeit': datetime}]``, the first entry counts) and
        ``weiterleitung`` (bool). What counts as an answer, the trunk line, ``Local/`` legs, queues and
        the time zone of the PBX are interpreted here.

        Further keys the reconciliation uses: ``beginn_alt`` (datetime or ``None``: second UTC
        candidate of the start in the repeated autumn hour), ``ziele`` (all dialled extensions) and
        ``geraete`` (all devices that rang). For an answer via call forwarding ``weiterleitung`` (True)
        decides; ``annahmen[0]['geraet']`` may then be empty or ``tools.adapter.WEITERLEITUNG``. A window with too many calls raises
        ``AdapterZuVieleAnfragen`` (the caller shrinks the window).
        """
        raise NotImplementedError

    # --- Anlagen ohne Schnittstelle (Wählaufträge), Standard: Zustand kommt von der Anlage ---

    def _zustand_bestaetigt(self, anlage):
        """Return False if the key state is only the last switched one (the PBX does not report it)."""
        return True

    def _waehlauftrag_merken(self, anlage, user, schritte):
        """Store the dial orders of one switching and return a random key for the browser.

        Only for adapters whose ``_..._setzen`` add dial orders ``{'nummer', 'art', 'wert'}`` to the
        list in ``self.env.context['wb_voip_waehlauftrag']`` instead of switching on the PBX. The
        browser of ``user`` dials ``nummer`` of each step in order and reports the result with
        ``_waehlauftrag_ergebnis``.
        """
        raise NotImplementedError

    def _waehlauftrag_ergebnis(self, anlage, user, kennwort, gewaehlt):
        """Apply the first ``gewaehlt`` dial orders of the open order of ``user``.

        Return ``(valid, number of steps)``; an order is valid once and only for its user.
        """
        raise NotImplementedError
