from odoo import fields, models

from .res_partner import GRUPPE_MANAGER


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    # Firmenwerte (res.company); Datum und Benutzer der Häkchen setzt der Server
    wb_voip_transkript_avv_bestaetigt = fields.Boolean(
        related='company_id.wb_voip_transkript_avv_bestaetigt', readonly=False, groups=GRUPPE_MANAGER)
    wb_voip_transkript_avv_am = fields.Date(
        related='company_id.wb_voip_transkript_avv_am', groups=GRUPPE_MANAGER)
    wb_voip_transkript_avv_user_id = fields.Many2one(
        related='company_id.wb_voip_transkript_avv_user_id', groups=GRUPPE_MANAGER)
    wb_voip_transkript_dsfa_bestaetigt = fields.Boolean(
        related='company_id.wb_voip_transkript_dsfa_bestaetigt', readonly=False, groups=GRUPPE_MANAGER)
    wb_voip_transkript_dsfa_am = fields.Date(
        related='company_id.wb_voip_transkript_dsfa_am', groups=GRUPPE_MANAGER)
    wb_voip_transkript_dsfa_user_id = fields.Many2one(
        related='company_id.wb_voip_transkript_dsfa_user_id', groups=GRUPPE_MANAGER)
    wb_voip_transkript_betriebsrat = fields.Selection(
        related='company_id.wb_voip_transkript_betriebsrat', readonly=False, groups=GRUPPE_MANAGER)
    wb_voip_transkript_betriebsrat_am = fields.Date(
        related='company_id.wb_voip_transkript_betriebsrat_am', groups=GRUPPE_MANAGER)
    wb_voip_transkript_betriebsrat_user_id = fields.Many2one(
        related='company_id.wb_voip_transkript_betriebsrat_user_id', groups=GRUPPE_MANAGER)
    wb_voip_transkript_datenschutz_url = fields.Char(
        related='company_id.wb_voip_transkript_datenschutz_url', readonly=False, groups=GRUPPE_MANAGER)
    wb_voip_transkript_ansage_text = fields.Html(
        related='company_id.wb_voip_transkript_ansage_text', readonly=False, groups=GRUPPE_MANAGER)
    wb_voip_transkript_ansage_fassung = fields.Integer(
        related='company_id.wb_voip_transkript_ansage_fassung', groups=GRUPPE_MANAGER)
    wb_voip_transkript_ansage_audio = fields.Binary(
        related='company_id.wb_voip_transkript_ansage_audio', readonly=False, groups=GRUPPE_MANAGER)
    wb_voip_transkript_aufbewahrung_monate = fields.Integer(
        related='company_id.wb_voip_transkript_aufbewahrung_monate', readonly=False, groups=GRUPPE_MANAGER)
    wb_voip_transkript_ton_frist_h = fields.Integer(
        related='company_id.wb_voip_transkript_ton_frist_h', readonly=False, groups=GRUPPE_MANAGER)
    wb_voip_transkript_max_dauer_min = fields.Integer(
        related='company_id.wb_voip_transkript_max_dauer_min', readonly=False, groups=GRUPPE_MANAGER)
    wb_voip_transkript_aufgaben_automatisch = fields.Boolean(
        related='company_id.wb_voip_transkript_aufgaben_automatisch', readonly=False, groups=GRUPPE_MANAGER)
    wb_voip_transkript_woerterbuch = fields.Text(
        related='company_id.wb_voip_transkript_woerterbuch', readonly=False, groups=GRUPPE_MANAGER)
    wb_voip_transkript_besondere_kategorien = fields.Boolean(
        related='company_id.wb_voip_transkript_besondere_kategorien', readonly=False, groups=GRUPPE_MANAGER)
    wb_voip_transkript_anbieter_id = fields.Many2one(
        related='company_id.wb_voip_transkript_anbieter_id', readonly=False, groups=GRUPPE_MANAGER)
    wb_voip_transkript_zusammenfasser_id = fields.Many2one(
        related='company_id.wb_voip_transkript_zusammenfasser_id', readonly=False, groups=GRUPPE_MANAGER)
