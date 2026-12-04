from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    wb_voip_kampagne_agent_auswertung = fields.Boolean(
        string='Agent statistics in campaigns',
        help='If set, managers may see call results per agent. Off by default: a per-person '
             'performance view needs a works council agreement where one exists.',
        default=False)
