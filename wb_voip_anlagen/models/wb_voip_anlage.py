from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.tools import SQL

# Felder, die _wb_voip_stand_setzen schreiben darf
STAND_FELDER = ('abgleich_stand', 'abgleich_ab')


class WbVoipAnlage(models.Model):
    _inherit = 'wb.voip.anlage'

    # Ohne Eintrag gibt es keinen Adapter; Adaptermodule ergänzen die Auswahl per ``selection_add``
    # mit ``ondelete='set null'``. Rechte wie die übrigen Felder der Anlage (Verwaltung der Anlagen).
    adapter_typ = fields.Selection(
        selection=[], string='PBX interface', copy=False,
        help="How quick keys and the call list are served for this PBX. Empty: no interface.")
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
        return {}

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

    @api.model
    def _wb_voip_abgleich_alle(self):
        """Cron: reconcile every PBX with its call list.

        Without an adapter there is nothing to reconcile; adapter modules implement the run.
        """
        return None
