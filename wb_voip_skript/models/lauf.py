import datetime
import logging
import math
import re

import psycopg2

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import SQL

from odoo.addons.wb_voip.tools.lizenz import lizenz_erforderlich
from odoo.addons.wb_voip.models import PRODUKT_CODE as VOIP_CODE
from odoo.addons.wb_voip.models.wb_voip_anruf import FINALE_ZUSTAENDE
from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

from . import PRODUKT_CODE
from ..tools import bedingung, platzhalter, zeichen

_logger = logging.getLogger(__name__)

# Aufbewahrung beendeter Läufe und verwaister Antworten (Systemparameter, in Tagen)
AUFBEWAHRUNG_PARAMETER = 'wb_voip_skript.aufbewahrung_tage'
AUFBEWAHRUNG_STANDARD = 90
# Obergrenze (100 Jahre): größere Werte wären ein Tippfehler und führten zu OverflowError beim Rechnen
AUFBEWAHRUNG_MAX = 36500
# Löschen in Stapeln wie im Kern (wb_voip: LOESCH_STAPEL), im Cron mit Commit je Stapel
LOESCH_STAPEL = 1000
# Grenzen gegen unbegrenzt wachsende Läufe (Schleifen, Einwand-Sprünge) und große Eingaben
MAX_PFAD = 200
MAX_EINWAENDE = 500
MAX_ANTWORT_TEXT = 2000
# Läufe, die so lange nach dem Start noch offen sind, schließt der Cron (Art.-9-Sicht des Agenten endet)
LAUF_HOECHSTDAUER = datetime.timedelta(hours=4)
_LEERRAUM = ' \t\n\r'
_ISO_DATUM = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}')
_STEUERZEICHEN = zeichen.STEUERZEICHEN
# Vorbelegung (z. B. aus einem Webhook): Schreibweisen für Ja/Nein, Trenner für Mehrfachauswahl
_JA = frozenset({'ja', 'j', 'yes', 'y', 'true', '1', 'x', 'wahr'})
_NEIN = frozenset({'nein', 'n', 'no', 'false', '0', 'falsch'})
_MEHRFACH_TRENNER = re.compile(r'[,;|\n]')
_DATUM_DE = re.compile(r'([0-9]{1,2})\.([0-9]{1,2})\.([0-9]{4})')
_ZAHL = re.compile(r'[+-]?[0-9]+([.,][0-9]+)?')
# „5.000“ oder „5,000“: Tausender- oder Dezimaltrenner? Mehrdeutig, deshalb kein Vorschlag
_ZAHL_MEHRDEUTIG = re.compile(r'[+-]?[0-9]{1,3}[.,][0-9]{3}')


def _id_pruefen(env, wert, pflicht=False):
    """Return ``wert`` as record id (``0`` for "none"); raise ``UserError`` on anything else."""
    if wert is False or wert is None:
        if pflicht:
            raise UserError(env._("Invalid request."))
        return 0
    # bool ist eine Unterklasse von int, gilt hier aber nicht als ID
    if isinstance(wert, bool) or not isinstance(wert, int) or not 0 < wert < 2 ** 31:
        raise UserError(env._("Invalid request."))
    return wert


def _antwort_normalisieren(frage, wert):
    """Return the answer ``wert`` for ``frage`` in stored form, ``None`` if empty.

    Raises ``ValueError`` if the value does not fit the question type.
    """
    if wert is None:
        return None
    typ = frage.typ
    if typ == 'janein':
        if not isinstance(wert, bool):
            raise ValueError
        return wert
    if typ == 'zahl':
        if isinstance(wert, bool) or not isinstance(wert, (int, float)):
            raise ValueError
        # Nur Zahlen, die JavaScript exakt darstellt (wie in den Bedingungen)
        if isinstance(wert, float) and not math.isfinite(wert):
            raise ValueError
        if abs(wert) > bedingung.MAX_GANZZAHL:
            raise ValueError
        return wert
    if typ == 'mehrfach':
        if not isinstance(wert, list):
            raise ValueError
        optionen = frage.optionen or []
        # Nie mehr Werte als Optionen (begrenzt die Anfrage), jede Option höchstens einmal
        if len(wert) > len(optionen):
            raise ValueError
        auswahl = []
        for teil in wert:
            if not isinstance(teil, str) or teil not in optionen or teil in auswahl:
                raise ValueError
            auswahl.append(teil)
        return auswahl or None
    if not isinstance(wert, str) or _STEUERZEICHEN.search(wert):
        raise ValueError
    if not wert.strip(_LEERRAUM):
        return None
    if typ == 'auswahl':
        if wert not in (frage.optionen or []):
            raise ValueError
        return wert
    if typ == 'datum':
        # Nur ISO-Datum JJJJ-MM-TT (so vergleichen auch die Bedingungen)
        if not _ISO_DATUM.fullmatch(wert):
            raise ValueError
        datetime.date.fromisoformat(wert)
        return wert
    if len(wert) > MAX_ANTWORT_TEXT:
        raise ValueError
    return wert


def _vorschlag_umwandeln(frage, text):
    """Return the free text ``text`` as answer to ``frage`` in stored form, or ``None``.

    For suggestions that do not come from the agent (e.g. a web form). Anything that does not fit
    the question type is dropped instead of raising: a suggestion must never block the run.
    """
    if not isinstance(text, str):
        return None
    text = text.strip(_LEERRAUM)
    if not text:
        return None
    typ = frage.typ
    optionen = frage.optionen or []
    wert = text
    if typ == 'janein':
        klein = text.lower()
        wert = True if klein in _JA else False if klein in _NEIN else None
    elif typ == 'zahl':
        if not _ZAHL.fullmatch(text) or _ZAHL_MEHRDEUTIG.fullmatch(text):
            return None
        zahl = text.replace(',', '.')
        wert = float(zahl) if '.' in zahl else int(zahl)
    elif typ == 'datum':
        treffer = _DATUM_DE.fullmatch(text)
        if treffer:
            tag, monat, jahr = treffer.groups()
            wert = f'{jahr}-{int(monat):02d}-{int(tag):02d}'
    elif typ == 'auswahl':
        wert = next((o for o in optionen if o.casefold() == text.casefold()), None)
    elif typ == 'mehrfach':
        wert = []
        for teil in _MEHRFACH_TRENNER.split(text):
            option = next((o for o in optionen if o.casefold() == teil.strip(_LEERRAUM).casefold()), None)
            if option and option not in wert:
                wert.append(option)
    elif len(text) > MAX_ANTWORT_TEXT:
        wert = text[:MAX_ANTWORT_TEXT]
    try:
        return _antwort_normalisieren(frage, wert)
    except ValueError:
        return None


class WbVoipSkriptLauf(models.Model):
    """A run of a published script version during a call: path, answers and objections."""

    _name = 'wb.voip.skript.lauf'
    _description = 'Call script run'
    _order = 'create_date desc, id desc'

    fassung_id = fields.Many2one(
        'wb.voip.skript.fassung', string='Version', required=True, readonly=True,
        ondelete='cascade', index=True)
    company_id = fields.Many2one(
        related='fassung_id.company_id', string='Company', store=True, index=True)
    user_id = fields.Many2one(
        'res.users', string='Agent', required=True, readonly=True, index=True,
        ondelete='cascade', default=lambda self: self.env.user)
    anruf_id = fields.Many2one(
        'wb.voip.anruf', string='Call', readonly=True, ondelete='set null',
        index='btree_not_null')
    # Antworten folgen der Löschung von Vorgang und Kontakt
    lead_id = fields.Many2one(
        'crm.lead', string='Opportunity', readonly=True, ondelete='cascade',
        index='btree_not_null')
    partner_id = fields.Many2one(
        'res.partner', string='Contact', readonly=True, ondelete='cascade',
        index='btree_not_null')
    pfad = fields.Json(string='Path', readonly=True, copy=False)
    aktueller_schritt_id = fields.Many2one(
        'wb.voip.skript.schritt', string='Current step', readonly=True, ondelete='restrict')
    beendet = fields.Boolean(string='Finished', readonly=True, copy=False, index=True)
    einwand_log = fields.Json(string='Objections used', readonly=True, copy=False)
    antwort_ids = fields.One2many('wb.voip.skript.antwort', 'lauf_id', string='Answers')
    # Vorschläge für noch unbeantwortete Fragen ``{key: Wert}`` (z. B. aus einer Webanfrage, siehe
    # _wb_voip_vorbelegung). Nur der Server liest sie; an den Client gehen sie über _zustand. Geleert je
    # Schritt nach dem Weiter und beim Beenden des Laufs (Datensparsamkeit)
    vorbelegung = fields.Json(string='Suggested answers', readonly=True, copy=False,
                              groups='base.group_system')

    _anruf_fassung_eindeutig = models.UniqueIndex(
        '(anruf_id, fassung_id) WHERE anruf_id IS NOT NULL',
        "A call has only one run per script version.")
    # Ohne Anruf höchstens ein offener Lauf je Agent, Fassung und Ziel (Start nimmt ihn wieder auf;
    # der Index fängt zwei gleichzeitige Starts ab)
    _offen_ohne_anruf_eindeutig = models.UniqueIndex(
        '(user_id, fassung_id, COALESCE(lead_id, 0), COALESCE(partner_id, 0)) '
        'WHERE anruf_id IS NULL AND beendet IS NOT TRUE',
        "There is already an open run of this script for the same record.")

    # --- Hilfen ---------------------------------------------------------------------------------

    def _eigener_gesperrt(self):
        """Check that the single run belongs to the caller; lock it and return it with sudo."""
        self.ensure_one()
        self.check_access('read')  # Datensatzregel: fremde Läufe sind für Agenten unsichtbar
        if self.user_id != self.env.user:
            # Absicherung, falls eine Erweiterung fremde Läufe lesbar macht: bedienen nur eigene
            raise AccessError(self.env._("This is not your script run."))
        # Zwei Fenster desselben Laufs nacheinander abarbeiten, nicht gleichzeitig
        self.env.cr.execute(SQL(
            'SELECT id FROM wb_voip_skript_lauf WHERE id = %s FOR UPDATE', self.id))
        self.invalidate_recordset()
        # sudo: Lauf gehört dem Aufrufer (oben geprüft); Lauf-Felder schreibt nur der Server
        return self.sudo()

    def _offen_pruefen(self):
        if self.beendet:
            raise UserError(self.env._("The script run has ended."))

    def _pfad_erweitern(self, schritt):
        pfad = list(self.pfad or [])
        if len(pfad) >= MAX_PFAD:
            raise UserError(self.env._("The script run is too long. Please start it again."))
        self.write({'pfad': pfad + [schritt.id], 'aktueller_schritt_id': schritt.id})

    def _beenden(self):
        """Mark the runs as finished (end step done or call ended); hook for extensions."""
        # sudo: Vorschläge schreibt nur der Server; beendete Läufe brauchen sie nicht mehr
        self.filtered(lambda lauf: not lauf.beendet).sudo().write({'beendet': True, 'vorbelegung': False})

    @api.model
    def _wb_voip_vorbelegung(self, fassung, anruf, lead, partner):
        """Return suggested answers ``{question key: free text}`` for a new run; hook, default none.

        Called once when a run is created, after the access checks of ``wb_voip_skript_starten``.
        Extensions (e.g. call lists with a web form) return what the person entered; the run converts
        the texts per question type and never suggests answers to special-category questions.
        """
        return {}

    @api.model
    def _vorbelegung_pruefen(self, fassung, roh):
        """Return the suggestions ``roh`` converted for the questions of ``fassung`` (``{}`` if none)."""
        if not isinstance(roh, dict) or not roh:
            return {}
        vorschlaege = {}
        # sudo: Fragen der Fassung, die der Benutzer gerade starten darf (oben geprüft)
        for frage in fassung.sudo().schritt_ids.frage_ids:
            # Besondere Kategorien (Art. 9 DSGVO) nie aus fremden Quellen vorbelegen
            if frage.besondere_kategorie or frage.key not in roh:
                continue
            wert = _vorschlag_umwandeln(frage, roh[frage.key])
            if wert is not None:
                vorschlaege[frage.key] = wert
        return vorschlaege

    @api.model
    def _cron_laeufe_beenden(self):
        """End runs still open ``LAUF_HOECHSTDAUER`` after their start (no call end, lost hang-up)."""
        grenze = fields.Datetime.now() - LAUF_HOECHSTDAUER
        # sudo: Cron des Servers über alle Läufe; schreibt nur den Zustand „beendet“
        self.sudo().search([('beendet', '=', False), ('create_date', '<', grenze)])._beenden()

    @api.model
    def _aufbewahrung_tage(self):
        """Return the retention period in days (system parameter, default ``AUFBEWAHRUNG_STANDARD``).

        ``0``, invalid values and values above ``AUFBEWAHRUNG_MAX`` give the default; ``0`` does not
        mean "keep forever".
        """
        # sudo: Systemparameter liest nur der Server (Cron)
        roh = self.env['ir.config_parameter'].sudo().get_param(AUFBEWAHRUNG_PARAMETER)
        if roh in (None, False, ''):
            return AUFBEWAHRUNG_STANDARD
        try:
            tage = int(str(roh).strip())
        except ValueError:
            tage = 0
        if not 1 <= tage <= AUFBEWAHRUNG_MAX:
            # Ungültiger Wert: lieber die Standardfrist als gar nicht oder alles löschen
            _logger.warning("Systemparameter %s ungültig (erlaubt 1 bis %s), verwende %s Tage",
                            AUFBEWAHRUNG_PARAMETER, AUFBEWAHRUNG_MAX, AUFBEWAHRUNG_STANDARD)
            return AUFBEWAHRUNG_STANDARD
        return tage

    @api.model
    def _cron_aufbewahrung(self):
        """Delete finished runs and orphaned answers older than the retention period.

        Runs: finished and last changed before the limit. A run has no end timestamp of its own;
        only the server writes runs and a finished run is never moved again, so ``write_date`` is
        the time it ended (or its last step). Their answers stay on the opportunity/contact
        (``lauf_id`` is set to null) and are deleted with it.
        Answers without opportunity and contact (the agent's own) go when recorded before the limit.
        Deletes in batches; commits per batch only when running as cron.
        """
        grenze = fields.Datetime.now() - datetime.timedelta(days=self._aufbewahrung_tage())
        # sudo: Cron des Servers über alle Firmen; löscht nur, was die Frist überschritten hat
        anzahl_antworten, fertig = self._stapelweise_loeschen(
            self.env['wb.voip.skript.antwort'].sudo(),
            [('lead_id', '=', False), ('partner_id', '=', False), ('datum', '<', grenze)])
        anzahl_laeufe = 0
        if fertig:
            anzahl_laeufe, _fertig = self._stapelweise_loeschen(
                self.sudo(), [('beendet', '=', True), ('write_date', '<', grenze)])
        if anzahl_laeufe or anzahl_antworten:
            _logger.info("Skript-Aufbewahrung: %s Läufe und %s Antworten ohne Vorgang/Kontakt gelöscht",
                         anzahl_laeufe, anzahl_antworten)

    @api.model
    def _stapelweise_loeschen(self, modell, domain):
        """Delete the records of ``modell`` matching ``domain`` in batches.

        Returns ``(deleted, done)``; ``done`` is false when the cron's time budget ran out (the
        next cron run continues). Commits after each batch only inside a cron
        (``ir.cron._commit_progress``), like the core retention cron; outside a cron (tests,
        shell) everything stays in the caller's transaction.
        """
        im_cron = bool(self.env.context.get('ir_cron_progress_id'))
        geloescht = 0
        while True:
            stapel = modell.search(domain, limit=LOESCH_STAPEL, order='id')
            if not stapel:
                return geloescht, True
            anzahl = len(stapel)
            stapel.unlink()
            geloescht += anzahl
            if im_cron:
                rest = modell.search_count(domain)
                if self.env['ir.cron']._commit_progress(anzahl, remaining=rest) <= 0:
                    return geloescht, False

    @staticmethod
    def _sichtbar(baum, antworten):
        return bedingung.pruefen(bedingung.aus_feld(baum), antworten)

    # --- Antworten ------------------------------------------------------------------------------

    def _antwort_datensaetze(self):
        """Return all answer records of the run (sudo, for the server's own logic)."""
        self.ensure_one()
        # sudo: Antworten des Laufs für Pfad, Bedingungen und Pflichtfragen; der Aufrufer hat den
        # Lauf geprüft. Werte gehen nur über _zustand (mit Benutzerrechten) an den Client
        return self.env['wb.voip.skript.antwort'].sudo().search([('lauf_id', '=', self.id)])

    def _antworten(self):
        """Return the stored answers of the run as ``{key: value}`` (empty answers are missing)."""
        return {antwort.key: antwort._wert() for antwort in self._antwort_datensaetze()}

    def _antworten_speichern(self, schritt, werte, ausgeblendet=frozenset()):
        """Store the answers to the questions of ``schritt`` and write mapped fields.

        :param werte: ``{key: value}`` for every question of the step, already validated and
            normalized; ``None`` means "no answer" (remove a stored one)
        :param ausgeblendet: keys of questions hidden by their condition; their answers are
            removed even if the agent cannot read them
        """
        self.ensure_one()
        # sudo: Antworten haben für Benutzer nur Leserecht (ACL); anlegen, ändern und löschen darf
        # nur der Server. Der Aufrufer hat den Lauf als seinen eigenen geprüft (_eigener_gesperrt),
        # Werte sind validiert, Felder schreibt _feld_schreiben mit den Rechten des Agenten
        Antwort = self.env['wb.voip.skript.antwort'].sudo()
        bisher = {antwort.frage_id.id: antwort for antwort in self._antwort_datensaetze()}
        jetzt = fields.Datetime.now()
        for frage in schritt.frage_ids.sorted(lambda f: (f.sequence, f.id)):
            if frage.key not in werte:
                continue
            wert = werte[frage.key]
            antwort = bisher.get(frage.id, Antwort)
            if wert is None:
                if (antwort and frage.key not in ausgeblendet
                        and not antwort.with_user(self.user_id).has_access('read')):
                    # Der Agent sieht den Wert nicht (z. B. Art. 9): „leer“ heißt hier nicht löschen
                    continue
                # sudo-Löschen: Antworten schreibt und löscht nur der Server (Lauf geprüft)
                antwort.unlink()
                continue
            vals = Antwort._werte_vals(frage.typ, wert)
            if antwort:
                if antwort._wert() == wert:
                    continue
                vals.update({'datum': jetzt, 'user_id': self.user_id.id})
                antwort.write(vals)
            else:
                vals.update({
                    'lauf_id': self.id,
                    'fassung_id': self.fassung_id.id,
                    'frage_id': frage.id,
                    'key': frage.key,
                    'frage_text': frage.text,
                    'typ': frage.typ,
                    'lead_id': self.lead_id.id,
                    'partner_id': self.partner_id.id,
                    'anruf_id': self.anruf_id.id,
                    'user_id': self.user_id.id,
                    'datum': jetzt,
                })
                antwort = Antwort.create(vals)
            # Feld mit den Rechten des Agenten schreiben (nie bei besonderen Kategorien)
            antwort._feld_schreiben(frage, wert, self.user_id)

    def _antworten_verwerfen(self, keys):
        """Remove the answers to the questions ``keys`` (going back over a step)."""
        self.ensure_one()
        # sudo-Löschen: siehe _antwort_datensaetze
        self._antwort_datensaetze().filtered(lambda a: a.key in keys).unlink()

    def _antworten_lesbar(self):
        """Return ``{key: value}`` of the run's answers the current user may read (for the client)."""
        self.ensure_one()
        antworten = self.env['wb.voip.skript.antwort'].sudo(False).search(
            [('lauf_id', '=', self.id)])
        return {antwort.key: antwort._wert() for antwort in antworten}

    # --- Zustand --------------------------------------------------------------------------------

    def _pflicht_offen(self):
        """Return the keys of visible required questions on the path taken without an answer."""
        self.ensure_one()
        antworten = self._antworten()
        offen = []
        # sudo: Inhalt der Fassung des Laufs; Zugriff auf Lauf und Fassung ist beim Start geprüft
        schritte = self.env['wb.voip.skript.schritt'].sudo().browse(
            list(dict.fromkeys(self.pfad or [])))
        for schritt in schritte:
            for frage in schritt.frage_ids.sorted(lambda f: (f.sequence, f.id)):
                if (frage.pflicht and frage.key not in offen and frage.key not in antworten
                        and self._sichtbar(frage.sichtbar_wenn, antworten)):
                    offen.append(frage.key)
        return offen

    def _zustand(self):
        """Return the state of the run for the client (current step, objections, open questions)."""
        self.ensure_one()
        # sudo: Pfad, Schritt, Einwände und alle Antworten (auch unlesbare) braucht der Server, um
        # Sichtbarkeit und Pflichtfragen zu bestimmen. Aufrufer sind die öffentlichen Methoden, die
        # den Lauf vorher als eigenen geprüft (_eigener_gesperrt) oder eben angelegt haben. Werte
        # an den Client gehen nur mit Benutzerrechten (lesbar, lead, partner unten)
        lauf = self.sudo()
        antworten = lauf._antworten()
        # Werte nur, soweit der Benutzer sie lesen darf (besondere Kategorien: Regeln der Antwort)
        lesbar = self.sudo(False)._antworten_lesbar()
        # Vorgang und Kontakt mit den Rechten des Benutzers lesen (Platzhalter prüfen Leserechte)
        lead = self.env['crm.lead'].sudo(False).browse(lauf.lead_id.id)
        partner = self.env['res.partner'].sudo(False).browse(lauf.partner_id.id)
        daten = self._schritt_daten(lauf.aktueller_schritt_id, antworten, lesbar, lead, partner,
                                    vorschlaege=None if lauf.beendet else lauf.vorbelegung)
        einwaende = [
            {'id': e.id, 'name': e.name, 'antwort': str(e.antwort or '')}
            for e in lauf.fassung_id.einwand_ids.sorted(lambda e: (e.sequence, e.id))
        ]
        return {
            'lauf_id': self.id,
            'beendet': lauf.beendet,
            'schritt': daten['schritt'],
            'einwaende': einwaende,
            'antworten_frueher': daten['antworten_frueher'],
            'antworten_unlesbar': daten['antworten_unlesbar'],
            'pflicht_offen': lauf._pflicht_offen(),
            'kann_zurueck': not lauf.beendet and len(lauf.pfad or []) > 1,
        }

    @api.model
    def _schritt_daten(self, schritt, antworten, lesbar, lead, partner, vorschlaege=None):
        """Return the client data of ``schritt`` (also used by the editor's preview).

        :param antworten: all answers so far ``{key: value}`` (decide the visibility of the text)
        :param lesbar: the answers the user may read (only these values go to the client)
        :param vorschlaege: suggested answers of the run ``{key: value}``; only offered for questions
            without a stored answer (``vorschlag``), never for special-category questions
        :return: ``{'schritt': {...}, 'antworten_frueher': {...}, 'antworten_unlesbar': [...]}``
        """
        text = ''
        if self._sichtbar(schritt.sichtbar_wenn, antworten):
            text = str(platzhalter.ersetzen(
                schritt.text, lead, partner, {'agent': self.env.user.name}))
        fragen = []
        for frage in schritt.frage_ids.sorted(lambda f: (f.sequence, f.id)):
            wert = lesbar.get(frage.key)
            daten_frage = {
                'key': frage.key,
                'text': frage.text,
                'typ': frage.typ,
                'optionen': frage.optionen or [],
                'pflicht': frage.pflicht,
                'sichtbar_wenn': bedingung.aus_feld(frage.sichtbar_wenn),
                'wert': wert,
            }
            # Vorschlag nur für noch unbeantwortete Fragen (auch keine unlesbare Antwort), nie Art. 9
            if (vorschlaege and frage.key in vorschlaege and frage.key not in antworten
                    and not frage.besondere_kategorie):
                daten_frage['vorschlag'] = vorschlaege[frage.key]
            fragen.append(daten_frage)
        knoepfe = [
            {'id': u.id, 'text': u.knopf_text, 'bedingung': bedingung.aus_feld(u.bedingung),
             'pflicht_ignorieren': u.pflicht_ignorieren}
            for u in schritt.uebergang_ids.sorted(lambda u: (u.sequence, u.id)) if u.knopf_text
        ]
        # Frühere Antworten, die Bedingungen dieses Schritts nutzen: der Browser blendet damit
        # live ein und aus (nur lesbare Werte, nur die nötigen Keys)
        eigene = {frage.key for frage in schritt.frage_ids}
        benutzt = set()
        for baum in [f['sichtbar_wenn'] for f in fragen] + [k['bedingung'] for k in knoepfe]:
            benutzt |= bedingung.verwendete_keys(baum)
        frueher = {key: lesbar[key] for key in sorted(benutzt - eigene) if key in lesbar}
        # Beantwortet, aber nicht lesbar: der Browser zeigt davon abhängige Fragen und Knöpfe
        # sicherheitshalber (nur die Keys, keine Werte); maßgeblich bleibt der Server
        unlesbar = sorted(k for k in (benutzt - eigene) if k in antworten and k not in lesbar)
        return {
            'schritt': {
                'id': schritt.id,
                'name': schritt.name,
                'text': text,
                'ist_ende': schritt.ist_ende,
                'abschluss_vorschlag': schritt.abschluss_vorschlag or False,
                'fragen': fragen,
                'knoepfe': knoepfe,
            },
            'antworten_frueher': frueher,
            'antworten_unlesbar': unlesbar,
        }

    @api.model
    def _ziel_pruefen(self, lead_id, partner_id, anruf):
        """Return ``(lead, partner)`` the run may be attached to, checked as the current user.

        Answers are stored on the opportunity or contact, so the agent needs write access there
        (like answers written to fields). With an opportunity the contact must be its contact or
        belong to the same company (like the opportunity search of ``wb_voip_crm``); without an
        opportunity the contact itself must be writable. A suggested contact (of the opportunity or
        the call) that does not qualify is left out; an explicitly passed one raises.
        """
        lead = self.env['crm.lead']
        if lead_id:
            lead = lead.browse(lead_id).exists()
            if not lead:
                raise UserError(self.env._("The opportunity was not found."))
            lead.check_access('write')
        partner = self.env['res.partner']
        if partner_id:
            partner = partner.browse(partner_id).exists()
            if not partner:
                raise UserError(self.env._("The contact was not found."))
            partner.check_access('read')
            if lead:
                if not self._kontakt_passt(lead, partner):
                    raise UserError(self.env._("The contact does not belong to the opportunity."))
            else:
                partner.check_access('write')
        elif lead:
            # Kontakt des Vorgangs übernehmen, nur wenn der Benutzer ihn lesen darf
            if lead.partner_id and lead.partner_id.has_access('read'):
                partner = lead.partner_id
        elif anruf.partner_id and anruf.partner_id.has_access('write'):
            # Ohne Vorgang: Kontakt des Anrufs nur mit Schreibrecht (Antworten hängen dann an ihm)
            partner = anruf.partner_id
        return lead, partner

    @api.model
    def _kontakt_passt(self, lead, partner):
        """Return whether ``partner`` is the contact of ``lead`` or of the same company."""
        kontakt = lead.sudo().partner_id  # sudo: nur Vergleich der Ids, keine Werte an den Client
        if not kontakt:
            return False
        return (partner == kontakt
                or partner.sudo().commercial_partner_id == kontakt.commercial_partner_id)

    # --- Öffentliche Methoden -------------------------------------------------------------------

    @api.model
    @nur_voip_benutzer
    @lizenz_erforderlich(VOIP_CODE)
    @lizenz_erforderlich(PRODUKT_CODE)
    def wb_voip_skript_starten(self, fassung_id, anruf_id, lead_id, partner_id):
        """Start a run of a published version (or return the existing run of the call).

        :return: state dict, see ``_zustand``
        """
        fassung_id = _id_pruefen(self.env, fassung_id, pflicht=True)
        anruf_id = _id_pruefen(self.env, anruf_id)
        lead_id = _id_pruefen(self.env, lead_id)
        partner_id = _id_pruefen(self.env, partner_id)

        fassung = self.env['wb.voip.skript.fassung'].browse(fassung_id).exists()
        if not fassung:
            raise UserError(self.env._("The call script was not found."))
        fassung.check_access('read')  # Benutzer: nur veröffentlichte und alte, eigene Firmen
        anruf = self.env['wb.voip.anruf']
        if anruf_id:
            anruf = anruf.browse(anruf_id).exists()
            if not anruf:
                raise UserError(self.env._("The call was not found."))
            anruf.check_access('read')
            if anruf.user_id != self.env.user:
                # Administratoren sehen alle Anrufe, ein Skript läuft aber nur am eigenen
                raise AccessError(self.env._("This is not your call."))
        lead, partner = self._ziel_pruefen(lead_id, partner_id, anruf)

        if anruf:
            bestehend = self.search(
                [('anruf_id', '=', anruf.id), ('fassung_id', '=', fassung.id)], limit=1)
            if bestehend:
                return bestehend._zustand()
            if anruf.zustand in FINALE_ZUSTAENDE:
                raise UserError(self.env._("The call has already ended."))
        else:
            # Ohne Anruf: offenen Lauf derselben Fassung für dasselbe Ziel wieder aufnehmen, statt
            # bei jedem Start einen neuen anzulegen (Datensatzregel: nur eigene Läufe)
            bestehend = self.search([
                ('anruf_id', '=', False), ('fassung_id', '=', fassung.id),
                ('user_id', '=', self.env.uid), ('beendet', '=', False),
                ('lead_id', '=', lead.id), ('partner_id', '=', partner.id)], limit=1)
            if bestehend:
                return bestehend._zustand()
        if fassung.zustand != 'veroeffentlicht':
            raise UserError(self.env._("Only the published version of a call script can be started."))
        start = fassung.start_schritt_id
        try:
            with self.env.cr.savepoint():
                # sudo: Lauf-Felder schreibt nur der Server; Fassung, Anruf, Vorgang und Kontakt sind
                # oben mit den Rechten des Benutzers geprüft
                lauf = self.sudo().create({
                    'fassung_id': fassung.id,
                    'user_id': self.env.uid,
                    'anruf_id': anruf.id,
                    'lead_id': lead.id,
                    'partner_id': partner.id,
                    'pfad': [start.id],
                    'aktueller_schritt_id': start.id,
                    'einwand_log': [],
                    'vorbelegung': self._vorbelegung_pruefen(
                        fassung, self._wb_voip_vorbelegung(fassung, anruf, lead, partner)) or False,
                })
                lauf.flush_recordset()
        except psycopg2.errors.UniqueViolation:
            # Gleichzeitig in einem anderen Fenster gestartet; dessen Lauf ist hier noch unsichtbar
            raise UserError(self.env._(
                "The script was just started in another window. Please try again.")) from None
        return lauf.sudo(False)._zustand()

    @nur_voip_benutzer
    @lizenz_erforderlich(VOIP_CODE, begonnenes=True)
    @lizenz_erforderlich(PRODUKT_CODE, begonnenes=True)
    def wb_voip_skript_weiter(self, antworten, knopf_uebergang_id, schritt_id=False):
        """Save the answers of the current step and go to the next step.

        :param antworten: ``{question key: value}`` for questions of the current step
        :param knopf_uebergang_id: id of the pressed button transition, or ``False``
        :param schritt_id: optional id of the step the client shows (rejects stale windows)
        :return: state dict, see ``_zustand``
        """
        lauf = self._eigener_gesperrt()
        lauf._offen_pruefen()
        knopf_uebergang_id = _id_pruefen(self.env, knopf_uebergang_id)
        schritt_id = _id_pruefen(self.env, schritt_id)
        schritt = lauf.aktueller_schritt_id
        if schritt_id and schritt_id != schritt.id:
            raise UserError(self.env._(
                "The script has moved on in another window. Please reload it."))
        knopf = schritt.uebergang_ids.filtered(
            lambda u: u.id == knopf_uebergang_id and u.knopf_text)
        if knopf_uebergang_id and not knopf:
            raise UserError(self.env._("This button cannot be used in this step."))
        fragen = schritt.frage_ids.sorted(lambda f: (f.sequence, f.id))
        nach_key = {frage.key: frage for frage in fragen}
        if not isinstance(antworten, dict) or len(antworten) > len(nach_key):
            raise UserError(self.env._("Invalid answers."))
        neu = lauf._antworten()
        # Gespeicherte Antworten, die der Benutzer nicht lesen darf, bekommt der Client als leer; eine
        # leere Rückgabe dafür bedeutet „unverändert“, nicht „löschen“
        gespeichert = dict(neu)
        unlesbar = set(gespeichert) - set(self._antworten_lesbar())
        for key, wert in antworten.items():
            frage = nach_key.get(key) if isinstance(key, str) else None
            if not frage:
                raise UserError(self.env._("Invalid answers."))
            try:
                neu[key] = _antwort_normalisieren(frage, wert)
            except ValueError:
                raise UserError(self.env._(
                    'Invalid answer to the question "%(frage)s".', frage=frage.text)) from None
            if neu[key] is None:
                if key in unlesbar:
                    neu[key] = gespeichert[key]
                else:
                    del neu[key]

        # Sichtbarkeit in Reihenfolge: Bedingungen nutzen nur frühere Fragen. Antworten auf
        # ausgeblendete Fragen verfallen, damit nichts Unsichtbares gespeichert wird.
        offen = []
        ausgeblendet = set()
        for frage in fragen:
            if not self._sichtbar(frage.sichtbar_wenn, neu):
                neu.pop(frage.key, None)
                ausgeblendet.add(frage.key)
            elif frage.pflicht and frage.key not in neu:
                offen.append(frage.text)
        # Knöpfe wie „Kein Interesse“ gehen ohne Pflichtfragen (Spec 8.1)
        if offen and not knopf.pflicht_ignorieren:
            raise UserError(self.env._(
                "Please answer the required questions: %(fragen)s", fragen=', '.join(offen)))
        lauf._antworten_speichern(
            schritt, {key: neu.get(key) for key in nach_key}, ausgeblendet)
        if lauf.vorbelegung and set(lauf.vorbelegung) & set(nach_key):
            # Vorschläge dieses Schritts sind verbraucht: übernommen, geändert oder bewusst geleert
            rest = {key: wert for key, wert in lauf.vorbelegung.items() if key not in nach_key}
            lauf.vorbelegung = rest or False

        ziel = lauf._naechster_schritt(schritt, neu, knopf_uebergang_id)
        if ziel:
            lauf._pfad_erweitern(ziel)
        else:
            lauf._beenden()
        return self._zustand()

    def _naechster_schritt(self, schritt, antworten, knopf_uebergang_id):
        """Return the next step, or an empty recordset if the run ends at the end step."""
        uebergaenge = schritt.uebergang_ids.sorted(lambda u: (u.sequence, u.id))
        if knopf_uebergang_id:
            knopf = uebergaenge.filtered(lambda u: u.id == knopf_uebergang_id and u.knopf_text)
            if not knopf or not self._sichtbar(knopf.bedingung, antworten):
                raise UserError(self.env._("This button cannot be used in this step."))
            return knopf.ziel_id
        if schritt.ist_ende:
            return schritt.browse()
        for uebergang in uebergaenge:
            # Knöpfe wählt der Agent selbst, sie gelten nicht automatisch
            if not uebergang.knopf_text and self._sichtbar(uebergang.bedingung, antworten):
                return uebergang.ziel_id
        if not schritt.standard_nachfolger_id:
            raise UserError(self.env._("No next step applies. Please choose a button."))
        return schritt.standard_nachfolger_id

    @nur_voip_benutzer
    @lizenz_erforderlich(VOIP_CODE, begonnenes=True)
    @lizenz_erforderlich(PRODUKT_CODE, begonnenes=True)
    def wb_voip_skript_zurueck(self, bestaetigt):
        """Go back one step on the path.

        Answers given in the step that is left are discarded; without ``bestaetigt`` the method
        only returns ``{'rueckfrage': [keys]}`` if there are such answers.
        """
        lauf = self._eigener_gesperrt()
        lauf._offen_pruefen()
        if not isinstance(bestaetigt, bool):
            raise UserError(self.env._("Invalid request."))
        pfad = list(lauf.pfad or [])
        if len(pfad) < 2:
            raise UserError(self.env._("There is no previous step."))
        verlassen = lauf.aktueller_schritt_id
        abhaengig = []
        if verlassen.id not in pfad[:-1]:
            antworten = lauf._antworten()
            abhaengig = [frage.key
                         for frage in verlassen.frage_ids.sorted(lambda f: (f.sequence, f.id))
                         if frage.key in antworten]
        if abhaengig and not bestaetigt:
            return {'rueckfrage': abhaengig}
        if abhaengig:
            lauf._antworten_verwerfen(abhaengig)
        lauf.write({'pfad': pfad[:-1], 'aktueller_schritt_id': pfad[-2]})
        return self._zustand()

    @nur_voip_benutzer
    @lizenz_erforderlich(VOIP_CODE, begonnenes=True)
    @lizenz_erforderlich(PRODUKT_CODE, begonnenes=True)
    def wb_voip_skript_einwand(self, einwand_id):
        """Count an objection of the script; jump to its step if it has one."""
        lauf = self._eigener_gesperrt()
        lauf._offen_pruefen()
        einwand_id = _id_pruefen(self.env, einwand_id, pflicht=True)
        einwand = lauf.fassung_id.einwand_ids.filtered(lambda e: e.id == einwand_id)
        if not einwand:
            raise UserError(self.env._("This objection does not belong to the script."))
        log = list(lauf.einwand_log or [])
        if len(log) >= MAX_EINWAENDE:
            raise UserError(self.env._("Too many objections in this run."))
        log.append({'einwand_id': einwand.id,
                    'zeit': fields.Datetime.to_string(fields.Datetime.now())})
        lauf.write({'einwand_log': log})
        if einwand.sprung_id and einwand.sprung_id != lauf.aktueller_schritt_id:
            lauf._pfad_erweitern(einwand.sprung_id)
        return self._zustand()

