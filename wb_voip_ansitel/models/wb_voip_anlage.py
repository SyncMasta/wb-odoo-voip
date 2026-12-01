from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.addons.base.models.res_partner import _tz_get

from odoo.addons.wb_voip.tools import geheimnis
from odoo.addons.wb_voip.tools.rechte import nur_voip_manager

from ..tools.adresse import url_ist_https
from .ansitel_api import AnsitelFehler

# Veraltete Feldnamen (bis 19.0.2.x) -> Felder von wb_voip_anlagen
ALTE_NAMEN = {
    'ansitel_aktiv': 'adapter_aktiv',
    'ansitel_cdr_stand': 'abgleich_stand',
    'ansitel_cdr_ab': 'abgleich_ab',
    'ansitel_geraet_ids': 'geraet_ids',
    'ansitel_interne_ziele': 'interne_ziele',
}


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
    # Veraltete Namen (bis 19.0.2.x), leiten auf die Felder von wb_voip_anlagen weiter; entfallen in 19.0.4.0.0.
    # compute_sudo=False: lesen mit den Rechten des Aufrufers wie das neue Feld (related rechnet sonst als sudo)
    ansitel_aktiv = fields.Boolean(
        string='Ansitel interface (deprecated)', related='adapter_aktiv', readonly=False, compute_sudo=False,
        groups='base.group_system')
    ansitel_cdr_stand = fields.Datetime(
        string='Call list reconciled until (deprecated)', related='abgleich_stand', readonly=False, compute_sudo=False,
        groups='base.group_system')
    ansitel_cdr_ab = fields.Datetime(
        string='Call list reconciled from (deprecated)', related='abgleich_ab', readonly=False, compute_sudo=False,
        groups='base.group_system')
    ansitel_geraet_ids = fields.One2many(
        string='Devices (deprecated)', related='geraet_ids', readonly=False,
        compute_sudo=False)
    ansitel_interne_ziele = fields.Text(
        string='Additional internal targets (deprecated)', related='interne_ziele', readonly=False, compute_sudo=False,
        groups='base.group_system')

    def _wb_voip_adapter_modell(self):
        return {**super()._wb_voip_adapter_modell(), 'ansitel': 'wb.voip.ansitel'}

    def _ansitel_aktiv(self):
        """Return True if this PBX uses the Ansitel interface and it is switched on (sudo)."""
        self.ensure_one()
        anlage = self.sudo()
        return anlage.adapter_typ == 'ansitel' and anlage.adapter_aktiv

    def _ansitel_alte_namen(self, vals):
        """Map the deprecated field names to the new ones (``vals`` in place); True if the interface was
        switched on under its old name (then the PBX gets the type Ansitel, as the migration does)."""
        einschalten = False
        for alt, neu in ALTE_NAMEN.items():
            if alt in vals:
                wert = vals.pop(alt)
                vals.setdefault(neu, wert)
                einschalten = einschalten or (alt == 'ansitel_aktiv' and bool(wert))
        return einschalten and not vals.get('adapter_typ')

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
            if self._ansitel_alte_namen(vals):
                vals['adapter_typ'] = 'ansitel'
            self._ansitel_url_bereinigen(vals)
        return super().create(vals_list)

    def write(self, vals):
        typ_setzen = self._ansitel_alte_namen(vals)
        self._ansitel_tz_pruefen(vals)
        self._ansitel_url_bereinigen(vals)
        # Auch über sudo: eine umgebogene Adresse darf keinen gespeicherten Token erhalten
        verwerfen = 'ansitel_api_url' in vals and not self.env.user._is_system()
        ergebnis = super().write(vals)
        if typ_setzen:
            # Wer das Ansitel-Feld unter altem Namen einschaltet (nur Systemverwaltung), meint Ansitel
            self.sudo().filtered(lambda a: not a.adapter_typ).write({'adapter_typ': 'ansitel'})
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
        """Create a device for every peer of the PBX (``getpeer``) that is not in the table yet.

        Only the system administration: the table maps PBX devices to users. The owner is the
        unique user of this PBX with that SIP user, else with that extension.

        Deliberately ``_is_system()`` and not ``@nur_voip_benutzer``: stronger than the VoIP rights,
        because the owner assignment decides whose calls a device's calls are matched to.
        """
        if not self.env.user._is_system():
            raise AccessError(self.env._("Only system administrators may load devices."))
        Geraet = self.env['wb.voip.geraet'].sudo()
        Users = self.env['res.users'].sudo()
        neu = 0
        for anlage in self.sudo():
            try:
                liste = self.env['wb.voip.ansitel']._geraete(anlage)
            except AnsitelFehler as fehler:
                raise UserError(str(fehler)) from None
            vorhanden = set(Geraet.with_context(active_test=False).search(
                [('anlage_id', '=', anlage.id)]).mapped('peer_name'))
            for peer in liste:
                peer_name, intern, name = peer['peer_name'], peer['nebenstelle'], peer['name']
                if peer_name in vorhanden:
                    continue
                benutzer = Users.search([('wb_voip_anlage_id', '=', anlage.id),
                                         ('wb_voip_sip_benutzer', '=', peer_name)])
                if len(benutzer) != 1 and intern:
                    benutzer = Users.search([('wb_voip_anlage_id', '=', anlage.id),
                                             ('wb_voip_nebenstelle', '=', intern)])
                Geraet.create({
                    'name': name, 'peer_name': peer_name, 'nebenstelle': intern or False,
                    'anlage_id': anlage.id, 'user_id': benutzer.id if len(benutzer) == 1 else False,
                })
                vorhanden.add(peer_name)
                neu += 1
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'title': self.env._("Ansitel"), 'type': 'success', 'sticky': False,
                       'message': self.env._("%s new devices created.", neu)},
        }

    def _wb_voip_ansitel_sql_setzen(self, feld, wert):
        """Deprecated (until 19.0.2.x): use ``_wb_voip_stand_setzen``; old field names are mapped."""
        return self._wb_voip_stand_setzen(ALTE_NAMEN.get(feld, feld), wert)
