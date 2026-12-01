import logging

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.tools import SQL

_logger = logging.getLogger(__name__)


class ResUsers(models.Model):
    _inherit = 'res.users'

    # Nebenstelle an der Anlage: VoIP-Administratoren lesen sie, setzen darf sie nur die
    # Systemverwaltung (siehe write/create): wer sie setzt, schaltet Weiterleitungen dieser Nebenstelle.
    # Nicht für den Benutzer selbst lesbar: der Zustand der Tasten verrät sie nicht.
    wb_voip_nebenstelle = fields.Char(
        string='PBX extension', copy=False, groups='wb_voip.group_wb_voip_manager',
        help="Internal number or device name on the PBX, e.g. 100. Without an extension there are no "
             "quick keys.")
    # Wie ein Geheimnis geschützt: die Feldgruppe sperrt alle anderen, der Benutzer selbst
    # liest und schreibt die Nummer über SELF_READABLE/SELF_WRITEABLE
    wb_voip_handy = fields.Char(
        string='My mobile phone', copy=False, groups='base.group_system',
        help='Target of the "Own mobile phone" call forwarding key, e.g. +49 30 23125 101.')
    # Wo die Tastenleiste erscheint; der Benutzer stellt sie selbst ein (wirkt nach dem Neuladen).
    # Präferenz wie wb_voip_fenster_*: Feldgruppe system, eigene Werte über SELF_READABLE/SELF_WRITEABLE
    wb_voip_tastenleiste = fields.Selection(
        [('softphone', 'In the softphone'), ('rand', 'On the right edge'), ('beide', 'Softphone and edge')],
        string='Show quick keys', default='softphone', required=True, copy=False, groups='base.group_system',
        help="Where the quick keys for call forwarding, Do not disturb and voicemail appear. The change "
             "takes effect after reloading the page.")

    # Nicht ``_wb_voip_nebenstelle_eindeutig``: so heißt schon der Index des Kerns (SIP-Benutzer)
    _wb_voip_nebenstelle_je_anlage = models.UniqueIndex(
        '(wb_voip_anlage_id, wb_voip_nebenstelle) '
        'WHERE wb_voip_anlage_id IS NOT NULL AND wb_voip_nebenstelle IS NOT NULL',
        'The PBX extension is already assigned on this PBX.')

    @property
    def SELF_READABLE_FIELDS(self):
        return super().SELF_READABLE_FIELDS + ['wb_voip_handy', 'wb_voip_tastenleiste']

    @property
    def SELF_WRITEABLE_FIELDS(self):
        return super().SELF_WRITEABLE_FIELDS + ['wb_voip_handy', 'wb_voip_tastenleiste']

    def _wb_voip_session_wert(self):
        """Return the bar placement for the browser session, or False without a phone setup.

        Only the placement string (no credentials); False keeps the bar away for users
        without WB VoIP.
        """
        if len(self) != 1 or not self._wb_voip_session_aktiv():
            return False
        return self.sudo().wb_voip_tastenleiste or 'softphone'

    @staticmethod
    def _wb_voip_anlagen_bereinigen(vals):
        """Strip extension and mobile so that the stored value is the checked one."""
        for feld in ('wb_voip_nebenstelle', 'wb_voip_handy'):
            if feld in vals and (not vals[feld] or isinstance(vals[feld], str)):
                vals[feld] = (vals[feld] or '').strip() or False
        return vals

    def _wb_voip_nebenstelle_fehler(self):
        return AccessError(self.env._("Only system administrators may set the PBX extension."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._wb_voip_anlagen_bereinigen(vals)
        mit_nebenstelle = [vals for vals in vals_list if vals.get('wb_voip_nebenstelle')]
        if mit_nebenstelle and not self.env.user._is_system():
            raise self._wb_voip_nebenstelle_fehler()
        benutzer = super().create(vals_list)
        if mit_nebenstelle:
            _logger.info("[wb_voip_anlagen] Nebenstelle gesetzt: Benutzer %s durch Benutzer %s",
                         benutzer.filtered(lambda u: u.sudo().wb_voip_nebenstelle).ids, self.env.uid)
        return benutzer

    def write(self, vals):
        self._wb_voip_anlagen_bereinigen(vals)
        # Nur echte Änderungen zählen (das Formular schickt unveränderte Werte nicht, andere evtl. schon)
        geaendert = self.browse()
        if 'wb_voip_nebenstelle' in vals:
            neu = vals['wb_voip_nebenstelle'] or False
            geaendert = self.sudo().filtered(lambda u: (u.wb_voip_nebenstelle or False) != neu)
            if geaendert and not self.env.user._is_system():
                raise self._wb_voip_nebenstelle_fehler()
        # Wer ohne Systemrecht die Anlage wechselt, nimmt die Nebenstelle (und Zugangsdaten der Adapter)
        # nicht mit: dieselbe Nummer kann an der neuen Anlage jemand anderem gehören
        if 'wb_voip_anlage_id' in vals and not self.env.user._is_system():
            neu = self._wb_voip_wert(vals['wb_voip_anlage_id'])
            wechsel = self.sudo().filtered(lambda u: (u.wb_voip_anlage_id.id or False) != neu)
            if wechsel:
                self._wb_voip_anlage_loesen(wechsel)
        ergebnis = super().write(vals)
        if geaendert:
            # Nur Kennungen ins Log, keine Nummern
            _logger.info("[wb_voip_anlagen] Nebenstelle geändert: Benutzer %s durch Benutzer %s",
                         geaendert.ids, self.env.uid)
        return ergebnis

    @api.model
    def _wb_voip_loesen_spalten(self):
        """Return the ``res_users`` columns cleared when a user leaves the PBX without system rights.

        Adapter modules add their per-user credentials through ``super()``.
        """
        return ['wb_voip_nebenstelle']

    @api.model
    def _wb_voip_anlage_loesen(self, benutzer):
        """Clear extension and adapter credentials of ``benutzer`` (sudo) before a PBX change.

        Per SQL and before the actual write, so the uniqueness check at the new PBX does not
        see the old extension; the guard for the extension does not apply (nothing is set).
        """
        spalten = self._wb_voip_loesen_spalten()
        benutzer.flush_recordset(spalten)
        mit_nebenstelle = benutzer.filtered('wb_voip_nebenstelle')
        self.env.cr.execute(SQL(
            "UPDATE res_users SET %s WHERE id IN %s",
            SQL(', ').join(SQL('%s = NULL', SQL.identifier(spalte)) for spalte in spalten),
            tuple(benutzer.ids)))
        benutzer.invalidate_recordset(spalten)
        if mit_nebenstelle:
            _logger.info("[wb_voip_anlagen] Anlagenwechsel ohne Systemrecht: Nebenstelle von Benutzer %s "
                         "gelöscht (durch Benutzer %s)", mit_nebenstelle.ids, self.env.uid)

    # Nicht ``_check_wb_voip_nebenstelle``: so heißt die Prüfung des SIP-Benutzers im Kern (würde sie ersetzen)
    @api.constrains('wb_voip_anlage_id', 'wb_voip_nebenstelle')
    def _check_wb_voip_anlagen_nebenstelle(self):
        for benutzer in self.sudo():
            if not benutzer.wb_voip_anlage_id or not benutzer.wb_voip_nebenstelle:
                continue
            # Ohne Flush suchen: sonst schlägt der Unique-Index vor dieser Meldung an
            self.env.cr.execute(SQL(
                "SELECT 1 FROM res_users WHERE id != %s AND wb_voip_anlage_id = %s"
                " AND wb_voip_nebenstelle = %s LIMIT 1",
                benutzer.id, benutzer.wb_voip_anlage_id.id, benutzer.wb_voip_nebenstelle))
            if self.env.cr.fetchone():
                raise ValidationError(self.env._(
                    "The PBX extension %s is already assigned on this PBX.",
                    benutzer.wb_voip_nebenstelle))
