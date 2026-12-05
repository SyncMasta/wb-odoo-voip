from odoo import models

from ..tools import lizenz


class ResGroups(models.Model):
    _inherit = 'res.groups'

    def write(self, vals):
        # Portal → intern auch über das Gruppenformular: Hinweis, wenn danach mehr Benutzer zählen
        if not {'user_ids', 'implied_ids'} & set(vals):
            return super().write(vals)
        vorher = lizenz.benutzer_zaehlen(self.env)
        ergebnis = super().write(vals)
        if lizenz.benutzer_zaehlen(self.env) > vorher:
            self.env['res.users']._wb_voip_grenze_hinweis()
        return ergebnis
