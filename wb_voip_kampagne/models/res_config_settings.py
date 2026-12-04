from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    # Firmenstandard nur für Kampagnen-Verwalter und Administratoren (Schreiben an der Firma braucht
    # ohnehin das Recht auf res.company)
    wb_voip_kampagne_arbeitsplatz = fields.Selection(
        related='company_id.wb_voip_kampagne_arbeitsplatz', readonly=False, required=True,
        groups='wb_voip_kampagne.group_manager,base.group_system')
