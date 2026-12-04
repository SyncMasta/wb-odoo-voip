from odoo import api, fields, models
from odoo.exceptions import ValidationError

from ..tools import zeichen

# Kontextschlüssel: Einwände mit Fassungsnummer anzeigen (Auswertung, damit gleichnamige Einwände
# mehrerer Fassungen unterscheidbar sind)
KONTEXT_MIT_FASSUNG = 'wb_voip_skript_einwand_mit_fassung'


class WbVoipSkriptEinwand(models.Model):
    """An objection with a suggested answer, optionally jumping to a step of the script."""

    _name = 'wb.voip.skript.einwand'
    _description = 'Call script objection'
    _inherit = ['wb.voip.skript.entwurf.mixin']
    _order = 'fassung_id, sequence, id'

    fassung_id = fields.Many2one(
        'wb.voip.skript.fassung', string='Version', required=True, ondelete='cascade', index=True)
    name = fields.Char(string='Objection', required=True)
    antwort = fields.Html(string='Answer')
    sprung_id = fields.Many2one(
        'wb.voip.skript.schritt', string='Jump to step', ondelete='set null',
        domain="[('fassung_id', '=', fassung_id)]")
    sequence = fields.Integer(string='Sequence', default=10)

    @api.depends('name', 'fassung_id.nummer')
    @api.depends_context(KONTEXT_MIT_FASSUNG)
    def _compute_display_name(self):
        if not self.env.context.get(KONTEXT_MIT_FASSUNG):
            return super()._compute_display_name()
        for einwand in self:
            einwand.display_name = self.env._(
                "%(name)s (version %(nummer)s)",
                name=einwand.name or '', nummer=einwand.fassung_id.nummer)

    @api.constrains('name', 'antwort')
    def _check_texte(self):
        self._texte_pruefen({
            'name': (zeichen.MAX_NAME, False),
            'antwort': (zeichen.MAX_HTML, True),
        })

    @api.constrains('fassung_id', 'sprung_id')
    def _check_sprung(self):
        for einwand in self:
            if einwand.sprung_id and einwand.sprung_id.fassung_id != einwand.fassung_id:
                raise ValidationError(self.env._(
                    "The jump target must belong to the same version."))
