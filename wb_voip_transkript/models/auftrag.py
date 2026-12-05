from odoo import api, fields, models
from odoo.exceptions import AccessError

from odoo.addons.wb_voip.tools import serverfelder

ZUSTAENDE = [
    ('einwilligung', 'Consent'),
    ('aufnahme', 'Recording'),
    ('hochgeladen', 'Uploaded'),
    ('gesendet', 'Sent'),
    ('transkribiert', 'Transcribed'),
    ('zusammengefasst', 'Summarised'),
    ('angewendet', 'Applied'),
    ('abgebrochen', 'Cancelled'),
    ('widerrufen', 'Revoked'),
    ('fehler', 'Error'),
]


class WbVoipTranskriptAuftrag(models.Model):
    """Transcription job of one recorded call or dictation.

    Users change only ``zusammenfassung``; every other field is written by server methods after
    checking the caller (pattern of ``wb.voip.anruf``).
    """

    _name = 'wb.voip.transkript.auftrag'
    _description = 'WB VoIP Transcripts: Job'
    _inherit = ['mail.thread']
    _order = 'create_date desc, id desc'

    # Nur der Server darf diese Felder ändern (siehe create/write). Die Servermethoden prüfen den
    # Aufrufer und schreiben danach per sudo(); ein Kontext-Schlüssel würde nicht reichen, weil
    # Clients per RPC beliebigen Kontext mitschicken können.
    _WB_VOIP_NUR_SERVER = (
        'anruf_id', 'protokoll_id', 'user_id', 'partner_id', 'company_id', 'res_model', 'res_id',
        'art', 'quelle', 'anbieter_id', 'zusammenfasser_id', 'extern_id', 'einwilligung_id',
        'zustand', 'versuche', 'naechster_versuch', 'fehler_text',
        'dauer_sek', 'kanaele', 'stuecke', 'format', 'luecken', 'letztes_stueck_am',
        'ton_attachment_id', 'ton_geloescht_am',
        'transkript_attachment_id', 'aufgaben_json', 'angewendet_am',
        'upload_token_hash', 'upload_bis', 'webhook_token_hash', 'kosten_minuten',
    )

    # --- Verknüpfungen ---
    anruf_id = fields.Many2one(
        'wb.voip.anruf', string='Call', index='btree_not_null', ondelete='set null')
    protokoll_id = fields.Many2one(
        'wb.voip.protokoll', string='Call log', index='btree_not_null', ondelete='set null')
    user_id = fields.Many2one(
        'res.users', string='User', required=True, index=True, ondelete='cascade',
        default=lambda self: self.env.user)
    partner_id = fields.Many2one('res.partner', string='Contact', ondelete='set null')
    company_id = fields.Many2one(
        'res.company', string='Company', required=True, index=True,
        default=lambda self: self.env.company)
    res_model = fields.Char(string='Record model')
    res_id = fields.Many2oneReference(string='Record', model_field='res_model')

    art = fields.Selection(
        [('gespraech', 'Call'), ('diktat', 'Dictation')], string='Type', required=True)
    quelle = fields.Selection([('browser', 'Browser')], string='Source', required=True,
                              default='browser')
    anbieter_id = fields.Many2one(
        'wb.voip.transkript.anbieter', string='Transcription provider', ondelete='restrict')
    zusammenfasser_id = fields.Many2one(
        'wb.voip.transkript.anbieter', string='Summary provider', ondelete='restrict')
    # Kennung beim Anbieter, eindeutig je Anbieter (Index unten)
    extern_id = fields.Char(string='External ID', copy=False)
    # Nachweis darf nicht verschwinden, solange der Auftrag besteht
    einwilligung_id = fields.Many2one(
        'wb.voip.transkript.einwilligung', string='Consent record', ondelete='restrict')

    # --- Ablauf ---
    zustand = fields.Selection(
        ZUSTAENDE, string='State', required=True, default='einwilligung', index=True,
        tracking=True)
    versuche = fields.Integer(string='Attempts')
    naechster_versuch = fields.Datetime(string='Next attempt', index='btree_not_null')
    # ohne Inhalte und ohne Rufnummern
    fehler_text = fields.Char(string='Error')

    # --- Ton ---
    dauer_sek = fields.Integer(string='Duration (s)')
    kanaele = fields.Integer(string='Channels')
    stuecke = fields.Integer(string='Chunks')
    format = fields.Selection(
        [('kanaele', 'Separate channels'), ('mix', 'Mixed')], string='Recording format')
    # Folgenummern fehlender Stücke, kommagetrennt
    luecken = fields.Char(string='Missing chunks')
    letztes_stueck_am = fields.Datetime(string='Last chunk at')
    # Ton nur für den Server (verschlüsselt, nie öffentlich); Benutzer sehen nicht einmal die ID
    ton_attachment_id = fields.Many2one(
        'ir.attachment', string='Audio', ondelete='set null', groups='base.group_system')
    ton_geloescht_am = fields.Datetime(string='Audio deleted on')

    # --- Ergebnis ---
    transkript_attachment_id = fields.Many2one(
        'ir.attachment', string='Transcript', ondelete='set null')
    zusammenfassung = fields.Html(string='Summary')
    aufgaben_json = fields.Text(string='Tasks (JSON)')
    angewendet_am = fields.Datetime(string='Applied on')

    # --- Tokens nur als Hash ---
    upload_token_hash = fields.Char(string='Upload token hash', groups='base.group_system')
    upload_bis = fields.Datetime(string='Upload allowed until')
    webhook_token_hash = fields.Char(string='Webhook token hash', groups='base.group_system')

    kosten_minuten = fields.Float(string='Billed minutes')

    _anbieter_extern_eindeutig = models.UniqueIndex(
        '(anbieter_id, extern_id)', "This external ID already exists for the provider.")

    # --- Schutz der Serverfelder ---

    @api.model
    def _wb_voip_nur_server(self):
        """Return the server-only field names; extensions add theirs through ``super()``."""
        return self._WB_VOIP_NUR_SERVER

    def _wb_voip_pruefen(self, vals):
        # AccessError statt UserError (serverfelder.pruefen): es geht um ein fehlendes Recht
        gesperrt = serverfelder.gesperrte_felder(vals, self._wb_voip_nur_server())
        if gesperrt:
            raise AccessError(self.env._("Only the server sets these fields: %s",
                                         ', '.join(gesperrt)))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                self._wb_voip_pruefen(vals)
            self = self.with_context(
                serverfelder.kontext_ohne_defaults(self.env, self._wb_voip_nur_server()))
        # Systemmeldungen ohne Follower: niemand bekommt Mails zu Aufträgen
        return super(WbVoipTranskriptAuftrag, self.with_context(
            mail_create_nosubscribe=True, mail_create_nolog=True)).create(vals_list)

    def write(self, vals):
        if not self.env.su:
            self._wb_voip_pruefen(vals)
        return super().write(vals)
