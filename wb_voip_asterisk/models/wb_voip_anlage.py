import re

from cryptography.fernet import InvalidToken

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.addons.base.models.res_partner import _tz_get

from odoo.addons.wb_voip.tools import geheimnis
from odoo.addons.wb_voip.tools.rechte import nur_voip_manager

from ..tools.netz import host_gueltig
from .asterisk_adapter import AsteriskFehler

# SQL-Bezeichner (Tabelle, Datenbank, Benutzer der CDR-Datenbank), höchstens mit einem Schema davor
BEZEICHNER = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,62}(\.[A-Za-z_][A-Za-z0-9_]{0,62})?$')
# AMI-Benutzer (Abschnitt in manager.conf): kein Leerzeichen, kein Zeilenumbruch (Kopfzeilen des Protokolls)
AMI_BENUTZER = re.compile(r'^[A-Za-z0-9_.@-]{1,80}$')
# Benutzer der CDR-Datenbank: dieselben Zeichen (z. B. wbvoip-cdr). Geht nur als Verbindungsparameter an den
# Treiber (psycopg2/PyMySQL ``user``), nie in SQL-Text, libpq-``options`` oder das Log
CDR_BENUTZER = AMI_BENUTZER
# Amtsleitung = Name des PJSIP-Endpunkts des Trunks, eine je Zeile
AMTSLEITUNG = re.compile(r'^[A-Za-z0-9_.-]{1,80}$')
PEM_ANFANG = '-----BEGIN CERTIFICATE-----'
# Host-Felder, getrimmt und geprüft
HOST_FELDER = ('asterisk_ami_host', 'asterisk_cdr_host')
# Chiffrat -> Verbindungsfelder, an denen es hängt. Ändert ein Nicht-Systemverwalter (über sudo) eines
# davon, wird das Geheimnis verworfen: ein umgebogenes Ziel, abgeschaltetes TLS oder eine fremde CA würde
# es sonst einem Dritten zuspielen (Downgrade, Mitlesen)
GEHEIMNIS_ZIEL = {
    'asterisk_ami_secret_enc': ('asterisk_ami_host', 'asterisk_ami_port', 'asterisk_ami_tls',
                                'asterisk_ami_tls_ca'),
    'asterisk_cdr_passwort_enc': ('asterisk_cdr_host', 'asterisk_cdr_port', 'asterisk_cdr_tls',
                                  'asterisk_cdr_tls_ca', 'asterisk_cdr_typ', 'asterisk_cdr_datenbank'),
}
GEHEIMNIS_FELDER = frozenset(GEHEIMNIS_ZIEL)
CDR_STANDARD_PORT = {'mysql': 3306, 'postgresql': 5432}
# Standardport des AMI ohne bzw. mit TLS (manager.conf: port, tlsbindaddr)
AMI_STANDARD_PORT = {False: 5038, True: 5039}
LOOPBACK_PARAMETER = 'wb_voip_asterisk.loopback_erlaubt'


class WbVoipAnlage(models.Model):
    _inherit = 'wb.voip.anlage'

    adapter_typ = fields.Selection(
        selection_add=[('asterisk', 'Asterisk / FreePBX')], ondelete={'asterisk': 'set null'})
    # Alle Felder nur Systemverwaltung: sie bestimmen, wohin Odoo sich mit welchen Rechten verbindet
    asterisk_profil = fields.Selection(
        [('freepbx', 'FreePBX'), ('asterisk', 'Asterisk')], string='Asterisk profile', default='freepbx',
        required=True, copy=False, groups='base.group_system',
        help="FreePBX: AstDB keys and device states of the FreePBX feature codes. Asterisk: plain Asterisk "
             "with the same AstDB keys in its dial plan.")

    # --- AMI ---
    asterisk_ami_host = fields.Char(
        string='AMI host', copy=False, groups='base.group_system',
        help="Host name or IP address of the Asterisk Manager Interface, without scheme and port.")
    # TLS standardmäßig an: Bedingung für write=system (Entscheidung 01.12.2026), Port passend dazu
    asterisk_ami_port = fields.Integer(
        string='AMI port', default=AMI_STANDARD_PORT[True], copy=False, groups='base.group_system',
        help="Usually 5038, with TLS usually 5039.")
    asterisk_ami_tls = fields.Boolean(
        string='AMI with TLS', default=True, copy=False, groups='base.group_system',
        help="Recommended. The certificate and the host name are checked.")
    asterisk_ami_tls_ca = fields.Text(
        string='AMI CA certificate', copy=False, groups='base.group_system',
        help="Optional: CA certificate (PEM) for a certificate of your own CA. Empty: system CAs.")
    asterisk_ami_benutzer = fields.Char(
        string='AMI user', copy=False, groups='base.group_system',
        help="User from manager.conf; restrict its permit to the address of the Odoo server.")
    # Nur schreibbar: liefert beim Lesen immer leer, gespeichert wird das Chiffrat
    asterisk_ami_secret = fields.Char(
        string='AMI secret', compute='_compute_asterisk_ami_secret', inverse='_inverse_asterisk_ami_secret',
        store=False, copy=False, groups='base.group_system')
    asterisk_ami_secret_enc = fields.Char(
        string='AMI secret (encrypted)', copy=False, groups='base.group_system')
    # Ohne groups (wie ansitel_token_gesetzt): verrät nur, ob ein Geheimnis gespeichert ist; die VoIP-Verwaltung
    # braucht es im Formular (Knopf „Verbindung testen“)
    asterisk_ami_secret_gesetzt = fields.Boolean(
        string='AMI secret saved', compute='_compute_asterisk_ami_secret_gesetzt')
    asterisk_geraetestatus = fields.Boolean(
        string='Device state lamps', default=False, copy=False, groups='base.group_system',
        help="Needs write=call for the AMI user.")
    asterisk_amtsleitungen = fields.Text(
        string='Trunks', copy=False, groups='base.group_system',
        help="Names of the PJSIP endpoints of the trunks, one per line. Without an entry the call list is not "
             "reconciled.")

    # --- CDR-Datenbank ---
    asterisk_cdr_typ = fields.Selection(
        [('mysql', 'MySQL / MariaDB'), ('postgresql', 'PostgreSQL')], string='CDR database type',
        default='mysql', copy=False, groups='base.group_system')
    asterisk_cdr_host = fields.Char(
        string='CDR database host', copy=False, groups='base.group_system',
        help="Host name or IP address of the CDR database, without scheme and port.")
    asterisk_cdr_port = fields.Integer(
        string='CDR database port', default=3306, copy=False, groups='base.group_system')
    asterisk_cdr_datenbank = fields.Char(
        string='CDR database', default='asteriskcdrdb', copy=False, groups='base.group_system')
    asterisk_cdr_tabelle = fields.Char(
        string='CDR table', default='cdr', copy=False, groups='base.group_system',
        help="Table name, optionally with schema (e.g. public.cdr).")
    asterisk_cdr_benutzer = fields.Char(
        string='CDR database user', copy=False, groups='base.group_system',
        help="Read-only user (SELECT on the CDR table only).")
    asterisk_cdr_passwort = fields.Char(
        string='CDR database password', compute='_compute_asterisk_cdr_passwort',
        inverse='_inverse_asterisk_cdr_passwort', store=False, copy=False, groups='base.group_system')
    asterisk_cdr_passwort_enc = fields.Char(
        string='CDR database password (encrypted)', copy=False, groups='base.group_system')
    # Ohne groups wie asterisk_ami_secret_gesetzt: nur „gespeichert ja/nein“, nie der Wert
    asterisk_cdr_passwort_gesetzt = fields.Boolean(
        string='CDR database password saved', compute='_compute_asterisk_cdr_passwort_gesetzt')
    asterisk_cdr_tls = fields.Boolean(
        string='CDR database with TLS', default=True, copy=False, groups='base.group_system',
        help="Recommended. Without TLS the password can be intercepted.")
    asterisk_cdr_tls_ca = fields.Text(
        string='CDR database CA certificate', copy=False, groups='base.group_system',
        help="Optional: CA certificate (PEM) for a certificate of your own CA. Empty: system CAs.")
    asterisk_tz = fields.Selection(
        _tz_get, string='CDR time zone', default='Europe/Berlin', required=True, copy=False,
        groups='base.group_system',
        help="Time zone of the times in the CDR database. Choose UTC if Asterisk writes them in UTC "
             "(usegmtime=yes or timezone=UTC).")

    def _wb_voip_adapter_modell(self):
        return {**super()._wb_voip_adapter_modell(), 'asterisk': 'wb.voip.asterisk'}

    def _asterisk_aktiv(self):
        """Return True if this PBX uses the Asterisk interface and it is switched on (sudo)."""
        self.ensure_one()
        anlage = self.sudo()
        return anlage.adapter_typ == 'asterisk' and anlage.adapter_aktiv

    def _asterisk_amt(self):
        """Return the trunk endpoint names of this PBX as a frozenset (sudo)."""
        self.ensure_one()
        return frozenset(zeile.strip() for zeile in (self.sudo().asterisk_amtsleitungen or '').splitlines()
                         if zeile.strip())

    def _asterisk_geheimnis(self, feld_enc):
        """Return the decrypted secret stored in ``feld_enc`` or ``None`` if none is stored.

        Raises ``AsteriskFehler`` if the ciphertext cannot be read (key changed, value damaged);
        the message never contains the value.
        """
        self.ensure_one()
        if feld_enc not in GEHEIMNIS_FELDER:
            raise ValueError(feld_enc)
        chiffrat = self.sudo()[feld_enc]
        if not chiffrat:
            return None
        fernet = geheimnis.pruefen(self.env)
        try:
            return fernet.decrypt(chiffrat.encode()).decode()
        except (InvalidToken, ValueError, TypeError):
            pass  # Inhalt nie ausgeben, keine verkettete Ausnahme
        raise AsteriskFehler(self.env._("Stored Asterisk access data unreadable, please enter it again."))

    def _asterisk_loopback_erlaubt(self):
        """Return True if the system parameter allows targets on the Odoo host itself (loopback)."""
        wert = self.env['ir.config_parameter'].sudo().get_param(LOOPBACK_PARAMETER)
        return (wert or '').strip() == '1'

    # --- Schreiben ---

    @staticmethod
    def _asterisk_hosts_bereinigen(vals):
        """Strip the host names so that the stored value is the checked one."""
        for feld in HOST_FELDER:
            if isinstance(vals.get(feld), str):
                vals[feld] = vals[feld].strip() or False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._asterisk_hosts_bereinigen(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._asterisk_hosts_bereinigen(vals)
        # Auch über sudo: ein geändertes Ziel (Host, Port, TLS, CA …) darf kein gespeichertes Geheimnis
        # erhalten. Schreibt ein Nicht-Systemverwalter Ziel und Geheimnis zusammen, wird auch das neue
        # Geheimnis verworfen: Absicht, Zugangsdaten setzt nur die Systemverwaltung
        verwerfen = [] if self.env.user._is_system() else [
            enc for enc, ziel in GEHEIMNIS_ZIEL.items() if any(feld in vals for feld in ziel)]
        ergebnis = super().write(vals)
        if verwerfen:
            self.sudo().write(dict.fromkeys(verwerfen, False))
        return ergebnis

    @api.onchange('asterisk_cdr_typ')
    def _onchange_asterisk_cdr_typ(self):
        """Propose the standard port of the chosen database type (form only)."""
        if self.asterisk_cdr_typ:
            self.asterisk_cdr_port = CDR_STANDARD_PORT[self.asterisk_cdr_typ]

    @api.onchange('asterisk_ami_tls')
    def _onchange_asterisk_ami_tls(self):
        """Propose 5039 with TLS and 5038 without, only while the port still has the other default (form only)."""
        tls = bool(self.asterisk_ami_tls)
        if self.asterisk_ami_port == AMI_STANDARD_PORT[not tls]:
            self.asterisk_ami_port = AMI_STANDARD_PORT[tls]

    # --- Prüfungen ---

    @api.constrains('asterisk_ami_host', 'asterisk_cdr_host')
    def _check_asterisk_hosts(self):
        for anlage in self.sudo():
            for feld in HOST_FELDER:
                if anlage[feld] and not host_gueltig(anlage[feld]):
                    raise ValidationError(self.env._(
                        '"%s" must be a host name or IP address, without scheme, port, path, user or spaces.',
                        anlage._fields[feld].get_description(self.env)['string']))

    @api.constrains('asterisk_ami_port', 'asterisk_cdr_port')
    def _check_asterisk_ports(self):
        for anlage in self.sudo():
            for feld in ('asterisk_ami_port', 'asterisk_cdr_port'):
                if not 1 <= anlage[feld] <= 65535:
                    raise ValidationError(self.env._(
                        '"%s" must be between 1 and 65535.',
                        anlage._fields[feld].get_description(self.env)['string']))

    @api.constrains('asterisk_cdr_datenbank', 'asterisk_cdr_tabelle')
    def _check_asterisk_bezeichner(self):
        for anlage in self.sudo():
            for feld in ('asterisk_cdr_datenbank', 'asterisk_cdr_tabelle'):
                if anlage[feld] and not BEZEICHNER.fullmatch(anlage[feld]):
                    raise ValidationError(self.env._(
                        '"%s" may only contain letters, digits and underscores (at most 63 characters, '
                        'optionally with a schema and a dot in front) and must not start with a digit.',
                        anlage._fields[feld].get_description(self.env)['string']))

    @api.constrains('asterisk_cdr_benutzer')
    def _check_asterisk_cdr_benutzer(self):
        for anlage in self.sudo():
            if anlage.asterisk_cdr_benutzer and not CDR_BENUTZER.fullmatch(anlage.asterisk_cdr_benutzer):
                raise ValidationError(self.env._(
                    "The CDR database user may only contain letters, digits and . _ @ - (at most 80 characters)."))

    @api.constrains('asterisk_ami_benutzer')
    def _check_asterisk_ami_benutzer(self):
        for anlage in self.sudo():
            if anlage.asterisk_ami_benutzer and not AMI_BENUTZER.fullmatch(anlage.asterisk_ami_benutzer):
                raise ValidationError(self.env._(
                    "The AMI user may only contain letters, digits and . _ @ - (at most 80 characters)."))

    @api.constrains('asterisk_amtsleitungen')
    def _check_asterisk_amtsleitungen(self):
        for anlage in self.sudo():
            for zeile in (anlage.asterisk_amtsleitungen or '').splitlines():
                name = zeile.strip()
                if name and not AMTSLEITUNG.fullmatch(name):
                    raise ValidationError(self.env._(
                        'Trunks (one endpoint name per line), "%s": only letters, digits and . _ - are allowed, '
                        'at most 80 characters.', name[:80]))

    @api.constrains('asterisk_ami_tls_ca', 'asterisk_cdr_tls_ca')
    def _check_asterisk_tls_ca(self):
        for anlage in self.sudo():
            for feld in ('asterisk_ami_tls_ca', 'asterisk_cdr_tls_ca'):
                if anlage[feld] and PEM_ANFANG not in anlage[feld]:
                    raise ValidationError(self.env._(
                        '"%s" must be a certificate in PEM format (-----BEGIN CERTIFICATE-----).',
                        anlage._fields[feld].get_description(self.env)['string']))

    # --- Geheimnisse (nur schreibbar) ---

    def _compute_asterisk_ami_secret(self):
        for anlage in self:
            anlage.asterisk_ami_secret = False

    def _inverse_asterisk_ami_secret(self):
        self._asterisk_geheimnis_speichern('asterisk_ami_secret')

    @api.depends('asterisk_ami_secret_enc')
    def _compute_asterisk_ami_secret_gesetzt(self):
        for anlage in self:
            anlage.asterisk_ami_secret_gesetzt = bool(anlage.sudo().asterisk_ami_secret_enc)

    def _compute_asterisk_cdr_passwort(self):
        for anlage in self:
            anlage.asterisk_cdr_passwort = False

    def _inverse_asterisk_cdr_passwort(self):
        self._asterisk_geheimnis_speichern('asterisk_cdr_passwort')

    @api.depends('asterisk_cdr_passwort_enc')
    def _compute_asterisk_cdr_passwort_gesetzt(self):
        for anlage in self:
            anlage.asterisk_cdr_passwort_gesetzt = bool(anlage.sudo().asterisk_cdr_passwort_enc)

    def _asterisk_geheimnis_speichern(self, feld):
        """Store the plain text of the write-only field ``feld`` as ciphertext in ``<feld>_enc``.

        Empty deletes the stored secret.
        """
        for anlage in self:
            klartext = anlage[feld]
            anlage.sudo()[f'{feld}_enc'] = geheimnis.verschluesseln(self.env, klartext) if klartext else False
        # Klartext nicht im Cache lassen: nächstes Lesen rechnet neu (leer)
        self.invalidate_recordset([feld])

    # --- Aktionen ---

    @nur_voip_manager
    def action_asterisk_testen(self):
        """Log in to the AMI, ``Ping`` and count the endpoints; show the result as a notification."""
        self.ensure_one()
        try:
            art, text = 'success', self.env['wb.voip.asterisk']._verbindung_testen(self)
        except UserError as fehler:
            art, text = 'danger', str(fehler)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'title': self.env._("Asterisk"), 'message': text, 'type': art, 'sticky': False},
        }

    def action_wb_voip_asterisk_geraete_laden(self):
        """Create a device for every PJSIP endpoint (without trunks) that is not in the table yet.

        Only the system administration: the table maps PBX devices to users. The owner is the
        unique user of this PBX with that SIP user, else with that extension. Deliberately the same
        assignment as ``action_wb_voip_ansitel_geraete_laden`` (duplicated, no change to
        wb_voip_anlagen in this module).
        """
        if not self.env.user._is_system():
            raise AccessError(self.env._("Only system administrators may load devices."))
        Geraet = self.env['wb.voip.geraet'].sudo()
        Users = self.env['res.users'].sudo()
        neu = 0
        for anlage in self.sudo():
            try:
                liste = self.env['wb.voip.asterisk']._geraete(anlage)
            except AsteriskFehler as fehler:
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
            'params': {'title': self.env._("Asterisk"), 'type': 'success', 'sticky': False,
                       'message': self.env._("%s new devices created.", neu)},
        }
