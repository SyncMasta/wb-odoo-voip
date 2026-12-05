"""Network check of the Asterisk adapter: moved to ``wb_voip.tools.netz`` (shared by all adapters).

Only re-exports the core module, so the old import path keeps working.
"""
from odoo.addons.wb_voip.tools.netz import ZielGesperrt, adressen_pruefen, host_gueltig, socket  # noqa: F401
