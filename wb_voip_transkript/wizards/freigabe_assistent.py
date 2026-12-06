from odoo import api, fields, models


class WbVoipTranskriptFreigabeAssistent(models.TransientModel):
    """Wizard for transcript managers: allow or withdraw call recording for users."""

    _name = 'wb.voip.transkript.freigabe.assistent'
    _description = 'WB VoIP Transcripts: Set user release'

    user_ids = fields.Many2many(
        'res.users', string='Users', required=True,
        domain=[('share', '=', False)])
    an = fields.Boolean(string='Call recording allowed', default=True)
    einweisung_am = fields.Date(string='Briefed on')

    @api.model
    def default_get(self, fields_list):
        werte = super().default_get(fields_list)
        # aus der Liste „User releases“: markierte Benutzer übernehmen
        if self.env.context.get('active_model') == 'res.users' and 'user_ids' in fields_list:
            ids = [i for i in self.env.context.get('active_ids') or [] if isinstance(i, int)]
            werte['user_ids'] = [(6, 0, ids)]
        return werte

    def action_anwenden(self):
        """Apply the release through the checked server method of ``res.users``."""
        self.ensure_one()
        self.user_ids.wb_voip_transkript_freigabe_setzen(self.an, self.einweisung_am)
        return {'type': 'ir.actions.act_window_close'}
