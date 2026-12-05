from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from ..models import PRODUKT_CODE
from ..tools import lizenz
from ..tools.lizenz import lizenz_erforderlich
from ..tools.rechte import nur_voip_benutzer

NICHT_SPEICHERN = 'nicht_speichern'


class WbVoipZuordnen(models.TransientModel):
    _name = 'wb.voip.zuordnen'
    _description = 'WB VoIP: Assign phone number to a contact'

    anruf_id = fields.Many2one(
        'wb.voip.anruf', string='Call', required=True, ondelete='cascade')
    nummer = fields.Char(string='Phone number', compute='_compute_nummer')
    partner_id = fields.Many2one('res.partner', string='Contact')
    feld = fields.Selection(
        selection='_selection_feld', string='Save number in', default='phone',
        required=True)
    ersetzen = fields.Boolean(
        string='Replace', help="Overwrite an existing number in the chosen field.")

    @api.depends('anruf_id')
    def _compute_nummer(self):
        # Nur die Nummer eines eigenen Anrufs (der Zugriff auf ``anruf_id`` läuft sonst über sudo)
        for assistent in self:
            anruf = assistent.anruf_id.sudo()
            assistent.nummer = (anruf.nummer or False) \
                if anruf and anruf.user_id == self.env.user else False

    @api.model
    def _selection_feld(self):
        """Return the phone fields of the contact (labels from the fields) plus "do not save"."""
        Partner = self.env['res.partner']
        auswahl = [(name, Partner._fields[name]._description_string(self.env))
                   for name in Partner._wb_voip_nummernfelder()]
        return auswahl + [(NICHT_SPEICHERN, self.env._("Do not save"))]

    # --- Schutz: nur eigene Anrufe ---

    def _anruf_pruefen(self, anruf):
        """Raise unless ``anruf`` is the caller's own call."""
        if not anruf:
            raise UserError(self.env._("The call is missing."))
        anruf._wb_voip_eigener()

    @api.model
    def default_get(self, fields_list):
        werte = super().default_get(fields_list)
        if werte.get('anruf_id'):
            self._anruf_pruefen(self.env['wb.voip.anruf'].browse(werte['anruf_id']))
        return werte

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('anruf_id'):
                self._anruf_pruefen(self.env['wb.voip.anruf'].browse(vals['anruf_id']))
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('anruf_id') and not self.env.su:
            self._anruf_pruefen(self.env['wb.voip.anruf'].browse(vals['anruf_id']))
        return super().write(vals)

    # --- Aktion ---

    @nur_voip_benutzer
    # Nachbearbeitung: bei zu kleinem Paket nur für laufende oder kürzlich beendete Anrufe
    @lizenz_erforderlich(
        PRODUKT_CODE, begonnenes=lambda assistent: lizenz.anruf_nachbearbeitbar(assistent.anruf_id))
    def action_zuordnen(self):
        """Assign the call (and its log) to the contact; optionally save the number there.

        Runs as the caller: the call must be the caller's own, the contact readable.
        The number is stored as entered, only if the caller may write that field of
        the contact; otherwise the assignment still happens and a warning is returned.
        """
        self.ensure_one()
        anruf = self.anruf_id
        self._anruf_pruefen(anruf)
        partner = self.partner_id
        if not partner:
            raise UserError(self.env._("Please choose a contact."))
        if not partner.has_access('read'):
            raise AccessError(self.env._("You are not allowed to read this contact."))
        nummer = anruf.sudo().nummer
        gespeichert = True
        if self.feld != NICHT_SPEICHERN and nummer:
            if self.feld not in partner._wb_voip_nummernfelder():
                raise UserError(self.env._("Invalid field."))
            feld = partner._fields[self.feld]
            if partner.has_access('write') and partner._has_field_access(feld, 'write'):
                vorhanden = partner[self.feld]
                if vorhanden and vorhanden.strip() != nummer.strip() and not self.ersetzen:
                    raise UserError(self.env._(
                        'The field is already in use. Tick "Replace" or choose another field.'))
                anruf._wb_voip_partner_setzen(partner)
                if vorhanden != nummer:
                    partner.write({self.feld: nummer})
                return {'type': 'ir.actions.act_window_close'}
            gespeichert = False
        anruf._wb_voip_partner_setzen(partner)
        if not gespeichert:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'type': 'warning',
                    'message': self.env._(
                        "Assigned. The number was not saved on the contact (no write permission)."),
                    'next': {'type': 'ir.actions.act_window_close'},
                },
            }
        return {'type': 'ir.actions.act_window_close'}
