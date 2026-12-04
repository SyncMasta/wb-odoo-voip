import re

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from ..tools import bedingung, zeichen, zuordnung
from .fassung import bedingung_struktur

KEY_MUSTER = re.compile(r'[a-z][a-z0-9_]{0,39}')
TYPEN_MIT_OPTIONEN = ('auswahl', 'mehrfach')
MAX_OPTIONEN = 50


class WbVoipSkriptFrage(models.Model):
    """A question asked in a step; its answer is stored under ``key``."""

    _name = 'wb.voip.skript.frage'
    _description = 'Call script question'
    _inherit = ['wb.voip.skript.entwurf.mixin']
    _order = 'schritt_id, sequence, id'
    _rec_name = 'text'

    schritt_id = fields.Many2one(
        'wb.voip.skript.schritt', string='Step', required=True, ondelete='cascade', index=True)
    fassung_id = fields.Many2one(
        related='schritt_id.fassung_id', string='Version', store=True, index=True)
    sequence = fields.Integer(string='Sequence', default=10)
    key = fields.Char(
        string='Key', required=True,
        help="Technical name of the answer, unique per version (a-z, 0-9, _).")
    text = fields.Char(string='Question', required=True)
    typ = fields.Selection(
        [('text', 'Text'), ('zahl', 'Number'), ('datum', 'Date'), ('janein', 'Yes/No'),
         ('auswahl', 'Choice'), ('mehrfach', 'Multiple choice')],
        string='Type', required=True, default='text')
    optionen = fields.Json(string='Options')
    pflicht = fields.Boolean(string='Required')
    sichtbar_wenn = fields.Json(string='Visible if')
    besondere_kategorie = fields.Boolean(
        string='Special category (Art. 9 GDPR)',
        help="Health, religion, political opinion and other special categories of personal data. "
             "Such answers are never written to fields, chatter or reports.")
    ziel_modell = fields.Selection(
        [('crm.lead', 'Opportunity'), ('res.partner', 'Contact')], string='Write to')
    ziel_feld = fields.Char(string='Field')

    @api.constrains('key', 'schritt_id')
    def _check_key(self):
        for frage in self:
            if not KEY_MUSTER.fullmatch(frage.key or ''):
                raise ValidationError(self.env._(
                    'Invalid question key "%(key)s": use 1 to 40 characters a-z, 0-9 and _, '
                    'starting with a letter.', key=frage.key))
            # Eindeutigkeit nur hier (kein SQL-Index: das gespeicherte related-Feld fassung_id wird erst
            # nach dem INSERT geschrieben, der Index meldete sonst einen Datenbankfehler statt Meldung).
            # sudo: nur Zählung gleicher Keys in derselben Fassung, unabhängig von Regeln
            if self.sudo().search_count([('fassung_id', '=', frage.fassung_id.id),
                                         ('key', '=', frage.key), ('id', '!=', frage.id)]):
                raise ValidationError(self.env._(
                    'The question key "%(key)s" is already used in this version.', key=frage.key))

    @api.constrains('typ', 'optionen')
    def _check_optionen(self):
        for frage in self:
            optionen = frage.optionen
            if frage.typ not in TYPEN_MIT_OPTIONEN:
                if optionen not in (None, False, []):
                    raise ValidationError(self.env._("Only choice questions have options."))
                continue
            if (not isinstance(optionen, list) or not 1 <= len(optionen) <= MAX_OPTIONEN
                    or not all(isinstance(o, str) and o.strip() and len(o) <= bedingung.MAX_TEXT
                               for o in optionen)
                    or len(set(optionen)) != len(optionen)):
                raise ValidationError(self.env._(
                    "A choice question needs 1 to %(max)s different options, each a text of at "
                    "most %(laenge)s characters.", max=MAX_OPTIONEN, laenge=bedingung.MAX_TEXT))
            if any(zeichen.STEUERZEICHEN.search(option) for option in optionen):
                raise ValidationError(self.env._("Texts must not contain control characters."))

    @api.constrains('text', 'ziel_feld')
    def _check_texte(self):
        self._texte_pruefen({
            'text': (zeichen.MAX_FRAGE_TEXT, False),
            'ziel_feld': (zeichen.MAX_FELDNAME, False),
        })

    @api.constrains('sichtbar_wenn')
    def _check_sichtbar_wenn(self):
        for frage in self:
            bedingung_struktur(frage, frage.sichtbar_wenn)

    @api.constrains('besondere_kategorie', 'ziel_modell', 'ziel_feld', 'typ')
    def _check_zuordnung(self):
        for frage in self:
            if not frage.ziel_feld:
                continue
            if frage.besondere_kategorie:
                raise ValidationError(self.env._(
                    "Answers of special categories (Art. 9 GDPR) must not be written to a field."))
            if not zuordnung.erlaubt(self.env, frage.ziel_modell, frage.ziel_feld, frage.typ):
                raise ValidationError(self.env._(
                    'The field "%(feld)s" cannot be used for this question.', feld=frage.ziel_feld))
