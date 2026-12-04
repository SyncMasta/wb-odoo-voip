from odoo import api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.wb_voip.tools.nummer import e164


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
    def _land_der_firma(self, firma):
        """Return the country code for numbers of ``firma`` (same order as the lead number)."""
        return (firma.sudo().country_id.code
                or self.env['res.partner']._wb_voip_standard_land())

    @api.model
    def _nummer_normalisieren(self, nummer, firma):
        """Return the E.164 form of ``nummer`` for ``firma``; raise if it is not a valid number."""
        normal = e164(nummer, self._land_der_firma(firma))
        if not normal:
            raise ValidationError(self.env._("Invalid phone number."))
        return normal

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            firma = self.env['res.company'].browse(vals.get('company_id') or self.env.company.id)
            vals['nummer_e164'] = self._nummer_normalisieren(vals.get('nummer_e164'), firma)
        return super().create(vals_list)

    def write(self, vals):
        if 'nummer_e164' in vals or 'company_id' in vals:
            for eintrag in self:
                firma = self.env['res.company'].browse(vals.get('company_id') or eintrag.company_id.id)
                nummer = vals.get('nummer_e164', eintrag.nummer_e164)
                super(WbVoipKampagneSperrliste, eintrag).write(
                    dict(vals, nummer_e164=self._nummer_normalisieren(nummer, firma)))
            return True
        return super().write(vals)

    @api.model
    def _ist_gesperrt(self, nummer_e164, company=None):
        """Return whether the number is on the do-not-call list of ``company`` (default: current)."""
        if not nummer_e164:
            return False
        firma = company or self.env.company
        # sudo: Die Firmenregel zeigt nur die Firmen des Benutzers; Holen und Protokoll-Hook prüfen
        # für die Firma der Liste, die Sperre muss dort unabhängig vom Firmenkontext gelten
        return bool(self.sudo().search_count(
            [('company_id', '=', firma.id), ('nummer_e164', '=', nummer_e164)], limit=1))
