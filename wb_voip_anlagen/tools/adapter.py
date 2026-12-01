"""Exceptions and constants of the PBX adapter contract (``wb.voip.adapter``)."""
from psycopg2 import errors

from odoo.exceptions import ConcurrencyError, UserError

# Gerät einer Annahme über eine Weiterleitung nach außen (kein Peer-Name, enthält ':')
WEITERLEITUNG = ':weiterleitung'
# Fehler, nach denen Odoo den ganzen Lauf wiederholt: nie verschlucken
WIEDERHOLBAR = (errors.SerializationFailure, errors.DeadlockDetected, errors.LockNotAvailable,
                ConcurrencyError)


class AdapterFehler(UserError):
    """The PBX refuses or sent an unusable answer; the message is safe to show (no token, no URL)."""


class AdapterNichtErreichbar(AdapterFehler):
    """PBX not reachable (network error, time-out, server error): further calls would only wait."""


class AdapterZuVieleAnfragen(AdapterFehler):
    """The call list needs more pages than allowed for the window (the caller may shrink the window)."""
