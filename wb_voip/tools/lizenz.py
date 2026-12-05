"""Licence rule shared by all WB VoIP modules.

A WB VoIP licence (``VOIP``, ``VSKR``, ``VKMP``) covers the whole database: every active internal
Odoo user needs a seat. With more active internal users than the package allows the module
behaves as without a valid licence.
"""
import functools

from odoo import SUPERUSER_ID
from odoo.exceptions import UserError

from odoo.addons.wb_license_client.models.wb_license_client import license_required

# Name des Pakets je Produktcode für die Meldung (Produktnamen, nicht übersetzt)
PAKETE = {
    'VOIP': 'WB VoIP',
    'VSKR': 'WB VoIP Call Scripts',
    'VKMP': 'WB VoIP Campaigns',
}


def benutzer_zaehlen(env):
    """Return the number of active internal users (no portal/public users, no archived users).

    The superuser ``__system__`` never counts, even if someone reactivated it.
    """
    # sudo: Datensatzregeln (z. B. Firmen) dürfen die Zählung nicht verkleinern; nach außen geht
    # nur die Zahl. active_test ausdrücklich, weil ein Client den Kontext mitschicken kann.
    return env['res.users'].sudo().with_context(active_test=True).search_count([
        ('share', '=', False), ('id', '!=', SUPERUSER_ID)])


def paket_meldung(env, produkt_code):
    """Return the message if the package of ``produkt_code`` is too small, else ``False``.

    Without a valid licence also ``False``: that case is reported by the licence check itself.
    ``0`` users in the licence means unlimited. May raise if the licence cannot be checked.
    """
    grenze = env['wb.license.client']._wb_license_max_users(produkt_code)
    if not grenze:
        return False
    anzahl = benutzer_zaehlen(env)
    if anzahl <= grenze:
        return False
    return env._(
        "Your package “%(paket)s” allows %(grenze)s users, this database has %(anzahl)s active "
        "users. Please upgrade your licence.",
        paket=PAKETE.get(produkt_code, produkt_code), grenze=grenze, anzahl=anzahl)


def lizenz_meldung(env, produkt_code):
    """Return ``False`` if ``produkt_code`` may be used, else the message for the user.

    Covers a missing or expired licence and a package that is too small. May raise if the licence
    cannot be checked; callers that must never raise catch and log themselves.
    """
    info = env['wb.license.client'].check_license(produkt_code)
    if not info.is_valid:
        return info.user_message or env._("License missing or expired")
    return paket_meldung(env, produkt_code)


def lizenz_erforderlich(produkt_code):
    """Decorator like ``license_required`` that also blocks if the package is too small.

    Raises ``UserError`` with the licence message (no or expired licence) or the package message.
    Put ``nur_voip_benutzer`` outside, so that the group is checked first.
    """
    def decorator(methode):
        @functools.wraps(methode)
        def mit_grenze(self, *args, **kwargs):
            meldung = paket_meldung(self.env, produkt_code)
            if meldung:
                raise UserError(meldung)
            return methode(self, *args, **kwargs)
        # Erst die Lizenz selbst (deren Meldung), dann die Benutzerzahl
        return license_required(produkt_code)(mit_grenze)
    return decorator
