from odoo import fields, models
from odoo.fields import Domain


def _quelle_entfernt(gruppen):
    # Beim Deinstallieren: Gruppe ohne Quelle archivieren statt plötzlich alle Kollegen zu zeigen
    gruppen.write({'quelle': False, 'active': False})


class WbVoipFavoritGruppe(models.Model):
    _inherit = 'wb.voip.favorit.gruppe'

    quelle = fields.Selection(
        selection_add=[('abteilung', 'Department'), ('kontakt_tags',)],
        ondelete={'abteilung': _quelle_entfernt})
    department_ids = fields.Many2many(
        'hr.department', 'wb_voip_favorit_gruppe_hr_department_rel', 'gruppe_id', 'department_id',
        string='Departments')

    def _wb_voip_dynamisch_datensaetze(self):
        """Department source: VoIP colleagues linked to the employees of the departments.

        Employees are searched as ``hr.employee.public`` and users with the rights of the
        reading user; only callable colleagues count toward ``hoechstens``.
        """
        if self.quelle != 'abteilung':
            return super()._wb_voip_dynamisch_datensaetze()
        self.ensure_one()
        konfig = self.sudo()
        Benutzer = self.env['res.users']
        Mitarbeitende = self.env['hr.employee.public']
        if not konfig.department_ids or not Mitarbeitende.has_access('read'):
            return Benutzer
        mitarbeitende = Mitarbeitende.search([
            ('department_id', 'in', konfig.department_ids.ids), ('user_id', '!=', False)])
        return Benutzer.search(
            Domain('id', 'in', mitarbeitende.user_id.ids)
            & self.env['wb.voip.favorit']._wb_voip_kollegen_domain(),
            order='name, id', limit=konfig.hoechstens)
