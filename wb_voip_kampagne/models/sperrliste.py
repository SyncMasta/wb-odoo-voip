from odoo import api, fields, models


class WbVoipKampagneSperrliste(models.Model):
    """Do-not-call list: numbers that must never be dialed by a campaign (per company)."""

    _name = 'wb.voip.kampagne.sperrliste'
    _description = 'Do-not-call list'
    _order = 'datum desc, id desc'
    _rec_name = 'nummer_e164'

    company_id = fields.Many2one(
        'res.company', string='Company', required=True, index=True, default=lambda self: self.env.company)
    nummer_e164 = fields.Char(string='Phone number (E.164)', required=True)
    grund = fields.Char(string='Reason')
    datum = fields.Datetime(string='Date', default=fields.Datetime.now, readonly=True)
    user_id = fields.Many2one(
        'res.users', string='Added by', default=lambda self: self.env.user, readonly=True,
        ondelete='set null')

    _nummer_je_firma = models.UniqueIndex(
        '(company_id, nummer_e164)', "This number is already on the do-not-call list.")

    @api.model
    def _ist_gesperrt(self, nummer_e164):
        """Return whether the number is on the do-not-call list of the current company."""
        if not nummer_e164:
            return False
        return bool(self.search_count(
            [('company_id', '=', self.env.company.id), ('nummer_e164', '=', nummer_e164)], limit=1))
