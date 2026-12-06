"""Processing of transcription jobs by the crons (spec 7 states, 9 steps 5–9, 12).

``hochgeladen`` → ``gesendet`` → ``transkribiert`` → ``zusammengefasst`` → ``angewendet``; ``fehler``
only when final. Every step runs per job in its own transaction (``_commit_progress`` in the cron),
locks the row with ``FOR UPDATE SKIP LOCKED`` and checks the state before, so a second cron, a
webhook or a revocation never leads to a double step. The crons never check the licence: jobs
already begun are finished (spec 11).
"""
import hmac
import json
import logging
import math
import secrets
import time
from datetime import timedelta

import psycopg2
from cryptography.fernet import InvalidToken
from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import SQL, config

from odoo.addons.wb_voip.tools import geheimnis
from odoo.addons.wb_voip.tools.lizenz import lizenz_erforderlich
from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

from . import (ABBRUCH_OHNE_STUECK_MIN, BACKOFF_MIN, MAX_ABBRUECHE, MAX_FEHLERZEIT_H, TON_FRIST_H_MAX,
               TON_FRIST_H_STANDARD)
from .adapter import TranskriptFehler
from .auftrag import GRUND_ABBRUCH, ZUSTAENDE, token_hash
from .res_partner import GRUPPE_MANAGER
from .zusammenfasser import SPRECHER_MITARBEITER, SPRECHER_UNBEKANNT

_logger = logging.getLogger(__name__)

# Typ der zusammengesetzten Spuren (WebM/Opus aus dem MediaRecorder)
MIMETYPE = 'audio/webm'
WEBHOOK_ROUTE = '/wb_voip_transkript/hook/'
# Längste angenommene Kennung beim Anbieter und längster gespeicherter Fehlertext
MAX_EXTERN_ID = 255
MAX_FEHLER_TEXT = 200
ALLE_ZUSTAENDE = tuple(zustand for zustand, _name in ZUSTAENDE)
# Grobe Grenzen des Anbieter-Ergebnisses vor dem Speichern (90 min Gespräch liegen weit darunter)
MAX_ERGEBNIS_ZEICHEN = 2 * 1024 * 1024
MAX_SEGMENTE = 20000
# Sperr- und Serialisierungsfehler: der Cron-Lauf endet, der nächste Lauf wiederholt
NEBENLAEUFIG = (psycopg2.errors.SerializationFailure, psycopg2.errors.LockNotAvailable)
# Schritte mit (bezahlten) Anbieteraufrufen: Versuch vor dem Aufruf festschreiben (I-2)
EXTERNE_SCHRITTE = ('_schritt_senden', '_schritt_abholen', '_schritt_zusammenfassen')
# Kontextschlüssel: in diesen Schritten gibt ``_sicher`` unerwartete Fehler an ``_verarbeiten`` weiter, das
# sie wie einen abgebrochenen Aufruf zählt (Wartezeit, höchstens MAX_ABBRUECHE bezahlte Versuche)
UNERWARTET_WEITERGEBEN = 'wb_voip_transkript_unerwartet_weitergeben'
# Reserve (Sekunden) zwischen geschätzter Dauer eines Schritts und dem Zeitlimit des Cron-Laufs
ZEIT_RESERVE_S = 15


def cron_zeitgrenze_s():
    """Return the hard time limit of one cron run in seconds, or ``None`` without a limit.

    Prefork (``workers`` > 0): ``limit_time_real_cron``; 0 means none, -1 means
    ``limit_time_real``. Threaded server: ``limit_time_real_cron`` if positive, else
    ``limit_time_real`` (``odoo/service/server.py``).
    """
    cron = config.get('limit_time_real_cron') or 0
    real = config.get('limit_time_real') or 0
    if config.get('workers'):
        if cron == -1:
            return real or None
        return cron if cron > 0 else None
    if cron > 0:
        return cron
    return real or None


def _ergebnis_pruefen(daten):
    """Return the provider result reduced to the known keys, or raise ``TranskriptFehler``
    (dauerhaft) if its structure is wrong. Content is checked for type only; the result view
    escapes and shortens it."""
    def zahl(wert):
        return isinstance(wert, (int, float)) and not isinstance(wert, bool)

    if not isinstance(daten, dict) or not isinstance(daten.get('segmente'), list):
        raise TranskriptFehler('dauerhaft', 'Invalid result from the provider')
    if len(daten['segmente']) > MAX_SEGMENTE:
        raise TranskriptFehler('dauerhaft', 'Result too large')
    segmente = []
    for segment in daten['segmente']:
        if not (isinstance(segment, dict) and isinstance(segment.get('spur'), str)
                and zahl(segment.get('start')) and zahl(segment.get('ende'))
                and isinstance(segment.get('text'), str)):
            raise TranskriptFehler('dauerhaft', 'Invalid result from the provider')
        segmente.append({schluessel: segment[schluessel] for schluessel in ('spur', 'start', 'ende', 'text')})
    text = daten.get('text')
    if not isinstance(text, str):
        text = ' '.join(segment['text'] for segment in segmente)
    ergebnis = {'sprache': daten.get('sprache') if isinstance(daten.get('sprache'), str) else False,
                'segmente': segmente, 'text': text}
    if 'zusammenfassung_html' in daten:
        ergebnis['zusammenfassung_html'] = daten['zusammenfassung_html']
    if 'aufgaben' in daten:
        ergebnis['aufgaben'] = daten['aufgaben']
    zeichen = len(text) + sum(len(segment['text']) for segment in segmente)
    if isinstance(ergebnis.get('zusammenfassung_html'), str):
        zeichen += len(ergebnis['zusammenfassung_html'])
    if zeichen > MAX_ERGEBNIS_ZEICHEN:
        raise TranskriptFehler('dauerhaft', 'Result too large')
    return ergebnis


class WbVoipTranskriptAuftragAblauf(models.Model):
    _inherit = 'wb.voip.transkript.auftrag'

    # Beginn des aktuellen Zustands: Grundlage für MAX_FEHLERZEIT_H (beim Abholen = seit gesendet)
    zustand_seit = fields.Datetime(string='State since', default=fields.Datetime.now)
    # Ergebnis des Anbieters bis zum Anwenden, Fernet-verschlüsselt (JSON); nie an Benutzer
    ergebnis_roh = fields.Text(string='Raw result', groups='base.group_system', copy=False)
    # Löschen beim Anbieter steht aus seit (leer: nichts offen)
    anbieter_loeschen_ab = fields.Datetime(string='Deletion at provider pending since',
                                           index='btree_not_null', copy=False)
    # Lebenszeichen des Browsers, solange die Aufnahme beim Halten pausiert (keine Stücke)
    letztes_lebenszeichen_am = fields.Datetime(string='Last keep-alive at', copy=False)
    # Suche des Webhooks über den Hash
    webhook_token_hash = fields.Char(index='btree_not_null')
    # Anbieteraufruf begonnen um (vor dem Aufruf festgeschrieben); steht der Wert beim nächsten Lauf
    # noch, hat der Lauf den Aufruf nicht überlebt (Zeitlimit des Crons, Neustart)
    versuch_seit = fields.Datetime(string='Provider call started at', copy=False)
    # so abgebrochene Anbieteraufrufe in Folge; ab MAX_ABBRUECHE endgültig „fehler“
    abbrueche = fields.Integer(string='Interrupted provider calls', copy=False)

    @api.model
    def _wb_voip_nur_server(self):
        return super()._wb_voip_nur_server() + (
            'zustand_seit', 'ergebnis_roh', 'anbieter_loeschen_ab', 'letztes_lebenszeichen_am',
            'versuch_seit', 'abbrueche')

    def write(self, vals):
        if 'zustand' in vals:
            # neuer Zustand: Zeit neu, abgebrochene Anbieteraufrufe zählen je Schritt
            vals = dict({'zustand_seit': fields.Datetime.now(), 'abbrueche': 0, 'versuch_seit': False}, **vals)
        return super().write(vals)

    # --- Hilfen ---

    def _ausloesen(self, cron_xmlid):
        """Wake the cron ``cron_xmlid`` after the commit."""
        # sudo: ir.cron ist nur für Administratoren lesbar; ausgelöst wird nur der eigene Cron
        self.env.ref('wb_voip_transkript.%s' % cron_xmlid).sudo()._trigger()

    def _adapter_pflicht(self):
        """Return the adapter of the job's provider or raise ``TranskriptFehler`` (dauerhaft)."""
        self.ensure_one()
        adapter = self.anbieter_id._adapter() if self.anbieter_id else None
        if adapter is None:
            raise TranskriptFehler('dauerhaft', 'No adapter installed for this provider')
        return adapter

    def _faehigkeiten(self):
        """Return the capabilities of the job's provider (empty without adapter); never raises."""
        self.ensure_one()
        adapter = self.anbieter_id._adapter() if self.anbieter_id else None
        if adapter is None:
            return frozenset()
        try:
            return frozenset(adapter._faehigkeiten(self.anbieter_id))
        except Exception as fehler:  # noqa: BLE001 - ohne Fähigkeiten weiter, nur Typ ins Log
            _logger.warning("[wb_voip_transkript] Auftrag %s: Fähigkeiten nicht lesbar (%s)",
                            self.id, type(fehler).__name__)
            return frozenset()

    def _zu_lange(self):
        """Return True once the current state lasts ``MAX_FEHLERZEIT_H`` or longer."""
        seit = self.zustand_seit or self.create_date
        return fields.Datetime.now() - seit >= timedelta(hours=MAX_FEHLERZEIT_H)

    def _spuren(self):
        """Return the audio as ``[(spur, bytes)]``: per track the decrypted chunks in order.

        WebM chunks of one MediaRecorder appended in order form a valid file. Raises
        ``TranskriptFehler`` (dauerhaft) without key, with undecryptable chunks or without audio.
        """
        self.ensure_one()
        try:
            fernet = geheimnis.pruefen(self.env)
        except UserError as fehler:
            raise TranskriptFehler('dauerhaft', str(fehler)) from None
        teile = {}
        # sudo: Tonstücke sind nur für den Server lesbar (STUECK_FELD)
        for anhang in self.env['ir.attachment'].sudo().search(self._stueck_domain()):
            spur, _strich, nummer = anhang.name.partition('-')
            try:
                daten = fernet.decrypt(anhang.raw)
            except (InvalidToken, TypeError):
                raise TranskriptFehler('dauerhaft', 'Audio unreadable') from None
            teile.setdefault(spur, []).append((int(nummer), daten))
        if not teile:
            raise TranskriptFehler('dauerhaft', 'No audio')
        return [(spur, b''.join(daten for _nummer, daten in sorted(stuecke)))
                for spur, stuecke in sorted(teile.items())]

    def _ton_loeschen(self):
        """Delete the audio of this job and note when."""
        self.ensure_one()
        self._stuecke_loeschen()
        # sudo: Serverfeld; Aufrufer sind Crons und geprüfte Servermethoden
        self.sudo().write({'ton_geloescht_am': fields.Datetime.now()})

    def _ergebnis_speichern(self, ergebnis):
        """Store the provider result encrypted until it is applied."""
        try:
            chiffrat = geheimnis.verschluesseln(self.env, json.dumps(ergebnis, ensure_ascii=False))
        except UserError as fehler:
            raise TranskriptFehler('dauerhaft', str(fehler)) from None
        # sudo: Serverfeld nur für Administratoren
        self.sudo().write({'ergebnis_roh': chiffrat})

    def _ergebnis_lesen(self):
        """Return the stored provider result (dict); ``TranskriptFehler`` if it is unreadable."""
        self.ensure_one()
        # sudo: Serverfeld nur für Administratoren; das Ergebnis bleibt auf dem Server
        chiffrat = self.sudo().ergebnis_roh
        if not chiffrat:
            raise TranskriptFehler('dauerhaft', 'No result stored')
        try:
            return json.loads(geheimnis.entschluesseln(self.env, chiffrat))
        except UserError:
            raise TranskriptFehler('dauerhaft', 'Result unreadable') from None

    def _kosten_minuten(self):
        """Return the billed minutes: started minutes of the recording times the tracks."""
        return math.ceil((self.dauer_sek or 0) / 60) * max(self.kanaele or 1, 1)

    # --- Meldungen an die Transkript-Manager ---

    def _manager(self):
        """Return the active internal transcript managers of the job's company."""
        # sudo: Benutzer und Gruppen liest der Server, nur um Aufgaben zuzuweisen
        return self.env['res.users'].sudo().search([
            ('all_group_ids', 'in', self.env.ref(GRUPPE_MANAGER).ids), ('share', '=', False),
            ('company_ids', 'in', self.company_id.ids)])

    def _manager_melden(self, titel, text):
        """Give each transcript manager of the company one open to-do on this job (no content,
        no phone number in ``titel`` and ``text``)."""
        self.ensure_one()
        # sudo: Aktivitäten für andere Benutzer legt der Server an
        auftrag = self.sudo()
        offen = auftrag.activity_ids.filtered(lambda aktivitaet: aktivitaet.summary == titel)
        for manager in auftrag._manager() - offen.user_id:
            auftrag.activity_schedule('mail.mail_activity_data_todo', summary=titel,
                                      note=Markup('<p>%s</p>') % text, user_id=manager.id)

    def _manuell_loeschen_melden(self):
        """Ask the transcript managers to delete the job's data at the provider by hand."""
        self.ensure_one()
        self._manager_melden(self.env._("Delete data at the provider"), self.env._(
            "Job %(auftrag)s: the provider %(anbieter)s keeps data of this job and cannot delete it "
            "automatically. Please delete it there by hand (ID at the provider: %(kennung)s).",
            auftrag=self.id, anbieter=self.anbieter_id.name, kennung=self.extern_id))

    # --- Fehler und Backoff ---

    def _sicher(self, arbeit):
        """Run ``arbeit()`` in a savepoint; return ``(result, None)`` or ``(None, TranskriptFehler)``.

        Other exceptions count as temporary; only their type is logged (texts may hold content). In
        a cron step with a provider call (context ``UNERWARTET_WEITERGEBEN``) they are raised again
        instead: the call may already be paid, ``_verarbeiten`` counts them towards ``MAX_ABBRUECHE``.
        """
        try:
            with self.env.cr.savepoint():
                return arbeit(), None
        except TranskriptFehler as fehler:
            return None, fehler
        except NEBENLAEUFIG:
            # Sperren und Serialisierung: der Cron-Lauf endet, der nächste wiederholt
            raise
        except Exception as fehler:  # noqa: BLE001 - nie Inhalte ins Log, Auftrag bleibt bearbeitbar
            if self.env.context.get(UNERWARTET_WEITERGEBEN):
                raise
            _logger.warning("[wb_voip_transkript] Auftrag %s: unerwarteter Fehler (%s)",
                            self.id, type(fehler).__name__)
            return None, TranskriptFehler('voruebergehend', 'Unexpected error (%s)' % type(fehler).__name__)

    def _naechster_versuch(self):
        """Return the time of the next attempt after ``versuche`` attempts (``BACKOFF_MIN``)."""
        stufe = min(self.versuche or 0, len(BACKOFF_MIN) - 1)
        return fields.Datetime.now() + timedelta(minutes=BACKOFF_MIN[stufe])

    def _fehlschlag(self, fehler):
        """Handle a failed step: retry later with backoff, or ``fehler`` for good if the error is
        permanent or the state lasts ``MAX_FEHLERZEIT_H``."""
        self.ensure_one()
        text = (fehler.text or '')[:MAX_FEHLER_TEXT]
        _logger.warning("[wb_voip_transkript] Auftrag %s, Anbieter %s: %s (%s)",
                        self.id, self.anbieter_id.code or '-', fehler.art, text)
        if fehler.art == 'dauerhaft' or self._zu_lange():
            self._endgueltig(text)
            return
        self.write({'versuche': (self.versuche or 0) + 1, 'naechster_versuch': self._naechster_versuch(),
                    'fehler_text': text})

    def _endgueltig(self, text):
        """Set ``fehler`` for good and tell the transcript managers (without content)."""
        self.ensure_one()
        werte = {'zustand': 'fehler', 'naechster_versuch': False, 'fehler_text': text}
        if self.extern_id and not self.anbieter_loeschen_ab and 'loeschen' in self._faehigkeiten():
            werte['anbieter_loeschen_ab'] = fields.Datetime.now()
            self._ausloesen('cron_anbieter_loeschen')
        self.write(werte)
        self.message_post(body=self.env._("Transcription failed: %s", text), subtype_xmlid='mail.mt_note')
        self._manager_melden(self.env._("Transcription failed"), self.env._(
            "Job %(auftrag)s could not be processed: %(grund)s", auftrag=self.id, grund=text))
        self._status_melden()

    def _warten(self):
        """The provider is still working: ask again later, give up after ``MAX_FEHLERZEIT_H``."""
        if self._zu_lange():
            self._fehlschlag(TranskriptFehler('dauerhaft', 'No result from the provider in time'))
            return
        self.write({'versuche': (self.versuche or 0) + 1, 'naechster_versuch': self._naechster_versuch()})

    # --- Sperre und Durchlauf ---

    @api.model
    def _holen(self, auftrag_id, zustaende):
        """Lock job ``auftrag_id`` if it is still in one of ``zustaende``; return it (sudo) or an
        empty set if another transaction holds it or its state changed."""
        try:
            with self.env.cr.savepoint():
                self.env.cr.execute(SQL(
                    "SELECT id FROM wb_voip_transkript_auftrag WHERE id = %s AND zustand IN %s "
                    "FOR UPDATE SKIP LOCKED", auftrag_id, tuple(zustaende)))
                gefunden = self.env.cr.fetchone()
        except NEBENLAEUFIG:
            # seit dem Lesen von einer anderen Transaktion geändert: im nächsten Lauf neu
            return self.browse()
        if not gefunden:
            return self.browse()
        # sudo: Crons arbeiten ohne Benutzerrechte; jeder Schritt betrifft nur diesen Auftrag
        auftrag = self.sudo().browse(auftrag_id)
        auftrag.invalidate_recordset()
        return auftrag

    @api.model
    def _verarbeiten(self, domain, zustaende, schritt):
        """Run method ``schritt`` for every job matching ``domain``, each locked and with its
        state checked; commits after every job when running as cron. Steps with provider calls
        (``EXTERNE_SCHRITTE``) first record and commit the attempt (``_versuch_beginnen``)."""
        im_cron = bool(self.env.context.get('ir_cron_progress_id'))
        beginn = time.monotonic()
        extern = schritt in EXTERNE_SCHRITTE
        # sudo: Cron des Servers über alle Firmen
        ids = self.sudo().search(domain, order='id').ids
        for nummer, auftrag_id in enumerate(ids, start=1):
            auftrag = self._holen(auftrag_id, zustaende)
            if auftrag and extern:
                auftrag = auftrag._versuch_beginnen(zustaende, schritt, im_cron, beginn)
            if auftrag:
                unerwartet = False
                try:
                    with self.env.cr.savepoint():
                        getattr(auftrag.with_context(**{UNERWARTET_WEITERGEBEN: extern}), schritt)()
                except NEBENLAEUFIG:
                    raise
                except Exception as fehler:  # noqa: BLE001 - ein Auftrag hält die anderen (und die Tonfrist) nie auf
                    _logger.warning("[wb_voip_transkript] Auftrag %s: %s fehlgeschlagen (%s)",
                                    auftrag_id, schritt, type(fehler).__name__)
                    unerwartet = True
                if extern:
                    auftrag._versuch_beenden(schritt, unerwartet)
            if im_cron and self.env['ir.cron']._commit_progress(1, remaining=len(ids) - nummer) <= 0:
                break

    # --- Bezahlte Aufrufe begrenzen (Zeitlimit des Crons) ---

    def _versuch_beginnen(self, zustaende, schritt, im_cron, beginn):
        """Record the provider call of ``schritt`` before it happens; return the job locked again,
        or an empty set if the step must not run now.

        A marker left by the previous run means that run died during the call (``limit_time_real_cron``
        or a restart rolled everything else back): it counts as an interrupted call, with backoff,
        and after ``MAX_ABBRUECHE`` the job fails for good, so a paid call is never repeated every
        minute. In cron mode the marker and the next attempt are committed before the call, and the
        call happens only if the remaining cron time allows it (``_zeit_reicht``).
        """
        self.ensure_one()
        if self.versuch_seit:
            if self._abbruch_zaehlen(schritt, 'Provider call interrupted repeatedly (cron time limit)'):
                return self.browse()
        if im_cron and not self._zeit_reicht(schritt, beginn):
            return self.browse()
        jetzt = fields.Datetime.now()
        stufe = min(self.abbrueche or 0, len(BACKOFF_MIN) - 1)
        # Der Schritt setzt naechster_versuch selbst neu; bleibt er stehen, gilt diese Wartezeit
        self.write({'versuch_seit': jetzt, 'naechster_versuch': jetzt + timedelta(minutes=BACKOFF_MIN[stufe])})
        if not im_cron:
            return self
        # festschreiben, bevor der Anbieter gerufen wird; danach die Zeile wieder sperren
        self.env['ir.cron']._commit_progress(0)
        return self._holen(self.id, zustaende)

    def _abbruch_zaehlen(self, schritt, text):
        """Count one interrupted or unexpectedly failed provider call of ``schritt``; return True if
        that was the ``MAX_ABBRUECHE``-th in a row and the job ended: ``fehler`` with ``text``, or
        for the summary step the transcript alone (spec 12)."""
        self.ensure_one()
        abbrueche = (self.abbrueche or 0) + 1
        _logger.warning("[wb_voip_transkript] Auftrag %s: Anbieteraufruf abgebrochen (%d von %d)",
                        self.id, abbrueche, MAX_ABBRUECHE)
        self.write({'versuch_seit': False, 'abbrueche': abbrueche})
        if abbrueche < MAX_ABBRUECHE:
            return False
        if schritt == '_schritt_zusammenfassen':
            # ohne Zusammenfassung weiter: nur das Transkript anwenden (Spec 12)
            self._zusammengefasst(None)
            self.message_post(body=self.env._("Summary not available; only the transcript is applied."),
                              subtype_xmlid='mail.mt_note')
        else:
            self._endgueltig(text)
        return True

    def _versuch_beenden(self, schritt, unerwartet):
        """Close the provider call of ``schritt`` recorded by ``_versuch_beginnen``.

        A call that came to an end (result, provider error or waiting) resets the counter. An
        unexpected error (not a ``TranskriptFehler``) may follow a paid call: it counts like an
        interrupted call, waits per ``BACKOFF_MIN`` and ends the job after ``MAX_ABBRUECHE``, so a
        broken job is never retried every minute without end.
        """
        self.ensure_one()
        # der Schritt ist per Savepoint zurückgerollt: Werte frisch aus der Datenbank
        self.invalidate_recordset()
        if not unerwartet:
            self.write({'versuch_seit': False, 'abbrueche': 0})
            return
        if self._abbruch_zaehlen(schritt, 'Provider call failed repeatedly (unexpected error)'):
            return
        stufe = min(self.abbrueche, len(BACKOFF_MIN) - 1)
        self.write({'naechster_versuch': fields.Datetime.now() + timedelta(minutes=BACKOFF_MIN[stufe])})

    def _laufzeit_s(self, schritt):
        """Return the estimated longest duration (seconds) of ``schritt`` for this job."""
        self.ensure_one()
        if schritt == '_schritt_zusammenfassen':
            zusammenfasser = self.zusammenfasser_id
            adapter = zusammenfasser._adapter() if zusammenfasser else None
            if adapter is None or 'zusammenfassung' in self._faehigkeiten():
                return 0
            return adapter._laufzeit_s(zusammenfasser)
        adapter = self.anbieter_id._adapter() if self.anbieter_id else None
        if adapter is None:
            return 0
        return adapter._laufzeit_s(self, 'senden' if schritt == '_schritt_senden' else 'abholen')

    def _zeit_reicht(self, schritt, beginn):
        """Return True if the cron run started at ``beginn`` (monotonic) has time left for
        ``schritt`` (estimate of the adapter plus ``ZEIT_RESERVE_S``).

        If even a fresh run is too short, the call still happens (the committed attempt bounds the
        repeats to ``MAX_ABBRUECHE``) and the transcript managers get a to-do to raise the limit.
        """
        grenze = cron_zeitgrenze_s()
        if not grenze:
            return True
        benoetigt = self._laufzeit_s(schritt) + ZEIT_RESERVE_S
        if benoetigt <= grenze - (time.monotonic() - beginn):
            return True
        if benoetigt <= grenze:
            # nur dieser Lauf ist schon zu weit: der nächste Lauf versucht es mit voller Zeit
            return False
        _logger.warning("[wb_voip_transkript] Auftrag %s: Zeitlimit des Crons (%s s) kürzer als %s (%s s)",
                        self.id, grenze, schritt, benoetigt)
        anbieter = self.zusammenfasser_id if schritt == '_schritt_zusammenfassen' else self.anbieter_id
        self._manager_melden(self.env._("Cron time limit too short"), self.env._(
            "Job %(auftrag)s: a call to the provider %(anbieter)s may take up to %(sekunden)s seconds, "
            "but a cron run may only take %(grenze)s seconds. If the run is stopped, the call is repeated "
            "at most %(versuche)s times. Please raise limit_time_real_cron in the Odoo configuration.",
            auftrag=self.id, anbieter=anbieter.name, sekunden=benoetigt, grenze=grenze,
            versuche=MAX_ABBRUECHE))
        return True

    @api.model
    def _faellig(self, zustaende):
        return [('zustand', 'in', zustaende), '|', ('naechster_versuch', '=', False),
                ('naechster_versuch', '<=', fields.Datetime.now())]

    # --- Crons ---

    @api.model
    def _cron_senden(self):
        """Send uploaded jobs to their provider (``hochgeladen`` → ``gesendet``)."""
        self._verarbeiten(self._faellig(('hochgeladen',)), ('hochgeladen',), '_schritt_senden')

    @api.model
    def _cron_abholen(self):
        """Fetch results of sent jobs (``gesendet`` → ``transkribiert``)."""
        self._verarbeiten(self._faellig(('gesendet',)), ('gesendet',), '_schritt_abholen')

    @api.model
    def _cron_zusammenfassen(self):
        """Summarise transcribed jobs (``transkribiert`` → ``zusammengefasst``)."""
        self._verarbeiten(self._faellig(('transkribiert',)), ('transkribiert',), '_schritt_zusammenfassen')

    @api.model
    def _cron_anwenden(self):
        """Apply summarised jobs (``zusammengefasst`` → ``angewendet``)."""
        self._verarbeiten(self._anwenden_faellig(), ('zusammengefasst',), '_schritt_anwenden')

    @api.model
    def _anwenden_faellig(self):
        """Return the domain of the jobs the cron applies; extensions narrow it (e.g. dictations
        only after confirmation, ``diktat.py``)."""
        return self._faellig(('zusammengefasst',))

    @api.model
    def _cron_abbruch(self):
        """End recordings without a new chunk for ``ABBRUCH_OHNE_STUECK_MIN`` (tab closed or
        crashed): ``hochgeladen`` as a partial recording, ``abgebrochen`` without any audio."""
        grenze = self._abbruch_grenze()
        # sudo: Cron des Servers über alle Firmen
        laufend = self.sudo().search([('zustand', '=', 'aufnahme')])
        faellig = laufend.filtered(lambda auftrag: auftrag._letzte_aktivitaet() < grenze)
        self._verarbeiten([('id', 'in', faellig.ids)], ('aufnahme',), '_schritt_abbruch')

    @api.model
    def _abbruch_grenze(self):
        return fields.Datetime.now() - timedelta(minutes=ABBRUCH_OHNE_STUECK_MIN)

    def _letzte_aktivitaet(self):
        """Return the last sign of the recording: chunk, keep-alive while on hold, else start."""
        zeiten = [zeit for zeit in (self.letztes_stueck_am, self.letztes_lebenszeichen_am) if zeit]
        return max(zeiten) if zeiten else self.create_date

    @api.model
    def _cron_ton_frist(self):
        """Delete audio at the latest ``ton_frist_h`` after the last chunk, in every state and
        without licence (spec 6.7)."""
        jetzt = fields.Datetime.now()
        # sudo: Cron des Servers über alle Firmen; Frist ist eine Firmeneinstellung (Manager)
        kandidaten = self.sudo().search([
            ('ton_geloescht_am', '=', False), '|', ('stuecke', '>', 0), ('ton_attachment_id', '!=', False)])
        faellig = self.browse()
        for firma in kandidaten.company_id:
            stunden = firma.sudo().wb_voip_transkript_ton_frist_h or TON_FRIST_H_STANDARD
            grenze = jetzt - timedelta(hours=min(max(stunden, 1), TON_FRIST_H_MAX))
            faellig |= kandidaten.filtered(lambda auftrag: auftrag.company_id == firma and (
                auftrag.letztes_stueck_am or auftrag.create_date) <= grenze)
        self._verarbeiten([('id', 'in', faellig.ids)], ALLE_ZUSTAENDE, '_schritt_ton_frist')

    @api.model
    def _cron_anbieter_loeschen(self):
        """Delete the data of finished or revoked jobs at providers that can delete."""
        self._verarbeiten([('anbieter_loeschen_ab', '!=', False)], ALLE_ZUSTAENDE, '_schritt_anbieter_loeschen')

    # --- Schritte (gesperrter Auftrag, sudo) ---

    def _schritt_senden(self):
        def senden():
            adapter = self._adapter_pflicht()
            extern_id = adapter._senden(self, self._spuren(), MIMETYPE)
            if not isinstance(extern_id, str) or not 0 < len(extern_id) <= MAX_EXTERN_ID:
                raise TranskriptFehler('dauerhaft', 'Invalid ID from the provider')
            self.write({'zustand': 'gesendet', 'extern_id': extern_id, 'versuche': 0,
                        'naechster_versuch': False, 'fehler_text': False})
            self._ausloesen('cron_abholen')

        _ergebnis, fehler = self._sicher(senden)
        if fehler:
            self._fehlschlag(fehler)
        else:
            self._status_melden()

    def _schritt_abholen(self):
        def abholen():
            adapter = self._adapter_pflicht()
            status = adapter._status(self)
            if status == 'wartet':
                return 'wartet'
            if status != 'fertig':
                raise TranskriptFehler('dauerhaft', 'Invalid status from the provider')
            self._ergebnis_speichern(_ergebnis_pruefen(adapter._ergebnis(self)))
            werte = {'zustand': 'transkribiert', 'versuche': 0, 'naechster_versuch': False,
                     'fehler_text': False, 'kosten_minuten': self._kosten_minuten()}
            if 'loeschen' in self._faehigkeiten():
                werte['anbieter_loeschen_ab'] = fields.Datetime.now()
                self._ausloesen('cron_anbieter_loeschen')
            self.write(werte)
            # Ton nach dem Ergebnis löschen (Spec 9.9)
            self._ton_loeschen()
            self._ausloesen('cron_zusammenfassen')
            return 'fertig'

        ergebnis, fehler = self._sicher(abholen)
        if fehler:
            self._fehlschlag(fehler)
        elif ergebnis == 'wartet':
            self._warten()
        else:
            self._status_melden()

    def _sprecher(self, spur):
        """Return the speaker label of track ``spur``: a neutral label for the employee (data
        minimisation, spec 8.3 lists only the contact's name), the contact's name, else the neutral
        "Speaker" (no contact, or the provider separated the speakers itself)."""
        if spur == '0':
            return SPRECHER_MITARBEITER
        if spur == '1' and self.partner_id.name:
            return self.partner_id.name
        return SPRECHER_UNBEKANNT

    def _text_mit_sprechern(self, ergebnis):
        """Return the transcript as lines ``Speaker: text`` in time order."""
        segmente = sorted(ergebnis['segmente'], key=lambda segment: segment['start'])
        zeilen = ['%s: %s' % (self._sprecher(segment['spur']), segment['text'].strip())
                  for segment in segmente if segment['text'].strip()]
        return '\n'.join(zeilen) or ergebnis['text']

    def _kontext(self):
        """Return the context for the summary: only company, contact, direction, date."""
        return {
            'firma': self.company_id.name or '',
            'kontakt': self.partner_id.name or '',
            'richtung': self.anruf_id.richtung or '',
            'datum': fields.Date.to_string(fields.Datetime.context_timestamp(self, self.create_date).date())
            if self.create_date else '',
        }

    def _zusammenfassung_holen(self, ergebnis):
        """Return the summary ``{'zusammenfassung_html', 'aufgaben', 'themen'}`` of ``ergebnis``
        or ``None``."""
        Pruefer = self.env['wb.voip.zusammenfassung.adapter']
        if 'zusammenfassung' in self._faehigkeiten():
            # Der Transkriptionsanbieter fasst selbst zusammen; der Zusammenfasser entfällt
            if not (ergebnis.get('zusammenfassung_html') or ergebnis.get('aufgaben')):
                return None
            return Pruefer._antwort_pruefen({
                'zusammenfassung_html': ergebnis.get('zusammenfassung_html') or '',
                'aufgaben': ergebnis.get('aufgaben') or [], 'themen': []})
        zusammenfasser = self.zusammenfasser_id
        if not (zusammenfasser and zusammenfasser.aktiv and ergebnis['text'].strip()):
            return None
        adapter = zusammenfasser._adapter()
        if adapter is None:
            raise TranskriptFehler('dauerhaft', 'No adapter installed for the summary provider')
        daten = adapter._zusammenfassen(zusammenfasser, self._text_mit_sprechern(ergebnis), self._kontext())
        return Pruefer._antwort_pruefen(daten)

    def _schritt_zusammenfassen(self):
        ergebnis, fehler = self._sicher(self._ergebnis_lesen)
        if fehler:
            # ohne lesbares Ergebnis gibt es auch nichts anzuwenden
            self._endgueltig(fehler.text)
            return

        def zusammenfassen():
            daten = self._zusammenfassung_holen(ergebnis)
            self._zusammengefasst(daten)

        _ergebnis, fehler = self._sicher(zusammenfassen)
        if not fehler:
            return
        if fehler.art == 'voruebergehend' and not self._zu_lange():
            self._fehlschlag(fehler)
            return
        # Zusammenfassung nicht möglich: nur das Transkript anwenden (Spec 12)
        _logger.warning("[wb_voip_transkript] Auftrag %s: Zusammenfassung nicht verfügbar (%s)",
                        self.id, (fehler.text or '')[:MAX_FEHLER_TEXT])
        self._zusammengefasst(None)
        self.message_post(body=self.env._("Summary not available; only the transcript is applied."),
                          subtype_xmlid='mail.mt_note')

    def _zusammengefasst(self, daten):
        werte = {'zustand': 'zusammengefasst', 'versuche': 0, 'naechster_versuch': False,
                 'fehler_text': False}
        if daten:
            # Html-Feld: html_sanitize beim Schreiben entfernt Skripte und Ereignisattribute
            werte['zusammenfassung'] = daten['zusammenfassung_html'] or False
            werte['aufgaben_json'] = json.dumps(daten['aufgaben'], ensure_ascii=False) if daten['aufgaben'] else False
        self.write(werte)
        self._ausloesen('cron_anwenden')

    def _anwenden(self):
        """Put the result where the user sees it (call log, record); see ``auftrag_anwenden.py``."""
        return None

    def _schritt_anwenden(self):
        def anwenden():
            self._anwenden()
            # Rohergebnis nach dem Anwenden löschen: das Transkript steht im Anhang (Datensparsamkeit)
            self.write({'zustand': 'angewendet', 'angewendet_am': self.angewendet_am or fields.Datetime.now(),
                        'versuche': 0, 'naechster_versuch': False, 'fehler_text': False,
                        'ergebnis_roh': False, 'widerruf_token_hash': False})

        _ergebnis, fehler = self._sicher(anwenden)
        if fehler:
            self._fehlschlag(fehler)
        else:
            self._status_melden()

    def _schritt_abbruch(self):
        # unter der Sperre nochmal: Stück oder Lebenszeichen kann seit der Suche gekommen sein
        if self._letzte_aktivitaet() >= self._abbruch_grenze():
            return
        self._aufnahme_beenden(GRUND_ABBRUCH)

    def _schritt_ton_frist(self):
        if self.ton_geloescht_am:
            return
        self._ton_loeschen()
        try:
            # Meldungen dürfen das Löschen nie rückgängig machen (eigener Savepoint)
            with self.env.cr.savepoint():
                self.message_post(body=self.env._("Audio deleted after the retention period."),
                                  subtype_xmlid='mail.mt_note')
                if self.zustand in ('aufnahme', 'hochgeladen'):
                    # nie gesendet: ohne Ton gibt es nichts mehr zu tun
                    self._endgueltig('Audio deleted after the retention period')
        except NEBENLAEUFIG:
            raise
        except Exception as fehler:  # noqa: BLE001 - Ton ist gelöscht, nur die Meldung fehlt
            _logger.warning("[wb_voip_transkript] Auftrag %s: Meldung zur Tonfrist fehlgeschlagen (%s)",
                            self.id, type(fehler).__name__)

    def _beim_anbieter_loeschen(self):
        if self.extern_id:
            self._adapter_pflicht()._loeschen(self)

    def _schritt_anbieter_loeschen(self):
        if not self.anbieter_loeschen_ab:
            return
        _ergebnis, fehler = self._sicher(self._beim_anbieter_loeschen)
        if not fehler:
            # Kennung zeigt auf nichts mehr: ein späterer Widerruf löscht nicht ein zweites Mal
            self.write({'anbieter_loeschen_ab': False, 'extern_id': False})
            self.message_post(body=self.env._("Data deleted at the provider."), subtype_xmlid='mail.mt_note')
            return
        _logger.warning("[wb_voip_transkript] Auftrag %s, Anbieter %s: Löschen fehlgeschlagen (%s, %s)",
                        self.id, self.anbieter_id.code or '-', fehler.art, (fehler.text or '')[:MAX_FEHLER_TEXT])
        abgelaufen = fields.Datetime.now() - self.anbieter_loeschen_ab >= timedelta(hours=MAX_FEHLERZEIT_H)
        if fehler.art == 'dauerhaft' or abgelaufen:
            self.write({'anbieter_loeschen_ab': False})
            self._manuell_loeschen_melden()

    def _anbieter_daten_entfernen(self):
        """Have the provider delete the data of this sent job: queued for the cron if the
        provider can delete, else a to-do for the transcript managers."""
        self.ensure_one()
        if 'loeschen' in self._faehigkeiten():
            if not self.anbieter_loeschen_ab:
                # sudo: Serverfeld; Aufrufer (Widerruf) wurde geprüft
                self.sudo().write({'anbieter_loeschen_ab': fields.Datetime.now()})
                self._ausloesen('cron_anbieter_loeschen')
        else:
            self._manuell_loeschen_melden()

    # --- Webhook ---

    def _webhook_url(self):
        """Return the webhook URL of this job with a fresh token (only its hash is stored)."""
        self.ensure_one()
        token = secrets.token_urlsafe(32)
        # sudo: Serverfeld nur für Administratoren
        self.sudo().write({'webhook_token_hash': token_hash(token)})
        return '%s%s%s/%s' % (self.get_base_url(), WEBHOOK_ROUTE, self.anbieter_id.code, token)

    @api.model
    def _webhook_auftrag(self, code, token):
        """Return the job (as superuser) whose webhook token is ``token`` for adapter ``code``,
        else an empty set."""
        gesucht = token_hash(token)
        # sudo: öffentlicher Aufruf ohne Benutzer; bis zur Tokenprüfung nur diese Suche. Danach
        # schreibt der technische Superuser (write_uid statt leer).
        auftrag = self.with_user(api.SUPERUSER_ID).search([('webhook_token_hash', '=', gesucht)], limit=1)
        if (not auftrag or auftrag.anbieter_id.code != code
                or not hmac.compare_digest(auftrag.webhook_token_hash or '', gesucht)):
            return self.browse()
        return auftrag

    @api.model
    def _webhook_url_anbieter(self, anbieter, token):
        """Return the webhook URL of ``anbieter`` for providers whose webhook covers the whole
        account (one URL for all jobs); ``token`` is the plain provider token."""
        return '%s%s%s/%s' % (anbieter.get_base_url(), WEBHOOK_ROUTE, anbieter.code, token)

    @api.model
    def _webhook_anbieter(self, code, token):
        """Return the provider (as superuser) whose webhook token is ``token`` for adapter
        ``code``, else an empty set."""
        # sudo: öffentlicher Aufruf ohne Benutzer; nur die Anbieter dieses Codes, Vergleich in
        # konstanter Zeit. Danach schreibt der technische Superuser (write_uid statt leer).
        Anbieter = self.env['wb.voip.transkript.anbieter'].with_user(api.SUPERUSER_ID)
        for anbieter in Anbieter.search([('code', '=', code)]):
            gespeichert = anbieter._webhook_token()
            if gespeichert and hmac.compare_digest(gespeichert.encode(), token.encode()):
                return anbieter
        return Anbieter.browse()

    @api.model
    def _webhook_auftrag_extern(self, anbieter, extern_id):
        """Return the job (as superuser) of ``anbieter`` with ``extern_id``, else an empty set."""
        if not (anbieter and extern_id and isinstance(extern_id, str)):
            return self.browse()
        # sudo: wie _webhook_auftrag; Anbieter ist über sein Token geprüft
        return self.with_user(api.SUPERUSER_ID).search(
            [('anbieter_id', '=', anbieter.id), ('extern_id', '=', extern_id)], limit=1)

    @api.model
    def _webhook_anbieter_abholen(self, anbieter):
        """Wake the fetch cron if ``anbieter`` has sent jobs (webhook without a known job).

        Only the cron is woken; the times of the next attempts stay as they are (backoff)."""
        # sudo: wie _webhook_auftrag_extern; nur ob offene Aufträge des geprüften Anbieters bestehen
        if self.with_user(api.SUPERUSER_ID).search_count(
                [('anbieter_id', '=', anbieter.id), ('zustand', '=', 'gesendet')], limit=1):
            self._ausloesen('cron_abholen')

    def _webhook_eingang(self, extern_id):
        """Wake fetching if the provider reported this job's ``extern_id``; return True if so.

        Only the time of the next attempt is reset; the body is never taken as a result.
        """
        self.ensure_one()
        if self.zustand != 'gesendet' or not extern_id or extern_id != self.extern_id:
            return False
        # ohne Warten: hält der Abhol-Cron die Zeile, holt er ohnehin gerade ab
        gesperrt = self._holen(self.id, ('gesendet',))
        if gesperrt.naechster_versuch:
            gesperrt.write({'naechster_versuch': False})
        self._ausloesen('cron_abholen')
        return True

    # --- Aktionen (Transkript-Manager) ---

    # Begonnenes läuft ohne gültige VTRS-Lizenz zu Ende (Entscheidung 06.12.2026, Spec 11/12): der
    # Auftrag entstand nur mit Lizenz; neue Aufnahmen und Diktate sperrt der Start weiter
    @nur_voip_benutzer
    @lizenz_erforderlich('VOIP', begonnenes=True)
    def action_erneut(self):
        """Send a failed job again (transcript managers only, only while its audio exists)."""
        self.ensure_one()
        if not self.env.user.has_group(GRUPPE_MANAGER):
            raise AccessError(self.env._("For transcript managers only."))
        self.check_access('write')
        # sudo: Serverfelder; Gruppe und Datensatzregeln oben geprüft
        auftrag = self.sudo()
        auftrag._sperren()
        if auftrag.zustand != 'fehler':
            raise UserError(self.env._("Only failed jobs can be sent again."))
        if auftrag.ton_geloescht_am or not auftrag.stuecke:
            raise UserError(self.env._("Audio already deleted. The job cannot be sent again."))
        if auftrag.extern_id:
            auftrag._alten_stand_loeschen()
        auftrag.write({'zustand': 'hochgeladen', 'versuche': 0, 'naechster_versuch': False,
                       'fehler_text': False, 'extern_id': False, 'anbieter_loeschen_ab': False,
                       'versuch_seit': False, 'abbrueche': 0})
        auftrag.message_post(body=self.env._("Sent again by %s.", self.env.user.name),
                             subtype_xmlid='mail.mt_note')
        auftrag._ausloesen('cron_senden')
        auftrag._status_melden()
        return True

    def _alten_stand_loeschen(self):
        """Delete the data of the previous attempt at the provider before sending again; if that
        is not possible, the transcript managers delete it by hand."""
        if 'loeschen' in self._faehigkeiten():
            _ergebnis, fehler = self._sicher(self._beim_anbieter_loeschen)
            if not fehler:
                return
        self._manuell_loeschen_melden()
