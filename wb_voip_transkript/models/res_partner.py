from odoo import api, fields, models
from odoo.exceptions import AccessError

from odoo.addons.wb_voip.tools import serverfelder

from ..tools.schutz import geaenderte_felder

GRUPPE_MANAGER = 'wb_voip_transkript.group_wb_voip_transkript_manager'

# Einwilligungsstatus am Kontakt: Benutzer sehen ihn, ändern nur Manager (oder Servermethoden)
EINWILLIGUNG_FELDER = frozenset({
    'wb_voip_aufnahme_einwilligung', 'wb_voip_aufnahme_einwilligung_datum',
    'wb_voip_aufnahme_einwilligung_dokument', 'wb_voip_aufnahme_widerruf_am',
})
# Standardwerte beim Anlegen: res.users (_inherits) und copy() schicken sie mit
EINWILLIGUNG_STANDARD = {'wb_voip_aufnahme_einwilligung': 'nachfragen'}


class ResPartner(models.Model):
    _inherit = 'res.partner'

    # „Mündlich“ ist kein Dauerzustand, sondern ein Nachweis je Anruf
    wb_voip_aufnahme_einwilligung = fields.Selection(
        [('nachfragen', 'Ask'), ('schriftlich', 'Written'), ('abgelehnt', 'Refused')],
        string='Recording consent', default='nachfragen', copy=False)
    wb_voip_aufnahme_einwilligung_datum = fields.Date(string='Consent date', copy=False)
    wb_voip_aufnahme_einwilligung_dokument = fields.Many2one(
        'ir.attachment', string='Consent document', copy=False, ondelete='set null')
    wb_voip_aufnahme_widerruf_am = fields.Datetime(string='Consent revoked on', copy=False)

    def _wb_voip_einwilligung_darf(self):
        # Ein Benutzer könnte sonst per RPC „schriftlich“ setzen und damit ohne echte Einwilligung
        # aufnehmen; deshalb nur Manager, Servermethoden schreiben mit sudo nach eigener Prüfung
        return self.env.su or self.env.user.has_group(GRUPPE_MANAGER)

    def _wb_voip_einwilligung_verweigern(self):
        raise AccessError(self.env._("Only transcript managers change the recording consent."))

    @api.model_create_multi
    def create(self, vals_list):
        if not self._wb_voip_einwilligung_darf():
            for vals in vals_list:
                if any(vals[f] and vals[f] != EINWILLIGUNG_STANDARD.get(f)
                       for f in EINWILLIGUNG_FELDER & set(vals)):
                    self._wb_voip_einwilligung_verweigern()
            # default_<feld> aus dem RPC-Kontext würde nach der Prüfung gesetzt
            self = self.with_context(serverfelder.kontext_ohne_defaults(self.env, EINWILLIGUNG_FELDER))
        return super().create(vals_list)

    def write(self, vals):
        # Unveränderte Werte (Zusammenführen von Kontakten, Re-Import) sind keine Änderung
        if (EINWILLIGUNG_FELDER & set(vals) and not self._wb_voip_einwilligung_darf()
                and geaenderte_felder(self, vals, EINWILLIGUNG_FELDER)):
            self._wb_voip_einwilligung_verweigern()
        return super().write(vals)
