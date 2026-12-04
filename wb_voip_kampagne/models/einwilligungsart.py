from odoo import api, fields, models
from odoo.exceptions import UserError

from .crm_lead import EINWILLIGUNG_ARTEN


class WbVoipKampagneEinwilligungsart(models.Model):
    """Consent type a call list accepts for dialing; four fixed records, one per ``code``."""

    _name = 'wb.voip.kampagne.einwilligungsart'
    _description = 'Consent type'
    _order = 'sequence, id'

    name = fields.Char(string='Name', required=True, translate=True)
    # Schlüssel wie crm.lead.wb_voip_einwilligung; daran prüft der Abruf die Einwilligung
    code = fields.Selection(EINWILLIGUNG_ARTEN, string='Code', required=True, readonly=True)
    sequence = fields.Integer(string='Sequence', default=10)

    _code_eindeutig = models.UniqueIndex('(code)', "Each consent type exists only once.")

    def write(self, vals):
        # Der Code verbindet die Art mit dem Feld am Vorgang; umgeschrieben würde eine Liste still
        # andere Vorgänge wählen
        if 'code' in vals and any(art.code != vals['code'] for art in self):
            raise UserError(self.env._("The code of a consent type cannot be changed."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _nie_loeschen(self):
        raise UserError(self.env._("The consent types are fixed and cannot be deleted."))
