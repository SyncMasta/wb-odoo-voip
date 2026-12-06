from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

from ..tools.schutz import geaenderte_felder
from .res_partner import GRUPPE_MANAGER

# Freigabe und Einweisung ändert nur der Transkript-Manager über wb_voip_transkript_freigabe_setzen,
# auch nicht die Benutzerverwaltung ohne Transkript-Rolle
FREIGABE_FELDER = frozenset({'wb_voip_transkript_freigabe', 'wb_voip_transkript_einweisung_am'})


class ResUsers(models.Model):
    _inherit = 'res.users'

    # Bewusst nicht in SELF_WRITEABLE_FIELDS: der Benutzer gibt sich die Aufnahme nicht selbst frei
    wb_voip_transkript_freigabe = fields.Boolean(
        string='Call recording allowed', copy=False,
        help='The user may record and transcribe calls. Requires a documented briefing.')
    wb_voip_transkript_einweisung_am = fields.Date(
        string='Briefed on', copy=False,
        help='Date of the briefing on consent and data protection for call recording.')

    @api.constrains('wb_voip_transkript_freigabe', 'wb_voip_transkript_einweisung_am')
    def _check_wb_voip_transkript_freigabe(self):
        for benutzer in self:
            if benutzer.wb_voip_transkript_freigabe and not benutzer.wb_voip_transkript_einweisung_am:
                raise ValidationError(self.env._(
                    "Call recording can only be allowed after a briefing (enter its date)."))

    def _wb_voip_transkript_freigabe_verweigern(self):
        raise AccessError(self.env._(
            "Only transcript managers set the call recording release, under Transcripts › User releases."))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                if any(vals[f] for f in FREIGABE_FELDER & set(vals)):
                    self._wb_voip_transkript_freigabe_verweigern()
            # default_<feld> aus dem RPC-Kontext würde nach der Prüfung gesetzt
            self = self.with_context({k: v for k, v in self.env.context.items()
                                      if not (k.startswith('default_') and k[8:] in FREIGABE_FELDER)})
        return super().create(vals_list)

    def write(self, vals):
        # Unveränderte Werte (Formular, Re-Import) sind keine Änderung
        if (not self.env.su and FREIGABE_FELDER & set(vals)
                and geaenderte_felder(self, vals, FREIGABE_FELDER)):
            self._wb_voip_transkript_freigabe_verweigern()
        return super().write(vals)

    @nur_voip_benutzer
    def wb_voip_transkript_freigabe_setzen(self, an, einweisung_am=False):
        """Allow (``an``) or withdraw call recording for the users in ``self``.

        Transcript managers only. Targets must be active internal users of the manager's allowed
        companies. Allowing needs a briefing date (given here or already stored).

        :param bool an: allow (``True``) or withdraw (``False``)
        :param einweisung_am: date of the briefing (``date`` or ``YYYY-MM-DD``), optional
        :return: ``True``
        """
        if not self.env.user.has_group(GRUPPE_MANAGER):
            raise AccessError(self.env._("For transcript managers only."))
        if not isinstance(an, bool):
            raise ValidationError(self.env._("Invalid value for the release."))
        datum = fields.Date.to_date(einweisung_am) if einweisung_am else False
        if datum and datum > fields.Date.context_today(self):
            raise ValidationError(self.env._("The briefing date cannot be in the future."))
        # sudo: Status der Zielbenutzer lesen, auch archivierte; geprüft wird gleich danach
        ziele = self.sudo().with_context(active_test=False)
        erlaubt = self.env.user.company_ids
        if any(benutzer.share or not benutzer.active or benutzer.company_id not in erlaubt
               for benutzer in ziele):
            raise AccessError(self.env._(
                "The release can only be set for active internal users of your companies."))
        werte = {'wb_voip_transkript_freigabe': an}
        if datum:
            werte['wb_voip_transkript_einweisung_am'] = datum
        # sudo: res.users schreibt sonst nur die Benutzerverwaltung, und die Feldsperre lässt nur
        # den Superuser durch; Gruppe des Aufrufers und Zielbenutzer sind oben geprüft
        ziele.write(werte)
        return True
