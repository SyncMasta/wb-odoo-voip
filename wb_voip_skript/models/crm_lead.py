from odoo import fields, models


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    # Gesprächsdaten aus Skripten; welche Antworten sichtbar sind, regelt die Antwort selbst
    wb_voip_skript_antwort_ids = fields.One2many(
        'wb.voip.skript.antwort', 'lead_id', string='Call data', readonly=True,
        groups='base.group_user')

    def _merge_dependences(self, opportunities):
        """Move script answers and runs of merged opportunities to the head opportunity.

        Without this, deleting the merged opportunities would delete them by cascade.
        """
        result = super()._merge_dependences(opportunities)
        # sudo: das Zusammenführen hat der Kern mit den Rechten des Benutzers freigegeben; Antworten
        # und Läufe sind für niemanden schreibbar und hängen nur am Vorgang, der gleich gelöscht wird
        self.env['wb.voip.skript.antwort'].sudo().search(
            [('lead_id', 'in', opportunities.ids)]).write({'lead_id': self.id})
        self.env['wb.voip.skript.lauf'].sudo().search(
            [('lead_id', 'in', opportunities.ids)]).write({'lead_id': self.id})
        return result
