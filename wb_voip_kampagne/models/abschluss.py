import re

from odoo import api, fields, models
from odoo.exceptions import ValidationError

FOLGEN = [
    ('topf', 'Back to pool'),
    ('wiedervorlage', 'Callback'),
    ('weiter', 'Next stage'),
    ('verloren', 'Mark as lost'),
    ('sperren', 'Do not call again'),
    ('entfernen', 'Remove from list'),
]
CODE_MUSTER = re.compile(r'[a-z0-9_]{1,32}')
# Höchste Sperrfrist (ein Jahr); längere Sperren gehören auf die Sperrliste
MAX_STUNDEN = 8760


def ergebnis_auswahl(env):
    """Return the result values of the core call log, so that both never drift apart."""
    return env['wb.voip.protokoll']._fields['ergebnis']._description_selection(env)


class WbVoipKampagneAbschluss(models.Model):
    """Closing code of a call list: base result of the call and what happens to the entry."""

    _name = 'wb.voip.kampagne.abschluss'
    _description = 'Closing code'
    _order = 'sequence, id'

    liste_id = fields.Many2one(
        'wb.voip.kampagne.liste', string='Call list', required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(related='liste_id.company_id', store=True, index=True)
    sequence = fields.Integer(string='Sequence', default=10)
    name = fields.Char(string='Name', required=True)
    code = fields.Char(string='Code', required=True)
    ergebnis = fields.Selection(
        selection=lambda self: ergebnis_auswahl(self.env), string='Result', required=True,
        default='erreicht')
    folge = fields.Selection(FOLGEN, string='Follow-up', required=True, default='topf')
    stage_id = fields.Many2one('crm.stage', string='Stage', ondelete='set null')
    lost_reason_id = fields.Many2one('crm.lost.reason', string='Lost reason', ondelete='set null')
    ist_abschluss = fields.Boolean(string='Counts as closing')
    braucht_pflichtfragen = fields.Boolean(string='Requires mandatory questions')

    _code_je_liste = models.UniqueIndex('(liste_id, code)', "This code already exists in the call list.")

    @api.constrains('code')
    def _check_code(self):
        for abschluss in self:
            if not CODE_MUSTER.fullmatch(abschluss.code or ''):
                raise ValidationError(self.env._(
                    "The code may only contain lower-case letters, digits and underscores (at most 32)."))


class WbVoipKampagneSperrfristErgebnis(models.Model):
    """Waiting time after a call result that overrides the list default (e.g. busy: 30 min)."""

    _name = 'wb.voip.kampagne.sperrfrist_ergebnis'
    _description = 'Waiting time per result'
    _order = 'liste_id, ergebnis'

    liste_id = fields.Many2one(
        'wb.voip.kampagne.liste', string='Call list', required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(related='liste_id.company_id', store=True, index=True)
    ergebnis = fields.Selection(
        selection=lambda self: ergebnis_auswahl(self.env), string='Result', required=True)
    stunden = fields.Float(string='Hours', required=True, default=0.0)

    _ergebnis_je_liste = models.UniqueIndex(
        '(liste_id, ergebnis)', "There is already a waiting time for this result.")

    @api.constrains('stunden')
    def _check_stunden(self):
        for regel in self:
            if not 0 <= regel.stunden <= MAX_STUNDEN:
                raise ValidationError(self.env._("The waiting time must be between 0 and 8760 hours."))
