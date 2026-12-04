from odoo import api, fields, models
from odoo.exceptions import UserError

from odoo.addons.wb_license_client.models.wb_license_client import license_required
from odoo.addons.wb_voip.models import PRODUKT_CODE as VOIP_CODE
from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

from . import PRODUKT_CODE
from .holen import _jetzt
from .res_company import VARIANTEN

GRUPPE_AGENT = 'wb_voip_kampagne.group_agent'
STANDARD_VARIANTE = 'voll'


class ResUsers(models.Model):
    _inherit = 'res.users'

    # Eigene Wahl des Benutzers, leer = Firmenstandard. Feldgruppe system wie die Einstellungen in
    # wb_voip: lesen und schreiben nur der Benutzer selbst (SELF_*) und Administratoren
    wb_voip_kampagne_arbeitsplatz = fields.Selection(
        VARIANTEN, string='Call list workplace', copy=False, groups='base.group_system',
        help='Where you work on call lists. Empty: the default of the company.')

    @property
    def SELF_READABLE_FIELDS(self):
        return super().SELF_READABLE_FIELDS + ['wb_voip_kampagne_arbeitsplatz']

    @property
    def SELF_WRITEABLE_FIELDS(self):
        return super().SELF_WRITEABLE_FIELDS + ['wb_voip_kampagne_arbeitsplatz']

    def _wb_voip_kampagne_variante(self):
        """Return the workplace variant of the user: own choice, else the company default.

        :return: ``"voll"``, ``"reiter"`` or ``"leiste"``
        """
        self.ensure_one()
        # sudo: Feldgruppe system; gelesen werden nur die Wahl dieses Benutzers und der Firmenstandard
        benutzer = self.sudo()
        firma = self.env.company if self == self.env.user else benutzer.company_id
        return (benutzer.wb_voip_kampagne_arbeitsplatz or firma.sudo().wb_voip_kampagne_arbeitsplatz
                or STANDARD_VARIANTE)

    @api.model
    @nur_voip_benutzer
    @license_required(VOIP_CODE)
    @license_required(PRODUKT_CODE)
    def wb_voip_kampagne_einstieg(self):
        """Return where the menu "Call lists" leads the caller.

        For the bar on the opportunity (``leiste``) the lead to open: the lead of the caller's own
        edit lock (checked again by fetching, ruling K11), else the next lead fetched from his
        lists in name order; ``False`` if none. A list that cannot be fetched from (e.g. outside its
        calling hours) is skipped.

        :return: ``{"variante": str, "lead_id": int | False}``
        """
        variante = self.env.user._wb_voip_kampagne_variante()
        lead_id = False
        if variante == 'leiste' and self.env.user.has_group(GRUPPE_AGENT):
            lead_id = self._wb_voip_kampagne_naechster_vorgang()
        return {'variante': variante, 'lead_id': lead_id}

    @api.model
    def _wb_voip_kampagne_naechster_vorgang(self):
        """Fetch for the caller (own lock first) and return the lead id, or ``False``."""
        Eintrag = self.env['wb.voip.kampagne.eintrag']
        listen = [liste['id'] for liste in Eintrag.wb_voip_kampagne_listen()]
        # sudo: nur die eigene Sperre des Aufrufers in seinen Listen (oben ermittelt); hinaus geht nur
        # die Liste, aus der dann mit seinen Rechten geholt wird
        eigen = Eintrag.sudo().search([
            ('liste_id', 'in', listen), ('zustand', '=', 'in_arbeit'),
            ('sperre_user_id', '=', self.env.uid), ('sperre_bis', '>', _jetzt())], order='id', limit=1)
        if eigen:
            listen.remove(eigen.liste_id.id)
            listen.insert(0, eigen.liste_id.id)
        for liste_id in listen:
            try:
                # Savepoint: ein Fehler beim Holen aus einer Liste nimmt nur deren Änderungen zurück
                with self.env.cr.savepoint():
                    karte = Eintrag.wb_voip_kampagne_holen(liste_id)
            except UserError:
                # z. B. außerhalb der Anrufzeiten oder ohne Einwilligungsart: nächste Liste versuchen
                continue
            if karte and not karte.get('leer'):
                return karte['lead_id']
        return False
