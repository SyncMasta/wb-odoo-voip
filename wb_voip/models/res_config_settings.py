import logging

from odoo import api, fields, models

from ..tools import lizenz
from . import PRODUKT_CODE

_logger = logging.getLogger(__name__)


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    wb_voip_aufbewahrung_monate = fields.Integer(
        string='Retain call data (months)',
        config_parameter='wb_voip.aufbewahrung_monate', default=12,
        groups='wb_voip.group_wb_voip_manager',
        help="A daily job deletes ended calls that are older. 0 = never delete. Call logs are kept.")
    wb_voip_team_aktiv = fields.Boolean(
        related='company_id.wb_voip_team_aktiv', readonly=False,
        groups='wb_voip.group_wb_voip_manager')
    wb_voip_team_dauer = fields.Boolean(
        related='company_id.wb_voip_team_dauer', readonly=False,
        groups='wb_voip.group_wb_voip_manager')
    wb_voip_benutzer_info = fields.Char(
        string='Licensed users', compute='_compute_wb_voip_benutzer_info', readonly=True,
        groups='wb_voip.group_wb_voip_manager')

    @api.depends_context('uid')
    def _compute_wb_voip_benutzer_info(self):
        anzahl = lizenz.benutzer_zaehlen(self.env)
        try:
            grenze = self.env['wb.license.client']._wb_license_max_users(PRODUKT_CODE)
        except Exception:  # noqa: BLE001 - die Einstellungen müssen sich immer öffnen lassen
            _logger.warning("[wb_voip] Benutzergrenze der Lizenz nicht ermittelbar", exc_info=True)
            grenze = None
        if grenze is None:
            text = self.env._("Active users: %s (no valid licence)") % anzahl
        elif grenze == 0:
            text = self.env._("Active users: %s (unlimited)") % anzahl
        elif anzahl > grenze:
            text = self.env._(
                "Active users: %(anzahl)s of %(grenze)s – package too small, WB VoIP is blocked",
                anzahl=anzahl, grenze=grenze)
        else:
            text = self.env._("Active users: %(anzahl)s of %(grenze)s", anzahl=anzahl, grenze=grenze)
        for einstellung in self:
            einstellung.wb_voip_benutzer_info = text
