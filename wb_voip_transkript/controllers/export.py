from werkzeug.exceptions import Forbidden

from odoo import http
from odoo.http import content_disposition, request

from ..models.res_partner import GRUPPE_MANAGER


class TranskriptExport(http.Controller):
    """Download of a contact's transcripts (Art. 15 GDPR), built in memory, never stored."""

    @http.route('/wb_voip_transkript/export/<int:partner_id>', type='http', auth='user', methods=['GET'])
    def export(self, partner_id):
        """Send the ZIP of contact ``partner_id``. Transcript managers only (checked again in
        ``_wb_voip_transkript_export_daten``); never cached by the browser."""
        # Rolle zuerst: anderen Benutzern nicht verraten, ob es den Kontakt gibt
        if not request.env.user.has_group(GRUPPE_MANAGER):
            raise Forbidden()
        partner = request.env['res.partner'].browse(partner_id).exists()
        if not partner:
            raise request.not_found()
        name, daten = partner._wb_voip_transkript_export_daten()
        return request.make_response(daten, headers=[
            ('Content-Type', 'application/zip'),
            ('Content-Disposition', content_disposition(name)),
            ('Cache-Control', 'no-store'),
            ('X-Content-Type-Options', 'nosniff'),
        ])
