from odoo import api, fields, models

from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

GRUPPE = 'wb_voip_transkript.group_wb_voip_transkript_user'


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    wb_voip_transkript_anzahl = fields.Integer(
        string='Calls (AI)', compute='_compute_wb_voip_transkript_anzahl', groups=GRUPPE)

    def _wb_voip_transkript_domain(self):
        """Domain of the applied transcript jobs of these leads."""
        return [('res_model', '=', 'crm.lead'), ('res_id', 'in', self.ids),
                ('zustand', '=', 'angewendet')]

    @api.depends_context('uid')
    def _compute_wb_voip_transkript_anzahl(self):
        """Count the applied jobs the current user may see (record rules apply, even in sudo)."""
        zaehler = {}
        if self.ids:
            Auftrag = self.env['wb.voip.transkript.auftrag'].with_user(self.env.user)
            zaehler = dict(Auftrag._read_group(
                self._wb_voip_transkript_domain(), ['res_id'], ['__count']))
        for lead in self:
            lead.wb_voip_transkript_anzahl = zaehler.get(lead._origin.id, 0)

    @nur_voip_benutzer
    def action_wb_voip_transkript_auftraege(self):
        """Open the applied transcript jobs of this lead (the record rules of the jobs apply)."""
        self.ensure_one()
        self.check_access('read')
        self.env['wb.voip.transkript.auftrag'].check_access('read')
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Calls (AI)"),
            'res_model': 'wb.voip.transkript.auftrag',
            'view_mode': 'list,form',
            'domain': self._wb_voip_transkript_domain(),
            'context': {'create': False},
        }
