from odoo import fields, models


def _quelle_entfernt(gruppen):
    # Beim Deinstallieren: Gruppe ohne Quelle archivieren statt andere Mitglieder zu zeigen
    gruppen.write({'quelle': False, 'active': False})


class WbVoipFavoritGruppe(models.Model):
    _inherit = 'wb.voip.favorit.gruppe'

    quelle = fields.Selection(
        selection_add=[('projekt', 'Project'), ('kontakt_tags',)],
        ondelete={'projekt': _quelle_entfernt})
    projekt_ids = fields.Many2many(
        'project.project', 'wb_voip_favorit_gruppe_project_rel', 'gruppe_id', 'project_id',
        string='Projects')

    def _wb_voip_dynamisch_datensaetze(self):
        """Project source: customers of the projects and of their tasks, without duplicates.

        Projects, tasks and contacts are searched with the rights of the reading user: projects
        or tasks he cannot read do not count, nor do contacts he cannot read.
        """
        if self.quelle != 'projekt':
            return super()._wb_voip_dynamisch_datensaetze()
        self.ensure_one()
        konfig = self.sudo()
        Partner = self.env['res.partner']
        Projekt = self.env['project.project']
        Aufgabe = self.env['project.task']
        if not konfig.projekt_ids or not Projekt.has_access('read'):
            return Partner
        projekte = Projekt.search([('id', 'in', konfig.projekt_ids.ids)])
        kunden = set(projekte.partner_id.ids)
        if projekte and Aufgabe.has_access('read'):
            # Eine gruppierte Abfrage statt alle Aufgaben zu lesen; Datensatzregeln gelten
            for (kunde,) in Aufgabe._read_group(
                    [('project_id', 'in', projekte.ids), ('partner_id', '!=', False)], ['partner_id']):
                kunden.add(kunde.id)
        if not kunden:
            return Partner
        return Partner.search([('id', 'in', list(kunden)), ('wb_voip_nummern_e164', '!=', False)],
                              order='name, id', limit=konfig.hoechstens)
