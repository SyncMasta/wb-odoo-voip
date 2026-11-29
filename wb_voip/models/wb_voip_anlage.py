import base64
import hashlib
import hmac
import logging
import re
import time

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from ..tools import geheimnis
from ..tools.rechte import GRUPPE_MANAGER, nur_voip_manager
from .wb_voip_anlage_pruefung import BROWSER_MAX, ERGEBNIS_BOOLEANS, MELDUNG_MAX, text_bereinigen

_logger = logging.getLogger(__name__)

# ICE-Server: nur STUN (RFC 7064), ohne Leerzeichen, begrenzt in Anzahl und Länge.
# TURN (RFC 7065) steht im eigenen Feld ``turn_urls``: es braucht Benutzername und Passwort
# (sonst wirft RTCPeerConnection), die der Server je Benutzer zeitlich begrenzt erzeugt.
ICE_URL_MUSTER = re.compile(r'^stun:\S+$', re.IGNORECASE)
ICE_MAX_ZEILEN = 10
ICE_MAX_LAENGE = 255
TURN_URL_MUSTER = re.compile(r'^turns?:\S+$', re.IGNORECASE)
# turns: läuft über TLS, also nur TCP (RFC 7065 Abschnitt 3)
TURNS_UDP_MUSTER = re.compile(r'^turns:[^?]*\?(?:.*&)?transport=udp(?:&|$)', re.IGNORECASE)
TURN_MAX_ZEILEN = 5
# Gültigkeit der TURN-Zugangsdaten (TURN REST API, draft-uberti-behave-turn-rest): 12 h
TURN_GUELTIG_S = 43200
# Heranholen: Wahlpräfix der Anlage, nur Ziffern, * und # (kein Wählstring mit Steuerzeichen)
HERANHOLEN_MUSTER = re.compile(r'[0-9*#]{1,8}')
# Amtsholung: Ziffer(n), die die Anlage vor einer Außenwahl erwartet (höchstens 4, leer = keine)
AMTSHOLUNG_MUSTER = re.compile(r'[0-9]{0,4}')
# Prüfnummer des Selbsttests (z. B. Echo-Test der Anlage): Ziffern, * und #, nicht mit 0 oder +
# am Anfang. Das Muster weist nur externe Formate ab; ob die Nummer wirklich intern ist (keine
# Notruf-/Kurzwahl, kein *-/#-Code mit Weiterleitung nach außen), verantwortet die Verwaltung.
# Der Prüfanruf umgeht die Zielprüfung des Servers und das Anrufprotokoll.
PRUEF_NUMMER_MUSTER = re.compile(r'[1-9*#][0-9*#]{0,15}')
# Felder, an denen der Browser sich anmeldet: nur die Systemverwaltung ändert sie
# (``country_id`` gehört dazu: das Land der Anlage gilt bei der Zielprüfung als Inland)
VERBINDUNGSFELDER = frozenset({
    'ws_url', 'sip_domain', 'ice_server_urls', 'country_id',
    'turn_urls', 'turn_geheimnis', 'turn_geheimnis_enc',
})


def _jetzt():
    """Return the current Unix time in seconds (own helper so that tests can patch it)."""
    return int(time.time())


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
        help="Optional, one URL per line, e.g. stun:stun.example.org:3478. TURN: see own field. "
             "Empty = no STUN; that is enough if the PBX relays media itself.")
    # TURN-Relay (z. B. coturn mit use-auth-secret): der Browser bekommt nie das Geheimnis,
    # nur je Benutzer erzeugte Zugangsdaten mit 12 h Gültigkeit
    turn_urls = fields.Text(
        string='TURN servers',
        help="Optional, one URL per line (at most 5), e.g. turn:turn.example.org:3478?transport=udp "
             "or turns:turn.example.org:5349. Needs the shared secret below (coturn: use-auth-secret, "
             "static-auth-secret). Empty = no TURN.")
    # Nur schreibbar: liefert beim Lesen immer leer, gespeichert wird das Chiffrat
    turn_geheimnis = fields.Char(
        string='TURN shared secret', compute='_compute_turn_geheimnis',
        inverse='_inverse_turn_geheimnis', store=False, copy=False,
        groups='base.group_system',
        help="Shared secret of the TURN server (coturn: static-auth-secret). Stored encrypted, "
             "never shown again. The browser only receives credentials valid for 12 hours.")
    turn_geheimnis_enc = fields.Char(
        string='TURN shared secret (encrypted)', groups='base.group_system', copy=False)
    turn_geheimnis_gesetzt = fields.Boolean(
        string='TURN secret saved', compute='_compute_turn_geheimnis_gesetzt')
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
             "(no leading 0) and codes with * or # are dialled unchanged. 'National' replaces the "
             "country code by 0: for countries that keep the leading 0 in international format "
             "(e.g. Italy +39) or use another national prefix (e.g. NANP +1) choose '+ as 00' or "
             "'E.164 with +'.")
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

    # Selbsttest „Anlage prüfen“: Standard leer, dann gibt es keinen Prüfanruf
    pruef_nummer = fields.Char(
        string='Test number',
        help="Number the self-test 'Check PBX' calls. Recommended: an announcement or playback "
             "number of the PBX, it sends audio without anyone speaking; an echo test works if you "
             "speak during the check. The audio step is a heuristic (level threshold). Incoming "
             "calls during the check (about 15 s) are rejected and appear as missed calls. At most "
             "16 characters from 0-9, * and #, not starting with 0 or +; the check only rejects "
             "external formats. Choosing an internal test number (e.g. an echo or announcement "
             "extension) is the administrator's responsibility: the test call is not logged, so "
             "never use emergency or short numbers or * / # codes that forward outside. Empty = no "
             "test call.")
    pruefung_ids = fields.One2many(
        'wb.voip.anlage.pruefung', 'anlage_id', string='Checks', readonly=True,
        groups='wb_voip.group_wb_voip_manager')
    pruefen_moeglich = fields.Boolean(
        string='Check possible', compute='_compute_pruefen_moeglich',
        help="True if the current user is a WB VoIP administrator with an extension at this PBX.")

    @api.depends_context('uid')
    def _compute_pruefen_moeglich(self):
        benutzer = self.env.user
        moeglich = benutzer.has_group(GRUPPE_MANAGER) and bool(benutzer.sudo().wb_voip_sip_benutzer)
        eigene = benutzer.sudo().wb_voip_anlage_id
        for anlage in self:
            anlage.pruefen_moeglich = bool(moeglich and anlage.id and anlage == eigene)

    def _compute_turn_geheimnis(self):
        for anlage in self:
            anlage.turn_geheimnis = False

    def _inverse_turn_geheimnis(self):
        for anlage in self:
            klartext = anlage.turn_geheimnis
            # Leer (Formular, Import, RPC) heißt „nicht ändern“; Entfernen nur per Knopf
            if isinstance(klartext, str) and klartext.strip():
                anlage.sudo().turn_geheimnis_enc = geheimnis.verschluesseln(self.env, klartext)
        # Klartext nicht im Cache lassen: nächstes Lesen rechnet neu (leer)
        self.invalidate_recordset(['turn_geheimnis'])

    def action_turn_geheimnis_entfernen(self):
        """Remove the stored TURN shared secret (system administrators only)."""
        self._nur_system(self.env._("Only system administrators may change the PBX connection data."))
        # Recht oben geprüft; das Chiffrat-Feld ist nur für die Systemverwaltung
        self.sudo().write({'turn_geheimnis_enc': False})
        return True

    @api.depends('turn_geheimnis_enc')
    def _compute_turn_geheimnis_gesetzt(self):
        for anlage in self:
            anlage.turn_geheimnis_gesetzt = bool(anlage.sudo().turn_geheimnis_enc)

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
                    "stun:stun.example.org:3478. Only stun: is allowed; TURN: see own field.", anzahl=ICE_MAX_ZEILEN))

    def _wb_voip_turn_url_liste(self):
        """Return the TURN server URLs of this PBX as a list (empty lines dropped)."""
        self.ensure_one()
        return [zeile.strip() for zeile in (self.turn_urls or '').splitlines() if zeile.strip()]

    @api.constrains('turn_urls')
    def _check_turn_urls(self):
        for anlage in self:
            urls = anlage._wb_voip_turn_url_liste()
            if len(urls) > TURN_MAX_ZEILEN or any(
                    len(url) > ICE_MAX_LAENGE or not TURN_URL_MUSTER.match(url)
                    or TURNS_UDP_MUSTER.match(url) for url in urls):
                raise ValidationError(self.env._(
                    "TURN servers: at most %(anzahl)s lines, one URL each starting with turn: or turns:, "
                    "e.g. turn:turn.example.org:3478?transport=udp. turns: works only over TCP "
                    "(no transport=udp).", anzahl=TURN_MAX_ZEILEN))

    def _wb_voip_turn_zugang(self, user):
        """Return short-lived TURN credentials of ``user`` as RTCIceServer dict, or False.

        Scheme of the TURN REST API (coturn ``use-auth-secret``): the user name is
        ``<expiry>:<opaque id>``, the password is base64(HMAC-SHA1(secret, user name)). The
        opaque id is derived from the secret, the database UUID and the user id, so the TURN
        server never sees the Odoo user id. The secret itself never leaves the server. Without
        URLs, secret or a usable key: False.
        """
        self.ensure_one()
        anlage = self.sudo()
        urls = anlage._wb_voip_turn_url_liste()
        chiffrat = anlage.turn_geheimnis_enc
        if not urls or not chiffrat:
            return False
        if not geheimnis.schluessel_vorhanden():
            # Nie Inhalt ausgeben, nur den Umstand
            _logger.warning("[wb_voip] TURN skipped: WB_VOIP_FERNET_KEY missing")
            return False
        try:
            klartext = geheimnis.entschluesseln(self.env, chiffrat)
        except UserError:
            _logger.warning("[wb_voip] TURN skipped: shared secret unreadable")
            return False
        benutzername = f"{_jetzt() + TURN_GUELTIG_S}:{anlage._wb_voip_turn_kennung(klartext, user)}"
        signatur = hmac.new(klartext.encode(), benutzername.encode(), hashlib.sha1).digest()
        return {
            'urls': urls,
            'username': benutzername,
            'credential': base64.b64encode(signatur).decode(),
        }

    def _wb_voip_turn_kennung(self, klartext, user):
        """Return the opaque TURN user part (16 hex digits).

        HMAC-SHA256 over ``"<db uuid>:<user id>"`` with a key derived from the secret
        (``HMAC-SHA256(secret, b"wb_voip-kennung")``), so the secret is not used for two purposes.
        """
        db_uuid = self.env['ir.config_parameter'].sudo().get_param('database.uuid') or ''
        schluessel = hmac.new(klartext.encode(), b"wb_voip-kennung", hashlib.sha256).digest()
        return hmac.new(schluessel, f"{db_uuid}:{user.id}".encode(), hashlib.sha256).hexdigest()[:16]

    def _wb_voip_ice_daten(self, user, mit_turn=True):
        """Return ``{'ice_servers': [...], 'gueltig_s': int | False}`` for ``user``.

        STUN as before, plus TURN if configured and ``mit_turn``; ``gueltig_s`` is the remaining
        validity of the TURN credentials in seconds (False without TURN). Relative on purpose:
        the browser clock may differ from the server clock.
        """
        self.ensure_one()
        server = []
        stun = self._wb_voip_ice_urls()
        if stun:
            server.append({'urls': stun})
        turn = mit_turn and self._wb_voip_turn_zugang(user)
        gueltig_s = False
        if turn:
            server.append(turn)
            gueltig_s = max(0, int(turn['username'].split(':', 1)[0]) - _jetzt())
        return {'ice_servers': server, 'gueltig_s': gueltig_s}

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

    @api.constrains('pruef_nummer')
    def _check_pruef_nummer(self):
        for anlage in self:
            if anlage.pruef_nummer and not PRUEF_NUMMER_MUSTER.fullmatch(anlage.pruef_nummer):
                raise ValidationError(self.env._(
                    "Test number: at most 16 characters, digits, * and #, not starting with 0 or +. "
                    "Use an internal test number (e.g. echo or announcement) only."))

    def _pruefen_pruefen(self):
        """Raise ``AccessError`` unless the user may check this PBX (manager with extension here)."""
        self.ensure_one()
        if not self.env.user.has_group(GRUPPE_MANAGER):
            raise AccessError(self.env._("For WB VoIP administrators only."))
        if not self.pruefen_moeglich:
            raise AccessError(self.env._("You need an extension at this PBX to check it."))

    @nur_voip_manager
    def action_wb_voip_pruefen(self):
        """Open the self-test "Check PBX" in the browser (phone tab)."""
        self._pruefen_pruefen()
        return {
            'type': 'ir.actions.client',
            'tag': 'wb_voip_anlage_pruefen',
            'name': self.env._("Check PBX"),
            'params': {'anlage_id': self.id},
        }

    @nur_voip_manager
    def wb_voip_pruefung_speichern(self, ergebnis):
        """Store the result of the self-test and return the id of the new check.

        Only the keys registriert, anruf, ton, dtmf (True only if exactly ``True``), meldung
        (at most 500 characters) and browser (at most 200) are taken; control characters are
        removed. User and date are set by the server.
        """
        self._pruefen_pruefen()
        if not isinstance(ergebnis, dict):
            raise UserError(self.env._("Invalid value: %s.", self.env._("Result")))
        werte = {schluessel: ergebnis.get(schluessel) is True for schluessel in ERGEBNIS_BOOLEANS}
        werte.update({
            'anlage_id': self.id,
            'user_id': self.env.uid,
            'datum': fields.Datetime.now(),
            'meldung': text_bereinigen(ergebnis.get('meldung'), MELDUNG_MAX),
            'browser': text_bereinigen(ergebnis.get('browser'), BROWSER_MAX),
        })
        # Werte sind geprüft; Anlegen nur hier (create verlangt sudo)
        return self.env['wb.voip.anlage.pruefung'].sudo().create(werte).id
