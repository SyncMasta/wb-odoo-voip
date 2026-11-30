import logging
from datetime import timedelta

from psycopg2 import errors

from odoo import api, fields, models
from odoo.exceptions import AccessError, ConcurrencyError, UserError, ValidationError
from odoo.addons.base.models.res_partner import _tz_get

from odoo.addons.wb_voip.tools import geheimnis
from odoo.addons.wb_voip.tools.rechte import nur_voip_manager

from ..tools.adresse import url_ist_https
from .ansitel_api import AnsitelFehler, AnsitelZuVieleAnrufe
from .wb_voip_anruf import MAX_LINKEDID, zweig_ende

_logger = logging.getLogger(__name__)

# Gruppen, deren letzter Zweig später als jetzt − 60 s endet, laufen evtl. noch: nächster Lauf
CDR_RUHE = timedelta(seconds=60)
# Überlappung mit dem vorigen Lauf: die Anlage schreibt eine Zeile erst beim Auflegen, ein langes
# Gespräch erscheint also spät mit frühem ``calldate``. Doppelt Gelesenes ist harmlos (idempotent).
CDR_UEBERLAPPUNG = timedelta(hours=4)
# Erster Lauf ohne Stand (z. B. nach der Einrichtung): keine alten Anrufe importieren
CDR_ERSTES_FENSTER = timedelta(minutes=30)
# Höchstens so viel je Lauf; nach längerem Ausfall holen die folgenden Läufe Stück für Stück nach
CDR_MAX_FENSTER = timedelta(hours=6)
# Liefert die Anlage für ein Fenster zu viele Seiten, wird es halbiert, aber nicht unter diese Länge
CDR_MIN_FENSTER = timedelta(minutes=10)
# Veraltete Feldnamen (bis 19.0.2.x) -> Felder von wb_voip_anlagen
ALTE_NAMEN = {
    'ansitel_aktiv': 'adapter_aktiv',
    'ansitel_cdr_stand': 'abgleich_stand',
    'ansitel_cdr_ab': 'abgleich_ab',
    'ansitel_geraet_ids': 'geraet_ids',
    'ansitel_interne_ziele': 'interne_ziele',
}
# Fehler, nach denen Odoo den ganzen Lauf wiederholt: nie verschlucken
WIEDERHOLBAR = (errors.SerializationFailure, errors.DeadlockDetected, errors.LockNotAvailable,
                ConcurrencyError)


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

    @api.constrains('interne_ziele')
    def _check_ansitel_interne_ziele(self):
        Taste = self.env['wb.voip.taste']
        for anlage in self.sudo():
            for ziel in anlage._wb_voip_interne_ziele_liste():
                fehler = Taste._intern_format_fehler(ziel)
                if fehler:
                    raise ValidationError(self.env._(
                        'Additional internal targets (one number per line), "%(ziel)s": %(fehler)s',
                        ziel=ziel, fehler=fehler))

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
            self.env['wb.voip.ansitel']._aufruf(self, 'getpeer')
        except UserError as fehler:
            art, text = 'danger', str(fehler)
        else:
            art, text = 'success', self.env._("Connection to the PBX established.")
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
                liste = self.env['wb.voip.ansitel']._aufruf(anlage, 'getpeer').get('data') or []
            except AnsitelFehler as fehler:
                raise UserError(str(fehler)) from None
            if not isinstance(liste, list):
                raise UserError(self.env._("Ansitel sent an unintelligible response."))
            vorhanden = set(Geraet.with_context(active_test=False).search(
                [('anlage_id', '=', anlage.id)]).mapped('peer_name'))
            for peer in liste:
                if not isinstance(peer, dict):
                    continue
                peer_name = str(peer.get('peerName') or '').strip()[:128]
                if not peer_name or peer_name in vorhanden:
                    continue
                intern = str(peer.get('peerInternalCallerId') or '').strip()[:64]
                benutzer = Users.search([('wb_voip_anlage_id', '=', anlage.id),
                                         ('wb_voip_sip_benutzer', '=', peer_name)])
                if len(benutzer) != 1 and intern:
                    benutzer = Users.search([('wb_voip_anlage_id', '=', anlage.id),
                                             ('wb_voip_nebenstelle', '=', intern)])
                name = str(peer.get('peerDisplayName') or '').strip()[:128] or peer_name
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

    # --- Abgleich mit der Anrufliste (Cron) ---

    @api.model
    def _wb_voip_abgleich_alle(self):
        """Cron: synchronise every active Ansitel PBX with its call list.

        Runs without a licence: it only reads the call list and records calls, it switches
        nothing. A failure only affects its PBX (savepoint, log without token or numbers);
        retryable database errors propagate so that Odoo repeats the run.
        """
        anlagen = self.sudo().search([
            ('adapter_typ', '=', 'ansitel'), ('adapter_aktiv', '=', True), ('ansitel_api_url', '!=', False),
            ('ansitel_token_enc', '!=', False)])
        for anlage in anlagen:
            try:
                with self.env.cr.savepoint():
                    anlage._wb_voip_abgleich()
            except WIEDERHOLBAR:
                raise
            except Exception as fehler:  # noqa: BLE001 - eine Anlage darf die anderen nicht aufhalten
                _logger.warning("[wb_voip_ansitel] Abgleich: Anlage %s fehlgeschlagen (%s)",
                                anlage.id, type(fehler).__name__)

    def _wb_voip_abgleich(self):
        """Read the call list since the last state and align it per ``linkedid``.

        Window: from = max(state − 4 h, first start), to = min(now − 60 s, from + 6 h); without
        state the last 30 minutes, remembered as lower bound. Only groups with an incoming leg
        whose last leg ended by ``to``. A PBX error leaves the state; the next run catches up.
        The lower bound is stored only after the first successful read. Too many legs for the
        window: see ``_wb_voip_anrufliste_lesen``. The state never moves backwards.
        """
        Anruf = self.env['wb.voip.anruf'].sudo()
        for anlage in self.sudo():
            if not (anlage._ansitel_aktiv() and anlage.ansitel_api_url and anlage.ansitel_token_enc):
                continue
            jetzt = fields.Datetime.now()
            if anlage.abgleich_stand:
                von = anlage.abgleich_stand - CDR_UEBERLAPPUNG
                # nie vor den ersten Lauf: die Überlappung importierte sonst alte Anrufe
                if anlage.abgleich_ab:
                    von = max(von, anlage.abgleich_ab)
            else:
                von = jetzt - CDR_ERSTES_FENSTER
            bis = min(jetzt - CDR_RUHE, von + CDR_MAX_FENSTER)
            if bis <= von:
                continue
            try:
                zeilen, bis = anlage._wb_voip_anrufliste_lesen(von, bis)
            except AnsitelFehler as fehler:
                # feste Meldung ohne Token, URL und Rufnummern
                _logger.warning("[wb_voip_ansitel] Abgleich: Anlage %s nicht gelesen: %s",
                                anlage.id, fehler)
                continue
            if not anlage.abgleich_stand and not anlage.abgleich_ab:
                # erst nach dem ersten erfolgreichen Lesen: Beginn des Abgleichs merken
                anlage._wb_voip_stand_setzen('abgleich_ab', von)
            gruppen = {}
            for zeile in zeilen:
                lid = str(zeile.get('linkedid') or '').strip()[:MAX_LINKEDID]
                if lid:
                    gruppen.setdefault(lid, []).append(zeile)
            fehler_anzahl = geaendert = 0
            for zweige in gruppen.values():
                if not any(z.get('direction') == 'incoming' for z in zweige):
                    continue
                # endet ein Zweig nach ``bis``, kann die Gruppe unvollständig sein: nächster Lauf
                if max(zweig_ende(z) for z in zweige) > bis:
                    continue
                try:
                    with self.env.cr.savepoint():
                        geaendert += bool(Anruf._wb_voip_cdr_gruppe(anlage, zweige))
                except WIEDERHOLBAR:
                    raise
                except Exception as fehler:  # noqa: BLE001 - eine Gruppe hält den Lauf nicht auf
                    fehler_anzahl += 1
                    _logger.warning("[wb_voip_ansitel] Abgleich: Anruf der Anlage %s nicht "
                                    "abgeglichen (%s)", anlage.id, type(fehler).__name__)
            # nie hinter den alten Stand zurück
            stand = anlage.abgleich_stand
            anlage._wb_voip_stand_setzen('abgleich_stand', max(bis, stand) if stand else bis)
            _logger.log(logging.INFO if geaendert or fehler_anzahl else logging.DEBUG,
                        "[wb_voip_ansitel] Abgleich: Anlage %s, %s Anrufe, %s geändert, %s Fehler",
                        anlage.id, len(gruppen), geaendert, fehler_anzahl)

    def _wb_voip_anrufliste_lesen(self, von, bis):
        """Return ``(legs, to)`` of the window; shrink it while the PBX has too many legs.

        First the overlap is dropped (from = state), then the window is halved from there, down
        to ``CDR_MIN_FENSTER``. If even that overflows, the slice is given up (known loss): no
        legs, ``to`` of the smallest window so that the state advances, one error in the log.
        """
        self.ensure_one()
        Ansitel = self.env['wb.voip.ansitel']
        stand = self.abgleich_stand
        while True:
            try:
                return Ansitel._cdr_lesen(self, von, bis), bis
            except AnsitelZuVieleAnrufe:
                if stand and von < stand < bis:
                    von = stand  # erst die Überlappung weglassen
                    continue
                if bis - von <= CDR_MIN_FENSTER:
                    _logger.error("[wb_voip_ansitel] Abgleich: Anlage %s liefert auch für %s Minuten "
                                  "zu viele Anrufe, Fenster übersprungen", self.id,
                                  int((bis - von).total_seconds() // 60))
                    return [], bis
                bis = max(von + (bis - von) / 2, von + CDR_MIN_FENSTER)

    def _wb_voip_ansitel_sql_setzen(self, feld, wert):
        """Deprecated (until 19.0.2.x): use ``_wb_voip_stand_setzen``; old field names are mapped."""
        return self._wb_voip_stand_setzen(ALTE_NAMEN.get(feld, feld), wert)
