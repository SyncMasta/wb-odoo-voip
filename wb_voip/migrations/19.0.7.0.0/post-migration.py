from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Give the new default contact card its delivered blocks (the data file creates only the layout)."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['wb.voip.layout']._wb_voip_standard_bloecke_sicherstellen()
