from . import models


def _wb_voip_crm_post_init(env):
    """Add the block "Vorgänge" to the existing standard caller window (made by ``wb_voip``)."""
    env['wb.voip.layout']._wb_voip_crm_vorgaenge_ergaenzen()
