from odoo import fields, models


class WbVoipAnlage(models.Model):
    _inherit = 'wb.voip.anlage'

    # Ohne Eintrag gibt es keinen Adapter; Adaptermodule ergänzen die Auswahl per ``selection_add``
    # mit ``ondelete='set null'``. Rechte wie die übrigen Felder der Anlage (Verwaltung der Anlagen).
    adapter_typ = fields.Selection(
        selection=[], string='PBX interface', copy=False,
        help="How quick keys and the call list are served for this PBX. Empty: no interface.")

    def _wb_voip_adapter_modell(self):
        """Return ``{adapter_typ: model name}`` of the installed adapters (adapter modules extend it)."""
        return {}

    def _wb_voip_adapter(self):
        """Return the adapter model (``wb.voip.adapter``) of this PBX or ``None`` without adapter."""
        self.ensure_one()
        modell = self._wb_voip_adapter_modell().get(self.adapter_typ)
        return self.env[modell] if modell else None
