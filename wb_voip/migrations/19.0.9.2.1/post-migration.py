from odoo.tools import SQL


def migrate(cr, version):
    """Switch the favourite transfer from "direct" to "with consultation" (new default since 19.0.9.2.1).

    Every user who still has "direct" gets the new default: before 19.0.9.2.1 "direct" was the default, so a
    deliberate choice cannot be told apart from an untouched setting. "Transfer on answer" stays as chosen.
    """
    cr.execute(SQL(
        "UPDATE res_users SET wb_voip_favorit_uebergabe = %s WHERE wb_voip_favorit_uebergabe = %s",
        'rueckfrage', 'blind'))
