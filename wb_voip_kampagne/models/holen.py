import datetime
import logging
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import SQL, html2plaintext, is_html_empty

from odoo.addons.wb_voip.tools.lizenz import lizenz_erforderlich
from odoo.addons.wb_voip.models import PRODUKT_CODE as VOIP_CODE
from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

from . import PRODUKT_CODE

_logger = logging.getLogger(__name__)

# Bearbeitungssperre nach dem Holen; danach gibt der Cron den Eintrag zurück in den Topf
SPERRE_MIN = 10
# Übersprungene Einträge sind so lange für alle zurückgestellt, sonst käme derselbe sofort wieder
RUECKSTELLUNG_MIN = 10
# Obergrenze für Kandidaten, die erst Python verwirft (Firmenregel, Nummer gerade anderswo in Arbeit)
MAX_HOLVERSUCHE = 50
MAX_GRUND = 200
ZEITZONE_STANDARD = 'Europe/Berlin'
WOCHENTAGE = ('mo', 'di', 'mi', 'do', 'fr', 'sa', 'so')
# Ohne Einwilligung wird nie gewählt, auch wenn eine Liste die Art „keine“ zulässt
NIE_ERLAUBT = {'keine'}


def _jetzt():
    """Return the current time (naive UTC); one clock for SQL and Python, patchable in tests."""
    return fields.Datetime.now()


def _id_pruefen(env, wert):
    """Return ``wert`` as record id; raise ``UserError`` on anything else (``bool`` is no id)."""
    if isinstance(wert, bool) or not isinstance(wert, int) or not 0 < wert < 2 ** 31:
        raise UserError(env._("Invalid request."))
    return wert


def _zeitzone(firma):
    """Return the time zone of ``firma`` (its contact), ``Europe/Berlin`` if unset or unknown."""
    # sudo: Zeitzone des Firmenkontakts, unabhängig vom Leserecht des Agenten auf Kontakte
    name = firma.sudo().partner_id.tz or ZEITZONE_STANDARD
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(ZEITZONE_STANDARD)


def _lokal(zeit, zone):
    """Return ``zeit`` (naive UTC) as aware local time in ``zone``."""
    return zeit.replace(tzinfo=datetime.timezone.utc).astimezone(zone)


def _in_anrufzeit(liste, jetzt):
    """Return whether ``jetzt`` (naive UTC) lies in the call time of ``liste``, in the company's time zone."""
    lokal = _lokal(jetzt, _zeitzone(liste.company_id))
    if not liste[f'anrufzeit_{WOCHENTAGE[lokal.weekday()]}']:
        return False
    stunde = lokal.hour + lokal.minute / 60 + lokal.second / 3600
    return liste.anrufzeit_von <= stunde < liste.anrufzeit_bis


class WbVoipKampagneEintragHolen(models.Model):
    """Fetching from the pool: choice, edit lock and order (see ``wb_voip_kampagne_holen``)."""

    _inherit = 'wb.voip.kampagne.eintrag'

    # ------------------------------------------------------------------ Öffentlich

    @api.model
    @nur_voip_benutzer
    @lizenz_erforderlich(VOIP_CODE)
    @lizenz_erforderlich(PRODUKT_CODE)
    def wb_voip_kampagne_holen(self, liste_id):
        """Fetch the next entry of the list for the calling agent and lock it for 10 minutes.

        Order: due callbacks of the agent, new entries (newest first), further attempts (oldest
        attempt first). Never returns a number without matching consent, on the do-not-call list,
        within its waiting time or currently in progress with another agent (in any list).

        :return: card dict (see ``_karte``) or ``{"leer": True, "grund": "anrufzeit"|"keine"}``
        """
        liste = self._liste_des_agenten(_id_pruefen(self.env, liste_id))
        jetzt = _jetzt()
        if not _in_anrufzeit(liste, jetzt):
            return {'leer': True, 'grund': 'anrufzeit'}
        # sudo: Agenten schreiben Einträge nie selbst (nur lesen) und lesen Vorgänge erst mit der Sperre;
        # die Liste ist oben als eigene Liste geprüft, gelesen und geschrieben wird nur in ihr
        Eintrag = self.sudo()
        # Überfällige Wiedervorlagen dieser Liste nicht erst mit dem täglichen Cron zurück in den Topf
        Eintrag._wiedervorlagen_zurueck(jetzt, liste)
        erlaubte = liste._einwilligung_codes() - NIE_ERLAUBT
        # Neuladen oder doppelter Klick: die eigene laufende Sperre zurückgeben statt eine zweite zu
        # holen, aber nur, wenn der Eintrag noch alle Prüfungen besteht (sonst Sperre lösen, weiter)
        eigen = Eintrag.search([
            ('liste_id', '=', liste.id), ('zustand', '=', 'in_arbeit'),
            ('sperre_user_id', '=', self.env.uid), ('sperre_bis', '>', jetzt)], limit=1)
        if eigen:
            if erlaubte and eigen._noch_anrufbar(liste, jetzt, erlaubte):
                return eigen.with_env(self.env)._karte()
            eigen.write(eigen._rueckgabe_werte())
        if not erlaubte:
            return {'leer': True, 'grund': 'keine'}
        eintrag = Eintrag._naechster(liste, jetzt, erlaubte)
        if not eintrag:
            return {'leer': True, 'grund': 'keine'}
        eintrag.write({
            'zustand': 'in_arbeit',
            'sperre_user_id': self.env.uid,
            'sperre_bis': jetzt + datetime.timedelta(minutes=SPERRE_MIN),
        })
        return eintrag.with_env(self.env)._karte()

    @nur_voip_benutzer
    @lizenz_erforderlich(VOIP_CODE, begonnenes=True)
    @lizenz_erforderlich(PRODUKT_CODE, begonnenes=True)
    def wb_voip_kampagne_freigeben(self, grund=False):
        """Give back the own edit lock (e.g. skip); no attempt is counted.

        The entry returns to the pool (callbacks to their agent) and is held back for everyone for
        10 minutes, so that the next fetch brings another lead. With a ``grund`` (≤ 200 characters)
        a fixed note "Skipped in call list …" is posted on the opportunity; the reason itself is
        checked but never stored (free text may contain special categories of personal data).
        """
        if grund is None:
            grund = False
        if grund is not False and (not isinstance(grund, str) or len(grund) > MAX_GRUND):
            raise UserError(self.env._("Invalid request."))
        if len(self) != 1:
            raise UserError(self.env._("Invalid request."))
        # sudo: Agenten schreiben Einträge nie selbst; geprüft wird die eigene Sperre
        eintrag = self.sudo().exists()
        if not eintrag or eintrag.zustand != 'in_arbeit' or eintrag.sperre_user_id != self.env.user:
            raise UserError(self.env._("This entry is not locked by you."))
        if grund and grund.strip():
            # Fester Text (K18): der Freitext des Agenten kann besondere Kategorien enthalten und kommt
            # nie in den Chatter; Markup % escapet den Listennamen
            text = self.env._("Skipped in call list %(liste)s.", liste=eintrag.liste_id.name)
            # Ohne sudo (K31): Notiz, solange der Agent die Sperre hält (Regel für Agenten), erst danach
            # wird die Sperre gelöst
            eintrag.lead_id.with_env(self.env).message_post(
                body=Markup('<p>%s</p>') % text, message_type='comment', subtype_xmlid='mail.mt_note')
        jetzt = _jetzt()
        eintrag.write(dict(eintrag._rueckgabe_werte(),
                           sperre_bis=jetzt + datetime.timedelta(minutes=RUECKSTELLUNG_MIN)))
        return True

    # ------------------------------------------------------------------ Cron

    @api.model
    def _cron_sperren_loesen(self):
        """Return entries with an expired edit lock to the pool (callbacks to their agent).

        Runs without a license check: a lead never stays locked because a license ended.
        """
        # sudo: Server-Cron über alle Listen und Firmen
        abgelaufen = self.sudo().search([('zustand', '=', 'in_arbeit'), ('sperre_bis', '<', _jetzt())])
        wiedervorlage = abgelaufen.filtered(lambda e: e._zustand_nach_sperre() == 'wiedervorlage')
        werte = {'sperre_user_id': False, 'sperre_bis': False}
        wiedervorlage.write(dict(werte, zustand='wiedervorlage'))
        # Zurück im Topf ohne Buchung: Notiz geht (siehe _rueckgabe_werte)
        (abgelaufen - wiedervorlage).write(dict(werte, zustand='offen', letzte_notiz=False))
        if abgelaufen:
            _logger.info("Bearbeitungssperre abgelaufen: %s Einträge zurück", len(abgelaufen))

    # ------------------------------------------------------------------ Intern

    def _zustand_nach_sperre(self):
        """State after the edit lock ends: a callback stays with its agent, everything else is open."""
        self.ensure_one()
        return 'wiedervorlage' if self.zustaendig_id and self.wiedervorlage_am else 'offen'

    def _rueckgabe_werte(self):
        """Values that end the edit lock without a booking (state see ``_zustand_nach_sperre``).

        Back in the pool, the last note goes (K18: free text may hold special categories and is kept
        no longer than needed); only a booking passes a note on to the next attempt. A callback keeps
        it for its agent.
        """
        zustand = self._zustand_nach_sperre()
        werte = {'zustand': zustand, 'sperre_user_id': False, 'sperre_bis': False}
        if zustand == 'offen':
            werte['letzte_notiz'] = False
        return werte

    @api.model
    def _liste_des_agenten(self, liste_id):
        """Return the list (sudo) if the caller is one of its agents; raise ``AccessError`` otherwise.

        A missing list raises the same error, so that ids of other lists reveal nothing.
        """
        # sudo: Agenten lesen Listen nur über ihre Datensatzregel; die Prüfung hier ist strenger
        # (Agent der Liste, Firma des Benutzers, Liste aktiv)
        liste = self.env['wb.voip.kampagne.liste'].sudo().browse(liste_id).exists()
        if (not liste or not liste.active or self.env.user not in liste._agenten()
                or liste.company_id not in self.env.user.company_ids):
            raise AccessError(self.env._("You are not an agent of this call list."))
        return liste

    def _flushen(self):
        """Write pending ORM changes of the models the choice statements read."""
        for modell in ('wb.voip.kampagne.eintrag', 'crm.lead', 'wb.voip.kampagne.nummer',
                       'wb.voip.kampagne.sperrliste'):
            self.env[modell].flush_model()

    def _naechster(self, liste, jetzt, erlaubte):
        """Return the next entry of ``liste`` (row-locked) or an empty recordset.

        One statement chooses and locks (``FOR UPDATE OF e SKIP LOCKED``): two agents fetching at the
        same time never get the same entry. Python then checks what SQL cannot express (company rule
        of the consent) and takes a lock on the number, so that one number is never in progress with
        two agents, also across lists. Rejected candidates are skipped, at most ``MAX_HOLVERSUCHE``.
        """
        self._flushen()
        uebersprungen = []
        for _versuch in range(MAX_HOLVERSUCHE):
            self.env.cr.execute(self._auswahl_sql(liste, jetzt, erlaubte, uebersprungen))
            zeile = self.env.cr.fetchone()
            if not zeile:
                return self.browse()
            eintrag_id, nummer = zeile
            eintrag = self.browse(eintrag_id)
            if (not eintrag.lead_id._wb_voip_einwilligung_ok(erlaubte)
                    or not self._nummer_sperren(eintrag_id, nummer)):
                uebersprungen.append(eintrag_id)
                continue
            return eintrag
        _logger.warning("Holen Liste %s: nach %s verworfenen Kandidaten abgebrochen", liste.id, MAX_HOLVERSUCHE)
        return self.browse()

    def _noch_anrufbar(self, liste, jetzt, erlaubte):
        """Return whether the entry (already locked by the agent) still passes every fetch check.

        Same lead and number conditions as the choice (``_anrufbar_sql``) plus the company rule of
        the consent; used before an existing lock is handed out again.
        """
        self.ensure_one()
        self._flushen()
        self.env.cr.execute(SQL(
            """
            SELECT 1
              FROM %(eintrag)s e
              JOIN crm_lead l ON l.id = e.lead_id
             WHERE e.id = %(id)s AND %(anrufbar)s
            """,
            eintrag=SQL.identifier(self._table), id=self.id,
            anrufbar=self._anrufbar_sql(liste, jetzt, erlaubte)))
        return bool(self.env.cr.fetchone()) and self.lead_id._wb_voip_einwilligung_ok(erlaubte)

    def _anrufbar_sql(self, liste, jetzt, erlaubte):
        """Conditions on lead ``l`` and number of entry ``e`` that every fetched entry must meet.

        Active and neither won nor lost (as the filter sync), a normalized number, an accepted consent
        type, no waiting time and not on the do-not-call list. The waiting time does not hold back the
        agent's own callback (agreed with the person), also while he holds it. Waiting time and
        do-not-call list of the list's company apply; for a lead without company (it may stand in lists of several
        companies) those of every company apply.
        """
        return SQL(
            """
                l.active
            AND l.won_status = 'pending'
            AND e.nummer_e164 IS NOT NULL
            AND l.wb_voip_einwilligung = ANY(%(erlaubte)s)
            AND ((e.zustand IN ('wiedervorlage', 'in_arbeit') AND e.zustaendig_id = %(agent)s
                  AND e.wiedervorlage_am IS NOT NULL)
                 OR NOT EXISTS (
                SELECT 1 FROM %(nummer)s n
                 WHERE n.nummer_e164 = e.nummer_e164 AND n.nicht_vor > %(jetzt)s
                   AND (n.company_id = %(firma)s OR l.company_id IS NULL)))
            AND NOT EXISTS (
                SELECT 1 FROM %(sperrliste)s s
                 WHERE s.nummer_e164 = e.nummer_e164
                   AND (s.company_id = %(firma)s OR l.company_id IS NULL))
            """,
            nummer=SQL.identifier(self.env['wb.voip.kampagne.nummer']._table),
            sperrliste=SQL.identifier(self.env['wb.voip.kampagne.sperrliste']._table),
            jetzt=jetzt, erlaubte=sorted(erlaubte), firma=liste.company_id.id,
            agent=self.env.uid,  # sudo() behält die uid des Agenten
        )

    def _auswahl_sql(self, liste, jetzt, erlaubte, uebersprungen, limit=1, sperren=True):
        """Build the choice statement (see ``_naechster`` and ``_anrufbar_sql``).

        ``sperren=False`` reads the next ``limit`` entries in the same order without row locks
        (workplace preview, see ``wb_voip_kampagne_vorschau``).
        """
        return SQL(
            """
            SELECT e.id, e.nummer_e164
              FROM %(eintrag)s e
              JOIN crm_lead l ON l.id = e.lead_id
             WHERE e.liste_id = %(liste)s
               AND %(anrufbar)s
               AND (e.zustand = 'offen'
                    OR (e.zustand = 'wiedervorlage' AND e.zustaendig_id = %(agent)s
                        AND e.wiedervorlage_am <= %(jetzt)s))
               AND (e.sperre_bis IS NULL OR e.sperre_bis < %(jetzt)s)
               AND NOT (e.id = ANY(%(uebersprungen)s))
               AND NOT EXISTS (
                   SELECT 1 FROM %(eintrag)s o
                    WHERE o.nummer_e164 = e.nummer_e164 AND o.id <> e.id
                      AND o.zustand = 'in_arbeit' AND o.sperre_bis >= %(jetzt)s)
             ORDER BY CASE WHEN e.zustand = 'wiedervorlage' THEN 0 WHEN e.versuche = 0 THEN 1 ELSE 2 END,
                      CASE WHEN e.zustand = 'wiedervorlage' THEN e.wiedervorlage_am END ASC,
                      CASE WHEN e.zustand <> 'wiedervorlage' AND e.versuche = 0 THEN e.erstellt_am END DESC,
                      e.letzter_versuch ASC NULLS FIRST,
                      e.id
             LIMIT %(limit)s
             %(sperre)s
            """,
            eintrag=SQL.identifier(self._table),
            anrufbar=self._anrufbar_sql(liste, jetzt, erlaubte),
            liste=liste.id, agent=self.env.uid,  # sudo() behält die uid des Agenten
            jetzt=jetzt, uebersprungen=uebersprungen, limit=limit,
            sperre=SQL("FOR UPDATE OF e SKIP LOCKED") if sperren else SQL(""),
        )

    def _nummer_sperren(self, eintrag_id, nummer):
        """Lock ``nummer`` for this transaction; return False if another fetch holds it right now.

        The row lock of the entry covers one list only. The advisory lock (held until commit) keeps a
        second agent from taking the same number in another list before the first fetch is
        committed. Afterwards the other entries of the number are row-locked: had one of them been
        taken and committed since this transaction's snapshot, PostgreSQL raises a serialization
        failure here, and Odoo retries the request with a fresh snapshot.
        """
        self.env.cr.execute(SQL(
            "SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0))", f'wb_voip_kampagne_nummer:{nummer}'))
        if not self.env.cr.fetchone()[0]:
            return False
        self.env.cr.execute(SQL(
            "SELECT id FROM %s WHERE nummer_e164 = %s AND id <> %s FOR UPDATE",
            SQL.identifier(self._table), nummer, eintrag_id))
        return True

    def _karte(self):
        """Return what the workplace shows for this entry.

        The lead is read with the agent's rights (lead rule for agents: the edit lock is set), no
        script answers (special categories of personal data stay with the script module and its
        access rules).
        """
        self.ensure_one()
        # sudo nur für den Eintrag (Agenten haben letzte_notiz nicht, Feldgruppe Verwalter): nur der
        # gesperrte Eintrag des Agenten, letzte_notiz bekommt der Inhaber der Sperre nur hier
        eintrag = self.sudo()
        liste = eintrag.liste_id
        # Vorgang ohne sudo (Spec 9a, K30): die Regel für Agenten erlaubt ihn über die Sperre, die
        # dafür in der Datenbank stehen muss
        eintrag.flush_recordset(['sperre_user_id', 'zustaendig_id'])
        lead = eintrag.lead_id.with_env(self.env)

        def wert(feld, umwandeln=None):
            if not lead[feld]:
                return False
            return umwandeln(lead[feld]) if umwandeln else lead[feld]

        partner_name = (lead.partner_id.display_name if lead.partner_id else False) \
            or wert('partner_name') or wert('contact_name')
        beschreibung = False
        if not is_html_empty(lead.description):
            beschreibung = html2plaintext(lead.description)
        # sudo: Angaben des Webhook-Eingangs (K53) sind nur für Verwalter lesbar; der Aufrufer ist Inhaber
        # der Sperre (holen setzt oder prüft sie, die Regel für Agenten hat den Vorgang oben freigegeben)
        eingang = eintrag.lead_id.wb_voip_kampagne_eingang_text
        formular = '\n\n'.join(filter(None, [eingang, beschreibung])) or False
        return {
            'eintrag_id': eintrag.id,
            'lead_id': lead.id,
            'name': wert('name'),
            'partner_name': partner_name,
            'nummer': wert('wb_voip_nummer_e164'),
            'quelle': wert('source_id', lambda s: s.display_name),
            'kampagne': liste.name,
            'einwilligung': {
                'art': wert('wb_voip_einwilligung'),
                'datum': wert('wb_voip_einwilligung_datum', fields.Datetime.to_string),
                'text': wert('wb_voip_einwilligung_text'),
            },
            'versuche': eintrag.versuche,
            'versuche_max': liste.versuche_max,
            'letztes_ergebnis': eintrag.letztes_ergebnis or False,
            'letzter_versuch': fields.Datetime.to_string(eintrag.letzter_versuch) or False,
            'formular_felder': formular,
            'skript_fassung_id': liste.skript_id.active and liste.skript_id.aktuelle_id.id or False,
            # Notiz der letzten Buchung ohne Protokoll; nur für den Inhaber der Sperre (diese Karte)
            'letzte_notiz': eintrag.letzte_notiz or False,
            'modus': liste.modus,
            'nachbearbeitung_s': liste.nachbearbeitung_s,
        }
