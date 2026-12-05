"""Licence rule shared by all WB VoIP modules.

A WB VoIP licence (``VOIP``, ``VSKR``, ``VKMP``) covers the whole database: every active internal
Odoo user needs a seat. With more active internal users than the package allows the module
behaves as without a valid licence for anything new; work already begun (a running call, a held
lead, a running script) may still be finished.
"""
import functools
import logging

from odoo import SUPERUSER_ID
from odoo.exceptions import UserError

from odoo.addons.wb_license_client.models.wb_license_client import license_required

_logger = logging.getLogger(__name__)

# Paketname je Produktcode für die Meldung. Bewusst Produktnamen und nicht übersetzt: sie stehen so
# auf Lizenz und Rechnung.
PAKETE = {
    'VOIP': 'WB VoIP',
    'VSKR': 'WB VoIP Call Scripts',
    'VKMP': 'WB VoIP Campaigns',
}
# Technischer Modulname je Produktcode (Hinweis beim Anlegen von Benutzern nur für installierte)
MODULE = {
    'VOIP': 'wb_voip',
    'VSKR': 'wb_voip_skript',
    'VKMP': 'wb_voip_kampagne',
}

# Zählung je Datenbank-Cursor (eine Anfrage bzw. ein Cron-Lauf), siehe benutzer_zaehlen
_CACHE_SCHLUESSEL = 'wb_voip.benutzer_anzahl'


def benutzer_zaehlen(env):
    """Return the number of active internal users (no portal/public users, no archived users).

    The superuser ``__system__`` never counts, even if someone reactivated it. Counted at most once
    per cursor; ``res.users`` forgets the figure when users are created, changed or deleted.
    """
    # Offene Gruppenänderungen zuerst berechnen: _compute_share vergisst dabei die Zahl
    env['res.users'].flush_model(['active', 'share'])
    cache = env.cr.cache
    if _CACHE_SCHLUESSEL not in cache:
        # sudo: Datensatzregeln (z. B. Firmen) dürfen die Zählung nicht verkleinern; nach außen geht
        # nur die Zahl. active_test ausdrücklich, weil ein Client den Kontext mitschicken kann.
        cache[_CACHE_SCHLUESSEL] = env['res.users'].sudo().with_context(active_test=True).search_count([
            ('share', '=', False), ('id', '!=', SUPERUSER_ID)])
    return cache[_CACHE_SCHLUESSEL]


def zaehlung_vergessen(env):
    """Drop the cached user count of this cursor (after users changed)."""
    env.cr.cache.pop(_CACHE_SCHLUESSEL, None)


def _ist_admin(env):
    return env.su or env.user.has_group('base.group_system')


def paket_meldung(env, produkt_code, info=None):
    """Return the message if the package of ``produkt_code`` is too small, else ``False``.

    ``info`` is the result of ``check_license`` if the caller already has it. Without a valid
    licence also ``False``: that case is reported by the licence check itself. ``0`` users in the
    licence means unlimited. Only administrators see the figures. May raise if the licence cannot
    be checked.
    """
    if info is None:
        info = env['wb.license.client'].check_license(produkt_code)
    if not info.is_valid:
        return False
    # wie wb.license.client._wb_license_max_users, aber ohne zweite Lizenzabfrage
    grenze = info.max_users or 0
    if not grenze:
        return False
    anzahl = benutzer_zaehlen(env)
    if anzahl <= grenze:
        return False
    if not _ist_admin(env):
        return env._("Your WB VoIP licence package is too small. Please inform your administrator.")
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
    return paket_meldung(env, produkt_code, info)


def lizenz_erforderlich(produkt_code, begonnenes=False):
    """Decorator like ``license_required`` that also blocks if the package is too small.

    ``begonnenes=True`` marks methods that only finish work already begun (running call, held
    lead, running script): a package that is too small does not block them, a missing or expired
    licence still does. Raises ``UserError`` with the licence message, the package message or, if
    the licence cannot be checked at all, "The license could not be checked." (fail-closed).
    Put ``nur_voip_benutzer`` outside, so that the group is checked first.
    """
    def decorator(methode):
        # Nur für den Fall ohne gültige Lizenz: Meldung genau wie license_required
        ohne_lizenz = license_required(produkt_code)(methode)

        @functools.wraps(methode)
        def huelle(self, *args, **kwargs):
            env = self.env
            try:
                info = env['wb.license.client'].check_license(produkt_code)
                gueltig = bool(info.is_valid)
                meldung = False if (begonnenes or not gueltig) else paket_meldung(env, produkt_code, info)
            except UserError:
                raise
            except Exception:  # noqa: BLE001 - nie ohne Prüfung freigeben (fail-closed)
                _logger.exception("[wb_voip] Lizenzprüfung für %s fehlgeschlagen", produkt_code)
                raise UserError(env._("The license could not be checked.")) from None
            if not gueltig:
                return ohne_lizenz(self, *args, **kwargs)
            if meldung:
                raise UserError(meldung)
            return methode(self, *args, **kwargs)
        return huelle
    return decorator


def grenze_ueberschritten(env):
    """Return the package messages of all installed WB VoIP products whose limit is exceeded.

    Used for the hint after creating or reactivating users; never raises (logs instead).
    """
    meldungen = []
    for code, modul in MODULE.items():
        try:
            # sudo: nur der Installationsstand wird gelesen
            if not env['ir.module.module'].sudo().search_count([
                    ('name', '=', modul), ('state', '=', 'installed')]):
                continue
            meldung = paket_meldung(env, code)
        except Exception:  # noqa: BLE001 - ein Hinweis darf das Anlegen von Benutzern nie stören
            _logger.warning("[wb_voip] Benutzergrenze für %s nicht prüfbar", code, exc_info=True)
            continue
        # Nicht-Administratoren sehen je Paket denselben Text: nur einmal melden
        if meldung and meldung not in meldungen:
            meldungen.append(meldung)
    return meldungen
