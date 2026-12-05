from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    # Firmenstandard nur für Administratoren: Odoo 19 erlaubt res.config.settings nur base.group_system
    # (ir.model.access) und execute() verlangt is_admin; Kampagnen-Verwalter könnten nicht speichern
    wb_voip_kampagne_arbeitsplatz = fields.Selection(
        related='company_id.wb_voip_kampagne_arbeitsplatz', readonly=False, required=True,
        groups='base.group_system')
    # Firmenschalter der Auswertung je Agent (K47); wie der Arbeitsplatz nur für Administratoren
    wb_voip_kampagne_agent_auswertung = fields.Boolean(
        related='company_id.wb_voip_kampagne_agent_auswertung', readonly=False, groups='base.group_system')
