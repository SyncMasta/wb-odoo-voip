"""Applying the result of a transcription job (spec 9 steps 7–8, 12, 14.3, 14.8).

The result goes to the call log: a section under the existing description (marked with an ``id``
so that applying again replaces only this section), the transcript as a plain text attachment and
short chatter notes. Tasks found in the call are suggestions; the user picks them in the result view
(``wb_voip_transkript_aufgaben_anlegen``), or they are created right away if the company switched
that on. Without call log the result stays at the call, without call at the job.
"""
import json
import logging
from datetime import timedelta

from lxml import etree, html
from markupsafe import Markup, escape

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import html2plaintext, html_sanitize

from odoo.addons.wb_voip.tools.lizenz import lizenz_erforderlich
from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

from .auftrag import WIDERRUF_ERLAUBT, ist_ganzzahl
from .res_partner import GRUPPE_MANAGER
from .zusammenfasser import MAX_AUFGABEN

_logger = logging.getLogger(__name__)

# Grenzen des angewendeten Ergebnisses (Review Focus 3)
MAX_TRANSKRIPT_BYTES = 2 * 1024 * 1024
MAX_ZUSAMMENFASSUNG_ZEICHEN = 50000
# Chatter-Notiz: so viele Zeichen der Zusammenfassung, Rest nur über den Verweis
MAX_NOTIZ_ZEICHEN = 500
# Anfang des Transkripts im Block (Beleg der Ansage, Spec 6)
ANFANG_ZEILEN = 5
ANFANG_ZEICHEN = 600
# Kennung des Blocks in der Beschreibung. Ein data-Attribut entfernt Odoos HTML-Bereinigung
# (sanitize_attributes), ``id`` bleibt erhalten, auch wenn der Benutzer die Beschreibung bearbeitet.
BLOCK_ID = 'wb_voip_transkript_%d'
BLOCK_KLASSE = 'wb_voip_transkript_ergebnis'
BLOCK_PRAEFIX = 'wb_voip_transkript_'
# Kontext-Schalter: nur damit darf ein Schreibzugriff den Block aus der Beschreibung entfernen oder
# ersetzen (Anwenden, Löschen); sonst stellt write() fehlende Blöcke wieder her.
BLOCK_ENTFERNEN = 'wb_voip_transkript_block_entfernen'
BUS_FERTIG = 'wb_voip_transkript/fertig'
# Trennzeile zwischen Kopf und Text im Transkript-Anhang
KOPF_ENDE = '\n\n'
AKTIVITAET_TYP = 'mail.mail_activity_data_todo'


def _zeit(sekunden):
    """Return ``mm:ss`` for ``sekunden`` (minutes may exceed 59)."""
    sekunden = max(int(sekunden or 0), 0)
    return '%02d:%02d' % (sekunden // 60, sekunden % 60)


def _einzeilig(text):
    """Return ``text`` on one line (a transcript line must not start a new one)."""
    return ' '.join(str(text or '').split())


def block_einsetzen(alt, block_id, block):
    """Return the HTML ``alt`` with the section ``block`` (element with ``id`` ``block_id``)
    replaced, or appended at the end if it is not there yet; other content stays as it is."""
    if not str(alt or '').strip():
        return Markup(block)
    wurzel = html.fragment_fromstring(str(alt or ''), create_parent='div')
    neu = html.fragment_fromstring(str(block))
    treffer = wurzel.xpath('//*[@id=$kennung]', kennung=block_id)
    if treffer:
        erster = treffer[0]
        neu.tail = erster.tail
        erster.getparent().replace(erster, neu)
        # doppelte Blöcke (z. B. kopiert) entfernen, Text danach bleibt
        for weiterer in treffer[1:]:
            weiterer.drop_tree()
    else:
        wurzel.append(neu)
    teile = [str(escape(wurzel.text or ''))]
    teile += [etree.tostring(kind, encoding='unicode', method='html') for kind in wurzel]
    return Markup(''.join(teile))


def block_entfernen(alt, block_id):
    """Return the HTML ``alt`` without the section(s) with ``id`` ``block_id`` (text around them
    stays), or ``None`` if there is no such section."""
    if not str(alt or '').strip():
        return None
    wurzel = html.fragment_fromstring(str(alt), create_parent='div')
    treffer = wurzel.xpath('//*[@id=$kennung]', kennung=block_id)
    if not treffer:
        return None
    for element in treffer:
        # drop_tree behält den Text nach dem Element (tail)
        element.drop_tree()
    teile = [str(escape(wurzel.text or ''))]
    teile += [etree.tostring(kind, encoding='unicode', method='html') for kind in wurzel]
    return Markup(''.join(teile))


def _bloecke(wert):
    """Return ``{id: element}`` of the result sections in the HTML ``wert``, in document order."""
    if not str(wert or '').strip():
        return {}
    wurzel = html.fragment_fromstring(str(wert), create_parent='div')
    bloecke = {}
    for element in wurzel.xpath('//*[starts-with(@id, $praefix)]', praefix=BLOCK_PRAEFIX):
        kennung = element.get('id')
        if kennung[len(BLOCK_PRAEFIX):].isdigit():
            bloecke.setdefault(kennung, element)
    return bloecke


def bloecke_behalten(alt, neu):
    """Return ``neu`` with every result section of ``alt`` that ``neu`` lacks appended again,
    or ``None`` if nothing is missing (the other edits in ``neu`` stay as they are)."""
    fehlend = {kennung: element for kennung, element in _bloecke(alt).items()
               if kennung not in _bloecke(neu)}
    if not fehlend:
        return None
    for kennung, element in fehlend.items():
        element.tail = None
        neu = block_einsetzen(neu, kennung, etree.tostring(element, encoding='unicode', method='html'))
    return neu


class WbVoipTranskriptAuftragAnwenden(models.Model):
    _inherit = 'wb.voip.transkript.auftrag'

    # Notizen mit Inhalt, die das Anwenden gepostet hat: beim Löschen (Art. 17, Frist) gehen sie mit
    notiz_message_ids = fields.Many2many(
        'mail.message', 'wb_voip_transkript_auftrag_notiz_rel', 'auftrag_id', 'message_id',
        string='Result notes', groups='base.group_system', copy=False)
    # Aus Vorschlägen angelegte Aktivitäten (nur Kennungen, bleibt beim Leeren von aufgaben_json):
    # Löschung am Kontakt entfernt sie alle, die Frist nur erledigte (archivierte)
    aufgaben_activity_ids = fields.Many2many(
        'mail.activity', 'wb_voip_transkript_auftrag_aktivitaet_rel', 'auftrag_id', 'activity_id',
        string='Created activities', groups='base.group_system', copy=False)

    @api.model
    def _wb_voip_nur_server(self):
        return super()._wb_voip_nur_server() + ('notiz_message_ids', 'aufgaben_activity_ids')

    # --- Orte ---

    def _protokoll(self):
        """Return the call log of this job: the stored one, else the one of its call."""
        self.ensure_one()
        return self.protokoll_id or self.anruf_id.protokoll_id

    def _kontakt(self):
        """Return the contact of the call: from the call log (the user may have changed it), else
        the call, else the job."""
        self.ensure_one()
        return self._protokoll().partner_id or self.anruf_id.partner_id or self.partner_id

    def _datensatz(self):
        """Return the record the call belongs to (``res_model``/``res_id`` of call log, call or
        job, in this order), checked with the owner's read access; else ``None``."""
        self.ensure_one()
        for quelle in (self._protokoll(), self.anruf_id, self):
            if quelle and quelle.res_model and quelle.res_id:
                return self.env['wb.voip.anruf'].with_user(self.user_id)._wb_voip_ziel(
                    quelle.res_model, quelle.res_id)
        return None

    def _darf_posten(self, ziel):
        """Return True if the owner of the job may post messages on ``ziel`` (Odoo's rule:
        ``_mail_post_access`` on the document, default write)."""
        self.ensure_one()
        if not hasattr(ziel, 'message_post'):
            return False
        recht = getattr(type(ziel), '_mail_post_access', 'write')
        return ziel.with_user(self.user_id).has_access(recht)

    def _darf_aktivitaet(self, ziel):
        """Return True if the owner of the job may schedule activities on ``ziel`` (Odoo's rule
        for creating activities is the same as for posting)."""
        self.ensure_one()
        return 'activity_ids' in ziel._fields and self._darf_posten(ziel)

    def _ziel_fuer_aufgaben(self):
        """Return the record (sudo) the task activities go to.

        The record of the call (e.g. an opportunity), else the contact, each only if the owner may
        schedule activities there; else the call log, else the job. Extensions may change the order
        through ``super()``.
        """
        self.ensure_one()
        for kandidat in (self._datensatz(), self._kontakt()):
            if kandidat and self._darf_aktivitaet(kandidat):
                return kandidat.sudo()
        return (self._protokoll() or self).sudo()

    # --- Inhalt ---

    def _sprecher_name(self, spur):
        """Return the speaker shown in the transcript attachment: the user's name for the own
        microphone, the contact's name for the other party, else "Speaker"."""
        if spur == '0' and self.user_id.name:
            return self.user_id.name
        if spur == '1' and self._kontakt().name:
            return self._kontakt().name
        return self.env._("Speaker")

    def _transkript_zeilen(self, ergebnis):
        """Return the transcript lines ``[mm:ss] Speaker: text`` in time order (plain text)."""
        segmente = sorted(ergebnis.get('segmente') or [], key=lambda segment: segment['start'])
        zeilen = ['[%s] %s: %s' % (_zeit(segment['start']), self._sprecher_name(segment['spur']),
                                   _einzeilig(segment['text']))
                  for segment in segmente if _einzeilig(segment['text'])]
        if not zeilen and _einzeilig(ergebnis.get('text')):
            zeilen = [_einzeilig(ergebnis['text'])]
        return zeilen

    def _transkript_kopf(self):
        """Return the header lines of the transcript attachment (no phone number)."""
        zeit = fields.Datetime.context_timestamp(self.with_context(tz=self.user_id.tz), self.create_date)
        art = dict(self._fields['art']._description_selection(self.env)).get(self.art) or ''
        kopf = [self.env._("Transcript: %(art)s on %(zeit)s", art=art, zeit=zeit.strftime('%Y-%m-%d %H:%M')),
                self.env._("Employee: %s", self.user_id.name or '')]
        if self._kontakt():
            kopf.append(self.env._("Contact: %s", self._kontakt().name or ''))
        kopf.append(self.env._("Generated automatically by speech recognition, please review."))
        # Teilaufnahme (Spec 9.5, 12): Ende vor dem Gespräch oder fehlende Stücke
        kopf += self._teilaufnahme_hinweise()
        return kopf

    def _transkript_text(self, zeilen):
        """Return the attachment content (UTF-8), at most ``MAX_TRANSKRIPT_BYTES``; longer
        transcripts are cut at a line with a notice."""
        kopf = '\n'.join(self._transkript_kopf()) + KOPF_ENDE
        hinweis = '\n' + self.env._("[Transcript shortened: the full text exceeded 2 MB.]") + '\n'
        daten = kopf.encode()
        grenze = MAX_TRANSKRIPT_BYTES - len(hinweis.encode())
        teile = [daten]
        groesse = len(daten)
        for zeile in zeilen:
            bytes_ = (zeile + '\n').encode()
            if groesse + len(bytes_) > grenze:
                teile.append(hinweis.encode())
                break
            teile.append(bytes_)
            groesse += len(bytes_)
        return b''.join(teile)

    def _anhang_name(self):
        datum = fields.Datetime.context_timestamp(self.with_context(tz=self.user_id.tz), self.create_date).date()
        return 'transkript-%s-%d.txt' % (datum.isoformat(), self.id)

    def _zusammenfassung_gekappt(self):
        """Return ``(html, gekuerzt)``: the sanitized summary, as shortened plain text with a
        notice if it exceeds ``MAX_ZUSAMMENFASSUNG_ZEICHEN``."""
        roh = str(self.zusammenfassung or '')
        if not html2plaintext(roh).strip():
            return False, False
        if len(roh) <= MAX_ZUSAMMENFASSUNG_ZEICHEN:
            return Markup(html_sanitize(roh)), False
        text = html2plaintext(roh)[:MAX_ZUSAMMENFASSUNG_ZEICHEN]
        return Markup('<p style="white-space: pre-wrap">%s</p><p><em>%s</em></p>') % (
            text, self.env._("Summary shortened: it exceeded 50,000 characters.")), True

    def _anfang(self, zeilen):
        """Return the first lines of the transcript for the section (escaped by the caller)."""
        anfang, laenge = [], 0
        for zeile in zeilen[:ANFANG_ZEILEN]:
            if laenge + len(zeile) > ANFANG_ZEICHEN:
                anfang.append(zeile[:max(ANFANG_ZEICHEN - laenge, 0)] + ' …')
                break
            anfang.append(zeile)
            laenge += len(zeile)
        return anfang

    def _block(self, sprache, zusammenfassung, anfang, anhang):
        """Return the result section (Markup): fixed AI label, summary, start of the transcript and
        link to the attachment. Every text from the provider is sanitized or escaped."""
        teile = [Markup('<h4>%s</h4>') % self.env._("AI summary (generated automatically, please review)")]
        teile += [Markup('<p><strong>%s</strong></p>') % hinweis for hinweis in self._teilaufnahme_hinweise()]
        if not sprache:
            teile.append(Markup('<p><em>%s</em></p>') % self.env._("No speech detected."))
        elif zusammenfassung:
            teile.append(zusammenfassung)
        else:
            teile.append(Markup('<p><em>%s</em></p>') % self.env._("Summary not available."))
        if anfang:
            zeilen = Markup('<br/>').join(escape(zeile) for zeile in anfang)
            teile.append(Markup('<p><strong>%s</strong><br/>%s</p>') % (
                self.env._("Start of transcript:"), zeilen))
        if anhang:
            teile.append(Markup('<p>%s <a href="/web/content/%d?download=true">%s</a></p>') % (
                self.env._("Full transcript:"), anhang.id, anhang.name))
        return Markup('<div id="%s" class="%s">%s</div>') % (
            BLOCK_ID % self.id, BLOCK_KLASSE, Markup('').join(teile))

    def _notiz_text(self, zusammenfassung, sprache, verweis):
        """Return the chatter note: the summary as plain text shortened to ``MAX_NOTIZ_ZEICHEN``,
        and ``verweis`` (link)."""
        if not sprache:
            inhalt = self.env._("No speech detected.")
        elif zusammenfassung:
            inhalt = html2plaintext(str(zusammenfassung)).strip()
            if len(inhalt) > MAX_NOTIZ_ZEICHEN:
                inhalt = inhalt[:MAX_NOTIZ_ZEICHEN - 1] + '…'
        else:
            inhalt = self.env._("Summary not available.")
        return Markup('<p><strong>%s</strong></p><p>%s</p><p>%s</p>') % (
            self.env._("AI summary (generated automatically, please review)"), inhalt, verweis)

    # --- Anwenden ---

    def _ergebnis_oder_none(self):
        """Return the stored provider result, or ``None`` once it was deleted after applying."""
        # sudo: Serverfeld nur für Administratoren
        return self._ergebnis_lesen() if self.sudo().ergebnis_roh else None

    def _anwenden(self):
        """Put the result where the user sees it; safe to call again (one section, one attachment,
        notes and automatic tasks only once)."""
        self.ensure_one()
        # sudo: läuft im Cron des Servers; Inhalte gehen nur an Protokoll, Anruf oder Auftrag dieses
        # Auftrags und an Datensätze, die der Besitzer lesen darf. Texte in der Sprache des Besitzers.
        auftrag = self.sudo().with_context(
            lang=self.env['wb.voip.anruf']._wb_voip_sprache(self.sudo().user_id))
        auftrag._ergebnis_anwenden()

    def _ergebnis_anwenden(self):
        erstmals = not self.angewendet_am
        protokoll = self._protokoll()
        if protokoll and not self.protokoll_id:
            self.write({'protokoll_id': protokoll.id})
        ort = protokoll or self.anruf_id or self
        ergebnis = self._ergebnis_oder_none()
        anhang = self.transkript_attachment_id
        if ergebnis is not None:
            zeilen = self._transkript_zeilen(ergebnis)
        elif anhang:
            # Rohergebnis schon gelöscht: Zeilen aus dem Anhang (nach dem Kopf)
            text = (anhang.raw or b'').decode(errors='replace')
            zeilen = [z for z in text.partition(KOPF_ENDE)[2].split('\n') if z.strip()]
        else:
            zeilen = []
        sprache = bool(zeilen)
        if sprache:
            daten = self._transkript_text(zeilen)
            if anhang:
                if anhang.raw != daten:
                    anhang.write({'raw': daten})
            else:
                anhang = self.env['ir.attachment'].create({
                    'name': self._anhang_name(), 'type': 'binary', 'mimetype': 'text/plain',
                    'res_model': ort._name, 'res_id': ort.id, 'raw': daten,
                })
                self.write({'transkript_attachment_id': anhang.id})
        zusammenfassung, gekuerzt = self._zusammenfassung_gekappt() if sprache else (False, False)
        if gekuerzt:
            self.write({'zusammenfassung': zusammenfassung})
        block = self._block(sprache, zusammenfassung, self._anfang(zeilen), anhang)
        if ort._name == 'wb.voip.protokoll':
            # Schalter: der eigene Block wird hier bewusst ersetzt
            ort.with_context(**{BLOCK_ENTFERNEN: True}).write(
                {'beschreibung': block_einsetzen(ort.beschreibung, BLOCK_ID % self.id, block)})
        if erstmals:
            self._notizen(ort, block, sprache, anhang)
            self.write({'angewendet_am': fields.Datetime.now()})
        if sprache and self.company_id.wb_voip_transkript_aufgaben_automatisch:
            self._aufgaben_anlegen(range(len(self._aufgaben())))
        self.user_id._bus_send(BUS_FERTIG, {'auftrag_id': self.id, 'protokoll_id': protokoll.id or False})

    def _notizen(self, ort, block, sprache, anhang):
        """Post the notes once: at the call log (or, without call log, the whole section at the
        job), at the record of the call and a reference only at the contact."""
        autor = self.user_id.partner_id.id
        zusammenfassung = self.zusammenfassung if sprache else False
        if ort._name != 'wb.voip.protokoll':
            # ohne Protokoll: der Anruf hat keinen Chatter, das Ergebnis steht am Auftrag
            self._notiz_merken(self.message_post(body=block, subtype_xmlid='mail.mt_note'))
            return
        herunterladen = Markup('<a href="/web/content/%d?download=true">%s</a>') % (
            anhang.id, anhang.name) if anhang else ''
        self._notiz_merken(ort.message_post(body=self._notiz_text(zusammenfassung, sprache, herunterladen),
                                            author_id=autor, subtype_xmlid='mail.mt_note'))
        verweis = ort._get_html_link(title=self.env._("Call log"))
        kontakt = self._kontakt()
        datensatz = self._datensatz()
        partner_ziele = [kontakt] if kontakt else []
        if datensatz is not None and datensatz._name == 'res.partner':
            if datensatz != kontakt:
                partner_ziele.append(datensatz)
        elif datensatz is not None and self._darf_posten(datensatz):
            # Datensatz des Anrufs (z. B. Vorgang): gekürzte Zusammenfassung mit Verweis
            self._sicher_posten(datensatz, self._notiz_text(zusammenfassung, sprache, verweis), autor)
        # am Kontakt nur ein Verweis ohne Inhalt (Spec 9.7); wie bei Odoo nur mit dem Recht zum Posten
        for partner in partner_ziele:
            if self._darf_posten(partner):
                self._sicher_posten(partner, Markup('<p>%s %s</p>') % (
                    self.env._("A transcript of a call is available:"), verweis), autor)

    def _sicher_posten(self, datensatz, body, autor):
        """Post ``body`` on ``datensatz`` (sudo, the caller checked ``_darf_posten``); a failure never stops applying (only the type
        is logged)."""
        try:
            with self.env.cr.savepoint():
                self._notiz_merken(datensatz.sudo().message_post(
                    body=body, author_id=autor, subtype_xmlid='mail.mt_note'))
        except Exception as fehler:  # noqa: BLE001 - Notiz fehlt, das Ergebnis steht trotzdem am Protokoll
            _logger.warning("[wb_voip_transkript] Auftrag %s: Notiz an %s fehlgeschlagen (%s)",
                            self.id, datensatz._name, type(fehler).__name__)

    def _notiz_merken(self, nachricht):
        """Remember ``nachricht`` (posted with result content) for deletion (Art. 17, retention)."""
        if nachricht:
            # sudo: Serverfeld nur für Administratoren; läuft im geprüften Anwenden
            self.sudo().write({'notiz_message_ids': [(4, nachricht.id)]})

    # --- Aufgaben ---

    def _aufgaben(self):
        """Return the task suggestions (list of dicts, spec 8.3) stored at the job."""
        self.ensure_one()
        try:
            aufgaben = json.loads(self.aufgaben_json or '[]')
        except ValueError:
            return []
        return aufgaben if isinstance(aufgaben, list) else []

    def _aufgaben_anlegen(self, indizes):
        """Create an activity for each suggestion in ``indizes`` not yet created; return the
        number created. The ID ``<job id>:<index>`` in ``aufgaben_json`` prevents duplicates."""
        self.ensure_one()
        aufgaben = self._aufgaben()
        ziel = None
        neu = 0
        basis = fields.Datetime.context_timestamp(self.with_context(tz=self.user_id.tz), self.create_date).date()
        for index in sorted(set(indizes)):
            aufgabe = aufgaben[index] if 0 <= index < len(aufgaben) else None
            if not isinstance(aufgabe, dict) or aufgabe.get('kennung') or not aufgabe.get('titel'):
                continue
            if ziel is None:
                ziel = self._ziel_fuer_aufgaben()
            notiz = Markup('<p>%s</p>') % (aufgabe.get('notiz') or '')
            if aufgabe.get('fuer') == 'kollege':
                notiz = Markup('<p><em>%s</em></p>') % self.env._("Suggested for a colleague.") + notiz
            tage = aufgabe.get('faellig_in_tagen')
            aktivitaet = ziel.activity_schedule(
                AKTIVITAET_TYP, date_deadline=basis + timedelta(days=tage if ist_ganzzahl(tage) else 0),
                summary=str(aufgabe['titel']), note=notiz, user_id=self.user_id.id)
            aufgabe.update({'kennung': '%d:%d' % (self.id, index), 'activity_id': aktivitaet.id})
            # sudo: Serverfeld nur für Administratoren; Aufrufer (Cron, geprüfte Methode) wie oben
            self.sudo().write({'aufgaben_activity_ids': [(4, aktivitaet.id)]})
            neu += 1
        if neu:
            self.write({'aufgaben_json': json.dumps(aufgaben, ensure_ascii=False)})
        return neu

    # Begonnenes läuft ohne gültige VTRS-Lizenz zu Ende (Entscheidung 06.12.2026, Spec 11/12): der
    # Auftrag entstand nur mit Lizenz; neue Aufnahmen und Diktate sperrt der Start weiter
    @nur_voip_benutzer
    @lizenz_erforderlich('VOIP', begonnenes=True)
    def wb_voip_transkript_aufgaben_anlegen(self, indizes):
        """Create activities for the chosen task suggestions ``indizes`` (positions in the list)
        of this applied job; suggestions already created are skipped.

        Only the owner of the job or a transcript manager.

        :return: number of activities created
        """
        if not (isinstance(indizes, list) and len(indizes) <= MAX_AUFGABEN
                and all(ist_ganzzahl(index) for index in indizes)):
            raise UserError(self.env._("Invalid task selection."))
        self.ensure_one()
        self.check_access('read')
        if self.user_id != self.env.user and not self.env.user.has_group(GRUPPE_MANAGER):
            raise AccessError(self.env._("This is not your recording."))
        # sudo: Serverfeld aufgaben_json und Aktivitäten am Ziel; Besitz bzw. Manager-Rolle und
        # Datensatzregeln oben geprüft, das Ziel prüft die Rechte des Besitzers
        auftrag = self.sudo()
        auftrag._sperren()
        if auftrag.zustand != 'angewendet':
            raise UserError(self.env._("The result has not been applied yet."))
        if any(not 0 <= index < len(auftrag._aufgaben()) for index in indizes):
            raise UserError(self.env._("Invalid task selection."))
        return auftrag.with_context(
            lang=self.env['wb.voip.anruf']._wb_voip_sprache(auftrag.user_id))._aufgaben_anlegen(indizes)

    def _fuer_ansicht(self):
        """Return the data of the result view for this job (no transcript, no summary)."""
        self.ensure_one()
        zustaende = dict(self._fields['zustand']._description_selection(self.env))
        aufgaben = [{
            'index': index,
            'titel': str(aufgabe.get('titel') or ''),
            'notiz': str(aufgabe.get('notiz') or ''),
            'faellig_in_tagen': aufgabe.get('faellig_in_tagen') if ist_ganzzahl(aufgabe.get('faellig_in_tagen')) else 0,
            'fuer': aufgabe.get('fuer') if aufgabe.get('fuer') in ('ich', 'kollege') else 'ich',
            'angelegt': bool(aufgabe.get('kennung')),
        } for index, aufgabe in enumerate(self._aufgaben()) if isinstance(aufgabe, dict)]
        darf = self.zustand == 'angewendet' and (
            self.user_id == self.env.user or self.env.user.has_group(GRUPPE_MANAGER))
        # Widerruf nach dem Stopp bis zum Anwenden (Entscheidung 06.12.2026): nur der Aufnehmende,
        # nur Gespräche (Diktate haben „Verwerfen“), nicht während der Aufnahme (dort die Anzeige)
        darf_widerrufen = (self.art == 'gespraech' and self.user_id == self.env.user
                           and self.zustand in WIDERRUF_ERLAUBT and self.zustand not in ('einwilligung', 'aufnahme'))
        return {'id': self.id, 'zustand': self.zustand, 'zustand_text': zustaende.get(self.zustand, ''),
                'darf_anlegen': darf, 'darf_widerrufen': darf_widerrufen, 'aufgaben': aufgaben}


class WbVoipProtokollTranskript(models.Model):
    _inherit = 'wb.voip.protokoll'

    def write(self, vals):
        """Keep the AI result sections in the description: a value without a stored section (e.g.
        from a form opened before the result arrived) gets it appended again. Only with the context
        flag ``wb_voip_transkript_block_entfernen`` may a write remove or replace a section."""
        if 'beschreibung' not in vals or self.env.context.get(BLOCK_ENTFERNEN):
            return super().write(vals)
        # sudo: nur der gespeicherte Wert der Datensätze, die gerade beschrieben werden
        neu = {protokoll.id: bloecke_behalten(protokoll.sudo().beschreibung, vals['beschreibung'])
               for protokoll in self}
        if all(wert is None for wert in neu.values()):
            return super().write(vals)
        for protokoll in self:
            wert = neu[protokoll.id]
            super(WbVoipProtokollTranskript, protokoll).write(
                vals if wert is None else dict(vals, beschreibung=wert))
        return True

    # Begonnenes läuft ohne gültige VTRS-Lizenz zu Ende (Entscheidung 06.12.2026, Spec 11/12): der
    # Auftrag entstand nur mit Lizenz; neue Aufnahmen und Diktate sperrt der Start weiter
    @nur_voip_benutzer
    @lizenz_erforderlich('VOIP', begonnenes=True)
    def wb_voip_transkript_ergebnisse(self):
        """Return the transcription jobs of this call log the caller may see, for the result view:
        state and task suggestions, never transcript or summary (those are in the description).

        :return: list of ``{'id', 'zustand', 'zustand_text', 'darf_anlegen', 'darf_widerrufen',
            'aufgaben'}``
        """
        self.ensure_one()
        self.check_access('read')
        Auftrag = self.env['wb.voip.transkript.auftrag']
        if not Auftrag.has_access('read'):
            return []
        domain = [('protokoll_id', '=', self.id)]
        # sudo: nur die Kennung des Anrufs dieses (lesbaren) Protokolls
        anruf = self.sudo().anruf_id
        if anruf:
            domain = ['|', ('anruf_id', '=', anruf.id)] + domain
        # Suche mit den Rechten des Aufrufers: Benutzer eigene, Manager alle der Firma
        return [auftrag._fuer_ansicht() for auftrag in Auftrag.search(domain, order='id')]
