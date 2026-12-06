import logging

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.wb_voip.tools import geheimnis
from odoo.addons.wb_voip.tools.lizenz import lizenz_erforderlich
from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

from . import PRODUKT_CODE
from .res_partner import GRUPPE_MANAGER

# Systemparameter je Anbieter; Inhalt nur das Fernet-Chiffrat (Spec 8.4)
SCHLUESSEL_PARAMETER = 'wb_voip_transkript.anbieter_%s.api_key'
# Webhook-Token je Anbieter (Anbieter, deren Webhook für das ganze Konto gilt), ebenfalls nur als Chiffrat
WEBHOOK_PARAMETER = 'wb_voip_transkript.anbieter_%s.webhook_token'
# Merker: Webhook mit diesem Token beim Anbieter angemeldet ('1')
WEBHOOK_ANGEMELDET_PARAMETER = 'wb_voip_transkript.anbieter_%s.webhook_angemeldet'

_logger = logging.getLogger(__name__)


class WbVoipTranskriptAnbieter(models.Model):
    """Transcription or summary provider; the API key never lives in this record."""

    _name = 'wb.voip.transkript.anbieter'
    _description = 'WB VoIP Transcripts: Provider'
    _order = 'standard desc, name, id'

    name = fields.Char(string='Name', required=True)
    # Adapter-Auswahl: jeder Adapter ergänzt seinen Code per selection_add (ab Task 6)
    code = fields.Selection([], string='Adapter')
    art = fields.Selection(
        [('transkription', 'Transcription'), ('zusammenfassung', 'Summary')],
        string='Type', required=True, default='transkription')
    aktiv = fields.Boolean(string='Active', default=True)
    region = fields.Char(string='Region')
    modell = fields.Char(string='Model')
    sprache = fields.Char(string='Language', default='de')
    # nur Whisper: Adresse des eigenen Dienstes; Prüfung (nur https, keine internen Ziele) im Adapter
    basis_url = fields.Char(string='Base URL')
    nutzt_webhook = fields.Boolean(string='Uses webhook')
    company_id = fields.Many2one(
        'res.company', string='Company', required=True, index=True,
        default=lambda self: self.env.company)
    standard = fields.Boolean(string='Default')
    # Nur schreibbar: liefert beim Lesen immer leer; gespeichert wird das Chiffrat im Systemparameter
    api_key = fields.Char(
        string='API key', compute='_compute_api_key', inverse='_inverse_api_key', store=False,
        copy=False, groups='base.group_system',
        help='Stored encrypted. It is never shown again; enter a new one to replace it, empty to delete it.')
    api_key_gesetzt = fields.Boolean(string='API key saved', compute='_compute_api_key_gesetzt')
    api_key_hinterlegt_am = fields.Datetime(
        string='API key saved on', compute='_compute_api_key_gesetzt', groups='base.group_system')

    @api.constrains('standard', 'art', 'company_id')
    def _check_standard_eindeutig(self):
        # je Firma und Art höchstens ein Standard, sonst wäre die Auswahl beim Start zufällig
        for anbieter in self.filtered('standard'):
            if self.search_count([('id', '!=', anbieter.id), ('standard', '=', True),
                                  ('art', '=', anbieter.art),
                                  ('company_id', '=', anbieter.company_id.id)], limit=1):
                raise ValidationError(self.env._(
                    "There is already a default provider of this type for the company."))

    # --- API-Schlüssel ---

    def _api_key_parameter(self):
        """Return the name of the system parameter holding the encrypted key."""
        self.ensure_one()
        return SCHLUESSEL_PARAMETER % self.id

    def _compute_api_key(self):
        for anbieter in self:
            anbieter.api_key = False

    def _inverse_api_key(self):
        # Zusätzlich zur Feldgruppe: auch interner Code ohne Superuser setzt keinen Schlüssel
        if not (self.env.su or self.env.user._is_system()):
            raise AccessError(self.env._("Only system administrators may set API keys."))
        # sudo: Systemparameter; Systemrecht oben geprüft
        Parameter = self.env['ir.config_parameter'].sudo()
        for anbieter in self:
            klartext = anbieter.api_key
            # Ohne WB_VOIP_FERNET_KEY wirft verschluesseln, bevor etwas gespeichert ist
            chiffrat = geheimnis.verschluesseln(self.env, klartext) if klartext else False
            Parameter.set_param(anbieter._api_key_parameter(), chiffrat)
        # Klartext nicht im Cache lassen: nächstes Lesen rechnet neu (leer)
        self.invalidate_recordset(['api_key', 'api_key_gesetzt', 'api_key_hinterlegt_am'])

    def _compute_api_key_gesetzt(self):
        # sudo: nur ob und wann ein Schlüssel hinterlegt wurde, nie der Wert
        Parameter = self.env['ir.config_parameter'].sudo()
        schluessel = {SCHLUESSEL_PARAMETER % anbieter.id: anbieter
                      for anbieter in self if isinstance(anbieter.id, int)}
        gespeichert = {p.key: p.write_date for p in Parameter.search([('key', 'in', list(schluessel))])
                       if p.value}
        for anbieter in self:
            datum = gespeichert.get(SCHLUESSEL_PARAMETER % anbieter.id) if isinstance(anbieter.id, int) else False
            anbieter.api_key_gesetzt = bool(datum)
            anbieter.api_key_hinterlegt_am = datum or False

    def _api_key(self):
        """Return the plain API key of this provider, for the adapters on the server only.

        Never put the result into a log, bus message, error text or return value of an RPC method.
        Raises ``UserError`` if no key is saved, if ``WB_VOIP_FERNET_KEY`` is missing, or with
        "API key unreadable, please enter it again." if the stored value cannot be decrypted.
        """
        self.ensure_one()
        # sudo: der Systemparameter ist nur für Administratoren lesbar; der Schlüssel bleibt auf
        # dem Server (Aufrufer sind Adapter und Verbindungstest)
        chiffrat = self.env['ir.config_parameter'].sudo().get_param(self._api_key_parameter())
        if not chiffrat:
            raise UserError(self.env._("No API key is saved for this provider."))
        # Fehlt der Fernet-Schlüssel ganz, ist dessen Meldung die richtige
        geheimnis.pruefen(self.env)
        try:
            return geheimnis.entschluesseln(self.env, chiffrat)
        except UserError:
            # eigene Meldung, nie den Originaltext anhängen
            raise UserError(self.env._("API key unreadable, please enter it again.")) from None

    # --- Webhook-Token des Anbieters ---

    def _webhook_parameter(self):
        """Return the name of the system parameter holding the encrypted webhook token."""
        self.ensure_one()
        return WEBHOOK_PARAMETER % self.id

    def _webhook_token(self):
        """Return the plain webhook token of this provider, or ``None`` if there is none or it
        cannot be read. Server only: never put it into a log, message or RPC result."""
        self.ensure_one()
        # sudo: Systemparameter nur für Administratoren; das Token verlässt den Server nur in der
        # beim Anbieter angemeldeten Webhook-Adresse
        chiffrat = self.env['ir.config_parameter'].sudo().get_param(self._webhook_parameter())
        if not chiffrat:
            return None
        try:
            return geheimnis.entschluesseln(self.env, chiffrat)
        except UserError:
            # Fernet-Schlüssel fehlt oder gewechselt: Token gilt als nicht vorhanden
            return None

    def _webhook_token_speichern(self, token):
        """Store ``token`` encrypted (``False`` removes it); raises ``UserError`` without
        ``WB_VOIP_FERNET_KEY`` before anything is stored."""
        self.ensure_one()
        chiffrat = geheimnis.verschluesseln(self.env, token) if token else False
        # sudo: Systemparameter; Aufrufer sind Adapter auf dem Server (Cron)
        self.env['ir.config_parameter'].sudo().set_param(self._webhook_parameter(), chiffrat)

    def _webhook_angemeldet(self):
        """Return True if the webhook with the stored token is registered at the provider."""
        self.ensure_one()
        # sudo: Systemparameter, nur ein Merker ohne Geheimnis
        return self.env['ir.config_parameter'].sudo().get_param(WEBHOOK_ANGEMELDET_PARAMETER % self.id) == '1'

    def _webhook_angemeldet_setzen(self, angemeldet=True):
        self.ensure_one()
        # sudo: Systemparameter; Aufrufer sind Adapter auf dem Server (Cron)
        self.env['ir.config_parameter'].sudo().set_param(
            WEBHOOK_ANGEMELDET_PARAMETER % self.id, '1' if angemeldet else False)

    # --- Ziel ändern ohne Systemrecht ---

    def _ziel_felder(self):
        """Return the fields that decide where requests (with the stored key) go; adapters with
        further such fields extend it."""
        return {'code', 'basis_url', 'region'}

    def write(self, vals):
        # Ein Transkript-Manager ohne Systemrecht darf Anbieter pflegen, aber den vom Administrator
        # hinterlegten Schlüssel nie an ein anderes Ziel schicken (Verbindungstest, Aufträge). Ändert
        # er das Ziel, verfallen Schlüssel und Webhook-Token; der Administrator trägt den Schlüssel
        # neu ein. So bleibt die Maske für Manager benutzbar (statt AccessError).
        ziel_felder = self._ziel_felder() & set(vals)
        betroffen = self.browse()
        if ziel_felder and not (self.env.su or self.env.user._is_system()):
            betroffen = self.filtered(lambda anbieter: anbieter._geheimnisse_vorhanden() and any(
                (anbieter[feld] or False) != (vals[feld] or False) for feld in ziel_felder))
        ergebnis = super().write(vals)
        if betroffen:
            betroffen._geheimnisse_entfernen()
            # nur Kennungen, nie Werte
            _logger.warning("[wb_voip_transkript] Ziel von Anbieter %s durch Benutzer %s geändert: "
                            "API-Schlüssel und Webhook-Token entfernt", betroffen.ids, self.env.uid)
        return ergebnis

    def _geheimnis_parameter(self):
        """Return the names of the system parameters with secrets or webhook state of these
        providers."""
        namen = []
        for anbieter in self:
            namen += [anbieter._api_key_parameter(), anbieter._webhook_parameter(),
                      WEBHOOK_ANGEMELDET_PARAMETER % anbieter.id]
        return namen

    def _geheimnisse_vorhanden(self):
        """Return True if an API key or a webhook token is stored for this provider."""
        self.ensure_one()
        # sudo: nur ob ein Wert besteht, nie der Wert
        return bool(self.env['ir.config_parameter'].sudo().search_count([
            ('key', 'in', [self._api_key_parameter(), self._webhook_parameter()]), ('value', '!=', False)],
            limit=1))

    def _geheimnisse_entfernen(self):
        """Delete the stored API key, webhook token and webhook state of these providers."""
        # sudo: Systemparameter; Aufrufer ist write() nach einer Zieländerung (schränkt nur ein)
        self.env['ir.config_parameter'].sudo().search([('key', 'in', self._geheimnis_parameter())]).unlink()
        self.invalidate_recordset(['api_key_gesetzt', 'api_key_hinterlegt_am'])

    def unlink(self):
        schluessel = [anbieter._api_key_parameter() for anbieter in self]
        schluessel += [anbieter._webhook_parameter() for anbieter in self]
        schluessel += [WEBHOOK_ANGEMELDET_PARAMETER % anbieter.id for anbieter in self]
        ergebnis = super().unlink()
        # sudo: Systemparameter der gelöschten Anbieter mitlöschen; das Löschrecht prüfte super()
        self.env['ir.config_parameter'].sudo().search([('key', 'in', schluessel)]).unlink()
        return ergebnis

    # --- Verbindungstest ---

    def _adapter_modell(self):
        """Return ``{code: adapter model name}``; adapter modules extend it."""
        return {}

    def _adapter(self):
        """Return the adapter model for this provider, or ``None`` if none is installed."""
        self.ensure_one()
        name = self._adapter_modell().get(self.code)
        return self.env[name] if name and name in self.env else None

    @nur_voip_benutzer
    @lizenz_erforderlich('VOIP')
    @lizenz_erforderlich(PRODUKT_CODE)
    def action_verbindung_testen(self):
        """Check that the key is readable and let the adapter test the connection.

        Transcript managers only. Returns a notification; the key never appears in it.
        """
        self.ensure_one()
        if not self.env.user.has_group(GRUPPE_MANAGER):
            raise AccessError(self.env._("For transcript managers only."))
        self.check_access('read')
        try:
            adapter = self._adapter()
            # Schlüssel lesbar? Nur ohne Pflicht (eigener Whisper-Server) darf er fehlen
            if self.api_key_gesetzt or adapter is None or adapter._schluessel_pflicht(self):
                self._api_key()
            if adapter is None:
                art, text = 'warning', self.env._("No adapter installed for this provider.")
            else:
                art, text = 'success', adapter._verbindung_testen(self)
        except UserError as fehler:
            art, text = 'danger', str(fehler)
        except Exception as fehler:  # noqa: BLE001 - Adapterfehler als Meldung, nie als Traceback
            # nur der Ausnahmetyp: Text und Argumente könnten Schlüssel oder Antworten enthalten
            _logger.warning("[wb_voip_transkript] Verbindungstest Anbieter %s fehlgeschlagen: %s",
                            self.id, type(fehler).__name__)
            art, text = 'danger', self.env._("The connection test failed. Please check the provider settings.")
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'title': self.name, 'message': text, 'type': art, 'sticky': False},
        }
