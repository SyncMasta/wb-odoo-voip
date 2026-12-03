from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    # Gesprächsdaten aus Skripten; welche Antworten sichtbar sind, regelt die Antwort selbst
    wb_voip_skript_antwort_ids = fields.One2many(
        'wb.voip.skript.antwort', 'partner_id', string='Call data', readonly=True,
        groups='base.group_user')
