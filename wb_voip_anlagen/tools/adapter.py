"""Exceptions of the PBX adapter contract (``wb.voip.adapter``)."""
from odoo.exceptions import UserError


class AdapterFehler(UserError):
    """The PBX refuses or sent an unusable answer; the message is safe to show (no token, no URL)."""


class AdapterNichtErreichbar(AdapterFehler):
    """PBX not reachable (network error, time-out, server error): further calls would only wait."""


class AdapterZuVieleAnfragen(AdapterFehler):
    """The call list needs more pages than allowed for the window (the caller may shrink the window)."""
