"""Deleting the content of transcription jobs: erasure per contact (Art. 17 GDPR) and the
retention periods (spec 13).

Transcript, summary, tasks, result notes and audio go; the consent record stays (Art. 17(3)(e)
GDPR) until ``loeschen_ab``, counted ``NACHWEIS_JAHRE`` from its last use (the deletion of the data
processed under it). Only then the consent record and its jobs, emptied by then, are removed.
Crons run without licence check (spec 11).
"""
import logging

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.tools import SQL

from . import NACHWEIS_JAHRE
from .auftrag import WIDERRUF_ERLAUBT
from .auftrag_ablauf import ALLE_ZUSTAENDE, NEBENLAEUFIG
from .auftrag_anwenden import BLOCK_ENTFERNEN, BLOCK_ID, block_entfernen

_logger = logging.getLogger(__name__)

# Aufnahme läuft noch: Inhalt löschen heißt hier widerrufen (Stopp im Telefon-Tab per Bus)
LAUFEND = ('einwilligung', 'aufnahme')


class WbVoipTranskriptAuftragAufbewahrung(models.Model):
    _inherit = 'wb.voip.transkript.auftrag'

    # Transkript, Zusammenfassung und Ton gelöscht (Widerruf, Löschung am Kontakt oder Frist)
    inhalt_geloescht_am = fields.Datetime(string='Content deleted on', copy=False, index='btree_not_null')

    @api.model
    def _wb_voip_nur_server(self):
        return super()._wb_voip_nur_server() + ('inhalt_geloescht_am',)

    def _widerrufen(self, nachweis_markieren=True):
        super()._widerrufen(nachweis_markieren=nachweis_markieren)
        # Widerruf löscht den Inhalt; vermerken, damit Fristen und Nachweis-Löschung es sehen
        if self.zustand == 'widerrufen' and not self.inhalt_geloescht_am:
            # sudo: Serverfeld; der Aufrufer von _widerrufen wurde geprüft
            self.sudo().write({'inhalt_geloescht_am': fields.Datetime.now()})

    def _hat_inhalt(self):
        """Return True while this job still holds personal content (audio, raw result, transcript,
        summary, tasks or result notes)."""
        self.ensure_one()
        # sudo: Serverfelder (Ton, Rohergebnis, Notizen) liest nur der Server
        auftrag = self.sudo()
        if auftrag.inhalt_geloescht_am:
            return False
        return bool(auftrag.transkript_attachment_id or auftrag.zusammenfassung or auftrag.aufgaben_json
                    or auftrag.ergebnis_roh or auftrag.notiz_message_ids or auftrag.ton_attachment_id
                    or (auftrag.stuecke and not auftrag.ton_geloescht_am)
                    or auftrag.zustand in LAUFEND)

    def _aufgaben_aktivitaeten(self, nur_erledigte=False):
        """Return the activities created from this job's task suggestions (sudo, archived ones
        included), only the done (archived) ones if ``nur_erledigte``."""
        # sudo: Serverfeld und Aktivitäten an fremden Datensätzen; Aufrufer (Löschung, Cron) geprüft.
        # active_test=False: Odoo 19 archiviert erledigte Aktivitäten nur, ihr Text bleibt.
        aktivitaeten = self.sudo().with_context(active_test=False).aufgaben_activity_ids
        return aktivitaeten.filtered(lambda aktivitaet: not aktivitaet.active) if nur_erledigte else aktivitaeten

    def _inhalt_loeschen(self, alle_aktivitaeten=False):
        """Delete the content of this job wherever it was put: section in the call log, transcript
        attachment (call log, call or job), result notes, summary, tasks, raw result and audio, and
        the data at the provider (cron, or a to-do for the managers if the provider cannot delete).

        Activities created from task suggestions: with ``alle_aktivitaeten`` (erasure at the
        contact) all of them, open and done; otherwise (retention) they stay linked and the cron
        deletes them once done (``_erledigte_aktivitaeten_loeschen``).

        A job still recording or being processed is revoked first (stops the recording in the
        phone tab, no further processing). The consent record stays; its deletion date is moved to
        ``NACHWEIS_JAHRE`` from now (last use). The caller is checked; safe to call again.

        :return: True if content was deleted now, False if it was already gone
        """
        self.ensure_one()
        # sudo: Inhalte an Protokoll, Anhängen, Nachrichten und Serverfeldern löschen; der Aufrufer
        # (Manager-Knopf am Kontakt, Ablehnung, Cron) wurde geprüft
        auftrag = self.sudo()
        auftrag._sperren()
        if alle_aktivitaeten:
            # auch nach einer früheren Löschung durch die Frist (offene Aktivitäten blieben dort)
            auftrag._aufgaben_aktivitaeten()._wb_voip_transkript_loeschen()
        if auftrag.inhalt_geloescht_am and not auftrag._hat_reste():
            return False
        if auftrag.zustand in WIDERRUF_ERLAUBT:
            # dieselbe Löschung wie beim Widerruf, aber ohne Widerruf am Nachweis
            auftrag._widerrufen(nachweis_markieren=False)
        jetzt = fields.Datetime.now()
        for protokoll in auftrag.protokoll_id | auftrag.anruf_id.protokoll_id:
            ohne = block_entfernen(protokoll.beschreibung, BLOCK_ID % auftrag.id)
            if ohne is not None:
                # Schalter: sonst stellt write() den fehlenden Block wieder her
                protokoll.with_context(**{BLOCK_ENTFERNEN: True}).write({'beschreibung': ohne})
        auftrag.notiz_message_ids.unlink()
        auftrag.transkript_attachment_id.unlink()
        auftrag._stuecke_loeschen()
        auftrag.write({
            'zusammenfassung': False, 'aufgaben_json': False, 'ergebnis_roh': False, 'stuecke': 0,
            'luecken': False, 'naechster_versuch': False,
            'ton_geloescht_am': auftrag.ton_geloescht_am or jetzt,
            'inhalt_geloescht_am': auftrag.inhalt_geloescht_am or jetzt,
        })
        if auftrag.extern_id:
            auftrag._anbieter_daten_entfernen()
        nachweis = auftrag.einwilligung_id
        frist = fields.Date.context_today(auftrag) + relativedelta(years=NACHWEIS_JAHRE)
        if nachweis and (not nachweis.loeschen_ab or nachweis.loeschen_ab < frist):
            # Nachweis: 3 Jahre ab der letzten Nutzung, das ist das Löschen der Daten
            nachweis.write({'loeschen_ab': frist})
        auftrag.message_post(body=self.env._("Transcript, summary and audio deleted."),
                             subtype_xmlid='mail.mt_note')
        return True

    def _hat_reste(self):
        """Return True if a revoked job still has something applied (section, notes, attachment)."""
        self.ensure_one()
        # sudo: Serverfeld notiz_message_ids
        auftrag = self.sudo()
        if auftrag.notiz_message_ids or auftrag.transkript_attachment_id:
            return True
        kennung = 'id="%s"' % (BLOCK_ID % auftrag.id)
        return any(kennung in str(protokoll.beschreibung or '')
                   for protokoll in auftrag.protokoll_id | auftrag.anruf_id.protokoll_id)

    # --- Fristen ---

    @api.model
    def _cron_aufbewahrung(self):
        """Delete transcripts and summaries after the company's retention period (months, 0 =
        keep), including dictations never confirmed; then consent records past ``loeschen_ab``
        whose jobs hold no content any more, together with these jobs. Runs without licence."""
        jetzt = fields.Datetime.now()
        # sudo: Cron des Servers über alle Firmen; die Frist ist eine Firmeneinstellung (Manager)
        for firma in self.env['res.company'].sudo().search([]):
            monate = firma.wb_voip_transkript_aufbewahrung_monate
            if not monate or monate < 0:
                continue
            grenze = jetzt - relativedelta(months=monate)
            self._verarbeiten([('company_id', '=', firma.id), ('create_date', '<', grenze),
                               ('inhalt_geloescht_am', '=', False), ('zustand', 'not in', LAUFEND)],
                              ALLE_ZUSTAENDE, '_schritt_aufbewahrung')
        self._erledigte_aktivitaeten_loeschen()
        self._nachweise_loeschen()

    @api.model
    def _erledigte_aktivitaeten_loeschen(self):
        """Delete the done (archived) activities created from suggestions of jobs whose content is
        deleted; open ones are still in use and stay (their ids stay at the job for a later run)."""
        self.env.cr.execute(SQL(
            "SELECT DISTINCT rel.activity_id FROM wb_voip_transkript_auftrag_aktivitaet_rel rel "
            "JOIN wb_voip_transkript_auftrag auftrag ON auftrag.id = rel.auftrag_id "
            "WHERE auftrag.inhalt_geloescht_am IS NOT NULL"))
        ids = [zeile[0] for zeile in self.env.cr.fetchall()]
        if ids:
            # sudo: Aktivitäten an fremden Datensätzen löscht nur dieser Cron; nur die aus Vorschlägen
            # gelöschter Aufträge, und nur erledigte
            self.env['mail.activity'].sudo().with_context(active_test=False).search(
                [('id', 'in', ids), ('active', '=', False)])._wb_voip_transkript_loeschen()

    def _schritt_aufbewahrung(self):
        if self.inhalt_geloescht_am:
            return
        self._inhalt_loeschen()

    @api.model
    def _nachweise_loeschen(self):
        """Delete consent records past ``loeschen_ab`` and their jobs, unless a job still holds
        content, is still recording or waits for the deletion at the provider."""
        im_cron = bool(self.env.context.get('ir_cron_progress_id'))
        heute = fields.Date.context_today(self)
        # sudo: Nachweise und Aufträge aller Firmen löscht nur dieser Cron
        Einwilligung = self.env['wb.voip.transkript.einwilligung'].sudo()
        ids = Einwilligung.search([('loeschen_ab', '<=', heute)], order='id').ids
        geloescht = 0
        for nummer, nachweis_id in enumerate(ids, start=1):
            nachweis = Einwilligung.browse(nachweis_id).exists()
            auftraege = self.sudo().search([('einwilligung_id', '=', nachweis_id)])
            if nachweis and not any(auftrag._hat_inhalt() or auftrag.anbieter_loeschen_ab
                                    for auftrag in auftraege):
                try:
                    with self.env.cr.savepoint():
                        # Obergrenze: mit dem Nachweis gehen auch noch offene Aktivitäten aus
                        # Vorschlägen (samt Erledigt-Nachrichten), dann die Aufträge (einwilligung_id
                        # ist ondelete='restrict'), zuletzt der Nachweis
                        for auftrag in auftraege:
                            auftrag._aufgaben_aktivitaeten()._wb_voip_transkript_loeschen()
                        auftraege.unlink()
                        nachweis.unlink()
                    geloescht += 1
                except NEBENLAEUFIG:
                    raise
                except Exception as fehler:  # noqa: BLE001 - ein Nachweis hält die anderen nie auf
                    _logger.warning("[wb_voip_transkript] Nachweis %s: Löschen fehlgeschlagen (%s)",
                                    nachweis_id, type(fehler).__name__)
            if im_cron and self.env['ir.cron']._commit_progress(1, remaining=len(ids) - nummer) <= 0:
                break
        if geloescht:
            _logger.info("[wb_voip_transkript] %s Einwilligungsnachweise nach Ablauf der Frist gelöscht",
                         geloescht)


class MailActivityTranskript(models.Model):
    _inherit = 'mail.activity'

    # Odoo 19 verknüpft die beim Erledigen gepostete Nachricht (mit Titel und Rückmeldung) nicht mit
    # der Aktivität. Für Aktivitäten aus Transkript-Vorschlägen merken wir sie, damit Löschung und
    # Frist sie mit der Aktivität entfernen.
    wb_voip_transkript_erledigt_message_id = fields.Many2one(
        'mail.message', string='Done message (transcript)', ondelete='set null',
        groups='base.group_system', copy=False)

    def _wb_voip_transkript_aus_vorschlag(self):
        """Return the activities of ``self`` that were created from a transcript task suggestion."""
        if not self.ids:
            return self.browse()
        self.env.cr.execute(SQL(
            "SELECT DISTINCT activity_id FROM wb_voip_transkript_auftrag_aktivitaet_rel "
            "WHERE activity_id IN %s", tuple(self.ids)))
        return self.browse(zeile[0] for zeile in self.env.cr.fetchall())

    def _action_done(self, feedback=False, attachment_ids=None):
        verknuepft = self._wb_voip_transkript_aus_vorschlag()
        if not verknuepft:
            return super()._action_done(feedback=feedback, attachment_ids=attachment_ids)
        # Aktivitäten aus Vorschlägen einzeln erledigen: nur so ist die gepostete Nachricht eindeutig
        # zuzuordnen (Odoo gibt die Nachrichten ohne Bezug zur Aktivität zurück)
        nachrichten = self.env['mail.message']
        naechste = self.env['mail.activity']
        for aktivitaet in verknuepft:
            nachricht, neu = super(MailActivityTranskript, aktivitaet)._action_done(
                feedback=feedback, attachment_ids=attachment_ids)
            if nachricht:
                # sudo: Serverfeld (nur Administratoren) an der eben vom Aufrufer erledigten Aktivität
                aktivitaet.sudo().write({'wb_voip_transkript_erledigt_message_id': nachricht[:1].id})
            nachrichten |= nachricht
            naechste |= neu
        rest = self - verknuepft
        if rest:
            nachricht, neu = super(MailActivityTranskript, rest)._action_done(
                feedback=feedback, attachment_ids=attachment_ids)
            nachrichten |= nachricht
            naechste |= neu
        return nachrichten, naechste

    def _wb_voip_transkript_loeschen(self):
        """Delete these (sudo) suggestion activities together with their done messages."""
        # sudo: Aufrufer (Löschung am Kontakt, Fristen-Cron) wurde geprüft; Nachrichten und Aktivitäten
        # liegen an fremden Datensätzen
        aktivitaeten = self.sudo().with_context(active_test=False)
        aktivitaeten.wb_voip_transkript_erledigt_message_id.unlink()
        aktivitaeten.unlink()
