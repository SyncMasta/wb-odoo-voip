"""Dictation at the call log (spec 9 "Diktat", 11).

The user dictates notes on a call after it (e.g. a call on a mobile phone). Same recorder and job
flow as a call recording, but only the own microphone (one mixed track ``m``) and therefore no
consent of the other party. The result is not applied by the cron: the user reviews it in the
result view and applies it to the call log by confirming (``wb_voip_transkript_diktat_uebernehmen``).
"""
from markupsafe import escape

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import SQL

from odoo.addons.wb_voip.tools.lizenz import lizenz_erforderlich
from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

from . import PRODUKT_CODE, STUECK_S
from .adapter import TranskriptFehler
from .aufnahme import GRUPPE_BENUTZER
from .auftrag import WIDERRUF_ERLAUBT
from .auftrag_anwenden import BUS_FERTIG
from .res_partner import GRUPPE_MANAGER
from .zusammenfasser import SPRECHER_MITARBEITER

# Diktat: nur das eigene Mikrofon, eine gemischte Spur
DIKTAT_FORMAT = 'mix'
# Zustände, in denen die Ergebnisansicht „Diktat verwerfen“ anbietet (nicht während der Aufnahme)
VERWERFEN_ANZEIGEN = tuple(zustand for zustand in WIDERRUF_ERLAUBT if zustand not in ('einwilligung', 'aufnahme'))


class WbVoipTranskriptAuftragDiktat(models.Model):
    _inherit = 'wb.voip.transkript.auftrag'

    # Zeitpunkt, zu dem der Diktierende das Ergebnis zur Übernahme ins Protokoll bestätigt hat
    bestaetigt_am = fields.Datetime(string='Confirmed on', copy=False)

    # Rückhalt zur Zeilensperre beim Start: je Protokoll und Benutzer höchstens ein laufendes Diktat
    _offenes_diktat_eindeutig = models.UniqueIndex(
        "(protokoll_id, user_id) WHERE art = 'diktat' AND zustand IN ('einwilligung', 'aufnahme')",
        "There is already a running dictation for this call log.")

    @api.model
    def _wb_voip_nur_server(self):
        return super()._wb_voip_nur_server() + ('bestaetigt_am',)

    def _wartet_auf_bestaetigung(self):
        """Return True for a dictation whose result the user has not confirmed yet."""
        self.ensure_one()
        return self.art == 'diktat' and not self.bestaetigt_am

    # --- Ablauf: Diktate erst nach Bestätigung anwenden ---

    @api.model
    def _anwenden_faellig(self):
        # unbestätigte Diktate bleiben „zusammengefasst“, bis der Benutzer übernimmt
        return super()._anwenden_faellig() + ['|', ('art', '!=', 'diktat'), ('bestaetigt_am', '!=', False)]

    def _schritt_anwenden(self):
        # Schutz auch für andere Auslöser als den Cron (z. B. „Erneut“)
        if self._wartet_auf_bestaetigung():
            return
        super()._schritt_anwenden()

    def _zusammengefasst(self, daten):
        super()._zusammengefasst(daten)
        if self._wartet_auf_bestaetigung():
            # Ergebnisansicht des Diktierenden neu laden (Vorschau); nur Kennungen, kein Inhalt
            # sudo: Besitzer lesen, um seine Tabs zu benachrichtigen (Cron des Servers)
            self.sudo().user_id._bus_send(BUS_FERTIG, {
                'auftrag_id': self.id, 'protokoll_id': self.protokoll_id.id or False})

    # --- Sprecher: beim Diktat spricht nur der Benutzer ---

    def _sprecher(self, spur):
        if self.art == 'diktat':
            return SPRECHER_MITARBEITER
        return super()._sprecher(spur)

    def _sprecher_name(self, spur):
        if self.art == 'diktat' and self.user_id.name:
            return self.user_id.name
        return super()._sprecher_name(spur)

    # --- Ergebnisansicht ---

    def _vorschau(self):
        """Return what confirming would put into the call log: ``{'zusammenfassung': sanitized
        HTML, 'anfang': first transcript lines (plain text)}``, or ``False`` if the stored result
        cannot be read."""
        self.ensure_one()
        # sudo: Rohergebnis und Zusammenfassung des eigenen Diktats; der Aufrufer prüft den Besitz
        auftrag = self.sudo()
        try:
            ergebnis = auftrag._ergebnis_lesen()
        except TranskriptFehler:
            return False
        zeilen = auftrag._transkript_zeilen(ergebnis)
        zusammenfassung, _gekuerzt = auftrag._zusammenfassung_gekappt() if zeilen else (False, False)
        if not zeilen:
            zusammenfassung = '<p><em>%s</em></p>' % escape(self.env._("No speech detected."))
        return {'zusammenfassung': str(zusammenfassung or ''), 'anfang': auftrag._anfang(zeilen)}

    def _fuer_ansicht(self):
        daten = super()._fuer_ansicht()
        darf = (self.art == 'diktat' and self.zustand == 'zusammengefasst' and not self.bestaetigt_am
                and self.user_id == self.env.user)
        vorschau = self._vorschau() if darf else False
        daten.update({'art': self.art, 'darf_uebernehmen': bool(vorschau), 'vorschau': vorschau,
                      'darf_verwerfen': self._darf_verwerfen() and self.zustand in VERWERFEN_ANZEIGEN})
        return daten

    def _darf_verwerfen(self):
        """Return True if the caller may discard this job as a dictation: owner or transcript
        manager, dictation not applied (the record rules decide what the caller sees)."""
        self.ensure_one()
        return (self.art == 'diktat' and self.zustand != 'angewendet'
                and (self.user_id == self.env.user or self.env.user.has_group(GRUPPE_MANAGER)))

    # --- Verwerfen ---

    @nur_voip_benutzer
    def wb_voip_transkript_diktat_verwerfen(self):
        """Discard this dictation: delete audio, transcript, summary, tasks and the stored result
        (also at the provider), state ``widerrufen``. Works without call log (deleted).

        Only the dictating user or a transcript manager of its company. No licence check: deleting
        must always work (Art. 17 GDPR). Repeating it changes nothing; an applied dictation is
        part of the call log and is not discarded here.

        :return: ``{'zustand': <state of the job>}``
        """
        self.ensure_one()
        # Datensatzregeln: Benutzer eigene, Manager alle der Firma
        self.check_access('read')
        if self.art != 'diktat':
            raise UserError(self.env._("Only a dictation can be discarded here."))
        if self.user_id != self.env.user and not self.env.user.has_group(GRUPPE_MANAGER):
            raise AccessError(self.env._("This is not your dictation."))
        # sudo: Ton, Ergebnis und Serverfelder löschen wie beim Widerruf; Art, Besitz bzw.
        # Manager-Rolle und Datensatzregeln oben geprüft
        auftrag = self.sudo()
        if auftrag.zustand == 'widerrufen':
            return {'zustand': auftrag.zustand}
        if auftrag.zustand == 'angewendet':
            raise UserError(self.env._(
                "The dictation has already been applied to the call log. Edit the call log instead."))
        auftrag._widerrufen()
        auftrag.message_post(body=self.env._("Dictation discarded by %s.", self.env.user.name),
                             subtype_xmlid='mail.mt_note')
        return {'zustand': auftrag.zustand}

    # --- Übernahme ---

    # Begonnenes läuft ohne gültige VTRS-Lizenz zu Ende (Entscheidung 06.12.2026, Spec 11/12): der
    # Auftrag entstand nur mit Lizenz; neue Aufnahmen und Diktate sperrt der Start weiter
    @nur_voip_benutzer
    @lizenz_erforderlich('VOIP', begonnenes=True)
    def wb_voip_transkript_diktat_uebernehmen(self):
        """Apply the result of this dictation to its call log after the user reviewed it.

        Only the dictating user, with write access to the call log (the result is written into
        it). Repeating it after the result was applied changes nothing.

        :return: ``{'zustand': <state of the job>}``
        """
        self.ensure_one()
        self.check_access('read')
        if self.user_id != self.env.user:
            raise AccessError(self.env._("This is not your dictation."))
        if self.art != 'diktat':
            raise UserError(self.env._("Only a dictation is applied by confirming it."))
        # Schreibrecht am Protokoll mit den Rechten des Aufrufers (Datensatzregeln)
        protokoll = self.protokoll_id
        if not protokoll:
            raise UserError(self.env._("The call log of this dictation no longer exists."))
        protokoll.check_access('write')
        # sudo: Serverfelder und Anwenden; Besitz, Art und Schreibrecht oben geprüft
        auftrag = self.sudo()
        auftrag._sperren()
        if auftrag.zustand == 'angewendet' or auftrag.bestaetigt_am:
            # schon bestätigt (Anwenden ggf. noch im Backoff des Crons): nur den Zustand melden
            return {'zustand': auftrag.zustand}
        if auftrag.zustand != 'zusammengefasst':
            raise UserError(self.env._("The dictation is not ready to be applied yet."))
        auftrag.write({'bestaetigt_am': fields.Datetime.now()})
        # sofort anwenden; schlägt es vorübergehend fehl, wiederholt der Cron mit Backoff
        auftrag._schritt_anwenden()
        return {'zustand': auftrag.zustand}


class WbVoipProtokollDiktat(models.Model):
    _inherit = 'wb.voip.protokoll'

    def _wb_voip_transkript_diktat_hindernis(self, firma):
        """Return the first reason why the caller cannot dictate for ``firma``, or ``False``:
        user cleared (AI Act Art. 4), company declarations (data processing agreement with the
        provider), usable provider. No consent: only the user's own voice is recorded."""
        if not self.env.user.wb_voip_transkript_freigabe:
            return self.env._("You are not cleared for transcription. Please ask a transcript manager.")
        grund = firma._wb_voip_transkript_bereit()
        if grund:
            return grund
        if not self.env['wb.voip.anruf']._wb_voip_transkript_anbieter(firma):
            return self.env._("No transcription provider configured.")
        return False

    def _wb_voip_transkript_diktat_laufend(self):
        """Return the caller's dictation of this call log that is still recording (sudo)."""
        self.ensure_one()
        # sudo: Aufträge setzt nur der Server; gesucht wird nur das eigene Diktat
        return self.env['wb.voip.transkript.auftrag'].sudo().search([
            ('protokoll_id', '=', self.id), ('user_id', '=', self.env.uid),
            ('art', '=', 'diktat'), ('zustand', 'in', ('einwilligung', 'aufnahme'))], limit=1)

    @nur_voip_benutzer
    @lizenz_erforderlich('VOIP')
    @lizenz_erforderlich(PRODUKT_CODE)
    def wb_voip_transkript_diktat_starten(self):
        """Start a dictation for this call log: only the caller's microphone, no consent needed.

        Needs write access to the call log, because the confirmed result is written into it. A
        second start while the dictation records returns the same job with a new token (the old
        one stops working). Ended with ``wb.voip.anruf.wb_voip_transkript_ende(auftrag_id,
        'stopp')``.

        :return: ``{'auftrag_id', 'token', 'format', 'stueck_s', 'max_dauer_s'}``
        """
        self.ensure_one()
        if not self.env.user.has_group(GRUPPE_BENUTZER):
            raise AccessError(self.env._("Transcription is not enabled for you."))
        self.check_access('write')
        # Zwei Tabs starten gleichzeitig: ein echtes UPDATE der Protokollzeile lässt den zweiten
        # Start mit einem Serialisierungsfehler scheitern (wie beim Gesprächsstart), Odoo wiederholt
        # ihn und er findet das laufende Diktat
        self.env.cr.execute(SQL("UPDATE wb_voip_protokoll SET write_date = write_date WHERE id = %s", self.id))
        firma = self.env.company
        grund = self._wb_voip_transkript_diktat_hindernis(firma)
        if grund:
            raise UserError(grund)
        Auftrag = self.env['wb.voip.transkript.auftrag']
        auftrag = self._wb_voip_transkript_diktat_laufend()
        if not auftrag:
            anbieter = self.env['wb.voip.anruf']._wb_voip_transkript_anbieter(firma)
            # sudo: Aufträge legt nur der Server an; Rolle, Schreibrecht und Bedingungen sind geprüft.
            # Kontakt und Datensatz kommen aus dem (schreibbaren) Protokoll.
            auftrag = Auftrag.sudo().create({
                'protokoll_id': self.id,
                'user_id': self.env.uid,
                'partner_id': self.partner_id.id,
                'company_id': firma.id,
                'res_model': self.res_model,
                'res_id': self.res_id,
                'art': 'diktat',
                'anbieter_id': anbieter.id,
                # sudo: Standard-Zusammenfasser der Firma (Feldgruppe Manager)
                'zusammenfasser_id': firma.sudo().wb_voip_transkript_zusammenfasser_id.id,
                'zustand': 'aufnahme',
                'format': DIKTAT_FORMAT,
                'kanaele': 1,
            })
        return {
            'auftrag_id': auftrag.id,
            'token': auftrag._neues_upload_token(),
            'format': auftrag.format,
            'stueck_s': STUECK_S,
            'max_dauer_s': Auftrag._max_dauer_min_fuer(auftrag.anbieter_id) * 60,
        }
