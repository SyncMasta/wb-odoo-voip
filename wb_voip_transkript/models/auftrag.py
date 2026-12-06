import hashlib
import hmac
import logging
import math
import secrets
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import SQL

from odoo.addons.wb_voip.tools import geheimnis, serverfelder

from . import MAX_DAUER_MIN_STANDARD, STUECK_S, UPLOAD_TOKEN_MIN

_logger = logging.getLogger(__name__)

# res_field der Tonstücke: es gibt bewusst kein Feld dieses Namens. ir.attachment gibt Anhänge mit
# res_field nur frei, wenn das Feld existiert und lesbar ist; so sieht nur der Systemadministrator
# die Stücke, nie ein Benutzer (Spec 6.7). Beim Löschen des Auftrags löscht das ORM sie per SQL mit.
STUECK_FELD = 'ton_stueck'
# Spuren: '0' eigenes Mikrofon, '1' Gegenstelle (Format „kanaele“), 'm' Mischung (Format „mix“)
SPUREN_JE_FORMAT = {'kanaele': frozenset({'0', '1'}), 'mix': frozenset({'m'})}
# Stücke über der Höchstdauer hinaus, die der Browser noch nachreichen darf (Takt nicht exakt)
FOLGE_PUFFER = 2
# Begründungen fürs Ende (Browser); gespeichert in ende_grund
ENDE_GRUENDE = ('aufgelegt', 'stopp', 'konferenz', 'uebergabe', 'zweite_leitung', 'max_dauer', 'upload_fehler')
# Ende durch den Server: Tab geschlossen oder abgestürzt, seit Minuten kein Stück (nicht vom Browser)
GRUND_ABBRUCH = 'abbruch'
# Enden, nach denen das Gespräch weiterging oder Ton fehlt: Ergebnis als Teilaufnahme kennzeichnen
# (Spec 9.5, 12). „aufgelegt“ und „stopp“ (Wunsch des Benutzers) sind keine Teilaufnahme.
TEIL_GRUENDE = frozenset({GRUND_ABBRUCH, 'max_dauer', 'upload_fehler', 'konferenz', 'uebergabe', 'zweite_leitung'})
# Zustände, aus denen ein Widerruf alles löscht; nach „angewendet“ gilt die Löschung über den Kontakt
WIDERRUF_ERLAUBT = ('einwilligung', 'aufnahme', 'hochgeladen', 'gesendet', 'transkribiert',
                    'zusammengefasst', 'abgebrochen', 'fehler')


def ist_ganzzahl(wert):
    """Return True for an ``int`` that is not a ``bool``."""
    return isinstance(wert, int) and not isinstance(wert, bool)


def token_hash(token):
    """Return the SHA-256 (hex) of an upload token; only the hash is stored."""
    return hashlib.sha256(token.encode()).hexdigest()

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
    # Aktivitäten nur für Hinweise an Transkript-Manager (Fehler, Löschen beim Anbieter)
    _inherit = ['mail.thread', 'mail.activity.mixin']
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
        'upload_token_hash', 'upload_bis', 'webhook_token_hash', 'kosten_minuten', 'ende_grund',
        'widerruf_token_hash',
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
    # Warum die Aufnahme endete (Browser oder Server); Teilaufnahmen kennzeichnet das Ergebnis
    ende_grund = fields.Selection(
        [('aufgelegt', 'Call ended'), ('stopp', 'Stopped by the user'), ('konferenz', 'Conference started'),
         ('uebergabe', 'Call transferred'), ('zweite_leitung', 'Second line'),
         ('max_dauer', 'Maximum length reached'), ('upload_fehler', 'Upload failed'),
         (GRUND_ABBRUCH, 'No audio received (browser closed)')], string='End of recording', copy=False)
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
    # Hash desselben Tokens für den Widerruf: bleibt nach dem Ende der Aufnahme gültig, bis das Ergebnis
    # angewendet ist, damit ein Widerruf auch ohne gültige Sitzung ankommt (Review M-3)
    widerruf_token_hash = fields.Char(string='Revocation token hash', groups='base.group_system', copy=False)
    webhook_token_hash = fields.Char(string='Webhook token hash', groups='base.group_system')

    kosten_minuten = fields.Float(string='Billed minutes')

    _anbieter_extern_eindeutig = models.UniqueIndex(
        '(anbieter_id, extern_id)', "This external ID already exists for the provider.")
    # Rückhalt zur Zeilensperre beim Start: je Anruf und Benutzer höchstens eine offene Aufnahme
    _offene_aufnahme_eindeutig = models.UniqueIndex(
        "(anruf_id, user_id) WHERE art = 'gespraech' AND zustand IN ('einwilligung', 'aufnahme')",
        "There is already a running recording for this call.")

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

    # --- Aufnahme: Einstellungen je Anbieter ---

    @api.model
    def _format_fuer(self, anbieter):
        """Return the recording format for ``anbieter``: the adapter's ``_aufnahmeformat``, else
        ``'kanaele'`` (two mono tracks, exact speaker separation)."""
        adapter = anbieter._adapter()
        if adapter is not None and hasattr(adapter, '_aufnahmeformat'):
            return adapter._aufnahmeformat(anbieter)
        return 'kanaele'

    @api.model
    def _max_dauer_min_fuer(self, anbieter):
        """Return the longest recording in minutes for ``anbieter`` (company setting; adapters may
        lower it to their limit)."""
        # sudo: Einstellung der Firma (Feldgruppe Manager), nur eine Zahl
        minuten = anbieter.company_id.sudo().wb_voip_transkript_max_dauer_min or MAX_DAUER_MIN_STANDARD
        adapter = anbieter._adapter() if len(anbieter) == 1 else None
        grenze = adapter._max_dauer_min(anbieter) if adapter is not None else None
        return min(minuten, grenze) if grenze else minuten

    def _hoechste_folge(self):
        """Return the highest accepted chunk number of this job."""
        self.ensure_one()
        return math.ceil(self._max_dauer_min_fuer(self.anbieter_id) * 60 / STUECK_S) + FOLGE_PUFFER

    def _neues_upload_token(self):
        """Store the hash of a fresh upload token (old token invalid) and return the token."""
        self.ensure_one()
        token = secrets.token_urlsafe(32)
        self.sudo().write({
            'upload_token_hash': token_hash(token),
            'widerruf_token_hash': token_hash(token),
            'upload_bis': fields.Datetime.now() + timedelta(minutes=UPLOAD_TOKEN_MIN),
        })
        return token

    def _upload_token_gueltig(self, token):
        """Return True if ``token`` is the current, unexpired upload token of this job."""
        self.ensure_one()
        # sudo: der Hash ist nur für Administratoren lesbar; verglichen wird nur auf dem Server
        gespeichert = self.sudo().upload_token_hash
        if not gespeichert or not self.upload_bis or self.upload_bis < fields.Datetime.now():
            return False
        return hmac.compare_digest(gespeichert, token_hash(token))

    # --- Zugriff des Aufnehmenden ---

    def _sperren(self):
        """Lock the job row until the end of the transaction and reload it."""
        self.ensure_one()
        # Echtes UPDATE statt SELECT … FOR UPDATE: unter REPEATABLE READ sähe ein wartender
        # paralleler Aufruf (gleiches Stück doppelt) sonst den alten Snapshot; so scheitert er mit
        # einem Serialisierungsfehler und Odoo wiederholt ihn mit frischem Stand.
        self.env.cr.execute(SQL(
            "UPDATE wb_voip_transkript_auftrag SET write_date = write_date WHERE id = %s", self.id))
        self.invalidate_recordset()

    @api.model
    def _eigener_auftrag(self, auftrag_id):
        """Return the caller's own job ``auftrag_id`` locked and with sudo, else raise ``AccessError``.

        Only the recording user may end or revoke; managers see other jobs through the rules but
        neither end nor revoke them here.
        """
        if not ist_ganzzahl(auftrag_id):
            raise UserError(self.env._("Invalid recording."))
        # sudo: auch ohne Transkript-Rolle soll der Aufnehmende widerrufen können; Besitzer und Firma
        # werden direkt danach geprüft
        auftrag = self.sudo().browse(auftrag_id).exists()
        if (not auftrag or auftrag.user_id != self.env.user
                or auftrag.company_id not in self.env.user.company_ids):
            raise AccessError(self.env._("This is not your recording."))
        auftrag._sperren()
        return auftrag

    # --- Stücke ---

    def _stueck_domain(self):
        return [('res_model', '=', self._name), ('res_id', '=', self.id), ('res_field', '=', STUECK_FELD)]

    @api.model
    def _stueck_annehmen(self, auftrag_id, token, folge, spur, daten):
        """Store one encrypted audio chunk of the caller's recording; return the HTTP status.

        200 stored or already there (same number again), 400 invalid number or track, 403 not the
        caller's job or wrong/expired token, 409 job not recording, 503 encryption key missing.
        Never logs content or token.
        """
        if not (ist_ganzzahl(auftrag_id) and ist_ganzzahl(folge) and isinstance(token, str)
                and isinstance(daten, bytes)):
            return 400
        # sudo: Auftrag zum Prüfen lesen; ohne Besitz gibt es nur 403, ohne zu verraten, ob er existiert
        auftrag = self.sudo().browse(auftrag_id).exists()
        if (not auftrag or auftrag.user_id != self.env.user
                or auftrag.company_id not in self.env.user.company_ids):
            return 403
        # Stücke eines Auftrags nacheinander: Doppel und Lückenliste bleiben stimmig
        auftrag._sperren()
        if auftrag.zustand != 'aufnahme':
            return 409
        if not auftrag._upload_token_gueltig(token):
            return 403
        if (spur not in SPUREN_JE_FORMAT.get(auftrag.format or 'kanaele', ())
                or not 0 <= folge <= auftrag._hoechste_folge()):
            return 400
        # sudo: Tonstücke sind für Benutzer unsichtbar (siehe STUECK_FELD); Aufrufer oben geprüft
        Anhang = self.env['ir.attachment'].sudo()
        name = '%s-%05d' % (spur, folge)
        if Anhang.search_count(auftrag._stueck_domain() + [('name', '=', name)], limit=1):
            return 200
        try:
            fernet = geheimnis.pruefen(self.env)
        except UserError:
            _logger.warning("[wb_voip_transkript] Auftrag %s: WB_VOIP_FERNET_KEY fehlt, Stück abgewiesen",
                            auftrag.id)
            return 503
        Anhang.create({
            'name': name, 'type': 'binary', 'mimetype': 'application/octet-stream',
            'res_model': self._name, 'res_id': auftrag.id, 'res_field': STUECK_FELD,
            'raw': fernet.encrypt(daten),
        })
        auftrag._stuecke_zaehlen()
        return 200

    def _stueck_folgen(self):
        """Return ``{spur: set of chunk numbers}`` of the stored chunks."""
        self.ensure_one()
        folgen = {}
        # sudo: siehe STUECK_FELD; gelesen werden nur die Namen
        for zeile in self.env['ir.attachment'].sudo().search_read(self._stueck_domain(), ['name']):
            spur, _strich, nummer = zeile['name'].partition('-')
            folgen.setdefault(spur, set()).add(int(nummer))
        return folgen

    def _dauer_berechnen(self):
        """Return the recorded length in seconds: between the full chunks and the started last
        one, refined by the time from the start to the last chunk."""
        self.ensure_one()
        folgen = self._stueck_folgen()
        if not folgen:
            return 0
        anzahl = max(max(nummern) + 1 for nummern in folgen.values())
        ende = self.letztes_stueck_am or fields.Datetime.now()
        verstrichen = (ende - self.create_date).total_seconds() if self.create_date else anzahl * STUECK_S
        return int(min(anzahl * STUECK_S, max(verstrichen, (anzahl - 1) * STUECK_S, 1)))

    def _stuecke_zaehlen(self):
        """Update the chunk count, the gap list and the time of the last chunk."""
        self.ensure_one()
        folgen = self._stueck_folgen()
        fehlend = set()
        for nummern in folgen.values():
            fehlend |= set(range(max(nummern))) - nummern
        self.sudo().write({
            'stuecke': sum(len(nummern) for nummern in folgen.values()),
            'luecken': ','.join(str(nummer) for nummer in sorted(fehlend)) or False,
            'letztes_stueck_am': fields.Datetime.now(),
        })

    def _stuecke_loeschen(self):
        """Delete all audio of this job: chunks and the assembled audio file."""
        self.ensure_one()
        # sudo: Ton ist für Benutzer unsichtbar; der Aufrufer wurde geprüft
        anhaenge = self.env['ir.attachment'].sudo().search(self._stueck_domain())
        anhaenge |= self.sudo().ton_attachment_id
        anhaenge.unlink()

    # --- Ende und Widerruf ---

    def _aufnahme_beenden(self, grund):
        """End the recording: ``hochgeladen`` and trigger sending, or ``abgebrochen`` without audio.
        ``grund`` is stored (``ende_grund``); the revocation token stays valid."""
        self.ensure_one()
        zustand = 'hochgeladen' if self.stuecke else 'abgebrochen'
        # sudo: Serverfelder; der Aufrufer wurde geprüft (_eigener_auftrag bzw. Cron)
        auftrag = self.sudo()
        auftrag.write({'zustand': zustand, 'upload_token_hash': False, 'upload_bis': False,
                       'dauer_sek': auftrag._dauer_berechnen(), 'ende_grund': grund})
        text = self.env._("Recording ended: %s", self._ende_text(grund))
        hinweise = auftrag._teilaufnahme_hinweise()
        if hinweise:
            text = ' '.join([text] + hinweise)
        auftrag.message_post(body=text, subtype_xmlid='mail.mt_note')
        if zustand == 'hochgeladen':
            # Nach dem Commit wacht der Cron auf (ir.cron.trigger, Benachrichtigung erst beim Commit)
            self.env.ref('wb_voip_transkript.cron_senden').sudo()._trigger()
        self._status_melden()

    def _status_melden(self):
        """Tell the recording user's browser tabs the state of this job (bus
        ``wb_voip_transkript/status``): only call id, job id and state, never audio, text or numbers."""
        self.ensure_one()
        # sudo: Besitzer des Auftrags lesen, um seine Tabs zu benachrichtigen
        auftrag = self.sudo()
        if auftrag.user_id and auftrag.anruf_id:
            auftrag.user_id._bus_send('wb_voip_transkript/status', {
                'anruf_id': auftrag.anruf_id.id, 'auftrag_id': auftrag.id, 'zustand': auftrag.zustand})

    def _ende_text(self, grund):
        """Return the translated text for the end reason ``grund`` (one of ``ENDE_GRUENDE``)."""
        texte = {
            'aufgelegt': self.env._("call ended"),
            'stopp': self.env._("stopped by the user"),
            'konferenz': self.env._("conference started"),
            'uebergabe': self.env._("call transferred"),
            'zweite_leitung': self.env._("second line"),
            'max_dauer': self.env._("maximum length reached"),
            'upload_fehler': self.env._("upload of the audio failed"),
            GRUND_ABBRUCH: self.env._("no audio received for several minutes (browser closed?)"),
        }
        return texte[grund]

    def _teilaufnahme_hinweise(self):
        """Return the notices for a partial recording (translated, without content): the recording
        ended before the call (``TEIL_GRUENDE``) and/or chunks are missing. Empty if complete."""
        self.ensure_one()
        hinweise = []
        if self.ende_grund in TEIL_GRUENDE:
            hinweise.append(self.env._("Partial recording (%s): the rest is not included.",
                                       self._ende_text(self.ende_grund)))
        if self.luecken:
            hinweise.append(self.env._("Parts of the recording are missing."))
        return hinweise

    def _widerruf_token_gueltig(self, token):
        """Return True if ``token`` is the revocation token of this job: the last upload token of the
        recording, kept (as hash) until the result is applied. A revoked job keeps it, so that a
        repeated revocation is answered as done."""
        self.ensure_one()
        # sudo: der Hash ist nur für Administratoren lesbar; verglichen wird nur auf dem Server
        gespeichert = self.sudo().widerruf_token_hash
        if not gespeichert or not isinstance(token, str):
            return False
        return hmac.compare_digest(gespeichert, token_hash(token))

    @api.model
    def _widerruf_per_token(self, auftrag_id, token):
        """Revoke job ``auftrag_id`` with its revocation token, without a valid session (e.g. the
        session expired or the user logged out in another tab while recording, review M-3).

        Returns the HTTP status: 200 revoked (also if it already was), 403 unknown job or wrong
        token (never tells which), 409 result already applied, 400 invalid input. Never logs the
        token.
        """
        if not (ist_ganzzahl(auftrag_id) and isinstance(token, str) and 0 < len(token) <= 128):
            return 400
        # sudo (technischer Superuser): öffentlicher Aufruf ohne gültige Sitzung; berechtigt allein
        # das geheime Token dieses Auftrags, geprüft direkt danach in konstanter Zeit
        auftrag = self.with_user(api.SUPERUSER_ID).browse(auftrag_id).exists()
        if not auftrag or not auftrag._widerruf_token_gueltig(token):
            return 403
        if auftrag.zustand == 'widerrufen':
            return 200
        if auftrag.zustand not in WIDERRUF_ERLAUBT:
            return 409
        try:
            auftrag._widerrufen()
        except UserError:
            # inzwischen angewendet (unter der Sperre erneut geprüft)
            return 409
        auftrag.message_post(body=self.env._("Consent revoked by the recording user."),
                             subtype_xmlid='mail.mt_note')
        return 200

    def _widerrufen(self, nachweis_markieren=True):
        """Revoke the consent of this job: delete audio and results, mark the consent record.

        The consent record itself stays (proof, Art. 17(3)(e) GDPR). Audio already sent is deleted
        at the provider (cron) or, if the provider cannot delete, the transcript managers are asked
        to do it by hand. ``nachweis_markieren=False``: same deletion without a revocation (erasure
        request, retention period); the consent record then keeps no revocation date.
        """
        self.ensure_one()
        # wie die übrigen Servermethoden: Zeile sperren, damit kein Cron parallel sendet
        self._sperren()
        if self.zustand == 'widerrufen':
            return
        if self.zustand not in WIDERRUF_ERLAUBT:
            raise UserError(self.env._(
                "The result has already been applied. Please ask a transcript manager to delete it."))
        jetzt = fields.Datetime.now()
        # sudo: Ton und Ergebnis löschen, Serverfelder; der Aufrufer wurde geprüft
        auftrag = self.sudo()
        auftrag._stuecke_loeschen()
        auftrag.transkript_attachment_id.unlink()
        auftrag.write({
            'zustand': 'widerrufen', 'upload_token_hash': False, 'upload_bis': False,
            'ton_geloescht_am': jetzt, 'stuecke': 0, 'luecken': False,
            'zusammenfassung': False, 'aufgaben_json': False,
            'ergebnis_roh': False, 'naechster_versuch': False, 'webhook_token_hash': False,
        })
        if auftrag.extern_id:
            auftrag._anbieter_daten_entfernen()
        if nachweis_markieren and auftrag.einwilligung_id and not auftrag.einwilligung_id.widerrufen_am:
            auftrag.einwilligung_id.write({'widerrufen_am': jetzt})
        auftrag._status_melden()
