from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Show the open opportunities in the caller window of existing databases.

    Until 19.0.2.2.0 the block "Vorgänge" was only allowed, not delivered: the standard caller
    window showed no opportunities unless an administrator added the block. Adds it once after
    the buttons; layouts that already have it stay unchanged.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['wb.voip.layout']._wb_voip_crm_vorgaenge_ergaenzen()
