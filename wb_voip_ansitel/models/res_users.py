from odoo import api, fields, models

from odoo.addons.wb_voip.tools import geheimnis


# Veraltete Feldnamen (bis 19.0.2.x) -> Felder von wb_voip_anlagen
ALTE_NAMEN = {
    'wb_voip_ansitel_nebenstelle': 'wb_voip_nebenstelle',
    'wb_voip_ansitel_tastenleiste': 'wb_voip_tastenleiste',
}


class ResUsers(models.Model):
    _inherit = 'res.users'

    # Persönlicher Token: nur Systemverwaltung; liefert beim Lesen immer leer, gespeichert wird das Chiffrat
    wb_voip_ansitel_token = fields.Char(
        string='Ansitel token (personal)', compute='_compute_wb_voip_ansitel_token',
        inverse='_inverse_wb_voip_ansitel_token', store=False, copy=False, groups='base.group_system',
        help="Token of this employee's Ansitel user. Only needed for the voicemail key if the central token "
             "owns several extensions.")
    wb_voip_ansitel_token_enc = fields.Char(
        string='Ansitel token (encrypted)', copy=False, groups='base.group_system')
    wb_voip_ansitel_token_gesetzt = fields.Boolean(
        string='Ansitel token saved', compute='_compute_wb_voip_ansitel_token_gesetzt',
        groups='wb_voip.group_wb_voip_manager')
    wb_voip_ansitel_ab_zentral = fields.Boolean(
        string='Switch voicemail via the central token', copy=False, default=False,
        groups='base.group_system',
        help="Only set if all extensions of the central Ansitel user belong to this user (shared voicemail). "
             "Without the tick, the central token applies to voicemail only if there is exactly one "
             "extension.")

    # Veraltete Namen (bis 19.0.2.x), leiten auf die Felder von wb_voip_anlagen weiter (gleiche Rechte);
    # entfallen in 19.0.4.0.0
    wb_voip_ansitel_nebenstelle = fields.Char(
        string='Ansitel extension (deprecated)', related='wb_voip_nebenstelle', readonly=False, compute_sudo=False,
        groups='wb_voip.group_wb_voip_manager')
    wb_voip_ansitel_tastenleiste = fields.Selection(
        string='Show quick keys (deprecated)', related='wb_voip_tastenleiste', readonly=False, compute_sudo=False,
        groups='base.group_system')

    @property
    def SELF_READABLE_FIELDS(self):
        return super().SELF_READABLE_FIELDS + ['wb_voip_ansitel_tastenleiste']

    @property
    def SELF_WRITEABLE_FIELDS(self):
        return super().SELF_WRITEABLE_FIELDS + ['wb_voip_ansitel_tastenleiste']

    @staticmethod
    def _wb_voip_ansitel_alte_namen(vals):
        """Map the deprecated field names to the new ones (``vals`` in place) before any check."""
        for alt, neu in ALTE_NAMEN.items():
            if alt in vals:
                wert = vals.pop(alt)
                vals.setdefault(neu, wert)
        return vals

    def _wb_voip_ansitel_session_wert(self):
        """Return the bar placement for the browser session, or False without a phone setup.

        Only the placement string (no credentials); False keeps the bar away for users
        without WB VoIP.
        """
        if len(self) != 1 or not self._wb_voip_session_aktiv():
            return False
        return self.sudo().wb_voip_tastenleiste or 'softphone'

    def _compute_wb_voip_ansitel_token(self):
        for benutzer in self:
            benutzer.wb_voip_ansitel_token = False

    def _inverse_wb_voip_ansitel_token(self):
        for benutzer in self:
            klartext = benutzer.wb_voip_ansitel_token
            chiffrat = geheimnis.verschluesseln(self.env, klartext) if klartext else False
            benutzer.sudo().wb_voip_ansitel_token_enc = chiffrat
        # Klartext nicht im Cache lassen
        self.invalidate_recordset(['wb_voip_ansitel_token'])

    @api.depends('wb_voip_ansitel_token_enc')
    def _compute_wb_voip_ansitel_token_gesetzt(self):
        for benutzer in self:
            benutzer.wb_voip_ansitel_token_gesetzt = bool(benutzer.sudo().wb_voip_ansitel_token_enc)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._wb_voip_ansitel_alte_namen(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._wb_voip_ansitel_alte_namen(vals)
        return super().write(vals)

    @api.model
    def _wb_voip_loesen_spalten(self):
        # Der persönliche Token gilt nur an der bisherigen Anlage
        return super()._wb_voip_loesen_spalten() + ['wb_voip_ansitel_token_enc']

    @api.model
    def _wb_voip_anlage_loesen(self, benutzer):
        super()._wb_voip_anlage_loesen(benutzer)
        # Das nicht gespeicherte Feld hängt am gelöschten Chiffrat; der Cache wüsste davon nichts
        benutzer.invalidate_recordset(['wb_voip_ansitel_token_gesetzt'])

    def _wb_voip_ansitel_loesen(self, benutzer):
        """Deprecated (until 19.0.2.x): use ``_wb_voip_anlage_loesen``."""
        return self._wb_voip_anlage_loesen(benutzer)

    def _wb_voip_tasten_texte(self):
        texte = super()._wb_voip_tasten_texte()
        # An einer Ansitel-Anlage nennt der Hinweis, was fehlt: der persönliche Ansitel-Token
        if self.env.user.sudo().wb_voip_anlage_id.adapter_typ == 'ansitel':
            texte['ab_token'] = self.env._("Voicemail needs a personal Ansitel token or approval – "
                                           "please ask an administrator.")
        return texte
