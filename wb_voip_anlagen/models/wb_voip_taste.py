from odoo import fields, models

# Systemparameter: Weiterleitung ins Ausland erlaubt, wenn der Wert ``1`` ist
PARAM_AUSLAND = 'wb_voip_anlagen.ausland_erlaubt'


class WbVoipTaste(models.Model):
    """Quick key of the softphone (call forwarding, do not disturb, voicemail).

    Target checks and switching live in the adapter layer; this model only holds the keys.
    """

    _name = 'wb.voip.taste'
    _description = 'Softphone quick key'
    _order = 'sequence, id'

    name = fields.Char(string='Label', required=True, translate=True)
    sequence = fields.Integer(string='Sequence', default=10)
    active = fields.Boolean(string='Active', default=True)
    icon = fields.Char(string='Icon', help="Font Awesome class, e.g. fa-mobile.")
    art = fields.Selection(
        [('weiterleitung', 'Call forwarding'), ('anrufschutz', 'Call protection (Do not disturb)'),
         ('anrufbeantworter', 'Voicemail')],
        string='Type', required=True)
    ziel_art = fields.Selection(
        [('fest', 'Fixed number'), ('handy', "User's own mobile phone"),
         ('intern', 'Internal extension')],
        string='Target', default='fest', required=True,
        help="Fixed number: applies to all users. Own mobile phone: each user enters their number under My "
             'Preferences › Telephony (field "My mobile phone"). Internal extension: extension or ring group of '
             "the user's PBX (2 to 6 digits).")
    ziel = fields.Char(
        string='Call forwarding target',
        help='Phone number, e.g. +49 152 28817386; for "Internal extension" the extension or ring group, '
             "e.g. 100. A call forwarding key with a fixed number or internal extension without a valid "
             "target stays hidden.")
    ab_modus = fields.Selection(
        [('sofort', 'Immediately'), ('nach_rufzeit', 'After ring time')],
        string='Voicemail picks up', default='sofort')
    ab_sekunden = fields.Integer(string='Ring time in seconds', default=20)

    def _ziel_fuer(self, benutzer):
        """Return the forwarding target of this key for ``benutzer`` (own mobile, fixed number or extension)."""
        self.ensure_one()
        if self.ziel_art == 'handy':
            return (benutzer.sudo().wb_voip_handy or '').strip()
        return (self.ziel or '').strip()
