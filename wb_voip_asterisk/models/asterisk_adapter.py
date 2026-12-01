"""Adapter for Asterisk and FreePBX PBXs (contract ``wb.voip.adapter``).

The contract methods follow in a later step; this module already defines the model and the
error classes. Messages of these errors never contain host, user or secret.
"""
from odoo import models

from odoo.addons.wb_voip_anlagen.tools.adapter import (
    AdapterFehler, AdapterNichtErreichbar, AdapterZuVieleAnfragen)


class AsteriskFehler(AdapterFehler):
    """PBX not reachable or refuses; the message is safe to show (no host, user or secret)."""


class AsteriskNichtErreichbar(AsteriskFehler, AdapterNichtErreichbar):
    """PBX or CDR database not reachable (network error, time-out): further calls would only wait."""


class AsteriskZuVieleAnrufe(AsteriskFehler, AdapterZuVieleAnfragen):
    """The CDR database returns too many rows for the window (the caller shrinks it)."""


class WbVoipAsterisk(models.AbstractModel):
    """Asterisk / FreePBX adapter; implements the adapter contract ``wb.voip.adapter``."""

    _name = 'wb.voip.asterisk'
    _inherit = ['wb.voip.adapter']
    _description = 'Asterisk / FreePBX adapter'
