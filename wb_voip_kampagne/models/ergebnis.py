import datetime
import logging

import psycopg2
from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import SQL, plaintext2html

from odoo.addons.wb_voip.tools.lizenz import lizenz_erforderlich
from odoo.addons.wb_voip.models import PRODUKT_CODE as VOIP_CODE
from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

from . import PRODUKT_CODE
from .holen import NIE_ERLAUBT, SPERRE_MIN, _id_pruefen, _jetzt, _lokal, _zeitzone

_logger = logging.getLogger(__name__)

MAX_NOTIZ = 2000
MAX_TERMIN_TEXT = 40
WIEDERVORLAGE_MAX = datetime.timedelta(days=365)
# Kennzeichnet Protokolle, die eine Listenbuchung schreibt. Gilt nur mit dem Wert BUCHUNG (Python-Objekt):
# Clients schicken Kontext als JSON und können diesen Wert nie erzeugen, auch nicht über sudo-Pfade des
# Kerns, die den Client-Kontext übernehmen (z. B. wb_voip_beendet)
BUCHUNG_KONTEXT = 'wb_voip_kampagne_buchung'
BUCHUNG = object()
# Vorfilter: vor einem Tag nach dem Termin ist keine Wiedervorlage überfällig
UEBERFAELLIG_FRUEHESTENS = datetime.timedelta(days=1)
# Folgen, nach denen der Eintrag die Liste verlässt
FOLGEN_ENTFERNT = ('verloren', 'sperren', 'entfernen')
AKTIVITAET_ANRUF = 'mail.mail_activity_data_call'
AKTIVITAET_UEBERGABE = 'mail.mail_activity_data_todo'


def _id_oder_nichts(env, wert):
    """Return ``wert`` as record id, ``0`` for ``False``/``None``; raise ``UserError`` otherwise."""
    if wert is False or wert is None:
        return 0
    return _id_pruefen(env, wert)


def _notiz_lesen(env, notiz):
    """Return the agent's note (stripped, ``''`` if empty); at most ``MAX_NOTIZ`` characters."""
    if notiz is False or notiz is None:
        return ''
    if not isinstance(notiz, str) or len(notiz) > MAX_NOTIZ:
        raise UserError(env._("Invalid request."))
    return notiz.strip()


def _termin_lesen(env, wert):
    """Return an ISO 8601 date-time (without zone: UTC) as naive UTC ``datetime``, ``False`` if empty."""
    if wert is False or wert is None or wert == '':
        return False
    if not isinstance(wert, str) or len(wert) > MAX_TERMIN_TEXT:
        raise UserError(env._("Invalid request."))
    try:
        termin = datetime.datetime.fromisoformat(wert.strip())
    except ValueError:
        raise UserError(env._("Invalid callback date.")) from None
    if termin.tzinfo:
        termin = termin.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return termin.replace(microsecond=0)


def _ueberfaellig_ab(termin, zone):
    """Return the moment (naive UTC) from which a callback at ``termin`` counts as overdue.

    One working day of grace: the callback stays with its agent until the end of the next working
    day (Monday to Friday in ``zone``) after the day of the appointment. Public holidays are not
    taken into account.
    """
    tag = _lokal(termin, zone).date() + datetime.timedelta(days=1)
    while tag.weekday() >= 5:
        tag += datetime.timedelta(days=1)
    ende = datetime.datetime.combine(tag + datetime.timedelta(days=1), datetime.time.min, tzinfo=zone)
    return ende.astimezone(datetime.timezone.utc).replace(tzinfo=None)


class WbVoipKampagneEintragErgebnis(models.Model):
    """Booking the result of a call list entry, keeping the edit lock, overdue callbacks."""

    _inherit = 'wb.voip.kampagne.eintrag'

    # ------------------------------------------------------------------ Öffentlich

    @nur_voip_benutzer
    @lizenz_erforderlich(VOIP_CODE, begonnenes=True)
    @lizenz_erforderlich(PRODUKT_CODE, begonnenes=True)
    def wb_voip_kampagne_ergebnis(self, abschluss_id, protokoll_id=False, notiz='', wiedervorlage_am=False,
                                  lauf_id=False):
        """Book the closing code of the call on the entry locked by the caller; release the lock.

        Writes the base result and the note to the call log (own log of this lead or number), counts
        the attempt and applies the follow-up of the closing code (back to pool with waiting time,
        callback, next stage, lost, do-not-call list, removed). Everything happens in one transaction:
        on any error nothing is written.

        :param abschluss_id: closing code of the entry's list
        :param protokoll_id: own call log of the call, or ``False``
        :param notiz: note of the agent (≤ 2000 characters)
        :param wiedervorlage_am: callback date-time (ISO 8601, UTC), required for callbacks
        :param lauf_id: own script run of this lead, or ``False``
        :return: ``{"ok": True, "naechster_in_s": wrap-up seconds (power) or None}``
        """
        abschluss_id = _id_pruefen(self.env, abschluss_id)
        protokoll_id = _id_oder_nichts(self.env, protokoll_id)
        lauf_id = _id_oder_nichts(self.env, lauf_id)
        notiz = _notiz_lesen(self.env, notiz)
        termin = _termin_lesen(self.env, wiedervorlage_am)
        jetzt = _jetzt()

        eintrag = self._eigene_sperre()
        lead = eintrag.lead_id
        if not lead.active or lead.won_status != 'pending':
            # Archiviert, verloren oder inzwischen gewonnen (K10b). Der Fehler rollt die Transaktion
            # zurück; die Sperre löst das nächste Holen (Prüfung der eigenen Sperre) oder der Cron
            raise UserError(self.env._("Lead no longer available."))
        liste = eintrag.liste_id
        abschluss = liste.abschluss_ids.filtered(lambda a: a.id == abschluss_id)
        if not abschluss:
            raise UserError(self.env._("Invalid request."))
        protokoll = eintrag._protokoll_pruefen(protokoll_id)
        lauf = eintrag._lauf_pruefen(lauf_id)
        if abschluss.folge == 'wiedervorlage':
            if not termin:
                raise UserError(self.env._("Please enter the callback date."))
            if not jetzt < termin <= jetzt + WIEDERVORLAGE_MAX:
                raise UserError(self.env._("The callback must lie in the future, at most one year ahead."))
        if abschluss.folge == 'weiter' and abschluss.braucht_pflichtfragen:
            eintrag._pflichtfragen_pruefen(lauf)

        eintrag._buchen(abschluss, protokoll, notiz, termin, jetzt)
        eintrag._lauf_abschliessen(lauf, protokoll)
        return {'ok': True, 'naechster_in_s': liste.nachbearbeitung_s if liste.modus == 'power' else None}

    @nur_voip_benutzer
    @lizenz_erforderlich(VOIP_CODE, begonnenes=True)
    @lizenz_erforderlich(PRODUKT_CODE, begonnenes=True)
    def wb_voip_kampagne_halten(self):
        """Extend the caller's edit lock to now + 10 minutes (card open, call running).

        Without it the lock ends after 10 minutes and the number could be fetched in another list
        during a long call. Always extends for the lock holder, so that the result of a long call can
        still be booked; ``anrufbar`` tells whether the lead may still be called (not archived, not on
        the do-not-call list, consent, waiting time), e.g. to block dialing again.

        :return: ``{"bis": new end of the lock (Odoo date-time string, UTC), "anrufbar": bool}``
        """
        eintrag = self._eigene_sperre()
        liste = eintrag.liste_id
        jetzt = _jetzt()
        erlaubte = liste._einwilligung_codes() - NIE_ERLAUBT
        anrufbar = bool(liste.active and erlaubte and eintrag._noch_anrufbar(liste, jetzt, erlaubte))
        bis = jetzt + datetime.timedelta(minutes=SPERRE_MIN)
        eintrag.write({'sperre_bis': bis})
        return {'bis': fields.Datetime.to_string(bis), 'anrufbar': anrufbar}

    # ------------------------------------------------------------------ Cron

    @api.model
    def _cron_wiedervorlagen_zurueck(self):
        """Return overdue callbacks to the pool (daily; fetching does it for its list, too).

        Runs without a license check: a lead never stays with an agent because a license ended.
        """
        self._wiedervorlagen_zurueck(_jetzt())

    def _wiedervorlagen_zurueck(self, jetzt, liste=None):
        """Put callbacks overdue by one working day (see ``_ueberfaellig_ab``) back to ``offen``.

        Clears agent, date and last note and posts a note on the lead. Limited to ``liste`` if given.
        """
        domain = [('zustand', '=', 'wiedervorlage'), ('wiedervorlage_am', '<', jetzt - UEBERFAELLIG_FRUEHESTENS)]
        if liste:
            domain.append(('liste_id', '=', liste.id))
        # sudo: Server-Lauf (Cron, Holen) über Wiedervorlagen aller Agenten; schreibt nur Zustand und
        # Zuständigkeit und eine Notiz am Vorgang
        kandidaten = self.sudo().search(domain)
        zonen = {}

        def zone(firma):
            if firma.id not in zonen:
                zonen[firma.id] = _zeitzone(firma)
            return zonen[firma.id]

        faellig = kandidaten.filtered(lambda e: _ueberfaellig_ab(e.wiedervorlage_am, zone(e.company_id)) <= jetzt)
        for eintrag in faellig:
            text = self.env._("Callback of %(agent)s overdue: back to the pool of call list %(liste)s.",
                              agent=eintrag.zustaendig_id.name or '', liste=eintrag.liste_id.name)
            eintrag.lead_id.message_post(
                body=Markup('<p>%s</p>') % text, message_type='comment', subtype_xmlid='mail.mt_note')
        # Die Rückruf-Aktivität des Agenten löschen statt erledigen: der Rückruf fand nicht statt, und der
        # Agent könnte den Vorgang ohne Zuständigkeit nicht mehr öffnen (tote Aktivität in seiner Liste)
        faellig._wiedervorlage_aktivitaet_loeschen()
        # Notiz ging an den zuständigen Agenten; zurück im Topf wird sie nicht weitergegeben (K18)
        faellig.write({'zustand': 'offen', 'zustaendig_id': False, 'wiedervorlage_am': False, 'letzte_notiz': False})
        if faellig:
            _logger.info("Wiedervorlagen überfällig: %s Einträge zurück in den Topf", len(faellig))

    def _wiedervorlage_aktivitaet(self):
        """Return the still open callback activity of the entries (sudo; done ones are archived)."""
        # sudo: Aktivitäten der Agenten pflegt der Server; geprüft ist der Zugriff auf den Eintrag
        return self.sudo().wiedervorlage_aktivitaet_id.filtered('active')

    def _wiedervorlage_aktivitaet_loeschen(self):
        """Delete the open callback activities of the entries and forget them."""
        self._wiedervorlage_aktivitaet().unlink()
        self.sudo().filtered('wiedervorlage_aktivitaet_id').write({'wiedervorlage_aktivitaet_id': False})

    @api.model
    def _sperrfrist_listen(self, nummer, firmen, ab, ausser_liste=None):
        """Block ``nummer`` in every active list of ``firmen`` with an open entry of it.

        ``nicht_vor`` = ``ab`` + standard waiting time of the list, per company of the list (the
        longest wins). Used after a reached call: by the call log hook outside list work and by the
        booking for the other lists (``ausser_liste``).
        """
        if not nummer or not firmen:
            return
        domain = [('nummer_e164', '=', nummer), ('zustand', '=', 'offen'),
                  ('company_id', 'in', firmen.ids), ('liste_id.active', '=', True)]
        if ausser_liste:
            domain.append(('liste_id', '!=', ausser_liste.id))
        # sudo: Sperrfristen gelten für alle Listen der Firma, unabhängig davon, welche Listen und
        # Einträge der Benutzer lesen darf; geschrieben wird nur nicht_vor, nichts geht an den Benutzer
        Nummer = self.env['wb.voip.kampagne.nummer'].sudo()
        for liste in self.sudo().search(domain).liste_id:
            Nummer._sperre_setzen(nummer, ab + datetime.timedelta(hours=liste.sperrfrist_h),
                                  company=liste.company_id)

    # ------------------------------------------------------------------ Prüfungen

    def _eigene_sperre(self):
        """Return the single entry (sudo, row-locked) if the caller holds its edit lock.

        Raises ``UserError("Lead no longer available.")`` if the entry is gone, booked already or
        locked by someone else. The row lock serializes two bookings of the same entry (two tabs).
        """
        if len(self) != 1:
            raise UserError(self.env._("Invalid request."))
        # sudo: Agenten schreiben Einträge nie selbst; maßgeblich ist die eigene Sperre (unten)
        eintrag = self.sudo().exists()
        if eintrag:
            self.env.cr.execute(SQL(
                "SELECT id FROM %s WHERE id = %s FOR UPDATE", SQL.identifier(self._table), eintrag.id))
            eintrag.invalidate_recordset()
        if not eintrag or eintrag.zustand != 'in_arbeit' or eintrag.sperre_user_id != self.env.user:
            raise UserError(self.env._("Lead no longer available."))
        return eintrag

    def _protokoll_pruefen(self, protokoll_id):
        """Return the call log (sudo) if it is the caller's own, readable and belongs to this entry.

        "Belongs" means linked to the entry's lead or written for a call to the entry's number.
        """
        Protokoll = self.env['wb.voip.protokoll'].sudo(False)
        if not protokoll_id:
            return Protokoll.sudo()
        protokoll = Protokoll.browse(protokoll_id).exists()
        if not protokoll or not protokoll.has_access('read') or protokoll.user_id != self.env.user:
            raise UserError(self.env._("Invalid request."))
        # sudo: Protokoll ist oben als eigenes und lesbares geprüft; Anruf und Verknüpfung liest der Server
        protokoll = protokoll.sudo()
        am_vorgang = protokoll.res_model == 'crm.lead' and protokoll.res_id == self.lead_id.id
        gleiche_nummer = bool(self.nummer_e164) and protokoll.anruf_id.nummer_e164 == self.nummer_e164
        if not (am_vorgang or gleiche_nummer):
            raise UserError(self.env._("Invalid request."))
        # Ein Protokoll nur einmal buchen: sonst zählte derselbe Anruf in der Auswertung mehrfach
        # (zwei gleichzeitige Buchungen fängt zusätzlich der eindeutige Index der Buchungen ab)
        if self.env['wb.voip.kampagne.buchung'].sudo().search_count([('protokoll_id', '=', protokoll.id)], limit=1):
            raise UserError(self.env._("Invalid request."))
        return protokoll

    def _lauf_pruefen(self, lauf_id):
        """Return the script run (sudo) if it is the caller's own, readable and of this entry's lead."""
        Lauf = self.env['wb.voip.skript.lauf'].sudo(False)
        if not lauf_id:
            return Lauf.sudo()
        lauf = Lauf.browse(lauf_id).exists()
        if not lauf or not lauf.has_access('read') or lauf.user_id != self.env.user:
            raise UserError(self.env._("Invalid request."))
        # sudo: Lauf ist oben als eigener geprüft; Vorgang und Fassung liest der Server
        lauf = lauf.sudo()
        if lauf.lead_id != self.lead_id:
            raise UserError(self.env._("Invalid request."))
        return lauf

    def _pflichtfragen_pruefen(self, lauf):
        """Raise ``UserError`` while required questions of the list's script are unanswered.

        A run is required if the list has an active script with a published version (only then the
        workplace offers one); it must be a run of that script.
        """
        skript = self.liste_id.skript_id
        mit_skript = bool(skript.active and skript.aktuelle_id)
        if not lauf:
            if mit_skript:
                raise UserError(self.env._("Please work through the call script first."))
            return
        if skript and lauf.fassung_id.skript_id != skript:
            raise UserError(self.env._("The script run does not belong to this call list."))
        offen = lauf._pflicht_offen()
        if offen:
            raise UserError(self.env._("Required questions are still open: %s", ", ".join(offen)))

    def _lauf_abschliessen(self, lauf, protokoll):
        """Link the checked own script run to the call of the checked log and end it (ruling K45).

        The run starts with the card, before dialling, and stays unlinked during the call: a run
        linked to its call ends with the call (``wb_voip_skript``), and the required questions could
        no longer be answered in the result step. Booking links run and answers and ends the run.
        A call already holding a run of the same script version keeps it; this run then only ends.
        """
        if not lauf:
            return
        anruf = protokoll.anruf_id
        if anruf and anruf.user_id == self.env.user and not lauf.anruf_id and not lauf.search_count(
                [('anruf_id', '=', anruf.id), ('fassung_id', '=', lauf.fassung_id.id)], limit=1):
            # lauf und protokoll sind sudo (in _lauf_pruefen/_protokoll_pruefen als eigene geprüft)
            lauf.write({'anruf_id': anruf.id})
            lauf.antwort_ids.filtered(lambda antwort: not antwort.anruf_id).write({'anruf_id': anruf.id})
        lauf._beenden()

    # ------------------------------------------------------------------ Buchen

    def _buchen(self, abschluss, protokoll, notiz, termin, jetzt):
        """Write the booking (entry is the caller's locked entry with sudo; inputs are checked)."""
        self.ensure_one()
        liste = self.liste_id
        # Vorgang ohne sudo (Spec 9a, K30/K31): solange der Agent die Sperre hält, erlaubt ihn die Regel
        # für Agenten; deshalb ändert die Buchung den Vorgang, bevor sie unten die Sperre löst
        lead = self.lead_id.with_env(self.env(su=False))
        agent = self.env.user
        folge = abschluss.folge
        # Freitext des Agenten nie in den Chatter (kann besondere Kategorien enthalten): ins Protokoll,
        # ohne Protokoll an den Eintrag (nur Verwalter und Bearbeiter lesen ihn)
        if protokoll:
            werte = {'ergebnis': abschluss.ergebnis}
            if notiz:
                werte['beschreibung'] = (protokoll.beschreibung or Markup()) + plaintext2html(notiz)
            # Kontext: der Protokoll-Hook setzt für Listenbuchungen keine eigene Sperrfrist (unten)
            protokoll.with_context(**{BUCHUNG_KONTEXT: BUCHUNG}).write(werte)
        ende = protokoll.anruf_id.ende or jetzt
        # Rückruf der Wiedervorlage gebucht: ihre Aktivität ist erledigt (eine neue Wiedervorlage legt unten
        # eine neue an)
        rueckruf = self._wiedervorlage_aktivitaet()

        versuche = self.versuche + 1
        werte = {
            'versuche': versuche, 'letzter_versuch': jetzt, 'letztes_ergebnis': abschluss.ergebnis,
            'letzter_abschluss_id': abschluss.id, 'sperre_user_id': False, 'sperre_bis': False,
            'zustaendig_id': False, 'wiedervorlage_am': False, 'wiedervorlage_aktivitaet_id': False,
        }
        if protokoll:
            # Die Notiz steht im Protokoll; eine ältere am Eintrag hat sich erledigt
            werte['letzte_notiz'] = False
        elif notiz:
            werte['letzte_notiz'] = notiz
        if folge == 'topf':
            regel = liste.sperrfrist_ergebnis_ids.filtered(lambda r: r.ergebnis == abschluss.ergebnis)[:1]
            stunden = regel.stunden if regel else liste.sperrfrist_h
            self.env['wb.voip.kampagne.nummer']._sperre_setzen(
                self.nummer_e164, ende + datetime.timedelta(hours=stunden), company=liste.company_id)
            werte['zustand'] = 'erschoepft' if versuche >= liste.versuche_max else 'offen'
        elif folge == 'wiedervorlage':
            werte.update(zustand='wiedervorlage', zustaendig_id=agent.id, wiedervorlage_am=termin)
            werte['wiedervorlage_aktivitaet_id'] = lead.activity_schedule(
                AKTIVITAET_ANRUF, date_deadline=_lokal(termin, _zeitzone(liste.company_id)).date(),
                summary=self.env._("Callback (%s)", liste.name),
                note=Markup('<p>%s</p>') % self.env._(
                    "Callback agreed in call list %(liste)s (%(abschluss)s).",
                    liste=liste.name, abschluss=abschluss.name),
                user_id=agent.id).id
        elif folge == 'weiter':
            # Übergabe an den Verkäufer: Skript-Vorschläge werden nicht mehr gebraucht
            werte.update(zustand='zugeordnet', vorbelegung=False)
            self._weiter(abschluss, agent)
        elif folge == 'verloren':
            lead.action_set_lost(**({'lost_reason_id': abschluss.lost_reason_id.id}
                                    if abschluss.lost_reason_id else {}))
        elif folge == 'sperren':
            self._nummer_sperrliste(abschluss)
        if folge in FOLGEN_ENTFERNT:
            # Aus der Liste: niemand bearbeitet den Eintrag mehr, die Notiz wird nicht mehr gebraucht
            werte.update(zustand='entfernt', letzte_notiz=False, vorbelegung=False)

        if folge == 'entfernen':
            self._vorgang_notiz(self.env._(
                "Removed from call list %(liste)s (%(abschluss)s).", liste=liste.name, abschluss=abschluss.name),
                lead=lead)
        if werte['zustand'] == 'erschoepft':
            # Liste ausgeschöpft: Eintrag abgeschlossen, die Notiz wird nicht mehr gebraucht (K28)
            werte['letzte_notiz'] = False
            self._erschoepft(lead)
        if abschluss.ergebnis == 'erreicht':
            # Erreicht zählt für alle Listen der Firma: die anderen Listen mit dieser Nummer warten ihre
            # Standardfrist ab (die eigene Wiedervorlage holt der Agent trotzdem, siehe _anrufbar_sql)
            self._sperrfrist_listen(self.nummer_e164, liste.company_id, ende, ausser_liste=liste)
        self.write(werte)
        if rueckruf:
            # sudo (rueckruf): die Aktivität gehört dem Agenten der Wiedervorlage; erledigt wird sie mit
            # der Buchung des Rückrufs, auch wenn ein Kollege ihn nach Ablauf bucht
            rueckruf.action_done()
        # Buchung verwendet die Einwilligung: Nachweise der Nummer bleiben 5 Jahre ab jetzt (§ 7a UWG, K52)
        self.env['wb.voip.kampagne.einwilligung_nachweis']._verwendung(self.nummer_e164, liste.company_id, jetzt)
        # Quelle der Auswertung: jeder Versuch mit Tag, Code, Protokoll und Agent (self ist sudo, s. oben;
        # das Buchungsprotokoll schreibt nur der Server)
        self.env['wb.voip.kampagne.buchung'].create({
            'eintrag_id': self.id, 'liste_id': liste.id, 'user_id': agent.id, 'datum': jetzt,
            'tag': _lokal(jetzt, _zeitzone(liste.company_id)).date(), 'abschluss_id': abschluss.id,
            'ergebnis': abschluss.ergebnis, 'protokoll_id': protokoll.id or False,
        })

    def _weiter(self, abschluss, agent):
        """Move the lead on: stage of the closing code (if any), seller, first contact, hand-over.

        A seller already set on the lead stays and gets the hand-over activity; otherwise the
        assignment of the list picks one. A hint of the assignment goes to the list's managers.
        """
        liste, lead = self.liste_id, self.lead_id
        lead_werte = {}
        if abschluss.stage_id:
            lead_werte['stage_id'] = abschluss.stage_id.id
        verkaeufer, hinweis = lead.user_id, False
        # Ein vorhandener Verkäufer wird nie überschrieben (und verbraucht keine Zuteilung)
        if not verkaeufer:
            verkaeufer, hinweis = liste._verkaeufer_fuer(agent)
            lead_werte['user_id'] = verkaeufer.id
        if not lead.wb_voip_erstkontakt_id:
            lead_werte['wb_voip_erstkontakt_id'] = agent.id
        eingang = lead.wb_voip_kampagne_eingang_text
        if eingang:
            # Übergabe an den Verkäufer (K53): die Angaben des Webhook-Eingangs gehören jetzt in die
            # Beschreibung, die nur er (und wer den Vorgang sonst lesen darf) sieht; escapet, nie interpretiert
            lead_werte.update(description=Markup(lead.description or '') + plaintext2html(eingang),
                              wb_voip_kampagne_eingang_text=False)
        if lead_werte:
            # sudo, K30-Ausnahme (self ist der Eintrag mit sudo, Sperre in _eigene_sperre geprüft): Phase,
            # Verkäufer, Beschreibung und das Server-Feld Erstkontakt schreibt die Buchung, auch wenn der
            # Agent den Vorgang nach dem Verkäuferwechsel nicht mehr schreiben dürfte
            lead.write(lead_werte)
        empfaenger = verkaeufer
        if verkaeufer != agent and not self._kann_uebernehmen(verkaeufer):
            # Vorhandener Verkäufer archiviert, ohne CRM-Recht oder ohne Leserecht am Vorgang: die
            # Übergabe ginge ins Leere. Der Agent bekommt die Aktivität, die Verwalter einen Hinweis
            empfaenger = agent
            hinweis = self.env._(
                "The seller %(verkaeufer)s of this lead cannot handle it (archived or no access): the "
                "hand-over from call list %(liste)s went to %(agent)s. Please check the seller.",
                verkaeufer=verkaeufer.name, liste=liste.name, agent=agent.name)
        # Nur feste Texte (K21): die Notiz des Agenten steht im Anrufprotokoll, nie in der Aktivität
        lead.activity_schedule(
            AKTIVITAET_UEBERGABE, summary=self.env._("New lead from %s", agent.name),
            note=Markup('<p>%s</p>') % self.env._(
                "Call list %(liste)s, closing code %(abschluss)s. The agent's note is in the call log.",
                liste=liste.name, abschluss=abschluss.name),
            user_id=empfaenger.id)
        if hinweis:
            self._vorgang_notiz(hinweis, empfaenger=liste.verwalter_ids.filtered('active').partner_id)

    def _kann_uebernehmen(self, verkaeufer):
        """Return whether ``verkaeufer`` can work on the entry's lead (active, CRM rights, may read it)."""
        verkaeufer = verkaeufer.sudo()
        return bool(verkaeufer.active and verkaeufer.has_group('sales_team.group_sale_salesman')
                    and self.lead_id.with_user(verkaeufer).has_access('read'))

    def _nummer_sperrliste(self, abschluss):
        """Put the entry's number on the do-not-call list of the list's company (once)."""
        Sperrliste = self.env['wb.voip.kampagne.sperrliste']
        firma = self.liste_id.company_id
        if Sperrliste._ist_gesperrt(self.nummer_e164, company=firma):
            return
        try:
            with self.env.cr.savepoint():
                Sperrliste.create({'company_id': firma.id, 'nummer_e164': self.nummer_e164,
                                   'grund': abschluss.name})
        except psycopg2.errors.UniqueViolation:
            # Gleichzeitig von anderer Stelle eingetragen: die Nummer ist gesperrt, wie gewünscht
            _logger.info("Sperrliste: Nummer von Eintrag %s war schon eingetragen", self.id)

    def _erschoepft(self, lead):
        """Apply stage and tags of the list to ``lead`` (the exhausted entry's, with the agent's rights)."""
        liste = self.liste_id
        lead_werte = {}
        if liste.erschoepft_stage_id:
            lead_werte['stage_id'] = liste.erschoepft_stage_id.id
        if liste.erschoepft_tag_ids:
            lead_werte['tag_ids'] = [(4, tag.id) for tag in liste.erschoepft_tag_ids]
        if lead_werte:
            lead.write(lead_werte)

    def _vorgang_notiz(self, text, empfaenger=None, lead=None):
        """Post ``text`` (escaped) as note on the lead, authored by the agent; notify ``empfaenger``.

        ``lead``: the lead with the agent's rights (lock held); without it the entry's lead (sudo).
        """
        # Nur feste Texte (Liste, Abschlusscode); Markup % escapet sie trotzdem.
        # sudo (self, ohne ``lead``): Hinweis nach der Zuordnung, der Verwalter benachrichtigt und
        # gepostet wird, wenn der Agent den Vorgang nach dem Verkäuferwechsel ggf. nicht mehr sieht;
        # K30-Ausnahme, Autor bleibt der Agent
        (lead or self.lead_id).message_post(
            body=Markup('<p>%s</p>') % text.strip(), author_id=self.env.user.partner_id.id,
            message_type='comment', subtype_xmlid='mail.mt_note',
            partner_ids=empfaenger.ids if empfaenger else None)
