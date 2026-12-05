from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ResUsers(models.Model):
    _inherit = 'res.users'

    # Bewusst nicht in SELF_WRITEABLE_FIELDS: der Benutzer gibt sich die Aufnahme nicht selbst frei
    wb_voip_transkript_freigabe = fields.Boolean(
        string='Call recording allowed', copy=False,
        help='The user may record and transcribe calls. Requires a documented briefing.')
    wb_voip_transkript_einweisung_am = fields.Date(
        string='Briefed on', copy=False,
        help='Date of the briefing on consent and data protection for call recording.')

    @api.constrains('wb_voip_transkript_freigabe', 'wb_voip_transkript_einweisung_am')
    def _check_wb_voip_transkript_freigabe(self):
        for benutzer in self:
            if benutzer.wb_voip_transkript_freigabe and not benutzer.wb_voip_transkript_einweisung_am:
                raise ValidationError(self.env._(
                    "Call recording can only be allowed after a briefing (enter its date)."))
