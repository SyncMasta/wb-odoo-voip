from odoo import fields, models


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    # Gesprächsdaten aus Skripten; welche Antworten sichtbar sind, regelt die Antwort selbst
    wb_voip_skript_antwort_ids = fields.One2many(
        'wb.voip.skript.antwort', 'lead_id', string='Call data', readonly=True,
        groups='base.group_user')
