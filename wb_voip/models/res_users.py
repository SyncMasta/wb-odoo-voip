import logging

from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import SQL

from odoo.addons.wb_license_client.models.wb_license_client import license_required

from ..tools import geheimnis, tasten
from ..tools.rechte import GRUPPE_MANAGER, ist_voip_benutzer, nur_voip_benutzer
from . import PRODUKT_CODE
from .wb_voip_favorit import _sichtbar_fuer

_logger = logging.getLogger(__name__)

# Team-Übersicht: Lebenszeichen des Telefon-Tabs, Gültigkeit und Obergrenze der Liste
LEBENSZEICHEN_SEKUNDEN = 60
LEBENSZEICHEN_GUELTIG = 150
TEAM_HOECHSTENS = 200

# Nebenstelle und Anlage setzen nur VoIP-Administratoren
_NUR_MANAGER = ('wb_voip_sip_benutzer', 'wb_voip_anlage_id')

# Felder, die die Zahl der VoIP-Benutzer erhöhen können: Gruppen, Nebenstelle, Reaktivieren,
# intern/Portal
_GRENZE_FELDER = ('group_ids', 'wb_voip_sip_benutzer', 'active', 'share')

# Einstellungen des Softphone-Fensters: nur der Benutzer selbst, nie fremde
_FENSTER_FELDER = (
    'wb_voip_fenster_ecke', 'wb_voip_fenster_x', 'wb_voip_fenster_y',
    'wb_voip_fenster_breite', 'wb_voip_fenster_hoehe')
_FENSTER_ZAHLEN = _FENSTER_FELDER[1:]
FENSTER_MAXIMUM = 10000

# Favoriten-Fenster: eigene Einstellungen des Benutzers (offen, Andockseite, Lage, Größe)
_FAVORITEN_FELDER = (
    'wb_voip_favoriten_offen', 'wb_voip_favoriten_andock', 'wb_voip_favoriten_x',
    'wb_voip_favoriten_y', 'wb_voip_favoriten_breite', 'wb_voip_favoriten_hoehe')
_FAVORITEN_ZAHLEN = _FAVORITEN_FELDER[2:]

# Übergabe bei Annahme: Wartezeit auf die zweite Person in Sekunden
UEBERGABE_WARTEZEIT_STANDARD = 20
UEBERGABE_WARTEZEIT_MIN = 5
UEBERGABE_WARTEZEIT_MAX = 120


class ResUsers(models.Model):
    _inherit = 'res.users'

    wb_voip_anlage_id = fields.Many2one(
        'wb.voip.anlage', string='PBX', ondelete='set null', copy=False,
        groups='wb_voip.group_wb_voip_user,base.group_system')
    wb_voip_sip_benutzer = fields.Char(
        string='SIP user', copy=False, groups='wb_voip.group_wb_voip_user,base.group_system')
    # Nur schreibbar: liefert beim Lesen immer leer, gespeichert wird das Chiffrat
    wb_voip_sip_passwort = fields.Char(
        string='SIP password', compute='_compute_wb_voip_sip_passwort',
        inverse='_inverse_wb_voip_sip_passwort', store=False, copy=False,
        groups='wb_voip.group_wb_voip_user')
    wb_voip_sip_passwort_enc = fields.Char(
        string='SIP password (encrypted)', groups='base.group_system', copy=False)
    wb_voip_sip_passwort_gesetzt = fields.Boolean(
        string='SIP password saved', compute='_compute_wb_voip_sip_passwort_gesetzt',
        groups='wb_voip.group_wb_voip_user')

    # Nur der Server schreibt diese Felder (nicht in SELF_WRITEABLE); Lesen nur per sudo
    wb_voip_lebenszeichen = fields.Datetime(
        string='VoIP: last heartbeat', copy=False, groups='base.group_system')
    wb_voip_registriert = fields.Boolean(
        string='VoIP: registered on the PBX', copy=False, groups='base.group_system')

    # Softphone-Fenster: Lage und Größe, nur die eigenen Werte les- und schreibbar (Feldgruppe system,
    # eigene Werte über SELF_READABLE_FIELDS/SELF_WRITEABLE_FIELDS; Audit N-3).
    # 0 bei Breite und Höhe heißt Standard (380 px, Höhe nach Inhalt).
    wb_voip_fenster_ecke = fields.Selection([
        ('unten_rechts', 'Bottom right'),
        ('unten_links', 'Bottom left'),
        ('oben_rechts', 'Top right'),
        ('oben_links', 'Top left'),
        ('frei', 'Free'),
    ], string='Softphone window: position', default='unten_rechts', required=True, copy=False,
        groups='base.group_system')
    wb_voip_fenster_x = fields.Integer(string='Softphone window: X', default=0, copy=False, groups='base.group_system')
    wb_voip_fenster_y = fields.Integer(string='Softphone window: Y', default=0, copy=False, groups='base.group_system')
    wb_voip_fenster_breite = fields.Integer(string='Softphone window: width', default=0, copy=False, groups='base.group_system')
    wb_voip_fenster_hoehe = fields.Integer(string='Softphone window: height', default=0, copy=False, groups='base.group_system')

    # Favoriten-Fenster: standardmäßig zu und rechts am Softphone angedockt. 0 bei Breite und Höhe
    # heißt Standard (240 px breit); x und y gelten nur bei „frei“.
    wb_voip_favoriten_offen = fields.Boolean(
        string='Favourites window: open', default=False, copy=False, groups='base.group_system')
    wb_voip_favoriten_andock = fields.Selection([
        ('rechts', 'Right'),
        ('links', 'Left'),
        ('oben', 'Top'),
        ('unten', 'Bottom'),
        ('frei', 'Floating'),
    ], string='Favourites window: docking', default='rechts', required=True, copy=False,
        groups='base.group_system')
    wb_voip_favoriten_x = fields.Integer(string='Favourites window: X', default=0, copy=False, groups='base.group_system')
    wb_voip_favoriten_y = fields.Integer(string='Favourites window: Y', default=0, copy=False, groups='base.group_system')
    wb_voip_favoriten_breite = fields.Integer(string='Favourites window: width', default=0, copy=False, groups='base.group_system')
    wb_voip_favoriten_hoehe = fields.Integer(string='Favourites window: height', default=0, copy=False, groups='base.group_system')

    # Favoriten: Übergabe direkt oder mit Rückfrage, eigene Einstellung jedes Benutzers. Standard Rückfrage, damit
    # kein Anrufer ungefragt bei einem Kollegen landet, der nicht abnimmt; ohne REFER mit Replaces an der Anlage
    # übergibt das Softphone direkt (favoriten_dienst.js).
    wb_voip_favorit_uebergabe = fields.Selection([
        ('blind', 'Direct'),
        ('rueckfrage', 'With consultation'),
        ('bei_annahme', 'Transfer on answer'),
    ], string='Favourites: transfer', default='rueckfrage', required=True, copy=False,
        groups='base.group_system')
    # Übergabe bei Annahme: so lange wartet das Telefon auf die zweite Person
    wb_voip_uebergabe_wartezeit = fields.Integer(
        string='Transfer on answer: wait (seconds)', default=UEBERGABE_WARTEZEIT_STANDARD, copy=False,
        groups='base.group_system')

    # Tastenkürzel: nur die eigenen Abweichungen vom Standard {befehl: kuerzel}; leer = Standard
    wb_voip_tasten = fields.Json(string='Softphone shortcuts', copy=False, groups='base.group_system')

    _wb_voip_nebenstelle_eindeutig = models.UniqueIndex(
        '(wb_voip_anlage_id, wb_voip_sip_benutzer) '
        'WHERE wb_voip_anlage_id IS NOT NULL AND wb_voip_sip_benutzer IS NOT NULL',
        'The extension is already assigned to another user.')

    @property
    def SELF_READABLE_FIELDS(self):
        return super().SELF_READABLE_FIELDS + [
            'wb_voip_anlage_id', 'wb_voip_sip_benutzer', 'wb_voip_sip_passwort_gesetzt',
            *_FENSTER_FELDER, *_FAVORITEN_FELDER, 'wb_voip_favorit_uebergabe',
            'wb_voip_uebergabe_wartezeit', 'wb_voip_tasten']

    @property
    def SELF_WRITEABLE_FIELDS(self):
        return super().SELF_WRITEABLE_FIELDS + [
            'wb_voip_sip_passwort', *_FENSTER_FELDER, *_FAVORITEN_FELDER, 'wb_voip_favorit_uebergabe',
            'wb_voip_uebergabe_wartezeit', 'wb_voip_tasten']

    @api.constrains('wb_voip_uebergabe_wartezeit')
    def _check_wb_voip_uebergabe_wartezeit(self):
        for benutzer in self:
            if not UEBERGABE_WARTEZEIT_MIN <= benutzer.wb_voip_uebergabe_wartezeit <= UEBERGABE_WARTEZEIT_MAX:
                raise ValidationError(self.env._(
                    "The wait for a transfer on answer must be between %(min)s and %(max)s seconds.",
                    min=UEBERGABE_WARTEZEIT_MIN, max=UEBERGABE_WARTEZEIT_MAX))

    def _wb_voip_befehl_name(self, befehl):
        """Return the label of a shortcut command for messages."""
        if befehl.startswith('favorit_'):
            return self.env._("Favourite %s", befehl.split('_', 1)[1])
        return {
            'annehmen': self.env._("Answer"),
            'auflegen': self.env._("Hang up"),
            'halten': self.env._("Hold"),
            'stumm': self.env._("Mute"),
            'uebergabe': self.env._("Transfer"),
            'softphone': self.env._("Show or hide the softphone"),
        }[befehl]

    @api.constrains('wb_voip_tasten')
    def _check_wb_voip_tasten(self):
        for benutzer in self:
            eigene = benutzer.wb_voip_tasten
            if not eigene:
                continue
            if not isinstance(eigene, dict):
                raise ValidationError(self.env._("The shortcuts must be a list of commands with keys."))
            if len(eigene) > tasten.MAX_EINTRAEGE:
                raise ValidationError(self.env._(
                    "At most %s shortcuts can be set.", tasten.MAX_EINTRAEGE))
            for befehl, kuerzel in eigene.items():
                if befehl not in tasten.ALLE_BEFEHLE:
                    raise ValidationError(self.env._("Unknown command: %s.", tasten.kurz(befehl)))
                if not tasten.kuerzel_gueltig(kuerzel):
                    raise ValidationError(self.env._(
                        "%(kuerzel)s is not a valid shortcut for %(befehl)s. Write it like Alt+Shift+A "
                        "(Ctrl, Alt, Shift, Meta, then a letter, digit or F1 to F12; "
                        "letters and digits need Ctrl, Alt or Meta).",
                        kuerzel=tasten.kurz(kuerzel), befehl=benutzer._wb_voip_befehl_name(befehl)))
                if tasten.kuerzel_reserviert(kuerzel):
                    raise ValidationError(self.env._(
                        "%(kuerzel)s is reserved by the browser or by Odoo and cannot be used for "
                        "%(befehl)s.",
                        kuerzel=tasten.kurz(kuerzel), befehl=benutzer._wb_voip_befehl_name(befehl)))
            vergeben = {}
            for befehl, kuerzel in tasten.belegung(eigene).items():
                if kuerzel in vergeben:
                    raise ValidationError(self.env._(
                        "%(kuerzel)s is used for %(erst)s and for %(zweit)s.",
                        kuerzel=kuerzel, erst=benutzer._wb_voip_befehl_name(vergeben[kuerzel]),
                        zweit=benutzer._wb_voip_befehl_name(befehl)))
                vergeben[kuerzel] = befehl

    def _wb_voip_tasten_info(self):
        """Return the effective shortcuts of the user as sent to the browser."""
        self.ensure_one()
        eigene = self.sudo().wb_voip_tasten
        if not isinstance(eigene, dict):
            eigene = {}
        # Nur Gültiges liefern, auch wenn die Datenbank von Hand geändert wurde
        eigene = {
            befehl: kuerzel for befehl, kuerzel in eigene.items()
            if befehl in tasten.ALLE_BEFEHLE and tasten.kuerzel_gueltig(kuerzel)
            and not tasten.kuerzel_reserviert(kuerzel)}
        ergebnis = tasten.belegung(eigene)
        if len(set(ergebnis.values())) != len(ergebnis):
            return dict(tasten.STANDARD)
        return ergebnis

    @api.constrains(*_FENSTER_ZAHLEN)
    def _check_wb_voip_fenster(self):
        for benutzer in self:
            if any(not 0 <= benutzer[feld] <= FENSTER_MAXIMUM for feld in _FENSTER_ZAHLEN):
                raise ValidationError(self.env._(
                    "Softphone window values must be between 0 and %s.", FENSTER_MAXIMUM))

    @api.constrains(*_FAVORITEN_ZAHLEN)
    def _check_wb_voip_favoriten_fenster(self):
        for benutzer in self:
            if any(not 0 <= benutzer[feld] <= FENSTER_MAXIMUM for feld in _FAVORITEN_ZAHLEN):
                raise ValidationError(self.env._(
                    "Favourites window values must be between 0 and %s.", FENSTER_MAXIMUM))

    def _wb_voip_favoriten_info(self):
        """Return the favourites window settings of the user as sent to the browser."""
        self.ensure_one()
        benutzer = self.sudo()
        return {
            'offen': benutzer.wb_voip_favoriten_offen,
            'andock': benutzer.wb_voip_favoriten_andock or 'rechts',
            'x': benutzer.wb_voip_favoriten_x,
            'y': benutzer.wb_voip_favoriten_y,
            'breite': benutzer.wb_voip_favoriten_breite,
            'hoehe': benutzer.wb_voip_favoriten_hoehe,
        }

    def _wb_voip_fenster_info(self):
        """Return the softphone window settings of the user as sent to the browser."""
        self.ensure_one()
        benutzer = self.sudo()
        return {
            'ecke': benutzer.wb_voip_fenster_ecke or 'unten_rechts',
            'x': benutzer.wb_voip_fenster_x,
            'y': benutzer.wb_voip_fenster_y,
            'breite': benutzer.wb_voip_fenster_breite,
            'hoehe': benutzer.wb_voip_fenster_hoehe,
        }

    def _compute_wb_voip_sip_passwort(self):
        for benutzer in self:
            benutzer.wb_voip_sip_passwort = False

    def _inverse_wb_voip_sip_passwort(self):
        for benutzer in self:
            klartext = benutzer.wb_voip_sip_passwort
            chiffrat = geheimnis.verschluesseln(self.env, klartext) if klartext else False
            benutzer.sudo().wb_voip_sip_passwort_enc = chiffrat
        # Klartext nicht im Cache lassen: nächstes Lesen rechnet neu (leer)
        self.invalidate_recordset(['wb_voip_sip_passwort'])

    @api.depends('wb_voip_sip_passwort_enc')
    def _compute_wb_voip_sip_passwort_gesetzt(self):
        for benutzer in self:
            benutzer.wb_voip_sip_passwort_gesetzt = bool(benutzer.sudo().wb_voip_sip_passwort_enc)

    def _wb_voip_ist_manager(self):
        return self.env.su or self.env.user.has_group(GRUPPE_MANAGER)

    def _wb_voip_manager_fehler(self):
        return AccessError(self.env._(
            "Only VoIP administrators may set the extension and PBX."))

    @staticmethod
    def _wb_voip_wert(wert):
        """Normalise a vals value of extension/PBX for comparison (id or str, else False)."""
        if isinstance(wert, models.BaseModel):
            wert = wert.id
        return wert or False

    @api.model
    def _wb_voip_benutzer_zaehlen(self):
        """Count the active VoIP users: internal, in the VoIP group (also implied) and with an SIP user.

        Only these can phone; users without an SIP user do not use up a seat.
        """
        gruppe = self.env.ref('wb_voip.group_wb_voip_user')
        return self.sudo().with_context(active_test=True).search_count([
            ('active', '=', True), ('share', '=', False),
            ('all_group_ids', 'in', gruppe.ids), ('wb_voip_sip_benutzer', '!=', False)])

    @api.model
    def _wb_voip_benutzer_grenze(self):
        """Return the user limit of the licence: ``None`` = no licence, ``0`` = unlimited."""
        try:
            return self.env['wb.license.client']._wb_license_max_users(PRODUKT_CODE)
        except Exception:  # noqa: BLE001 - ohne erreichbare Lizenzprüfung nie Benutzerpflege sperren
            _logger.warning("WB VoIP: user limit could not be determined", exc_info=True)
            return None

    @api.model
    def _wb_voip_grenze_betroffen(self, vals_list):
        """Return True if one of ``vals_list`` can raise the number of VoIP users."""
        if self.env.su and self.env.context.get('install_mode'):
            return False  # Moduldaten laden (läuft als su); der Kontext allein genügt nie (RPC)
        return any(
            feld in _GRENZE_FELDER
            for vals in vals_list for feld in vals)

    @api.model
    def _wb_voip_grenze_pruefen(self, vorher, grenze):
        """Raise if the count grew beyond the limit; existing users above it stay usable."""
        nachher = self._wb_voip_benutzer_zaehlen()
        if nachher > vorher and nachher > grenze:
            raise UserError(self.env._(
                "Your WB VoIP package allows %s users. Please upgrade your licence.") % grenze)

    @api.model_create_multi
    def create(self, vals_list):
        grenze = self._wb_voip_benutzer_grenze() if self._wb_voip_grenze_betroffen(vals_list) else None
        if grenze:
            vorher = self._wb_voip_benutzer_zaehlen()
            benutzer = self._wb_voip_create(vals_list)
            self._wb_voip_grenze_pruefen(vorher, grenze)
            return benutzer
        return self._wb_voip_create(vals_list)

    def write(self, vals):
        grenze = self._wb_voip_benutzer_grenze() if self._wb_voip_grenze_betroffen([vals]) else None
        if grenze:
            vorher = self._wb_voip_benutzer_zaehlen()
            ergebnis = self._wb_voip_write(vals)
            self._wb_voip_grenze_pruefen(vorher, grenze)
            return ergebnis
        return self._wb_voip_write(vals)

    @api.model
    def _wb_voip_create(self, vals_list):
        # Leere Werte (z. B. aus copy_data oder dem Formular) sind erlaubt
        if not self._wb_voip_ist_manager() and any(
                self._wb_voip_wert(vals.get(feld)) for vals in vals_list for feld in _NUR_MANAGER):
            raise self._wb_voip_manager_fehler()
        return super().create(vals_list)

    def _wb_voip_write(self, vals):
        # Nur echte Änderungen zählen: das Formular schickt unveränderte Werte nicht,
        # andere Aufrufer evtl. schon
        if not self._wb_voip_ist_manager() and set(vals) & set(_NUR_MANAGER):
            for benutzer in self.sudo():
                bisher = {
                    'wb_voip_anlage_id': benutzer.wb_voip_anlage_id.id or False,
                    'wb_voip_sip_benutzer': benutzer.wb_voip_sip_benutzer or False,
                }
                if any(self._wb_voip_wert(vals[feld]) != bisher[feld]
                       for feld in _NUR_MANAGER if feld in vals):
                    raise self._wb_voip_manager_fehler()
        if 'wb_voip_sip_passwort' in vals and not self.env.su \
                and self != self.env.user \
                and not self.env.user.has_group(GRUPPE_MANAGER):
            raise AccessError(self.env._(
                "Only VoIP administrators may set the SIP password of other users."))
        return super().write(vals)

    @api.constrains('wb_voip_anlage_id', 'wb_voip_sip_benutzer')
    def _check_wb_voip_nebenstelle(self):
        for benutzer in self.sudo():
            if not benutzer.wb_voip_anlage_id or not benutzer.wb_voip_sip_benutzer:
                continue
            # Ohne Flush suchen: sonst schlägt der Unique-Index vor dieser Meldung an
            self.env.cr.execute(SQL(
                "SELECT 1 FROM res_users WHERE id != %s AND wb_voip_anlage_id = %s"
                " AND wb_voip_sip_benutzer = %s LIMIT 1",
                benutzer.id, benutzer.wb_voip_anlage_id.id, benutzer.wb_voip_sip_benutzer))
            if self.env.cr.fetchone():
                raise ValidationError(self.env._(
                    "The extension is already assigned to another user."))

    def _wb_voip_zugang(self):
        """Return the SIP credentials of the current user (never of others)."""
        self.ensure_one()
        if self != self.env.user:
            raise AccessError(self.env._("SIP credentials are readable only by the user themselves."))
        # Passwort nur serverseitig per sudo lesen und entschlüsseln, nie weitergeben außer
        # an den Besitzer
        geheimnis.pruefen(self.env)
        benutzer = self.sudo()
        anlage = benutzer.wb_voip_anlage_id
        chiffrat = benutzer.wb_voip_sip_passwort_enc
        ice = self._wb_voip_ice()
        return {
            'anlage_id': anlage.id or False,
            'modus': anlage.modus or False,
            'sip_domain': anlage.sip_domain or False,
            'ws_url': anlage.ws_url or False,
            'sip_benutzer': benutzer.wb_voip_sip_benutzer or False,
            'sip_passwort': geheimnis.entschluesseln(self.env, chiffrat) if chiffrat else False,
            'land': anlage.country_id.code or False,
            'waehlformat': anlage.waehlformat or '00',
            'amtsholung': anlage.amtsholung or '',
            # Landesvorwahl ohne „+“ (z. B. „49“), leer ohne Land
            'landesvorwahl': str(anlage.country_id.phone_code) if anlage.country_id.phone_code else '',
            # Verhalten der Anlage (Standard = Asterisk/Ansitel)
            'abweisen_code': anlage.abweisen_code or '603',
            'reason_anderswo': bool(anlage.reason_anderswo) if anlage else True,
            'uebergeben_rueckfrage': bool(anlage.uebergeben_rueckfrage) if anlage else True,
            'dtmf_modus': anlage.dtmf_modus or 'rfc4733',
            # Altclients lesen nur die STUN-Liste; neue Clients ``ice_servers`` (mit TURN)
            'ice_server_urls': anlage._wb_voip_ice_urls() if anlage else [],
            'ice_servers': ice['ice_servers'],
            # Restgültigkeit der TURN-Zugangsdaten in s (False ohne TURN), relativ wegen
            # abweichender Browser-Uhr: der Client erneuert vorher
            'ice_gueltig_s': ice['gueltig_s'],
        }

    def _wb_voip_ice(self):
        """Return ``{'ice_servers', 'gueltig_s'}`` of the current user (never of others).

        TURN credentials only for a user set up for telephony (``_wb_voip_eingerichtet``) at a
        PBX in production mode; otherwise STUN only.
        """
        self.ensure_one()
        if self != self.env.user:
            raise AccessError(self.env._("SIP credentials are readable only by the user themselves."))
        anlage = self.sudo().wb_voip_anlage_id
        if not anlage:
            return {'ice_servers': [], 'gueltig_s': False}
        # TURN-Zugangsdaten nur für eingerichtete Benutzer an einer produktiven Anlage
        mit_turn = anlage.modus == 'prod' and self._wb_voip_eingerichtet()
        return anlage._wb_voip_ice_daten(self, mit_turn=mit_turn)

    @api.model
    @nur_voip_benutzer
    @license_required(PRODUKT_CODE)
    def wb_voip_zugang_lesen(self):
        """Return SIP access data of the current user (license gated)."""
        return self.env.user._wb_voip_zugang()

    @api.model
    @nur_voip_benutzer
    @license_required(PRODUKT_CODE)
    def wb_voip_ice_servers_lesen(self):
        """Return only fresh ICE servers of the current user: ``{'ice_servers', 'gueltig_s'}``.

        Used by long-running tabs to renew the TURN credentials before they expire; contains
        no SIP password or other access data.
        """
        ice = self.env.user._wb_voip_ice()
        return {'ice_servers': ice['ice_servers'], 'gueltig_s': ice['gueltig_s']}

    def _wb_voip_eingerichtet(self):
        """Return True if the user is a VoIP user with a PBX and a SIP user name."""
        self.ensure_one()
        benutzer = self.sudo()
        return bool(
            self.has_group('wb_voip.group_wb_voip_user')
            and benutzer.wb_voip_anlage_id
            and benutzer.wb_voip_sip_benutzer)

    def _wb_voip_session_aktiv(self):
        """Return True if the browser should start the phone service for this user."""
        if len(self) != 1 or not self._is_internal():
            return False
        return bool(self.has_group('wb_voip.group_wb_voip_user')
                    and self.sudo().wb_voip_anlage_id)

    @api.model
    def wb_voip_status(self):
        """Return the softphone state of the current user without raising.

        ``{'aktiv': True, 'lizenz_gueltig': bool, 'meldung': str,
        'eingerichtet': bool, 'konfiguriert': bool, 'team_aktiv': bool}`` for WB VoIP users and
        ``{'aktiv': False}`` for everybody else; no credentials. ``konfiguriert`` is False if the
        server lacks the encryption key. ``team_aktiv``: the team overview is switched on for the
        caller's active company (only then the phone tab sends signs of life). The browser asks
        this before reading the SIP access, so a missing license shows as such instead of as a
        connection error.
        """
        benutzer = self.env.user
        if not ist_voip_benutzer(self.env):
            return {'aktiv': False}
        try:
            info = self.env['wb.license.client'].check_license(PRODUKT_CODE)
            gueltig = bool(info.is_valid)
            meldung = '' if gueltig else (
                info.user_message or self.env._("License missing or expired"))
        except Exception:  # noqa: BLE001 - Status darf nie werfen
            _logger.exception("[wb_voip] Lizenzprüfung für den Softphone-Status fehlgeschlagen")
            gueltig = False
            meldung = self.env._("The license could not be checked.")
        konfiguriert = geheimnis.schluessel_vorhanden()
        if not konfiguriert:
            # Eigener Zustand: der Client zeigt dann nicht „ohne Lizenz“
            meldung = geheimnis.schluessel_meldung(self.env)
        return {
            'aktiv': True,
            'lizenz_gueltig': gueltig,
            'meldung': meldung,
            'eingerichtet': benutzer._wb_voip_eingerichtet(),
            'konfiguriert': konfiguriert,
            'team_aktiv': self._wb_voip_team_aktiv(),
        }

    def _wb_voip_layout(self, ort):
        """Return the window layout of this user for ``ort``.

        Layouts restricted to groups win by lowest sequence if one of the groups matches;
        layouts without groups apply to everyone; otherwise the standard layout of the place,
        or an unsaved layout with the delivered blocks if that is missing.
        Private helper (not callable via RPC); the search runs as superuser after the group check.
        """
        self.ensure_one()
        if ort not in dict(self.env['wb.voip.layout']._fields['ort'].selection):
            raise ValidationError(self.env._("Unknown window."))
        Layout = self.env['wb.voip.layout'].sudo()
        gruppen = self.sudo().all_group_ids.ids
        passend = Layout.search([
            ('ort', '=', ort), ('ist_standard', '=', False),
            '|', ('group_ids', '=', False), ('group_ids', 'in', gruppen),
        ], order='sequence, id', limit=1)
        # fehlt das Standard-Layout (z. B. per SQL gelöscht), gilt der Auslieferungszustand
        return (passend or Layout.search([('ort', '=', ort), ('ist_standard', '=', True)], limit=1)
                or Layout._wb_voip_ersatz(ort))

    # --- Team-Übersicht ---

    @api.model
    def _wb_voip_team_aktiv(self):
        """Return True if the team overview is switched on for the active company."""
        return bool(self.env.company.sudo().wb_voip_team_aktiv)

    def _wb_voip_lebenszeichen_schreiben(self, zeit, registriert):
        """Store the sign of life of this user per SQL (no ORM write on ``res.users``).

        Keeps ``write_date`` and avoids row-lock conflicts with the user's own preferences;
        the cache of both fields is invalidated afterwards. ``zeit``: datetime or None.
        """
        self.ensure_one()
        felder = ['wb_voip_lebenszeichen', 'wb_voip_registriert']
        self.flush_recordset(felder)
        self.env.cr.execute(SQL(
            "UPDATE res_users SET wb_voip_lebenszeichen = %s, wb_voip_registriert = %s"
            " WHERE id = %s", zeit, bool(registriert), self.id))
        self.invalidate_recordset(felder)

    def _wb_voip_team_mitglieder(self, firmen):
        """Return (sudo) the team members visible to a user of ``firmen``, without ``self``.

        Active internal users with the VoIP group, the same PBX as ``self`` and an SIP user that
        share at least one of ``firmen`` (a company recordset). Sorted by name, at most ``TEAM_HOECHSTENS``.
        """
        gruppe = self.env.ref('wb_voip.group_wb_voip_user')
        kandidaten = self.sudo().search([
            ('id', 'not in', self.ids), ('active', '=', True), ('share', '=', False),
            ('all_group_ids', 'in', gruppe.ids), ('wb_voip_anlage_id', '=', self.sudo().wb_voip_anlage_id.id or -1),
            ('wb_voip_sip_benutzer', '!=', False), ('company_ids', 'in', firmen.ids),
        ], order='name, id', limit=TEAM_HOECHSTENS)
        return kandidaten.filtered(lambda u: u.wb_voip_sip_benutzer)

    def _wb_voip_team_status(self, ausser=None):
        """Return ``{user_id: (status, seit)}`` for these users (read with sudo).

        ``abgemeldet``: no sign of life within ``LEBENSZEICHEN_GUELTIG`` seconds or not
        registered (whatever calls are open); else ``klingelt`` (own incoming call ringing),
        ``telefoniert`` (call running or an outgoing call ringing, ``seit`` = earliest answer,
        empty while ringing) or ``frei``. ``ausser``: calls to ignore (state before their creation).
        """
        jetzt = fields.Datetime.now()
        grenze = jetzt - timedelta(seconds=LEBENSZEICHEN_GUELTIG)
        angemeldet = self.sudo().filtered(
            lambda u: u.wb_voip_registriert and u.wb_voip_lebenszeichen
            and u.wb_voip_lebenszeichen >= grenze)
        anrufe = self.env['wb.voip.anruf'].sudo().search([
            ('user_id', 'in', angemeldet.ids), ('zustand', 'in', ('klingelt', 'laeuft'))])
        if ausser:
            anrufe -= ausser.sudo()
        ergebnis = {}
        for benutzer in self:
            if benutzer not in angemeldet:
                ergebnis[benutzer.id] = ('abgemeldet', False)
                continue
            eigene = anrufe.filtered(lambda a: a.user_id == benutzer)
            if eigene.filtered(lambda a: a.zustand == 'klingelt' and a.richtung == 'eingehend'):
                ergebnis[benutzer.id] = ('klingelt', False)
                continue
            if eigene:  # laufend oder ausgehend klingelnd
                zeiten = [a.annahme for a in eigene if a.zustand == 'laeuft' and a.annahme]
                seit = fields.Datetime.to_string(min(zeiten)) if zeiten else False
                ergebnis[benutzer.id] = ('telefoniert', seit)
            else:
                ergebnis[benutzer.id] = ('frei', False)
        return ergebnis

    def _wb_voip_team_melden(self):
        """Tell the team of each of these users that a status changed (empty payload).

        Per owner: the members of his team except himself, so owners hear of each other. Only
        companies with the team overview switched on count; without any, nothing is sent.
        """
        for besitzer in self.sudo():
            firmen = besitzer.company_ids.filtered('wb_voip_team_aktiv')
            if not firmen:
                continue
            for mitglied in besitzer._wb_voip_team_mitglieder(firmen):
                mitglied._bus_send('wb_voip/team', {})

    @api.model
    @nur_voip_benutzer
    def wb_voip_lebenszeichen_melden(self, registriert):
        """Record the sign of life of the caller's phone tab; tell the team if the status changes.

        ``registriert`` (bool): the tab is registered on the PBX. Never changes anyone else.
        With the team overview switched off for the active company nothing is stored (an old
        sign of life is deleted) and nothing is sent.
        """
        if type(registriert) is not bool:
            raise UserError(self.env._("Invalid value: %s.", self.env._("Signed in")))
        benutzer = self.env.user.sudo()
        if not self._wb_voip_team_aktiv():
            if benutzer.wb_voip_lebenszeichen or benutzer.wb_voip_registriert:
                benutzer._wb_voip_lebenszeichen_schreiben(None, False)
            return True
        vorher = benutzer._wb_voip_team_status()[benutzer.id][0]
        # Abmelden löscht das Lebenszeichen (Datensparsamkeit)
        benutzer._wb_voip_lebenszeichen_schreiben(
            fields.Datetime.now() if registriert else None, registriert)
        if benutzer._wb_voip_team_status()[benutzer.id][0] != vorher:
            benutzer._wb_voip_team_melden()
        return True

    @api.model
    @nur_voip_benutzer
    def wb_voip_team(self):
        """Return the pickup prefix of the caller's PBX and the colleagues' status.

        ``{'aktiv': bool, 'heranholen_praefix': str|False, 'kollegen': [{user_id, name,
        nebenstelle, status, seit}]}``. Colleagues: see ``_wb_voip_team_mitglieder`` with the
        caller's active company; only name, extension, status and, while on a call, the answer
        time (never the number). ``aktiv`` False (switched off for the active company): no
        colleagues. ``seit`` is always False unless the company shows the call duration.
        """
        benutzer = self.env.user.sudo()
        praefix = benutzer.wb_voip_anlage_id.heranholen_praefix or False
        firma = self.env.company.sudo()
        if not firma.wb_voip_team_aktiv:
            return {'aktiv': False, 'heranholen_praefix': praefix, 'kollegen': []}
        mitglieder = benutzer._wb_voip_team_mitglieder(self.env.company)
        status = mitglieder._wb_voip_team_status()
        dauer = firma.wb_voip_team_dauer
        return {
            'aktiv': True,
            'heranholen_praefix': praefix,
            'kollegen': [{
                'user_id': m.id,
                'name': m.name,
                'nebenstelle': m.wb_voip_sip_benutzer,
                'status': status[m.id][0],
                'seit': status[m.id][1] if dauer else False,
            } for m in mitglieder],
        }

    # --- Favoriten ---

    @api.model
    @nur_voip_benutzer
    def wb_voip_favoriten(self):
        """Return the favourites of the caller for the softphone, grouped.

        ``{'gruppen': [{id, name, farbe, global_, dynamisch, eintraege: [Eintrag]}]}`` in the
        order own groups, global groups visible to the caller, then “General” (favourites without
        a visible group; only if not empty). ``Eintrag`` = ``{id|False, name, art, farbe, ziel,
        partner_id, kollege_user_id, nebenstelle, gueltig, hinweis}``; entries of dynamic groups
        have ``id`` False. Everything is read with the caller's rights; colleagues show only
        name and extension. Invalid targets give ``gueltig`` False with a ``hinweis``.
        """
        benutzer = self.env.user
        Gruppe = self.env['wb.voip.favorit.gruppe']
        Favorit = self.env['wb.voip.favorit']
        # Manager lesen alle globalen Gruppen; angezeigt werden nur die für sie bestimmten
        gruppen = _sichtbar_fuer(Gruppe.search([]), benutzer)
        gruppen = gruppen.filtered('user_id') + gruppen.filtered('global_')
        # Globale Favoriten nur ohne Gruppe oder mit einer sichtbaren Gruppe (wie die Leseregel;
        # Manager lesen alle globalen, sehen im Softphone aber nur die für sie bestimmten)
        favoriten = Favorit.search([]).filtered(
            lambda f: not f.global_ or not f.sudo().gruppe_ids
            or _sichtbar_fuer(f.sudo().gruppe_ids, benutzer))
        eintraege = dict(zip(favoriten.ids, favoriten._wb_voip_eintraege()))
        manuell = gruppen.filtered(lambda g: g.art == 'manuell')
        zuordnung = {}
        for favorit in favoriten.sudo():
            for gruppe in favorit.gruppe_ids & manuell:
                zuordnung.setdefault(gruppe.id, []).append(eintraege[favorit.id])
        allgemein = [eintraege[f.id] for f in favoriten.sudo() if not f.gruppe_ids & manuell]
        ergebnis = []
        for gruppe in gruppen:
            dynamisch = gruppe.art == 'dynamisch'
            ergebnis.append({
                'id': gruppe.id, 'name': gruppe.name, 'farbe': gruppe.farbe, 'global_': gruppe.global_,
                'dynamisch': dynamisch,
                'eintraege': gruppe._wb_voip_dynamisch_eintraege() if dynamisch else zuordnung.get(gruppe.id, []),
            })
        if allgemein:
            ergebnis.append({
                'id': False, 'name': self.env._("General"), 'farbe': 0, 'global_': False, 'dynamisch': False,
                'eintraege': allgemein})
        return {'gruppen': ergebnis}
