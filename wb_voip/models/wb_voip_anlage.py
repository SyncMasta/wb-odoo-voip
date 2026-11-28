import re

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

# ICE-Server: nur STUN (RFC 7064), ohne Leerzeichen, begrenzt in Anzahl und Länge.
# TURN braucht Benutzername und Passwort (sonst wirft RTCPeerConnection), kommt später.
ICE_URL_MUSTER = re.compile(r'^stun:\S+$', re.IGNORECASE)
ICE_MAX_ZEILEN = 10
ICE_MAX_LAENGE = 255
# Heranholen: Wahlpräfix der Anlage, nur Ziffern, * und # (kein Wählstring mit Steuerzeichen)
HERANHOLEN_MUSTER = re.compile(r'[0-9*#]{1,8}')
# Felder, an denen der Browser sich anmeldet: nur die Systemverwaltung ändert sie
# (``country_id`` gehört dazu: das Land der Anlage gilt bei der Zielprüfung als Inland)
# Amtsholung: Ziffer(n), die die Anlage vor einer Außenwahl erwartet (höchstens 4, leer = keine)
AMTSHOLUNG_MUSTER = re.compile(r'[0-9]{0,4}')
VERBINDUNGSFELDER = frozenset({'ws_url', 'sip_domain', 'ice_server_urls', 'country_id'})


class WbVoipAnlage(models.Model):
    """PBX (telephone system) that users register their SIP extension on."""

    _name = 'wb.voip.anlage'
    _description = 'PBX'
    _order = 'name'

    name = fields.Char(string='Name', required=True)
    sip_domain = fields.Char(string='SIP domain', required=True)
    ws_url = fields.Char(string='WebSocket URL', required=True,
                         help="e.g. wss://anlage.example/ws")
    modus = fields.Selection(
        [('test', 'Test'), ('prod', 'Production')],
        string='Mode', required=True, default='test',
    )
    # Standard leer: der Browser fragt dann keinen fremden STUN-Server (keine Daten an Dritte)
    ice_server_urls = fields.Text(
        string='ICE servers (STUN)',
        help="Optional, one URL per line, e.g. stun:stun.example.org:3478. TURN servers are not supported "
             "yet. Empty = no STUN; that is enough if the PBX relays media itself.")
    country_id = fields.Many2one(
        'res.country', string='Country',
        default=lambda self: self.env.ref('base.de', raise_if_not_found=False),
    )

    heranholen_praefix = fields.Char(
        string='Pick-up prefix',
        help="Dial prefix of the PBX for picking up a colleague's ringing call, e.g. **. At most 8 "
             "characters from 0-9, * and #. Empty = pick-up off.")

    waehlformat = fields.Selection(
        [('00', '+ as 00'), ('e164', 'E.164 with +'), ('national', 'National with trunk prefix')],
        string='Dial format', default='00', required=True,
        help="How the softphone dials international numbers. '+ as 00': a leading + becomes 00 "
             "(default). 'E.164 with +': the + is kept. 'National with trunk prefix': numbers of "
             "the PBX country are dialled nationally, other countries with 00, both after the "
             "trunk prefix. Numbers starting with 0 get the trunk prefix; internal extensions "
             "(no leading 0) and codes with * or # are dialled unchanged.")
    amtsholung = fields.Char(
        string='Trunk prefix',
        help="Digit(s) the PBX expects before an outside number, e.g. 0. At most 4 digits. Used "
             "only with the dial format 'National with trunk prefix'. Empty = none.")

    abweisen_code = fields.Selection(
        [('603', '603 Decline'), ('486', '486 Busy Here')],
        string='Reject code', default='603', required=True,
        help="SIP status the softphone sends when the user rejects an incoming call. 603 Decline "
             "is the default; some PBXs only forward 486 Busy Here to the caller or to voicemail.")
    reason_anderswo = fields.Boolean(
        string='Answered-elsewhere detection', default=True,
        help="Recognise a CANCEL with the header Reason: SIP;cause=200;text=\"Call completed "
             "elsewhere\" as 'answered on another device'. Switch off if the PBX sends this "
             "header wrongly: the call then counts as missed.")
    uebergeben_rueckfrage = fields.Boolean(
        string='Attended transfer (REFER with Replaces)', default=True,
        help="Controls the consult-transfer buttons: 'With consult call' and 'Connect'. Switch "
             "off if the PBX does not support REFER with Replaces. The blind transfer and the "
             "conference mixed in the browser stay.")
    dtmf_modus = fields.Selection(
        [('rfc4733', 'RTP (RFC 4733) first'), ('info', 'SIP INFO first')],
        string='DTMF method', default='rfc4733', required=True,
        help="How keypad tones are sent. 'RTP (RFC 4733) first' falls back to SIP INFO, 'SIP "
             "INFO first' falls back to RTP.")

    verbindung_gesperrt = fields.Boolean(
        string='Connection data locked', compute='_compute_verbindung_gesperrt')

    @api.depends_context('uid')
    def _compute_verbindung_gesperrt(self):
        gesperrt = not self.env.user._is_system()
        for anlage in self:
            anlage.verbindung_gesperrt = gesperrt

    def _verbindung_pruefen(self, vals):
        """Raise ``AccessError`` if a user without system right changes connection data.

        Browsers register the SIP account at ``ws_url``; a rogue address would receive the
        credentials of every user. Internal code running as superuser stays allowed.
        """
        if VERBINDUNGSFELDER & set(vals) and not (self.env.su or self.env.user._is_system()):
            raise AccessError(self.env._("Only system administrators may change the PBX connection data."))

    def _nur_system(self, text):
        """Raise ``AccessError`` with ``text`` unless the caller is a system user (or superuser code)."""
        if not (self.env.su or self.env.user._is_system()):
            raise AccessError(text)

    @api.model_create_multi
    def create(self, vals_list):
        # Auch Vorgabewerte (Kontext default_*, ir.default) könnten eine fremde Adresse einsetzen
        self._nur_system(self.env._("Only system administrators may create PBXs."))
        for vals in vals_list:
            self._verbindung_pruefen(vals)
            self._ws_url_bereinigen(vals)
        return super().create(vals_list)

    def unlink(self):
        self._nur_system(self.env._("Only system administrators may delete PBXs."))
        return super().unlink()

    def write(self, vals):
        self._verbindung_pruefen(vals)
        self._ws_url_bereinigen(vals)
        return super().write(vals)

    @staticmethod
    def _ws_url_bereinigen(vals):
        """Strip ``ws_url`` so that the stored value is the checked one."""
        if isinstance(vals.get('ws_url'), str):
            vals['ws_url'] = vals['ws_url'].strip()

    @api.constrains('ws_url')
    def _check_ws_url(self):
        for anlage in self:
            if not (anlage.ws_url or '').lower().startswith('wss://'):
                raise ValidationError(self.env._(
                    "The WebSocket URL must start with wss://, e.g. wss://anlage.example/ws."))

    def _wb_voip_ice_urls(self):
        """Return the ICE server URLs of this PBX as a list (empty lines dropped)."""
        self.ensure_one()
        return [zeile.strip() for zeile in (self.ice_server_urls or '').splitlines() if zeile.strip()]

    @api.constrains('ice_server_urls')
    def _check_ice_server_urls(self):
        for anlage in self:
            urls = anlage._wb_voip_ice_urls()
            if len(urls) > ICE_MAX_ZEILEN or any(
                    len(url) > ICE_MAX_LAENGE or not ICE_URL_MUSTER.match(url) for url in urls):
                raise ValidationError(self.env._(
                    "ICE servers: at most %(anzahl)s lines, one URL each starting with stun:, e.g. "
                    "stun:stun.example.org:3478. Only stun: is allowed; TURN is not supported yet.", anzahl=ICE_MAX_ZEILEN))

    @api.constrains('heranholen_praefix')
    def _check_heranholen_praefix(self):
        for anlage in self:
            wert = anlage.heranholen_praefix
            if wert and not HERANHOLEN_MUSTER.fullmatch(wert):
                raise ValidationError(self.env._(
                    "Pick-up prefix: at most 8 characters, digits, * and # only."))

    @api.constrains('amtsholung')
    def _check_amtsholung(self):
        for anlage in self:
            if anlage.amtsholung and not AMTSHOLUNG_MUSTER.fullmatch(anlage.amtsholung):
                raise ValidationError(self.env._(
                    "Trunk prefix: at most 4 digits, 0-9 only."))
