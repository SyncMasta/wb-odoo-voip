import logging
import re
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import SQL

from ..tools.adapter import WIEDERHOLBAR, AdapterFehler, AdapterZuVieleAnfragen

_logger = logging.getLogger(__name__)

# Felder, die _wb_voip_stand_setzen schreiben darf
STAND_FELDER = ('abgleich_stand', 'abgleich_ab')
# Gruppen, deren letzter Zweig später als jetzt − 60 s endet, laufen evtl. noch: nächster Lauf
ABGLEICH_RUHE = timedelta(seconds=60)
# Überlappung mit dem vorigen Lauf: die Anlage schreibt einen Anruf erst beim Auflegen, ein langes
# Gespräch erscheint also spät mit frühem Beginn. Doppelt Gelesenes ist harmlos (idempotent).
ABGLEICH_UEBERLAPPUNG = timedelta(hours=4)
# Erster Lauf ohne Stand (z. B. nach der Einrichtung): keine alten Anrufe importieren
ABGLEICH_ERSTES_FENSTER = timedelta(minutes=30)
# Höchstens so viel je Lauf; nach längerem Ausfall holen die folgenden Läufe Stück für Stück nach
ABGLEICH_MAX_FENSTER = timedelta(hours=6)
# Liefert die Anlage für ein Fenster zu viele Anrufe, wird es halbiert, aber nicht unter diese Länge
ABGLEICH_MIN_FENSTER = timedelta(minutes=10)

# Kennziffern (Anlagen ohne Schnittstelle): Ziffern, * und #, beginnend mit * oder # (ein Code ist nie
# eine Rufnummer, also auch nie eine Sondernummer), höchstens ein Platzhalter {ziel}, höchstens 32 Zeichen
KZ_PLATZHALTER = '{ziel}'
KZ_MUSTER = re.compile(r'[*#][0-9*#]*')
KZ_MAX = 32
# Felder der Kennziffern je Art: (an, aus); nur der An-Code der Weiterleitung trägt das Ziel
KZ_FELDER = {
    'weiterleitung': ('kz_weiterleitung_an', 'kz_weiterleitung_aus'),
    'anrufschutz': ('kz_anrufschutz_an', 'kz_anrufschutz_aus'),
    'anrufbeantworter': ('kz_ab_an', 'kz_ab_aus'),
}
KZ_ALLE = tuple(feld for paar in KZ_FELDER.values() for feld in paar)


def kz_fehler(code, mit_ziel=False):
    """Return a function ``env -> message`` if ``code`` is no valid feature code, else ``None``.

    Empty is valid (feature not used). ``mit_ziel``: the placeholder ``{ziel}`` must occur exactly
    once, otherwise it must not occur at all.
    """
    if not code:
        return None
    if len(code) > KZ_MAX:
        return lambda env: env._("at most %s characters.", KZ_MAX)
    anzahl = code.count(KZ_PLATZHALTER)
    if mit_ziel and anzahl != 1:
        return lambda env: env._("the placeholder {ziel} must occur exactly once.")
    if not mit_ziel and anzahl:
        return lambda env: env._("only the code for forwarding on may contain {ziel}.")
    if not KZ_MUSTER.fullmatch(code.replace(KZ_PLATZHALTER, '')):
        return lambda env: env._("only digits, * and # are allowed, and the code must start with * or #.")
    return None


class WbVoipAnlage(models.Model):
    _inherit = 'wb.voip.anlage'

    # Ohne Eintrag gibt es keinen Adapter; Adaptermodule ergänzen die Auswahl per ``selection_add``
    # mit ``ondelete='set null'``. Rechte wie die übrigen Felder der Anlage (Verwaltung der Anlagen).
    adapter_typ = fields.Selection(
        selection=[('kennziffern', 'Feature codes (no interface)')], string='PBX interface', copy=False,
        help="How quick keys and the call list are served for this PBX. Empty: no interface. 'Feature codes': "
             "the softphone dials the codes of the PBX (e.g. *72 + target); the PBX does not report the state.")
    # Einschalten nur Systemverwaltung: die Schnittstelle schaltet Weiterleitungen aller Nebenstellen
    adapter_aktiv = fields.Boolean(
        string='Interface active', copy=False, groups='base.group_system',
        help="Quick keys and call list reconciliation via the PBX interface.")
    # Stand und Beginn des Abgleichs: per SQL geschrieben (_wb_voip_stand_setzen), damit das
    # Schreibdatum (Schlüssel der Caches der Adapter) unberührt bleibt
    abgleich_stand = fields.Datetime(
        string='Call list reconciled until (UTC)', readonly=True, copy=False,
        groups='base.group_system',
        help="The call list is reconciled up to here; the next run starts 4 hours earlier.")
    abgleich_ab = fields.Datetime(
        string='Call list reconciled from (UTC)', readonly=True, copy=False,
        groups='base.group_system',
        help="Start of the first reconciliation; no run reads further back.")
    geraet_ids = fields.One2many('wb.voip.geraet', 'anlage_id', string='Devices')
    # Zusätzliche interne Weiterleitungsziele (Rufgruppen, Warteschlangen), die die Anlage nicht als
    # Nebenstelle meldet: nur Systemverwaltung, weil jede Weiterleitungstaste „intern“ darauf schalten kann
    interne_ziele = fields.Text(
        string='Additional internal targets', copy=False, groups='base.group_system',
        help="Ring groups or queues of this PBX that are allowed as internal call forwarding targets: one "
             "number per line, 2 to 6 digits. Extensions of the PBX are allowed without an entry.")

    # Kennziffern: nur Systemverwaltung, weil jeder Code von allen Nebenstellen gewählt wird
    kz_vorlage_id = fields.Many2one(
        'wb.voip.kennziffern.vorlage', string='Feature code template', copy=False, groups='base.group_system',
        help="Fills in the feature codes below from the manufacturer's documentation; check them against your "
             "PBX afterwards.")
    kz_weiterleitung_an = fields.Char(
        string='Code: forwarding on', copy=False, groups='base.group_system',
        help="Digits, * and #, starting with * or #, with the placeholder {ziel} exactly once for the target, "
             "e.g. *72{ziel}. At most 32 characters.")
    kz_weiterleitung_aus = fields.Char(string='Code: forwarding off', copy=False, groups='base.group_system')
    kz_anrufschutz_an = fields.Char(string='Code: do not disturb on', copy=False, groups='base.group_system')
    kz_anrufschutz_aus = fields.Char(string='Code: do not disturb off', copy=False, groups='base.group_system')
    kz_ab_an = fields.Char(string='Code: voicemail on', copy=False, groups='base.group_system')
    kz_ab_aus = fields.Char(string='Code: voicemail off', copy=False, groups='base.group_system')

    @api.onchange('kz_vorlage_id')
    def _onchange_kz_vorlage_id(self):
        """Fill in the codes of the chosen template (form only; nothing is written by itself)."""
        if self.kz_vorlage_id:
            for feld in KZ_ALLE:
                self[feld] = self.kz_vorlage_id[feld] or False

    @api.constrains(*KZ_ALLE)
    def _check_wb_voip_kennziffern(self):
        for anlage in self.sudo():
            for feld in KZ_ALLE:
                fehler = kz_fehler(anlage[feld], mit_ziel=feld == 'kz_weiterleitung_an')
                if fehler:
                    name = anlage._fields[feld].get_description(self.env)['string']
                    raise ValidationError(self.env._(
                        'Invalid feature code in "%(feld)s": %(fehler)s', feld=name, fehler=fehler(self.env)))

    def _wb_voip_adapter_typ_pruefen(self, vals):
        """Raise ``AccessError`` if a user without system right changes the interface type.

        The type decides which PBX interface switches the keys (like ``adapter_aktiv``, which only the
        system administration sets). Internal code running as superuser stays allowed.
        """
        if 'adapter_typ' not in vals or self.env.su or self.env.user._is_system():
            return
        neu = vals['adapter_typ'] or False
        if not self or any((anlage.adapter_typ or False) != neu for anlage in self.sudo()):
            raise AccessError(self.env._("Only system administrators may change the PBX interface."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('adapter_typ'):
                self.browse()._wb_voip_adapter_typ_pruefen(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._wb_voip_adapter_typ_pruefen(vals)
        return super().write(vals)

    def _wb_voip_adapter_modell(self):
        """Return ``{adapter_typ: model name}`` of the installed adapters (adapter modules extend it)."""
        return {'kennziffern': 'wb.voip.adapter.kennziffern'}

    def _wb_voip_adapter(self):
        """Return the adapter model (``wb.voip.adapter``) of this PBX or ``None`` without adapter."""
        self.ensure_one()
        modell = self._wb_voip_adapter_modell().get(self.adapter_typ)
        return self.env[modell] if modell else None

    def _wb_voip_interne_ziele_liste(self):
        """Return the additional internal targets of this PBX as a set of strings (sudo)."""
        self.ensure_one()
        return {zeile.strip() for zeile in (self.sudo().interne_ziele or '').splitlines()
                if zeile.strip()}

    def _wb_voip_stand_setzen(self, feld, wert):
        """Write state or start of the reconciliation by SQL.

        ``write`` would change ``write_date`` and with it the keys of the adapter caches, which
        would then expire on every run.
        """
        if feld not in STAND_FELDER:
            raise ValueError(feld)
        self.ensure_one()
        self.env.cr.execute(SQL('UPDATE wb_voip_anlage SET %s = %s WHERE id = %s',
                                SQL.identifier(feld), wert, self.id))
        self.invalidate_recordset([feld])

    @api.constrains('interne_ziele')
    def _check_wb_voip_interne_ziele(self):
        Taste = self.env['wb.voip.taste']
        for anlage in self.sudo():
            for ziel in anlage._wb_voip_interne_ziele_liste():
                fehler = Taste._intern_format_fehler(ziel)
                if fehler:
                    raise ValidationError(self.env._(
                        'Additional internal targets (one number per line), "%(ziel)s": %(fehler)s',
                        ziel=ziel, fehler=fehler))

    # --- Geräte ---

    def action_wb_voip_geraete_laden(self):
        """Create a device for every device the adapter of the PBX reports that is not in the table yet.

        Only the system administration (see ``_wb_voip_geraete_laden``). A PBX whose interface cannot
        list devices (no adapter or no capability ``geraete``) raises ``UserError``.
        """
        return self._wb_voip_geraete_laden()

    def _wb_voip_geraete_laden(self, adapter=None, titel=None):
        """Load the devices of every PBX in ``self`` and return a notification action.

        ``adapter``: adapter model to ask (``_geraete``); without one, the adapter of each PBX. The
        owner is the unique user of the PBX with that SIP user, else with that extension; existing
        devices (also archived ones) stay untouched. ``titel``: title of the notification.

        Deliberately ``_is_system()`` and not ``@nur_voip_benutzer``: stronger than the VoIP rights,
        because the owner assignment decides whose calls a device's calls are matched to.
        """
        if not self.env.user._is_system():
            raise AccessError(self.env._("Only system administrators may load devices."))
        # sudo nach der Prüfung: Geräte und fremde Benutzer liest/schreibt nur die Systemverwaltung
        Geraet = self.env['wb.voip.geraet'].sudo()
        Users = self.env['res.users'].sudo()
        neu = 0
        for anlage in self.sudo():
            quelle = adapter
            if quelle is None:
                # Adaptermodule geben ihren Adapter mit (Knopf am eigenen Reiter); sonst der der Anlage
                quelle = anlage._wb_voip_adapter()
                if quelle is None or 'geraete' not in quelle._faehigkeiten(anlage):
                    raise UserError(self.env._("The interface of PBX %s cannot load devices.", anlage.name))
            try:
                liste = quelle._geraete(anlage)
            except AdapterFehler as fehler:
                # fester, anzeigbarer Text des Adapters (ohne Zugangsdaten); keine verkettete Ausnahme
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
            'params': {'title': titel or self.env._("Devices"), 'type': 'success', 'sticky': False,
                       'message': self.env._("%s new devices created.", neu)},
        }

    # --- Abgleich mit der Anrufliste (Cron) ---

    def _wb_voip_abgleich_adapter(self):
        """Return the adapter of this PBX if it reconciles the call list (switched on, capability), else None."""
        self.ensure_one()
        anlage = self.sudo()
        adapter = anlage._wb_voip_adapter()
        if adapter is None or not anlage.adapter_aktiv or 'anrufliste' not in adapter._faehigkeiten(anlage):
            return None
        return adapter

    @api.model
    def _wb_voip_abgleich_alle(self):
        """Cron: reconcile every PBX whose adapter reads the call list.

        Runs without a licence: it only reads the call list and records calls, it switches
        nothing. A failure only affects its PBX (savepoint, log without credentials or numbers);
        retryable database errors propagate so that Odoo repeats the run. PBXs without adapter
        are skipped silently.
        """
        anlagen = self.sudo().search([('adapter_typ', '!=', False), ('adapter_aktiv', '=', True)])
        for anlage in anlagen:
            try:
                with self.env.cr.savepoint():
                    if anlage._wb_voip_abgleich_adapter() is not None:
                        anlage._wb_voip_abgleich()
            except WIEDERHOLBAR:
                raise
            except Exception as fehler:  # noqa: BLE001 - eine Anlage darf die anderen nicht aufhalten
                _logger.warning("[wb_voip_anlagen] Abgleich: Anlage %s fehlgeschlagen (%s)",
                                anlage.id, type(fehler).__name__)

    def _wb_voip_abgleich(self):
        """Read the call groups since the last state and align the calls of the involved users.

        Window: from = max(state − 4 h, first start), to = min(now − 60 s, from + 6 h); without
        state the last 30 minutes, remembered as lower bound. Only incoming groups that ended by
        ``to``. A PBX error leaves the state; the next run catches up. The lower bound is stored
        only after the first successful read. Too many calls for the window: see
        ``_wb_voip_anrufliste_lesen``. The state never moves backwards.
        """
        Anruf = self.env['wb.voip.anruf'].sudo()
        for anlage in self.sudo():
            if anlage._wb_voip_abgleich_adapter() is None:
                continue
            jetzt = fields.Datetime.now()
            if anlage.abgleich_stand:
                von = anlage.abgleich_stand - ABGLEICH_UEBERLAPPUNG
                # nie vor den ersten Lauf: die Überlappung importierte sonst alte Anrufe
                if anlage.abgleich_ab:
                    von = max(von, anlage.abgleich_ab)
            else:
                von = jetzt - ABGLEICH_ERSTES_FENSTER
            bis = min(jetzt - ABGLEICH_RUHE, von + ABGLEICH_MAX_FENSTER)
            if bis <= von:
                continue
            try:
                gruppen, bis = anlage._wb_voip_anrufliste_lesen(von, bis)
            except AdapterFehler as fehler:
                # feste Meldung des Adapters ohne Zugangsdaten und Rufnummern
                _logger.warning("[wb_voip_anlagen] Abgleich: Anlage %s nicht gelesen: %s",
                                anlage.id, fehler)
                continue
            if not anlage.abgleich_stand and not anlage.abgleich_ab:
                # erst nach dem ersten erfolgreichen Lesen: Beginn des Abgleichs merken
                anlage._wb_voip_stand_setzen('abgleich_ab', von)
            fehler_anzahl = geaendert = 0
            for gruppe in gruppen:
                try:
                    # Fremde Adapter: eine kaputte Gruppe wird übersprungen, der Stand rückt trotzdem vor
                    if gruppe.get('richtung') != 'eingehend':
                        continue
                    # endet die Gruppe nach ``bis``, kann sie unvollständig sein: nächster Lauf
                    if gruppe['ende'] > bis:
                        continue
                    with self.env.cr.savepoint():
                        geaendert += bool(Anruf._wb_voip_abgleich_gruppe(anlage, gruppe))
                except WIEDERHOLBAR:
                    raise
                except Exception as fehler:  # noqa: BLE001 - eine Gruppe hält den Lauf nicht auf
                    fehler_anzahl += 1
                    _logger.warning("[wb_voip_anlagen] Abgleich: Anruf der Anlage %s nicht "
                                    "abgeglichen (%s)", anlage.id, type(fehler).__name__)
            # nie hinter den alten Stand zurück
            stand = anlage.abgleich_stand
            anlage._wb_voip_stand_setzen('abgleich_stand', max(bis, stand) if stand else bis)
            _logger.log(logging.INFO if geaendert or fehler_anzahl else logging.DEBUG,
                        "[wb_voip_anlagen] Abgleich: Anlage %s, %s Anrufe, %s geändert, %s Fehler",
                        anlage.id, len(gruppen), geaendert, fehler_anzahl)

    def _wb_voip_anrufliste_lesen(self, von, bis):
        """Return ``(groups, to)`` of the window; shrink it while the PBX has too many calls.

        First the overlap is dropped (from = state), then the window is halved from there, down
        to ``ABGLEICH_MIN_FENSTER``. If even that overflows, the slice is given up (known loss): no
        groups, ``to`` of the smallest window so that the state advances, one error in the log.
        """
        self.ensure_one()
        adapter = self._wb_voip_adapter()
        stand = self.abgleich_stand
        while True:
            try:
                return list(adapter._anrufgruppen(self, von, bis)), bis
            except AdapterZuVieleAnfragen:
                if stand and von < stand < bis:
                    von = stand  # erst die Überlappung weglassen
                    continue
                if bis - von <= ABGLEICH_MIN_FENSTER:
                    _logger.error("[wb_voip_anlagen] Abgleich: Anlage %s liefert auch für %s Minuten "
                                  "zu viele Anrufe, Fenster übersprungen", self.id,
                                  int((bis - von).total_seconds() // 60))
                    return [], bis
                bis = max(von + (bis - von) / 2, von + ABGLEICH_MIN_FENSTER)
