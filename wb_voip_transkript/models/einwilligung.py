import hashlib
import hmac

from odoo import fields, models
from odoo.exceptions import AccessError

# Einzige Felder, die sich nach der Anlage noch ändern dürfen (nur über Servermethoden)
NACH_ANLAGE_AENDERBAR = frozenset({'widerrufen_am', 'loeschen_ab'})


def nummer_hash(env, e164):
    """Return the HMAC-SHA256 (hex) of an E.164 number keyed with ``database.secret``.

    The consent record keeps only this hash. Keyed instead of salted: phone numbers are few enough
    to be found from a plain hash by trying them all; without the secret of this database they
    cannot. Returns ``False`` for an empty number.
    """
    if not e164:
        return False
    # sudo: Systemparameter liest nur der Server; der Schlüssel verlässt ihn nie
    schluessel = env['ir.config_parameter'].sudo().get_param('database.secret') or ''
    return hmac.new(schluessel.encode(), e164.encode(), hashlib.sha256).hexdigest()


class WbVoipTranskriptEinwilligung(models.Model):
    """Proof of the consent to record a call; read-only once created.

    Created and changed only by server methods. Afterwards only ``widerrufen_am`` and
    ``loeschen_ab`` change, and only with superuser rights after the caller was checked.
    """

    _name = 'wb.voip.transkript.einwilligung'
    _description = 'WB VoIP Transcripts: Consent record'
    _order = 'zeit desc, id desc'

    anruf_id = fields.Many2one(
        'wb.voip.anruf', string='Call', index='btree_not_null', ondelete='set null')
    partner_id = fields.Many2one(
        'res.partner', string='Contact', index='btree_not_null', ondelete='set null')
    # Rufnummer nur als Hash: der Nachweis bleibt prüfbar, ohne die Nummer zu speichern
    nummer_hash = fields.Char(string='Number hash', index='btree_not_null')
    user_id = fields.Many2one(
        'res.users', string='User', required=True, index=True, ondelete='restrict',
        default=lambda self: self.env.user)
    # Abweichung von Spec 7: Firma für die Firmen-Regel (Manager sehen nur Nachweise ihrer Firmen)
    company_id = fields.Many2one(
        'res.company', string='Company', required=True, index=True,
        default=lambda self: self.env.company)
    zeit = fields.Datetime(string='Time', required=True, default=fields.Datetime.now)
    art = fields.Selection(
        [('muendlich_je_anruf', 'Verbal, for this call'),
         ('schriftlich_dauerhaft', 'Written, permanent')],
        string='Type', required=True)
    ansage_fassung = fields.Char(string='Announcement version')
    ansage_automatisch = fields.Boolean(string='Automatic announcement')
    widerrufen_am = fields.Datetime(string='Revoked on')
    loeschen_ab = fields.Date(string='Delete from')

    def write(self, vals):
        # Nachweis: nach der Anlage unveränderlich, auch für Manager; Widerruf und Löschfrist setzen
        # nur Servermethoden (sudo nach Prüfung des Aufrufers). Gilt bewusst auch für den Superuser,
        # damit kein Codepfad den Nachweis nachträglich verfälscht.
        if not self.env.su or set(vals) - NACH_ANLAGE_AENDERBAR:
            raise AccessError(self.env._("Consent records cannot be changed."))
        return super().write(vals)
