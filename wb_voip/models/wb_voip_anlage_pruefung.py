import re

from odoo import api, fields, models
from odoo.exceptions import AccessError

# Grenzen der Freitexte aus dem Browser
MELDUNG_MAX = 500
BROWSER_MAX = 200
# Steuerzeichen (C0, DEL, C1) und Bidi-Steuerzeichen; wie anruferKennung() im Browser
STEUERZEICHEN = re.compile('[\x00-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]')
# Nur diese Ergebnisse übernimmt der Server aus dem Browser
ERGEBNIS_BOOLEANS = ('registriert', 'anruf', 'ton', 'dtmf')


def text_bereinigen(wert, laenge):
    """Return ``wert`` without control characters, cut to ``laenge``; False for non-strings or empty."""
    if not isinstance(wert, str):
        return False
    return STEUERZEICHEN.sub('', wert)[:laenge] or False


class WbVoipAnlagePruefung(models.Model):
    """Result of the browser self-test "Check PBX" (register, test call, audio, DTMF)."""

    _name = 'wb.voip.anlage.pruefung'
    _description = 'PBX check'
    _order = 'datum desc, id desc'

    anlage_id = fields.Many2one('wb.voip.anlage', string='PBX', required=True, ondelete='cascade',
                                index=True, readonly=True)
    user_id = fields.Many2one('res.users', string='Checked by', readonly=True, ondelete='set null')
    datum = fields.Datetime(string='Date', readonly=True)
    registriert = fields.Boolean(string='Registered', readonly=True)
    anruf = fields.Boolean(string='Call answered', readonly=True)
    ton = fields.Boolean(string='Audio received', readonly=True)
    dtmf = fields.Boolean(string='DTMF sent', readonly=True)
    meldung = fields.Char(string='Message', size=MELDUNG_MAX, readonly=True)
    browser = fields.Char(string='Browser', size=BROWSER_MAX, readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        # Nur über wb_voip_pruefung_speichern (prüft Gruppe, Nebenstelle und Werte, schreibt per sudo)
        if not self.env.su:
            raise AccessError(self.env._("PBX checks are stored only by the check itself."))
        return super().create(vals_list)
