"""Webhook intake of a call list (spec 7.8): mapping, intake log and the creation of leads."""
import hashlib
import hmac
import json
import logging
import secrets
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import ConcurrencyError, ValidationError
from odoo.fields import Domain
from odoo.tools import SQL, email_normalize, plaintext2html

from odoo.addons.wb_voip.tools.nummer import e164
from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer
from odoo.addons.wb_voip_skript.models.frage import KEY_MUSTER

from .crm_lead import EINWILLIGUNG_ARTEN, FIRMEN_ARTEN, MAX_NACHWEIS, MAX_TEXT

_logger = logging.getLogger(__name__)

GRUPPE_MANAGER = 'wb_voip_kampagne.group_manager'
ROUTE = '/wb_voip/kampagne/eingang/'
TECHNIK_XMLID = 'wb_voip_kampagne.benutzer_eingang'
# Ziele der Feldzuordnung; ohne Zuordnung gilt das Eingangsfeld gleichen Namens
ZIELE = [
    ('vorname', 'First name'),
    ('nachname', 'Last name'),
    ('name', 'Name'),
    ('telefon', 'Phone'),
    ('email', 'Email'),
    ('firma', 'Company'),
    ('einwilligung_art', 'Consent type'),
    ('einwilligung_text', 'Consent wording'),
    ('einwilligung_zeit', 'Consent date'),
    ('utm_source', 'UTM source'),
    ('utm_campaign', 'UTM campaign'),
    ('notiz', 'Note'),
]
# Ziel „Skript-Frage“: belegt die Antwort einer Frage im Gesprächsskript vor (nur mit Zuordnung, kein
# Feld gleichen Namens); der Wert bleibt zusätzlich bei den Angaben des Eingangs für die Verwalter
ZIEL_SKRIPT = 'skript_frage'
ZIELE_ZUORDNUNG = ZIELE + [(ZIEL_SKRIPT, 'Script question')]
MAX_FELDNAME = 64
MAX_SCHLUESSEL = 128
# Längen je Ziel; Freitexte länger, alles andere kurz (Namen, Nummern, UTM)
MAX_WERT = 200
MAX_EMAIL = 254
MAX_NOTIZ = 10000
MAX_LAENGE = {'notiz': MAX_NOTIZ, 'einwilligung_text': MAX_TEXT, 'email': MAX_EMAIL}
# Nicht zugeordnete Felder bei den Angaben des Eingangs (K53): je Wert und insgesamt begrenzt
MAX_ZUSATZ_WERT = 500
MAX_ZUSATZ = 4000
# Nie zu den Angaben des Eingangs: Idempotenzschlüssel des Absenders
NIE_ZUSATZ = frozenset({"id"})
# Rate-Limit je Minute (Spec 7.8); zählt auch abgelehnte Anfragen
FENSTER_S = 60
GRENZE_LISTE = 60
GRENZE_IP = 20
AUFBEWAHRUNG_TAGE = 30
LOESCH_STAPEL = 1000
# Einwilligungszeit aus der Zukunft gilt nicht (Uhrabweichung des Absenders bis hierhin geduldet)
ZUKUNFT_TOLERANZ = timedelta(minutes=5)
ERGEBNISSE = [('angenommen', 'Accepted'), ('dublette', 'Duplicate'), ('abgelehnt', 'Rejected')]


def geheimnis_hash(geheimnis):
    """Return the SHA-256 (hex) of a webhook secret; only this hash is stored."""
    return hashlib.sha256(geheimnis.encode()).hexdigest()


def ip_hash(env, ip):
    """Return HMAC-SHA256 of the client IP keyed with ``database.secret``; the IP is never stored."""
    # sudo: Systemparameter liest nur der Server; der Schlüssel verlässt ihn nie
    schluessel = env['ir.config_parameter'].sudo().get_param('database.secret') or ''
    return hmac.new(schluessel.encode(), (ip or '').encode(), hashlib.sha256).hexdigest()


def _zeit_lesen(text, jetzt):
    """Return ``text`` (ISO 8601 or Unix seconds) as naive UTC; ``jetzt`` if missing, invalid or future.

    Times without zone count as UTC.
    """
    text = (text or '').strip()
    if not text:
        return jetzt
    try:
        wert = datetime.fromisoformat(text)
    except ValueError:
        try:
            wert = datetime.fromtimestamp(float(text), tz=timezone.utc)
        except (ValueError, OverflowError, OSError):
            return jetzt
    if wert.tzinfo:
        wert = wert.astimezone(timezone.utc).replace(tzinfo=None)
    if wert > jetzt + ZUKUNFT_TOLERANZ or wert.year < 2000:
        return jetzt
    return wert.replace(microsecond=0)


class WbVoipKampagneEingang(models.Model):
    """One webhook request of a call list (accepted, duplicate or rejected); kept 30 days."""

    _name = 'wb.voip.kampagne.eingang'
    _description = 'Webhook intake'
    _order = 'zeit desc, id desc'

    liste_id = fields.Many2one(
        'wb.voip.kampagne.liste', string='Call list', required=True, index=True, ondelete='cascade',
        readonly=True)
    company_id = fields.Many2one(related='liste_id.company_id', store=True, index=True)
    zeit = fields.Datetime(string='Received', required=True, default=fields.Datetime.now, index=True,
                           readonly=True)
    ergebnis = fields.Selection(ERGEBNISSE, string='Result', required=True, readonly=True)
    lead_id = fields.Many2one('crm.lead', string='Opportunity', ondelete='set null', readonly=True)
    # HMAC der IP (Rate-Limit je IP über alle Worker), nie die IP selbst
    ip_hash = fields.Char(string='IP hash', index=True, readonly=True)
    # Idempotenzschlüssel des Absenders (Header Idempotency-Key oder Feld id)
    schluessel = fields.Char(string='Idempotency key', readonly=True)

    _schluessel_eindeutig = models.UniqueIndex(
        '(liste_id, schluessel) WHERE schluessel IS NOT NULL',
        "This idempotency key was already used for this call list.")

    @api.model
    def _protokollieren(self, liste, ergebnis, ip, jetzt, schluessel=None, lead_id=None):
        """Insert an intake row; return its id, or ``None`` if ``schluessel`` exists for the list.

        ``ON CONFLICT`` instead of ORM ``create`` with a caught unique violation: a second request
        with the same key waits for the first and then inserts nothing, without aborting the
        transaction or logging a failed statement.
        """
        self.env.cr.execute(SQL(
            """
            INSERT INTO %(tabelle)s (liste_id, company_id, zeit, ergebnis, lead_id, ip_hash, schluessel,
                                     create_uid, create_date, write_uid, write_date)
            VALUES (%(liste)s, %(firma)s, %(zeit)s, %(ergebnis)s, %(lead)s, %(ip)s, %(schluessel)s,
                    %(uid)s, %(zeit)s, %(uid)s, %(zeit)s)
            ON CONFLICT (liste_id, schluessel) WHERE schluessel IS NOT NULL DO NOTHING
            RETURNING id
            """,
            tabelle=SQL.identifier(self._table), liste=liste.id, firma=liste.company_id.id, zeit=jetzt,
            ergebnis=ergebnis, lead=lead_id, ip=ip, schluessel=schluessel, uid=self.env.uid))
        zeile = self.env.cr.fetchone()
        self.invalidate_model()
        return zeile[0] if zeile else None

    @api.model
    def _ergebnis_setzen(self, eingang_id, ergebnis, lead_id):
        self.env.cr.execute(SQL(
            "UPDATE %s SET ergebnis = %s, lead_id = %s WHERE id = %s",
            SQL.identifier(self._table), ergebnis, lead_id, eingang_id))
        self.invalidate_model()

    @api.model
    def _zu_viele(self, liste, ip, jetzt):
        """Return whether the list or the IP reached its limit in the last minute (all workers)."""
        seit = jetzt - timedelta(seconds=FENSTER_S)
        # sudo: Zählung des Servers vor jeder Verarbeitung, unabhängig von Leserechten
        Eingang = self.sudo()
        return (Eingang.search_count([('liste_id', '=', liste.id), ('zeit', '>=', seit)], limit=GRENZE_LISTE)
                >= GRENZE_LISTE
                or Eingang.search_count([('ip_hash', '=', ip), ('zeit', '>=', seit)], limit=GRENZE_IP)
                >= GRENZE_IP)

    @api.model
    def _cron_aufraeumen(self):
        """Delete intake rows older than 30 days, in batches; commits per batch only in a cron."""
        im_cron = bool(self.env.context.get('ir_cron_progress_id'))
        # sudo: Cron des Servers über alle Firmen; löscht nur, was die Aufbewahrung überschritten hat
        modell = self.sudo()
        domain = [('zeit', '<', fields.Datetime.now() - timedelta(days=AUFBEWAHRUNG_TAGE))]
        geloescht = 0
        while True:
            stapel = modell.search(domain, limit=LOESCH_STAPEL, order='id')
            if not stapel:
                break
            anzahl = len(stapel)
            stapel.unlink()
            geloescht += anzahl
            if im_cron:
                rest = modell.search_count(domain)
                if self.env['ir.cron']._commit_progress(anzahl, remaining=rest) <= 0:
                    break
        if geloescht:
            _logger.info("Webhook-Eingänge: %s alte Einträge gelöscht", geloescht)


class WbVoipKampagneWebhookFeld(models.Model):
    """Maps a field of the incoming request to a lead value (one row per incoming field)."""

    _name = 'wb.voip.kampagne.webhook_feld'
    _description = 'Webhook field mapping'
    _order = 'sequence, id'

    liste_id = fields.Many2one(
        'wb.voip.kampagne.liste', string='Call list', required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(related='liste_id.company_id', store=True, index=True)
    sequence = fields.Integer(string='Sequence', default=10)
    eingangsfeld = fields.Char(string='Incoming field', required=True, size=MAX_FELDNAME)
    ziel = fields.Selection(ZIELE_ZUORDNUNG, string='Target', required=True)
    # Ohne size: Odoo kürzte sonst still, die Prüfung meldet zu lange Keys
    frage_key = fields.Char(
        string='Question key',
        help='Key of the question in the call script whose answer the incoming value suggests '
             '(target "Script question"). Never suggested for special-category questions.')

    _feld_eindeutig = models.UniqueIndex(
        '(liste_id, eingangsfeld)', "Each incoming field can be mapped only once per call list.")

    @api.constrains('eingangsfeld')
    def _check_eingangsfeld(self):
        for feld in self:
            name = feld.eingangsfeld or ''
            if not name.strip() or name != name.strip() or len(name) > MAX_FELDNAME:
                raise ValidationError(self.env._(
                    "The incoming field must be 1 to 64 characters without leading or trailing spaces."))

    @api.constrains('ziel', 'frage_key')
    def _check_frage_key(self):
        for feld in self:
            if feld.ziel == ZIEL_SKRIPT and not KEY_MUSTER.fullmatch(feld.frage_key or ''):
                raise ValidationError(self.env._(
                    'Target "Script question" needs the key of the question (1 to 40 characters a-z, '
                    '0-9 and _, starting with a letter).'))
            if feld.ziel != ZIEL_SKRIPT and feld.frage_key:
                raise ValidationError(self.env._("A question key is only used with the target \"Script question\"."))


class WbVoipKampagneWebhookUrl(models.TransientModel):
    """Shows a freshly generated webhook URL once; the record is never saved (value from context)."""

    _name = 'wb.voip.kampagne.webhook_url'
    _description = 'Webhook URL'

    url = fields.Char(string='Webhook URL', readonly=True)


class WbVoipKampagneListe(models.Model):
    _inherit = 'wb.voip.kampagne.liste'

    webhook_aktiv = fields.Boolean(string='Webhook active', copy=False, groups=GRUPPE_MANAGER)
    # Nur der Hash; das Geheimnis zeigt der Assistent genau einmal
    webhook_hash = fields.Char(string='Webhook secret hash', copy=False, index='btree_not_null',
                               groups='base.group_system')
    webhook_gesetzt = fields.Boolean(
        string='Webhook URL generated', compute='_compute_webhook_gesetzt', groups=GRUPPE_MANAGER)
    webhook_zuordnung_ids = fields.One2many(
        'wb.voip.kampagne.webhook_feld', 'liste_id', string='Webhook fields', copy=True,
        groups=GRUPPE_MANAGER)
    webhook_einwilligung_standard = fields.Selection(
        EINWILLIGUNG_ARTEN, string='Consent without information', required=True, default='keine',
        groups=GRUPPE_MANAGER,
        help='Consent type used when a request sends no or no valid consent type. Company types '
             '(existing customer, presumed B2B) only apply to companies; otherwise "None".')

    def _compute_webhook_gesetzt(self):
        # sudo: Manager sehen nur, ob ein Hash existiert, nie den Hash selbst
        for liste in self:
            liste.webhook_gesetzt = bool(liste.sudo().webhook_hash)

    @nur_voip_benutzer
    def action_webhook_neu(self):
        """Generate a new secret (the old URL stops working) and show the URL once."""
        self.ensure_one()
        self._nur_manager()
        geheimnis = secrets.token_urlsafe(32)
        # sudo: das Hash-Feld ist nur für Systemadministratoren; Manager-Recht ist oben geprüft
        self.sudo().write({'webhook_hash': geheimnis_hash(geheimnis), 'webhook_aktiv': True})
        _logger.info("Webhook Liste %s: neues Geheimnis erzeugt", self.id)
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Webhook URL"),
            'res_model': 'wb.voip.kampagne.webhook_url',
            'view_mode': 'form',
            'target': 'new',
            # Nur im Kontext, nie gespeichert: der Assistent wird nicht gesichert
            'context': {'default_url': f'{self.get_base_url()}{ROUTE}{geheimnis}'},
        }

    # ------------------------------------------------------------------ Eingang (nach Geheimnisprüfung)

    def _webhook_quellen(self):
        """Return ``{ziel: [incoming field names]}``; without a mapping the field named like the target."""
        self.ensure_one()
        quellen = defaultdict(list)
        for feld in self.webhook_zuordnung_ids:
            quellen[feld.ziel].append(feld.eingangsfeld)
        return {ziel: quellen.get(ziel) or [ziel] for ziel, _bezeichnung in ZIELE}

    def _webhook_werte(self, daten):
        """Return ``{ziel: text}`` from the request fields using the list's mapping (cut to length)."""
        self.ensure_one()
        werte = {}
        for ziel, namen in self._webhook_quellen().items():
            for name in namen:
                wert = (daten.get(name) or '').strip()
                if wert:
                    werte[ziel] = wert[:MAX_LAENGE.get(ziel, MAX_WERT)]
                    break
        return werte

    def _webhook_vorbelegung(self, daten):
        """Return ``{question key: text}`` for the script from fields mapped to "Script question"."""
        self.ensure_one()
        vorbelegung = {}
        for feld in self.webhook_zuordnung_ids.filtered(lambda f: f.ziel == ZIEL_SKRIPT):
            wert = daten.get(feld.eingangsfeld)
            wert = wert.strip() if isinstance(wert, str) else ''
            if wert and feld.frage_key not in vorbelegung:
                vorbelegung[feld.frage_key] = wert[:MAX_ZUSATZ_WERT]
        return vorbelegung

    def _webhook_vorbelegung_merken(self, lead, daten):
        """Store the script suggestions of a submission at the lead's entry in this list.

        A later submission replaces the values per question. Read only by the server
        (``wb.voip.skript.lauf._wb_voip_vorbelegung`` when the agent starts the script).
        """
        self.ensure_one()
        # Ohne Skript der Liste gibt es nichts vorzubelegen (Datensparsamkeit)
        vorbelegung = self._webhook_vorbelegung(daten) if self.skript_id else {}
        if not vorbelegung:
            return
        # sudo: Einträge pflegt der Server; der technische Benutzer liest sie nicht. Nur Einträge, die noch
        # angerufen werden (übergebene, erschöpfte und entfernte brauchen keine Vorschläge)
        for eintrag in self.env['wb.voip.kampagne.eintrag'].sudo().search(
                [('liste_id', '=', self.id), ('lead_id', '=', lead.id),
                 ('zustand', 'in', ('offen', 'in_arbeit', 'wiedervorlage'))]):
            eintrag.vorbelegung = dict(eintrag.vorbelegung or {}, **vorbelegung)

    def _webhook_zusatz(self, daten):
        """Return the unmapped request fields as ``Feld: Wert`` lines (K53), cut per value and in total."""
        self.ensure_one()
        genutzt = set(NIE_ZUSATZ)
        for namen in self._webhook_quellen().values():
            genutzt.update(namen)
        zeilen, laenge = [], 0
        for name, wert in daten.items():
            wert = (wert or '').strip()
            if name in genutzt or not wert:
                continue
            zeile = f'{name}: {wert[:MAX_ZUSATZ_WERT]}'
            if laenge + len(zeile) > MAX_ZUSATZ:
                break
            zeilen.append(zeile)
            laenge += len(zeile) + 1
        return '\n'.join(zeilen)

    def _webhook_angaben(self, werte, daten):
        """Return note and unmapped fields as plain text (K53), or ``''``."""
        return '\n\n'.join(filter(None, [werte.get('notiz'), self._webhook_zusatz(daten)]))

    def _webhook_nachweis(self, daten):
        """Return the request fields as evidence text without the note (may hold Art. 9 data)."""
        self.ensure_one()
        notizfelder = set(self._webhook_quellen()['notiz'])
        roh = {name: wert for name, wert in sorted(daten.items()) if name not in notizfelder}
        return json.dumps(roh, ensure_ascii=False)[:MAX_NACHWEIS]

    def _webhook_einwilligung(self, angabe, ist_firma):
        """Return the consent type: the given one if valid, else the list default, else ``keine``."""
        self.ensure_one()
        if _art_gueltig(angabe, ist_firma):
            return angabe.strip().lower()
        if _art_gueltig(self.webhook_einwilligung_standard, ist_firma):
            return self.webhook_einwilligung_standard
        return 'keine'

    def _webhook_einwilligung_werte(self, art, werte, daten, jetzt):
        """Return the consent values of a lead for ``art`` (date, wording, source, evidence)."""
        self.ensure_one()
        vals = {
            'wb_voip_einwilligung': art,
            'wb_voip_einwilligung_quelle': self.env._("Webhook: %s", self.name)[:MAX_WERT],
            'wb_voip_einwilligung_nachweis': self._webhook_nachweis(daten),
        }
        if art != 'keine':
            vals['wb_voip_einwilligung_datum'] = _zeit_lesen(werte.get('einwilligung_zeit'), jetzt)
            vals['wb_voip_einwilligung_text'] = werte.get('einwilligung_text') or False
        return vals

    def _webhook_benutzer(self):
        """Return the technical intake user, member of the list's company."""
        self.ensure_one()
        # sudo: Benutzerdaten (Firmen) liest der Server; die Anfrage hat bis hier keinen Benutzer
        technik = self.env.ref(TECHNIK_XMLID).sudo()
        if self.company_id not in technik.company_ids:
            # sudo: Der technische Benutzer legt Kontakte und Vorgänge in der Firma der Liste an und
            # braucht sie dafür; die einzige Änderung an ihm
            technik.write({'company_ids': [(4, self.company_id.id)]})
        return technik

    def _webhook_partner(self, technik):
        self.ensure_one()
        return self.env['res.partner'].with_user(technik).with_company(self.company_id).with_context(
            mail_create_nosubscribe=True)

    def _webhook_kontakt_suchen(self, technik, nummer, email):
        """Return ``(kontakt, abweichend)``: the existing contact by number, else by email.

        Only contacts of the list's company or without company; several matches: the oldest.
        ``abweichend`` is True when the contact was found by email but lacks the submitted number (K34).
        """
        self.ensure_one()
        Partner = self._webhook_partner(technik)
        firmen = Domain('company_id', 'in', [self.company_id.id, False])
        if nummer:
            treffer = Partner.search(firmen & Domain('wb_voip_nummern_e164', 'ilike', nummer), order='id')
            treffer = treffer.filtered(lambda p: nummer in (p.wb_voip_nummern_e164 or '').split())
            if treffer:
                return treffer[0], False
        if email:
            treffer = Partner.search(firmen & Domain('email_normalized', '=', email), order='id', limit=1)
            if treffer:
                return treffer, bool(nummer)
        return Partner, False

    def _webhook_kontakt_anlegen(self, technik, werte, nummer, email):
        """Create the contact; reuse a company of the same name (K37), never change it."""
        self.ensure_one()
        Partner = self._webhook_partner(technik)
        name = _personenname(werte)
        kontaktdaten = {'phone': nummer or False, 'email': werte.get('email') if email else False,
                        'company_id': self.company_id.id}
        firma_name = werte.get('firma')
        firma = Partner
        if firma_name:
            firma = Partner.search([
                ('is_company', '=', True), ('name', '=ilike', _like_maskieren(firma_name)),
                ('company_id', 'in', [self.company_id.id, False])], order='id', limit=1)
            if not firma and not name:
                # Nur eine Firma ohne Ansprechpartner: die neue Firma trägt Nummer und E-Mail
                return Partner.create(dict(kontaktdaten, name=firma_name, is_company=True))
            if not firma:
                firma = Partner.create({'name': firma_name, 'is_company': True, 'company_id': self.company_id.id})
        # Ansprechpartner ohne Adresse: Odoo schreibt dann nichts in eine bestehende Firma zurück
        return Partner.create(dict(kontaktdaten, name=name or email or nummer, parent_id=firma.id or False))

    def _webhook_offener_vorgang(self, kontakt, nummer=False, email=False):
        """Return the newest open lead with an entry in this list: of ``kontakt``, or without contact by
        number/email (leads of K34)."""
        self.ensure_one()
        if kontakt:
            domain = [('lead_id.partner_id', '=', kontakt.id)]
        else:
            treffer = []
            if nummer:
                treffer.append([('lead_id.wb_voip_nummer_e164', '=', nummer)])
            if email:
                treffer.append([('lead_id.email_normalized', '=', email)])
            domain = Domain.AND([[('lead_id.partner_id', '=', False)], Domain.OR(treffer)])
        # sudo: Existenzprüfung des Servers; der technische Benutzer liest keine Einträge
        eintrag = self.env['wb.voip.kampagne.eintrag'].sudo().search(
            Domain.AND([domain, [('liste_id', '=', self.id), ('lead_id.won_status', '=', 'pending')]]),
            order='id desc', limit=1)
        return eintrag.lead_id

    def _webhook_nachtragen(self, lead, technik, werte, daten, jetzt):
        """Add a new submission to an open lead: note and unmapped fields (K53), a fixed chatter text
        (Art. 9), and a valid submitted consent other than ``keine`` (K35), which also reopens an
        exhausted entry of this list."""
        self.ensure_one()
        # sudo: Der Vorgang gehört oft schon einem Verkäufer, die Regel „eigene Vorgänge“ sperrt den
        # technischen Benutzer aus; geschrieben werden nur Angaben/Beschreibung, Einwilligung, die
        # Einträge dieser Liste und eine feste Notiz
        lead = lead.with_user(technik).sudo()
        angaben = self._webhook_angaben(werte, daten)
        if angaben:
            stempel = self.env._("Webhook %s (UTC)", fields.Datetime.to_string(jetzt))
            if lead.user_id:
                # Schon beim Verkäufer (K53): in die Beschreibung, die nur er und Berechtigte lesen
                lead.description = (Markup(lead.description or '') + Markup('<p><strong>%s</strong></p>') % stempel
                                    + plaintext2html(angaben))
            else:
                # Ohne Verkäufer sehen alle Agenten den Vorgang (K3): nur ins Feld der Verwalter
                bisher = lead.wb_voip_kampagne_eingang_text
                lead.wb_voip_kampagne_eingang_text = '\n\n'.join(filter(None, [bisher, f'{stempel}\n{angaben}']))
        art = werte.get('einwilligung_art')
        # Nur eine ausdrücklich übermittelte, gültige Einwilligung ersetzt die bisherige; ohne oder
        # ungültig (auch „keine“) bleibt sie unberührt
        if _art_gueltig(art, lead._wb_voip_firmenregel()) and art.strip().lower() != 'keine':
            lead.write(self._webhook_einwilligung_werte(art.strip().lower(), werte, daten, jetzt))
            self._webhook_wieder_oeffnen(lead)
        self._webhook_vorbelegung_merken(lead, daten)
        lead.message_post(
            body=self.env._("New submission via call list webhook %s.", self.name),
            message_type='comment', subtype_xmlid='mail.mt_note')

    def _webhook_wieder_oeffnen(self, lead):
        """Reopen the exhausted entry of ``lead`` in this list after a new consent (K55).

        Back to ``offen`` with no attempts and without the waiting time of the number in the list's
        company: the person just asked to be called. Removed entries stay removed (a manager took
        them off the list on purpose).
        """
        self.ensure_one()
        # sudo: Einträge und Nummernsperren pflegt der Server; der technische Benutzer liest sie nicht
        eintraege = self.env['wb.voip.kampagne.eintrag'].sudo().search(
            [('liste_id', '=', self.id), ('lead_id', '=', lead.id), ('zustand', '=', 'erschoepft')])
        if not eintraege:
            return
        eintraege.write({'zustand': 'offen', 'versuche': 0})
        if lead.wb_voip_nummer_e164:
            self.env['wb.voip.kampagne.nummer'].sudo().search([
                ('nummer_e164', '=', lead.wb_voip_nummer_e164), ('company_id', '=', self.company_id.id)]).unlink()
        _logger.info("Webhook Liste %s: Eintrag %s nach neuer Einwilligung wieder offen", self.id, eintraege.ids)

    def _webhook_vorgang_anlegen(self, technik, kontakt, werte, daten, jetzt, nummer, email):
        """Create the lead (no salesperson, no team) and its webhook entry in this list.

        With ``kontakt``, phone and email come from the contact: written to the lead, Odoo's inverse of
        ``phone``/``email_from`` would copy differing values into the existing contact. Without
        ``kontakt`` (K34) name, company, phone and email stand on the lead itself.
        """
        self.ensure_one()
        Lead = self.env['crm.lead'].with_user(technik).with_company(self.company_id).with_context(
            mail_create_nosubscribe=True)
        if kontakt:
            ist_firma = bool(kontakt.is_company or kontakt.parent_id.is_company)
            vals = {'name': kontakt.display_name, 'partner_id': kontakt.id}
        else:
            name = _personenname(werte)
            ist_firma = bool(werte.get('firma'))
            vals = {'name': name or werte.get('firma') or email or nummer, 'partner_id': False,
                    'contact_name': name or False, 'partner_name': werte.get('firma') or False,
                    'phone': nummer or False, 'email_from': werte.get('email') if email else False}
        art = self._webhook_einwilligung(werte.get('einwilligung_art'), ist_firma)
        einwilligung = self._webhook_einwilligung_werte(art, werte, daten, jetzt)
        nachweis = einwilligung.pop('wb_voip_einwilligung_nachweis')
        vals.update(einwilligung, type='opportunity', user_id=False, team_id=False, company_id=self.company_id.id)
        if werte.get('utm_source'):
            vals['source_id'] = Lead._find_or_create_record('utm.source', werte['utm_source']).id
        if werte.get('utm_campaign'):
            vals['campaign_id'] = Lead._find_or_create_record('utm.campaign', werte['utm_campaign']).id
        lead = Lead.create(vals)
        # sudo: Nachweis und Angaben des Eingangs (K53: nie in die Beschreibung, die ohne Verkäufer alle
        # Agenten lesen) sind nur für Manager les- und schreibbar; Inhalt aus der geprüften Anfrage
        lead.sudo().write({'wb_voip_einwilligung_nachweis': nachweis,
                           'wb_voip_kampagne_eingang_text': self._webhook_angaben(werte, daten) or False})
        if not kontakt:
            # Fester Text ohne Daten: ein Kontakt mit dieser E-Mail existiert, aber mit anderer Nummer
            lead.message_post(body=self.env._("Possible duplicate contact."),
                              message_type='comment', subtype_xmlid='mail.mt_note')
        # sudo: Einträge legt der Server an; der technische Benutzer hat kein Recht auf Listen/Einträge
        liste = self.with_user(technik).sudo()
        if not liste._eintraege_einfuegen(lead.ids, 'webhook'):
            # Der Anlage-Hook hat den neuen Vorgang über den Listenfilter schon eingetragen
            self.env['wb.voip.kampagne.eintrag'].sudo().search(
                [('liste_id', '=', self.id), ('lead_id', '=', lead.id)]).herkunft = 'webhook'
        self._webhook_vorbelegung_merken(lead, daten)
        return lead

    def _webhook_annehmen(self, daten, schluessel, ip, jetzt):
        """Process a request whose secret was verified; return ``angenommen``, ``dublette`` or ``ungueltig``.

        Called by the controller on the list as sudo. Needs a valid number or email. A repeated
        idempotency key and an open lead of the same contact in this list yield ``dublette`` (the
        submission is added to that lead). Runs without a license check: no lead may get lost.
        """
        self.ensure_one()
        werte = self._webhook_werte(daten)
        land = self.company_id.country_id.code or self.env['res.partner']._wb_voip_standard_land()
        nummer = e164(werte.get('telefon'), land) if werte.get('telefon') else False
        email = email_normalize(werte.get('email') or '', strict=True) or False
        if not nummer and not email:
            return 'ungueltig'
        Eingang = self.env['wb.voip.kampagne.eingang']
        eingang_id = Eingang._protokollieren(self, 'angenommen', ip, jetzt, schluessel=schluessel)
        if eingang_id is None:
            Eingang._protokollieren(self, 'dublette', ip, jetzt)
            return 'dublette'
        # Gleichzeitige Eingänge derselben Person ohne Idempotenzschlüssel (K56): Odoo läuft in REPEATABLE
        # READ, der Snapshot steht schon (Liste, Rate-Limit, Protokoll). Wer auf die Sperre wartete, sähe den
        # Vorgang des ersten Eingangs danach nicht und legte einen zweiten an. Deshalb nicht warten: ist die
        # Sperre belegt, ConcurrencyError; Odoo (service.model.retrying) wiederholt die ganze Anfrage mit
        # frischem Snapshot und findet dann den Vorgang. Sperre bis zum Ende der Transaktion
        for merkmal in filter(None, [nummer and f'nummer:{nummer}', email and f'email:{email}']):
            self.env.cr.execute(SQL(
                "SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0))",
                f'wb_voip_kampagne_eingang:{self.id}:{merkmal}'))
            if not self.env.cr.fetchone()[0]:
                raise ConcurrencyError(f'Webhook Liste {self.id}: Eingang derselben Person läuft')
        technik = self._webhook_benutzer()
        kontakt, abweichend = self._webhook_kontakt_suchen(technik, nummer, email)
        if abweichend:
            # K34: Vorgang ohne Kontakt, damit er die neue Nummer trägt und der Kontakt unverändert bleibt
            kontakt = kontakt.browse()
            lead = self._webhook_offener_vorgang(kontakt, nummer=nummer, email=email)
        elif kontakt:
            lead = self._webhook_offener_vorgang(kontakt)
        else:
            kontakt = self._webhook_kontakt_anlegen(technik, werte, nummer, email)
            lead = self.env['crm.lead']
        if lead:
            self._webhook_nachtragen(lead, technik, werte, daten, jetzt)
            ergebnis = 'dublette'
        else:
            lead = self._webhook_vorgang_anlegen(technik, kontakt, werte, daten, jetzt, nummer, email)
            ergebnis = 'angenommen'
        Eingang._ergebnis_setzen(eingang_id, ergebnis, lead.id)
        return ergebnis


def _personenname(werte):
    return ' '.join(filter(None, [werte.get('vorname'), werte.get('nachname')])) or werte.get('name')


def _like_maskieren(text):
    """Escape ``=ilike`` wildcards so that a company name only matches itself (case-insensitive)."""
    return text.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')


def _art_gueltig(art, ist_firma):
    """Return whether ``art`` is one of the four consent codes and meets the company rule.

    Company types only for companies (§ 7 Abs. 2 Nr. 1 UWG), like ``crm.lead._check_einwilligung_firma``.
    """
    art = (art or '').strip().lower()
    return art in {code for code, _bezeichnung in EINWILLIGUNG_ARTEN} and (art not in FIRMEN_ARTEN or ist_firma)
