from odoo import api, fields, models
from odoo.tools import SQL

from odoo.addons.wb_license_client.models.wb_license_client import license_required
from odoo.addons.wb_voip.models import PRODUKT_CODE as VOIP_CODE
from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

from . import PRODUKT_CODE


class WbVoipSkript(models.Model):
    """A call script; its content lives in versions (draft, published, old)."""

    _name = 'wb.voip.skript'
    _description = 'Call script'
    _order = 'name, id'

    name = fields.Char(string='Name', required=True)
    company_id = fields.Many2one(
        'res.company', string='Company', required=True, index=True,
        default=lambda self: self.env.company)
    active = fields.Boolean(string='Active', default=True)
    fassung_ids = fields.One2many(
        'wb.voip.skript.fassung', 'skript_id', string='Versions', copy=False)
    entwurf_id = fields.Many2one(
        'wb.voip.skript.fassung', string='Draft', compute='_compute_fassungen', store=True)
    aktuelle_id = fields.Many2one(
        'wb.voip.skript.fassung', string='Published version', compute='_compute_fassungen',
        store=True)

    @api.depends('fassung_ids.zustand')
    def _compute_fassungen(self):
        for skript in self:
            fassungen = skript.fassung_ids.sorted('nummer', reverse=True)
            skript.entwurf_id = fassungen.filtered(lambda f: f.zustand == 'entwurf')[:1]
            skript.aktuelle_id = fassungen.filtered(lambda f: f.zustand == 'veroeffentlicht')[:1]

    @api.model_create_multi
    def create(self, vals_list):
        skripte = super().create(vals_list)
        # Jedes neue Skript beginnt mit einem leeren Entwurf (Fassung 1)
        self.env['wb.voip.skript.fassung'].create([{'skript_id': s.id} for s in skripte])
        return skripte

    def _sperren(self):
        """Lock the script rows so that drafts and publishing do not race."""
        self.env.cr.execute(SQL(
            'SELECT id FROM %s WHERE id IN %s FOR UPDATE',
            SQL.identifier(self._table), tuple(self.ids)))

    def _entwurf_anlegen(self):
        """Return the draft of the script, creating it as a deep copy of the published version."""
        self.ensure_one()
        self.check_access('write')
        self._sperren()
        self.invalidate_recordset(['entwurf_id', 'aktuelle_id'])
        if self.entwurf_id:
            return self.entwurf_id
        entwurf = self.env['wb.voip.skript.fassung'].create({'skript_id': self.id})
        if self.aktuelle_id:
            self.aktuelle_id._kopieren_nach(entwurf)
        return entwurf

    @nur_voip_benutzer
    @license_required(VOIP_CODE)
    @license_required(PRODUKT_CODE)
    def action_entwurf_anlegen(self):
        """Open the draft of this script (created from the published version if missing)."""
        entwurf = self._entwurf_anlegen()
        return {
            'type': 'ir.actions.act_window',
            'res_model': entwurf._name,
            'res_id': entwurf.id,
            'view_mode': 'form',
            'target': 'current',
        }
