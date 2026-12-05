import logging

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.wb_voip.tools.lizenz import lizenz_meldung

from . import PRODUKT_CODE

_logger = logging.getLogger(__name__)

# Client-Aktion (static/src/skript_lauf/skript_lauf_fenster.js), die den Lauf zeigt
LAUF_FENSTER = 'wb_voip_skript.lauf_fenster'


class WbVoipAktion(models.Model):
    _inherit = 'wb.voip.aktion'

    # Ohne dieses Modul gibt es keine Skripte: solche Buttons werden mit gelöscht
    art = fields.Selection(
        selection_add=[('skript', 'Call script')], ondelete={'skript': 'cascade'})
    skript_id = fields.Many2one(
        'wb.voip.skript', string='Call script', ondelete='set null',
        groups='wb_voip.group_wb_voip_manager',
        help="Script shown during the call; its published version is started.")

    @api.constrains('art', 'skript_id', 'active')
    def _check_skript(self):
        for aktion in self:
            if aktion.art == 'skript' and aktion.active and not aktion.skript_id:
                raise ValidationError(self.env._("Please choose a call script."))

    def _wb_voip_skript_fassung(self):
        """Return the published version of the button's script, checked as the current user.

        Raises ``UserError`` without a usable version and ``AccessError`` if the user may not
        read the script or the version.
        """
        self.ensure_one()
        # sudo: skript_id ist nur für Verwalter lesbar; Zugriff prüfen wir danach als Benutzer
        skript = self.sudo().skript_id.with_user(self.env.user)
        if not skript:
            raise UserError(self.env._("No call script is chosen for this button."))
        skript.check_access('read')
        if not skript.active:
            raise UserError(self.env._("The call script is archived."))
        fassung = skript.aktuelle_id
        if not fassung:
            raise UserError(self.env._("The call script has no published version."))
        fassung.check_access('read')
        return fassung

    def _wb_voip_skript_lizenz_gueltig(self):
        """Return whether the script license is valid and large enough, never raising."""
        try:
            return not lizenz_meldung(self.env, PRODUKT_CODE)
        except Exception:  # noqa: BLE001 - die Button-Auswahl darf nie werfen
            _logger.exception("[wb_voip_skript] Lizenzprüfung für den Skript-Button fehlgeschlagen")
            return False

    def _wb_voip_passend(self, anruf):
        if not super()._wb_voip_passend(anruf):
            return False
        if self.art != 'skript':
            return True
        # Button nur zeigen, wenn der Benutzer das Skript auch starten kann
        if not self._wb_voip_skript_lizenz_gueltig():
            return False
        try:
            self._wb_voip_skript_fassung()
        except (AccessError, UserError):
            return False
        return True

    def _wb_voip_aktion_skript(self, anruf, partner):
        """Open the run window of the button's script for the caller's call.

        ``anruf`` and ``partner`` come checked from ``wb.voip.anruf.wb_voip_aktion_ausfuehren``.
        The run itself starts in the browser via ``wb_voip_skript_starten``, which checks all
        ids again.
        """
        fassung = self._wb_voip_skript_fassung()
        # Nur Ziele übergeben, die der Start annimmt (Schreibrecht, Kontakt passt zum Vorgang,
        # siehe wb.voip.skript.lauf._ziel_pruefen); sonst startet der Lauf ohne sie
        Lauf = self.env['wb.voip.skript.lauf']
        lead = anruf.wb_voip_lead_lesbar_id
        if lead and not lead.has_access('write'):
            lead = lead.browse()
        if partner and (not partner.has_access('write') if not lead
                        else not Lauf._kontakt_passt(lead, partner)):
            partner = partner.browse()
        return {
            'type': 'ir.actions.client',
            'tag': LAUF_FENSTER,
            'name': fassung.skript_id.name,
            'target': 'new',
            'params': {
                'fassung_id': fassung.id,
                'anruf_id': anruf.id,
                'lead_id': lead.id or False,
                'partner_id': partner.id or False,
            },
        }
