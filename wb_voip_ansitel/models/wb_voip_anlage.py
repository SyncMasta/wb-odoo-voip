from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.addons.base.models.res_partner import _tz_get

from odoo.addons.wb_voip.tools import geheimnis
from odoo.addons.wb_voip.tools.rechte import nur_voip_manager

from ..tools.adresse import url_ist_https

class WbVoipAnlage(models.Model):
    _inherit = 'wb.voip.anlage'

    adapter_typ = fields.Selection(selection_add=[('ansitel', 'Ansitel')], ondelete={'ansitel': 'set null'})
    ansitel_api_url = fields.Char(
        string='Ansitel REST URL', copy=False, groups='base.group_system',
        help="https only, e.g. https://anlage.example/awi/api/rest.")
    # Nur schreibbar: liefert beim Lesen immer leer, gespeichert wird das Chiffrat
    ansitel_token = fields.Char(
        string='Ansitel token (central)', compute='_compute_ansitel_token',
        inverse='_inverse_ansitel_token', store=False, copy=False, groups='base.group_system')
    ansitel_token_enc = fields.Char(
        string='Ansitel token (encrypted)', copy=False, groups='base.group_system')
    ansitel_token_gesetzt = fields.Boolean(
        string='Ansitel token saved', compute='_compute_ansitel_token_gesetzt')
    ansitel_tz = fields.Selection(
        _tz_get, string='Call list time zone', default='Europe/Berlin', required=True,
        help="The PBX delivers the times of the call list in local time of this zone.")
    def _wb_voip_adapter_modell(self):
        return {**super()._wb_voip_adapter_modell(), 'ansitel': 'wb.voip.ansitel'}

    def _ansitel_aktiv(self):
        """Return True if this PBX uses the Ansitel interface and it is switched on (sudo)."""
        self.ensure_one()
        anlage = self.sudo()
        return anlage.adapter_typ == 'ansitel' and anlage.adapter_aktiv

    def _ansitel_tz_pruefen(self, vals):
        """Raise ``AccessError`` if a user without system right changes the time zone.

        The zone decides how the call list is read; a wrong one shifts calls (and the state).
        Internal code running as superuser stays allowed.
        """
        if 'ansitel_tz' in vals and not (self.env.su or self.env.user._is_system()):
            raise AccessError(self.env._(
                "Only system administrators may change the time zone of the call list."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._ansitel_url_bereinigen(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._ansitel_tz_pruefen(vals)
        self._ansitel_url_bereinigen(vals)
        # Auch über sudo: eine umgebogene Adresse darf keinen gespeicherten Token erhalten
        verwerfen = 'ansitel_api_url' in vals and not self.env.user._is_system()
        ergebnis = super().write(vals)
        if verwerfen:
            self._ansitel_tokens_verwerfen()
        return ergebnis

    def _ansitel_tokens_verwerfen(self):
        """Delete all stored Ansitel tokens of these PBXs: central and personal ones of their users."""
        self.sudo().write({'ansitel_token_enc': False})
        benutzer = self.env['res.users'].sudo().with_context(active_test=False).search([
            ('wb_voip_anlage_id', 'in', self.ids), ('wb_voip_ansitel_token_enc', '!=', False)])
        benutzer.write({'wb_voip_ansitel_token_enc': False})

    @staticmethod
    def _ansitel_url_bereinigen(vals):
        """Strip the URL so that the stored value is the checked one."""
        if isinstance(vals.get('ansitel_api_url'), str):
            vals['ansitel_api_url'] = vals['ansitel_api_url'].strip() or False

    @api.constrains('adapter_typ', 'adapter_aktiv', 'ansitel_api_url')
    def _check_ansitel_api_url(self):
        for anlage in self.sudo():
            if anlage.ansitel_api_url and not url_ist_https(anlage.ansitel_api_url):
                raise ValidationError(self.env._(
                    "The Ansitel URL must start with https:// and have a host, without user name and "
                    "password, e.g. https://anlage.example/awi/api/rest."))
            if anlage.adapter_typ == 'ansitel' and anlage.adapter_aktiv and not anlage.ansitel_api_url:
                raise ValidationError(self.env._(
                    "The REST URL for the Ansitel interface is missing."))

    def _compute_ansitel_token(self):
        for anlage in self:
            anlage.ansitel_token = False

    def _inverse_ansitel_token(self):
        for anlage in self:
            klartext = anlage.ansitel_token
            chiffrat = geheimnis.verschluesseln(self.env, klartext) if klartext else False
            anlage.sudo().ansitel_token_enc = chiffrat
        # Klartext nicht im Cache lassen: nächstes Lesen rechnet neu (leer)
        self.invalidate_recordset(['ansitel_token'])

    @api.depends('ansitel_token_enc')
    def _compute_ansitel_token_gesetzt(self):
        for anlage in self:
            anlage.ansitel_token_gesetzt = bool(anlage.sudo().ansitel_token_enc)

    @nur_voip_manager
    def action_ansitel_testen(self):
        """Read the peer list as a harmless call and show the result as a notification."""
        self.ensure_one()
        try:
            art, text = 'success', self.env['wb.voip.ansitel']._verbindung_testen(self)
        except UserError as fehler:
            art, text = 'danger', str(fehler)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'title': self.env._("Ansitel"), 'message': text, 'type': art, 'sticky': False},
        }

    # --- Geräte ---

    def action_wb_voip_ansitel_geraete_laden(self):
        """Load the devices of the PBX from Ansitel (button of this module).

        Thin wrapper of ``wb.voip.anlage._wb_voip_geraete_laden`` (wb_voip_anlagen): same rights
        (system administration only), same assignment, notification titled "Ansitel".
        """
        return self._wb_voip_geraete_laden(self.env['wb.voip.ansitel'], self.env._("Ansitel"))
