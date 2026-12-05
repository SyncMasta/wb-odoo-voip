"""Licence rule shared by all WB VoIP modules.

A WB VoIP licence (``VOIP``, ``VSKR``, ``VKMP``, ``VTRS``) covers the whole database: every
active internal Odoo user needs a seat. With more active internal users than the package allows
the module behaves as without a valid licence for anything new; work already begun (a running
call, a held lead, a running script) may still be finished.
"""
import functools
import logging
from datetime import timedelta

from odoo import SUPERUSER_ID, fields
from odoo.exceptions import UserError

from odoo.addons.wb_license_client.models.wb_license_client import license_required

_logger = logging.getLogger(__name__)

# Paketname je Produktcode für die Meldung. Bewusst Produktnamen und nicht übersetzt: sie stehen so
# auf Lizenz und Rechnung.
PAKETE = {
    'VOIP': 'WB VoIP',
    'VSKR': 'WB VoIP Call Scripts',
    'VKMP': 'WB VoIP Campaigns',
    'VTRS': 'WB VoIP Transcripts',
}
# Technischer Modulname je Produktcode (Hinweis beim Anlegen von Benutzern nur für installierte)
MODULE = {
    'VOIP': 'wb_voip',
    'VSKR': 'wb_voip_skript',
    'VKMP': 'wb_voip_kampagne',
    'VTRS': 'wb_voip_transkript',
}

# Nachbearbeitung: so lange nach dem Ende (bzw. Beginn, solange er läuft) gilt ein Anruf als
# begonnene Arbeit (Vorgang setzen, Anrufer zuordnen), auch wenn das Paket inzwischen zu klein ist
NACHBEARBEITUNG = timedelta(hours=24)


def benutzer_zaehlen(env):
    """Return the number of active internal users (no portal/public users, no archived users).

    The superuser ``__system__`` never counts, even if someone reactivated it. Counted fresh on
    every call (one indexed ``search_count``): a cache would survive a savepoint rollback.
    ``search_count`` flushes pending changes of ``active`` and ``share`` (also from group changes).
    """
    # sudo: Datensatzregeln (z. B. Firmen) dürfen die Zählung nicht verkleinern; nach außen geht
    # nur die Zahl. active_test ausdrücklich, weil ein Client den Kontext mitschicken kann.
    return env['res.users'].sudo().with_context(active_test=True).search_count([
        ('share', '=', False), ('id', '!=', SUPERUSER_ID)])


def _ist_admin(env):
    # nicht env.su: auch eine Methode, die intern sudo nutzt, zeigt Zahlen nur echten Administratoren
    benutzer = env.user
    return benutzer._is_superuser() or benutzer.has_group('base.group_system')


def anruf_nachbearbeitbar(anrufe):
    """Return ``True`` if every call in ``anrufe`` runs or ended at most ``NACHBEARBEITUNG`` ago.

    Used as ``begonnenes`` check for working on a call afterwards. Ownership is checked by the
    caller; only the timestamps are read here.
    """
    grenze = fields.Datetime.now() - NACHBEARBEITUNG
    # sudo: nur Beginn/Ende für die Entscheidung lesen; ob der Anruf dem Benutzer gehört, prüft die Methode
    return all((anruf.ende or anruf.beginn or grenze) >= grenze for anruf in anrufe.sudo())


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
    licence still does. ``begonnenes`` may also be a function ``(records, *args, **kwargs) -> bool``
    deciding per call (e.g. only recent calls), asked only if the package is too small. Raises ``UserError`` with the licence message, the package message or, if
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
                meldung = False if (begonnenes is True or not gueltig) else paket_meldung(
                    env, produkt_code, info)
            except UserError:
                raise
            except Exception:  # noqa: BLE001 - nie ohne Prüfung freigeben (fail-closed)
                _logger.exception("[wb_voip] Lizenzprüfung für %s fehlgeschlagen", produkt_code)
                raise UserError(env._("The license could not be checked.")) from None
            if not gueltig:
                return ohne_lizenz(self, *args, **kwargs)
            if meldung and not (callable(begonnenes) and begonnenes(self, *args, **kwargs)):
                raise UserError(meldung)
            return methode(self, *args, **kwargs)
        return huelle
    return decorator


def grenze_ueberschritten(env):
    """Return the package messages of all installed WB VoIP products whose limit is exceeded.

    Used for the hint after creating or reactivating users. Reads only the stored licence status
    (``wb.license.info``, refreshed by the daily check), never contacts the licence server and
    writes nothing. Each product is checked in a savepoint; never raises (logs instead).
    """
    meldungen = []
    for code, modul in MODULE.items():
        try:
            with env.cr.savepoint():
                # sudo: nur Installationsstand und gespeicherter Lizenzstand werden gelesen
                if not env['ir.module.module'].sudo().search_count([
                        ('name', '=', modul), ('state', '=', 'installed')]):
                    continue
                info = env['wb.license.info'].sudo().search([
                    ('product_code', '=', code), ('company_id', '=', env.company.id)], limit=1)
                meldung = paket_meldung(env, code, info) if info else False
        except Exception:  # noqa: BLE001 - ein Hinweis darf das Anlegen von Benutzern nie stören
            _logger.warning("[wb_voip] Benutzergrenze für %s nicht prüfbar", code, exc_info=True)
            continue
        # Nicht-Administratoren sehen je Paket denselben Text: nur einmal melden
        if meldung and meldung not in meldungen:
            meldungen.append(meldung)
    return meldungen
