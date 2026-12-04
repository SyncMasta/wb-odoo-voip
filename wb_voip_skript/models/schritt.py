from odoo import api, fields, models
from odoo.exceptions import ValidationError

from ..tools import zeichen
from .fassung import bedingung_struktur


class WbVoipSkriptSchritt(models.Model):
    """A step of a script version: text to read out, questions and ways to the next step."""

    _name = 'wb.voip.skript.schritt'
    _description = 'Call script step'
    _inherit = ['wb.voip.skript.entwurf.mixin']
    _order = 'fassung_id, sequence, id'

    fassung_id = fields.Many2one(
        'wb.voip.skript.fassung', string='Version', required=True, ondelete='cascade', index=True)
    name = fields.Char(string='Name', required=True)
    sequence = fields.Integer(string='Sequence', default=10)
    text = fields.Html(string='Text', help="Text to read out; placeholders like {name} or {agent}.")
    ist_ende = fields.Boolean(string='End step')
    abschluss_vorschlag = fields.Char(
        string='Suggested outcome', help="Outcome code suggested when the call ends here.")
    frage_ids = fields.One2many('wb.voip.skript.frage', 'schritt_id', string='Questions')
    uebergang_ids = fields.One2many(
        'wb.voip.skript.uebergang', 'schritt_id', string='Transitions')
    standard_nachfolger_id = fields.Many2one(
        'wb.voip.skript.schritt', string='Default next step', ondelete='set null',
        domain="[('fassung_id', '=', fassung_id), ('id', '!=', id)]")
    sichtbar_wenn = fields.Json(string='Text visible if')
    # Lage des Kastens im Editor (Pixel); für den Ablauf ohne Bedeutung
    pos_x = fields.Integer(string='Position X')
    pos_y = fields.Integer(string='Position Y')

    @api.constrains('fassung_id', 'standard_nachfolger_id')
    def _check_nachfolger(self):
        for schritt in self:
            nachfolger = schritt.standard_nachfolger_id
            if nachfolger and nachfolger.fassung_id != schritt.fassung_id:
                raise ValidationError(self.env._(
                    "The next step must belong to the same version."))

    @api.constrains('sichtbar_wenn')
    def _check_sichtbar_wenn(self):
        for schritt in self:
            bedingung_struktur(schritt, schritt.sichtbar_wenn)

    @api.constrains('name', 'text', 'abschluss_vorschlag')
    def _check_texte(self):
        self._texte_pruefen({
            'name': (zeichen.MAX_NAME, False),
            'text': (zeichen.MAX_HTML, True),
            'abschluss_vorschlag': (zeichen.MAX_KURZ, False),
        })


class WbVoipSkriptUebergang(models.Model):
    """A transition from a step: taken if its condition holds or its button is pressed."""

    _name = 'wb.voip.skript.uebergang'
    _description = 'Call script transition'
    _inherit = ['wb.voip.skript.entwurf.mixin']
    _order = 'schritt_id, sequence, id'

    schritt_id = fields.Many2one(
        'wb.voip.skript.schritt', string='Step', required=True, ondelete='cascade', index=True)
    fassung_id = fields.Many2one(
        related='schritt_id.fassung_id', string='Version', store=True, index=True)
    sequence = fields.Integer(string='Sequence', default=10)
    bedingung = fields.Json(string='Condition')
    knopf_text = fields.Char(string='Button text')
    pflicht_ignorieren = fields.Boolean(
        string='Skip required questions',
        help="The button may be used even if required questions of the step are unanswered "
             "(e.g. \"Not interested\").")
    ziel_id = fields.Many2one(
        'wb.voip.skript.schritt', string='Next step', required=True, ondelete='cascade',
        domain="[('fassung_id', '=', fassung_id)]")

    @api.constrains('schritt_id', 'ziel_id')
    def _check_ziel(self):
        for uebergang in self:
            if uebergang.ziel_id.fassung_id != uebergang.schritt_id.fassung_id:
                raise ValidationError(self.env._(
                    "The next step must belong to the same version."))

    @api.constrains('bedingung')
    def _check_bedingung(self):
        for uebergang in self:
            bedingung_struktur(uebergang, uebergang.bedingung)

    @api.constrains('knopf_text')
    def _check_texte(self):
        self._texte_pruefen({'knopf_text': (zeichen.MAX_KURZ, False)})

    @api.constrains('pflicht_ignorieren', 'knopf_text')
    def _check_pflicht_ignorieren(self):
        for uebergang in self:
            if uebergang.pflicht_ignorieren and not uebergang.knopf_text:
                raise ValidationError(self.env._(
                    "Only a button can skip required questions."))
