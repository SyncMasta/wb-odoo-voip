"""Data subject rights at the contact (spec 13): list and export of the transcripts (Art. 15
GDPR), erasure (Art. 17 GDPR, the consent records stay) and refusal, which stops running
recordings of the contact and asks whether existing ones are deleted too (decision 06.12.2026).

Export and erasure are for transcript managers only and work without licence (spec 11).
"""
import csv
import io
import zipfile

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.tools import html2plaintext

from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

from .aufbewahrung import LAUFEND
from .res_partner import GRUPPE_MANAGER

EXPORT_ROUTE = '/wb_voip_transkript/export/%d'
# Spalten der Übersicht im Export (englisch wie alle Bezeichner, Werte in der Sprache des Managers)
SPALTEN_TRANSKRIPTE = ('id', 'date', 'type', 'state', 'user', 'call_log', 'summary', 'transcript_file',
                       'content_deleted_on')
SPALTEN_NACHWEISE = ('id', 'time', 'type', 'user', 'announcement_version', 'automatic_announcement',
                     'revoked_on', 'delete_from')
# Zellen, die eine Tabellenkalkulation als Formel ausführen würde (CSV-Injection, OWASP)
FORMEL_ZEICHEN = ('=', '+', '-', '@', '\t', '\r')


def _zelle(wert):
    """Return ``wert`` as a CSV cell that spreadsheets never run as a formula."""
    text = '' if wert is None or wert is False else str(wert)
    return "'" + text if text.startswith(FORMEL_ZEICHEN) else text


def _csv(spalten, zeilen):
    """Return the CSV (UTF-8 with BOM, for spreadsheets) of ``zeilen`` (dicts) under ``spalten``."""
    puffer = io.StringIO()
    schreiber = csv.DictWriter(puffer, fieldnames=spalten)
    schreiber.writeheader()
    for zeile in zeilen:
        schreiber.writerow({spalte: _zelle(zeile.get(spalte)) for spalte in spalten})
    return puffer.getvalue().encode('utf-8-sig')


class ResPartnerTranskriptRechte(models.Model):
    _inherit = 'res.partner'

    # Frage im Formular nach „abgelehnt“: bestehen noch Aufnahmen mit Inhalt? (nur ja/nein, nie welche)
    wb_voip_transkript_inhalte_vorhanden = fields.Boolean(
        string='Call recordings exist', compute='_compute_wb_voip_transkript_inhalte_vorhanden',
        groups=GRUPPE_MANAGER)

    def _compute_wb_voip_transkript_inhalte_vorhanden(self):
        for partner in self:
            partner.wb_voip_transkript_inhalte_vorhanden = (
                isinstance(partner.id, int) and partner._wb_voip_transkript_inhalte_vorhanden())

    def _wb_voip_transkript_inhalte_vorhanden(self):
        """Return True if a transcription job of this contact still holds content (audio,
        transcript, summary, notes, tasks). Only the answer leaves the server."""
        self.ensure_one()
        # sudo: nur ob Inhalte bestehen; Aufträge anderer Benutzer und Firmen zählen mit, angezeigt
        # wird nur ja/nein (Formular nur für Manager, Dialog nach der eigenen Ablehnung)
        auftraege = self.env['wb.voip.transkript.auftrag'].sudo().search(
            [('inhalt_geloescht_am', '=', False)] + self._wb_voip_transkript_domain())
        return any(auftrag._hat_inhalt() for auftrag in auftraege)

    @api.onchange('wb_voip_aufnahme_einwilligung')
    def _onchange_wb_voip_transkript_ablehnung(self):
        # Frage schon beim Umstellen: Löschen geht nach dem Speichern über den Hinweis im Reiter
        partner = self._origin
        if (self.wb_voip_aufnahme_einwilligung == 'abgelehnt' and partner
                and partner.wb_voip_aufnahme_einwilligung != 'abgelehnt'
                and self.env.user.has_group(GRUPPE_MANAGER)
                and partner._wb_voip_transkript_inhalte_vorhanden()):
            return {'warning': {
                'title': self.env._("Delete existing recordings too?"),
                'message': self.env._(
                    "Recordings and summaries of this contact already exist. After saving you can delete "
                    "them in the tab \"Call recording\" (the consent records are kept as proof)."),
            }}
        return None

    def _wb_voip_transkript_loeschen_titel(self):
        """Return the summary of the to-do that asks transcript managers to delete (also its key
        against duplicates; in the language of the caller)."""
        return self.env._("Delete call recordings of a refusing contact")

    def _wb_voip_transkript_loeschen_erbitten(self, firma):
        """Give each transcript manager of ``firma`` one open to-do at this contact: delete the
        existing recordings after a refusal (no content, no phone number)."""
        self.ensure_one()
        titel = self._wb_voip_transkript_loeschen_titel()
        # sudo: Aktivitäten für andere Benutzer am Kontakt legt der Server an; Aufrufer ist der
        # geprüfte eigene Anruf mit Ablehnung (aufnahme.py)
        partner = self.sudo()
        manager = self.env['res.users'].sudo().search([
            ('all_group_ids', 'in', self.env.ref(GRUPPE_MANAGER).ids), ('share', '=', False),
            ('company_ids', 'in', firma.ids)])
        offen = partner.activity_ids.filtered(lambda aktivitaet: aktivitaet.summary == titel).user_id
        for benutzer in manager - offen:
            partner.activity_schedule('mail.mail_activity_data_todo', summary=titel, user_id=benutzer.id,
                                      note=Markup('<p>%s</p>') % self.env._(
                                          "The contact refused call recording. %s asks to delete the existing "
                                          "recordings and summaries: tab \"Call recording\", button \"Delete "
                                          "call recordings\".", self.env.user.name))

    # --- Hilfen ---

    def _wb_voip_transkript_manager_pruefen(self):
        """Raise ``AccessError`` unless the caller is a transcript manager who may read these
        contacts."""
        if not self.env.user.has_group(GRUPPE_MANAGER):
            raise AccessError(self.env._("For transcript managers only."))
        self.check_access('read')

    def _wb_voip_transkript_domain(self):
        """Return the domain of the jobs of these contacts: the job's contact or the contact of its
        call log or call (the user may have changed it there). Search it with sudo only."""
        return ['|', '|', ('partner_id', 'in', self.ids), ('protokoll_id.partner_id', 'in', self.ids),
                ('anruf_id.partner_id', 'in', self.ids)]

    def _wb_voip_transkript_auftraege(self):
        """Return the transcription jobs of these contacts (``_wb_voip_transkript_domain``) the
        caller may see: found with sudo, then filtered by the record rules of the caller
        (managers: all jobs of their companies)."""
        # sudo: nur die Kennungen; Protokolle und Anrufe sind für Manager nicht alle lesbar. Was der
        # Aufrufer sehen darf, entscheiden direkt danach seine Datensatzregeln am Auftrag.
        kandidaten = self.env['wb.voip.transkript.auftrag'].sudo().search(self._wb_voip_transkript_domain())
        return self.env['wb.voip.transkript.auftrag'].search([('id', 'in', kandidaten.ids)], order='id')

    # --- Einwilligung „abgelehnt“ stoppt laufende Aufnahmen ---

    def write(self, vals):
        ergebnis = super().write(vals)
        # das Recht dazu hat write() in res_partner.py geprüft (nur Manager oder Servermethoden)
        if vals.get('wb_voip_aufnahme_einwilligung') == 'abgelehnt':
            self._wb_voip_transkript_laufende_stoppen()
        return ergebnis

    def _wb_voip_transkript_laufende_stoppen(self):
        """Revoke every running call recording of these contacts: the server deletes the audio and
        refuses further chunks, the owner's phone tab gets the new state on the bus (ids only)."""
        # sudo: Aufnahmen anderer Benutzer; nur nach einer geprüften Ablehnung am Kontakt (write)
        laufend = self.env['wb.voip.transkript.auftrag'].sudo().search(
            [('art', '=', 'gespraech'), ('zustand', 'in', LAUFEND)] + self._wb_voip_transkript_domain())
        for auftrag in laufend:
            auftrag._widerrufen()
            auftrag.message_post(body=self.env._(
                "Recording stopped and discarded: the contact refused call recording."),
                subtype_xmlid='mail.mt_note')

    # --- öffentliche Methoden ---

    @nur_voip_benutzer
    def action_wb_voip_transkript_auftraege(self):
        """Open the transcription jobs of this contact (transcript managers only)."""
        self.ensure_one()
        self._wb_voip_transkript_manager_pruefen()
        # Domain vor dem Rückgabe-Dict bauen: Odoos Übersetzungs-Extraktor hielt sonst `('id', ...)`
        # hinter `self.env._(...)` für einen übersetzbaren Text („id“ in der .pot).
        domain = [('id', 'in', self._wb_voip_transkript_auftraege().ids)]
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Call transcripts"),
            'res_model': 'wb.voip.transkript.auftrag',
            'view_mode': 'list,form',
            'domain': domain,
            'context': {'create': False},
        }

    @nur_voip_benutzer
    def action_wb_voip_transkript_export(self):
        """Download the transcripts, summaries and consent records of this contact as a ZIP
        (transcript managers only, Art. 15 GDPR). Built in memory on download, never stored."""
        self.ensure_one()
        self._wb_voip_transkript_manager_pruefen()
        return {'type': 'ir.actions.act_url', 'url': EXPORT_ROUTE % self.id, 'target': 'self'}

    def _wb_voip_transkript_export_daten(self):
        """Return ``(file name, ZIP bytes)`` with ``transkripte.csv``, ``einwilligungen.csv`` and
        the transcript files of this contact. Transcript managers only; nothing is logged."""
        self.ensure_one()
        self._wb_voip_transkript_manager_pruefen()
        auftraege = self._wb_voip_transkript_auftraege()
        arten = dict(auftraege._fields['art']._description_selection(self.env))
        zustaende = dict(auftraege._fields['zustand']._description_selection(self.env))
        zeilen, dateien = [], []
        # sudo: Anhänge und Protokolle der eben (Rolle, Regeln) geprüften Aufträge lesen
        for auftrag in auftraege.sudo():
            datei = False
            anhang = auftrag.transkript_attachment_id
            if anhang and anhang.raw:
                # Name selbst gebildet (Datum und Kennung), nie der änderbare Anhangname
                datei = 'transkripte/%s' % auftrag._anhang_name()
                dateien.append((datei, anhang.raw))
            zeilen.append({
                'id': auftrag.id,
                'date': fields.Datetime.to_string(auftrag.create_date),
                'type': arten.get(auftrag.art, ''),
                'state': zustaende.get(auftrag.zustand, ''),
                'user': auftrag.user_id.name,
                'call_log': auftrag.protokoll_id.display_name or '',
                'summary': html2plaintext(str(auftrag.zusammenfassung or '')).strip(),
                'transcript_file': datei,
                'content_deleted_on': fields.Datetime.to_string(auftrag.inhalt_geloescht_am),
            })
        Einwilligung = self.env['wb.voip.transkript.einwilligung']
        # Nachweise mit den Rechten des Managers (Firmen-Regel); ohne Rufnummern-Hash
        nachweise = Einwilligung.search([('partner_id', '=', self.id)])
        nachweise |= auftraege.einwilligung_id.filtered(lambda nachweis: nachweis.has_access('read'))
        nachweis_arten = dict(Einwilligung._fields['art']._description_selection(self.env))
        nachweis_zeilen = [{
            'id': nachweis.id,
            'time': fields.Datetime.to_string(nachweis.zeit),
            'type': nachweis_arten.get(nachweis.art, ''),
            'user': nachweis.user_id.name,
            'announcement_version': nachweis.ansage_fassung,
            'automatic_announcement': nachweis.ansage_automatisch,
            'revoked_on': fields.Datetime.to_string(nachweis.widerrufen_am),
            'delete_from': fields.Date.to_string(nachweis.loeschen_ab),
        } for nachweis in nachweise.sorted('id')]
        puffer = io.BytesIO()
        with zipfile.ZipFile(puffer, 'w', zipfile.ZIP_DEFLATED) as archiv:
            archiv.writestr('transkripte.csv', _csv(SPALTEN_TRANSKRIPTE, zeilen))
            archiv.writestr('einwilligungen.csv', _csv(SPALTEN_NACHWEISE, nachweis_zeilen))
            for name, daten in dateien:
                archiv.writestr(name, daten)
        name = 'transkripte-kontakt-%d-%s.zip' % (self.id, fields.Date.context_today(self).isoformat())
        return name, puffer.getvalue()

    def _wb_voip_transkript_inhalte_loeschen(self):
        """Delete the content of every job of these contacts the caller may see (transcript
        managers only, checked here); return the number of jobs deleted."""
        self._wb_voip_transkript_manager_pruefen()
        anzahl = 0
        for auftrag in self._wb_voip_transkript_auftraege():
            if auftrag._inhalt_loeschen(alle_aktivitaeten=True):
                anzahl += 1
                # sudo: Systemnotiz am geprüften Auftrag
                auftrag.sudo().message_post(body=self.env._(
                    "Deleted at the contact's request by %s.", self.env.user.name),
                    subtype_xmlid='mail.mt_note')
        # erbetene Löschung erledigt: offene Aufgaben dazu schließen
        titel = self._wb_voip_transkript_loeschen_titel()
        # sudo: Aufgaben der Manager an den eben geprüften Kontakten
        self.sudo().activity_ids.filtered(lambda aktivitaet: aktivitaet.summary == titel).action_feedback(
            feedback=self.env._("Recordings deleted by %s.", self.env.user.name))
        return anzahl

    @nur_voip_benutzer
    def action_wb_voip_transkript_loeschen(self):
        """Delete the call recordings of these contacts: transcripts, summary sections, result notes,
        attachments and audio, also at the provider (Art. 17 GDPR). The consent records stay as
        proof (Art. 17(3)(e) GDPR). Transcript managers only; no licence needed. Running
        recordings are revoked. Repeating it changes nothing.

        :return: client action showing how many jobs were deleted
        """
        anzahl = self._wb_voip_transkript_inhalte_loeschen()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'message': self.env._("Call recordings deleted: %s. The consent records are kept as proof.",
                                      anzahl),
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }
