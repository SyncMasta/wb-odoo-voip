import hashlib
import logging

from dateutil.relativedelta import relativedelta

from markupsafe import escape

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import SQL

from odoo.addons.wb_voip.tools.lizenz import lizenz_erforderlich
from odoo.addons.wb_voip.tools.nummer import e164
from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

from . import NACHWEIS_JAHRE, PRODUKT_CODE, STUECK_S
from .auftrag import ENDE_GRUENDE, ist_ganzzahl
from .einwilligung import nummer_hash

_logger = logging.getLogger(__name__)

GRUPPE_BENUTZER = 'wb_voip_transkript.group_wb_voip_transkript_user'
GRUPPE_MANAGER = 'wb_voip_transkript.group_wb_voip_transkript_manager'
# Antworten im Einwilligungsdialog
ARTEN = ('zugestimmt', 'schriftlich', 'abgelehnt')
NACHWEIS_ART = {'zugestimmt': 'muendlich_je_anruf', 'schriftlich': 'schriftlich_dauerhaft'}
# Länge des Text-Hashes in der Ansage-Fassung des Nachweises (Hex-Zeichen)
FASSUNG_HASH_LAENGE = 16


class WbVoipAnruf(models.Model):
    _inherit = 'wb.voip.anruf'

    # --- Hilfen ---

    def _wb_voip_transkript_firma(self):
        """Return the company of this call (the user's company for calls without one)."""
        self.ensure_one()
        return self.company_id or self.user_id.company_id

    def _wb_voip_transkript_anbieter(self, firma):
        """Return the default transcription provider of ``firma`` if it is usable, else an empty set.

        Usable: active, of type transcription, of this very company (a manager could set a foreign
        one by RPC) and with an API key (unless its adapter needs none, e.g. an own Whisper server).
        """
        # sudo: Standard-Anbieter der Firma (Feldgruppe Manager); geprüft wird nur, ob er nutzbar ist
        anbieter = firma.sudo().wb_voip_transkript_anbieter_id
        if not (anbieter and anbieter.aktiv and anbieter.art == 'transkription' and anbieter.company_id == firma):
            return anbieter.browse()
        if anbieter.api_key_gesetzt:
            return anbieter
        adapter = anbieter._adapter()
        return anbieter if adapter is not None and not adapter._schluessel_pflicht(anbieter) else anbieter.browse()

    def _wb_voip_transkript_hindernis(self, art=None):
        """Return the first reason why this call cannot be recorded, or ``False``.

        Order as in the start: call connected, user cleared, company declarations, contact not
        refused, written consent only if stored at the contact, usable provider.
        """
        self.ensure_one()
        if self.zustand != 'laeuft':
            return self.env._("Recording is only possible during a connected call.")
        if not self.env.user.wb_voip_transkript_freigabe:
            return self.env._("You are not cleared for call recording. Please ask a transcript manager.")
        firma = self._wb_voip_transkript_firma()
        grund = firma._wb_voip_transkript_bereit()
        if grund:
            return grund
        einwilligung = self.partner_id.wb_voip_aufnahme_einwilligung or 'nachfragen'
        if einwilligung == 'abgelehnt':
            return self.env._("The contact has refused call recording.")
        if art == 'schriftlich' and einwilligung != 'schriftlich':
            return self.env._("No written consent is stored at the contact.")
        if not self._wb_voip_transkript_anbieter(firma):
            return self.env._("No transcription provider configured.")
        return False

    def _wb_voip_transkript_ansage(self, firma):
        """Return the announcement of ``firma`` as shown (context language): placeholders filled
        in, plus the sentence on special categories of data if the company switched it on."""
        # sudo: Ansage, Datenschutz-URL und Schalter (Feldgruppe Manager) zeigt der Dialog an
        firma = firma.sudo()
        text = str(firma.wb_voip_transkript_ansage_text or '')
        url = firma.wb_voip_transkript_datenschutz_url or ''
        text = (text.replace('{company}', str(escape(firma.name or '')))
                .replace('{privacy_url}', str(escape(url))))
        if firma.wb_voip_transkript_besondere_kategorien:
            # Spec 6.9 (Art. 9 DSGVO): ausdrückliche Einwilligung, fester Satz, Teil des Hashs
            text += '<p>%s</p>' % escape(self.env._(
                "The call may contain special categories of personal data (e.g. health data). "
                "Do you explicitly consent to these data being processed as well?"))
        return text

    def _wb_voip_transkript_fassung(self, firma):
        """Return the announcement version for the consent record: ``<version>:<hash>`` over the
        announcement exactly as shown (``_wb_voip_transkript_ansage``)."""
        # sudo: Fassung der Ansage (Feldgruppe Manager)
        text = self._wb_voip_transkript_ansage(firma)
        return '%d:%s' % (firma.sudo().wb_voip_transkript_ansage_fassung,
                          hashlib.sha256(text.encode()).hexdigest()[:FASSUNG_HASH_LAENGE])

    def _wb_voip_transkript_laufend(self):
        """Return the caller's job of this call that is still recording (sudo), or an empty set."""
        self.ensure_one()
        # sudo: Aufträge setzt nur der Server; gesucht wird nur der eigene
        return self.env['wb.voip.transkript.auftrag'].sudo().search([
            ('anruf_id', '=', self.id), ('user_id', '=', self.env.uid),
            ('art', '=', 'gespraech'), ('zustand', 'in', ('einwilligung', 'aufnahme'))], limit=1)

    def _wb_voip_transkript_lizenz_gueltig(self):
        """Return True if the VTRS licence is valid (for the status; the start checks it again)."""
        try:
            return bool(self.env['wb.license.client'].check_license(PRODUKT_CODE).is_valid)
        except Exception:  # noqa: BLE001 - Status zeigt dann nur „nicht möglich“ (fail-closed)
            _logger.warning("[wb_voip_transkript] Lizenzprüfung für den Status fehlgeschlagen")
            return False

    # --- öffentliche Methoden ---

    @nur_voip_benutzer
    def wb_voip_transkript_status(self):
        """Return whether this call can be recorded and what the consent dialog needs.

        No licence block: a missing licence is returned as the reason. Users without the transcript
        user group get ``moeglich: False`` and no announcement.

        :return: ``{'moeglich', 'grund', 'kontakt', 'schriftlich_am', 'ansage_text',
            'ansage_audio_url', 'datenschutz_url', 'auftrag'}``
        """
        anruf = self._wb_voip_eigener()
        ergebnis = {
            'moeglich': False, 'grund': False, 'kontakt': 'nachfragen', 'schriftlich_am': False,
            'ansage_text': '', 'ansage_audio_url': False, 'datenschutz_url': '', 'auftrag': False,
        }
        if not self.env.user.has_group(GRUPPE_BENUTZER):
            ergebnis['grund'] = self.env._("Call recording is not enabled for you.")
            return ergebnis
        partner = anruf.partner_id
        firma = anruf._wb_voip_transkript_firma()
        # sudo: Audio der Ansage ist Feldgruppe Manager; geprüft wird nur, ob es eines gibt
        hat_audio = bool(firma.sudo().with_context(bin_size=True).wb_voip_transkript_ansage_audio)
        laufend = anruf._wb_voip_transkript_laufend()
        grund = anruf._wb_voip_transkript_hindernis()
        if not grund and not anruf._wb_voip_transkript_lizenz_gueltig():
            grund = self.env._("There is no valid licence for call transcription.")
        ergebnis.update({
            'moeglich': not grund,
            'grund': grund,
            'kontakt': partner.wb_voip_aufnahme_einwilligung or 'nachfragen',
            'schriftlich_am': (partner.wb_voip_aufnahme_einwilligung == 'schriftlich'
                               and fields.Date.to_string(partner.wb_voip_aufnahme_einwilligung_datum)),
            'ansage_text': anruf._wb_voip_transkript_ansage(firma),
            'ansage_audio_url': hat_audio and '/wb_voip_transkript/ansage/%d' % anruf.id,
            # sudo: Feldgruppe Manager; die URL steht ohnehin in der Ansage
            'datenschutz_url': firma.sudo().wb_voip_transkript_datenschutz_url or '',
            'auftrag': {'id': laufend.id, 'zustand': laufend.zustand} if laufend else False,
        })
        return ergebnis

    @nur_voip_benutzer
    @lizenz_erforderlich('VOIP')
    @lizenz_erforderlich(PRODUKT_CODE)
    def wb_voip_transkript_starten(self, art, dauerhaft_ablehnen=False, ansage_automatisch=False):
        """Record the answer of the consent dialog and start the recording.

        ``art``: ``'zugestimmt'`` (verbal consent for this call), ``'schriftlich'`` (written consent
        stored at the contact) or ``'abgelehnt'``. With ``abgelehnt`` and ``dauerhaft_ablehnen``
        the contact is marked as refused. ``ansage_automatisch``: the announcement was played into
        the call (stored on the consent record), else it was read out. A second start for the same call returns the running job
        with a new token (the old one stops working).

        :return: ``{'auftrag_id', 'token', 'format', 'stueck_s', 'max_dauer_s'}`` or
            ``{'abgelehnt': True, 'loeschen_fragen': bool, 'manager': bool}``; ``loeschen_fragen``:
            the contact is now refused and recordings with content of this contact exist (the
            dialog then asks whether to delete them, ``wb_voip_transkript_ablehnung_loeschen``)
        """
        if (art not in ARTEN or not isinstance(dauerhaft_ablehnen, bool)
                or not isinstance(ansage_automatisch, bool)):
            raise UserError(self.env._("Invalid answer of the consent dialog."))
        if not self.env.user.has_group(GRUPPE_BENUTZER):
            raise AccessError(self.env._("Call recording is not enabled for you."))
        anruf = self._wb_voip_eigener()
        if art == 'abgelehnt':
            anruf._wb_voip_transkript_ablehnen(dauerhaft_ablehnen)
            partner = anruf.partner_id
            fragen = bool(dauerhaft_ablehnen and partner
                          and partner.wb_voip_aufnahme_einwilligung == 'abgelehnt'
                          and partner._wb_voip_transkript_inhalte_vorhanden())
            return {'abgelehnt': True, 'loeschen_fragen': fragen,
                    'manager': self.env.user.has_group(GRUPPE_MANAGER)}
        # Zwei Tabs starten gleichzeitig: nur einer legt den Auftrag an. Ein SELECT … FOR UPDATE
        # reicht unter REPEATABLE READ nicht (der Wartende sucht danach mit altem Snapshot und
        # findet den neuen Auftrag nicht); ein echtes UPDATE der Zeile lässt den zweiten Start mit
        # einem Serialisierungsfehler scheitern, Odoo wiederholt ihn und er sieht den Auftrag.
        self.env.cr.execute(SQL("UPDATE wb_voip_anruf SET write_date = write_date WHERE id = %s", anruf.id))
        anruf.invalidate_recordset(['zustand'])
        grund = anruf._wb_voip_transkript_hindernis(art)
        if grund:
            raise UserError(grund)
        firma = anruf._wb_voip_transkript_firma()
        anbieter = anruf._wb_voip_transkript_anbieter(firma)
        auftrag = anruf._wb_voip_transkript_laufend()
        if not auftrag:
            auftrag = anruf._wb_voip_transkript_auftrag_anlegen(art, firma, anbieter, ansage_automatisch)
        # andere Tabs des Benutzers zeigen den roten Punkt
        auftrag._status_melden()
        Auftrag = self.env['wb.voip.transkript.auftrag']
        return {
            'auftrag_id': auftrag.id,
            'token': auftrag._neues_upload_token(),
            'format': auftrag.format,
            'stueck_s': STUECK_S,
            'max_dauer_s': Auftrag._max_dauer_min_fuer(auftrag.anbieter_id) * 60,
        }

    def _wb_voip_transkript_ablehnen(self, dauerhaft):
        """Store a permanent refusal at the contact of this (checked, sudo) call."""
        self.ensure_one()
        partner = self.partner_id
        if not (dauerhaft and partner):
            return
        werte = {'wb_voip_aufnahme_einwilligung': 'abgelehnt',
                 'wb_voip_aufnahme_einwilligung_datum': fields.Date.context_today(self)}
        if partner.wb_voip_aufnahme_einwilligung == 'schriftlich':
            werte['wb_voip_aufnahme_widerruf_am'] = fields.Datetime.now()
        # sudo: den Status am Kontakt ändern sonst nur Manager; eine Ablehnung schränkt nur ein und
        # stammt aus dem eigenen Anruf (_wb_voip_eigener)
        partner.sudo().write(werte)

    def _wb_voip_transkript_auftrag_anlegen(self, art, firma, anbieter, ansage_automatisch=False):
        """Create the consent record and the recording job for this (checked, sudo) call."""
        self.ensure_one()
        land = firma.country_id.code or 'DE'
        nummer = self.nummer_e164 or e164(self.nummer, land)
        zeit = fields.Datetime.now()
        # sudo: Nachweis und Auftrag legt nur der Server an; alle Bedingungen sind geprüft
        nachweis = self.env['wb.voip.transkript.einwilligung'].sudo().create({
            'anruf_id': self.id,
            'partner_id': self.partner_id.id,
            'nummer_hash': nummer_hash(self.env, nummer),
            'user_id': self.env.uid,
            'company_id': firma.id,
            'zeit': zeit,
            'loeschen_ab': fields.Date.to_date(zeit) + relativedelta(years=NACHWEIS_JAHRE),
            'art': NACHWEIS_ART[art],
            'ansage_fassung': self._wb_voip_transkript_fassung(firma),
            'ansage_automatisch': ansage_automatisch,
        })
        Auftrag = self.env['wb.voip.transkript.auftrag'].sudo()
        format_ = Auftrag._format_fuer(anbieter)
        return Auftrag.create({
            'anruf_id': self.id,
            'protokoll_id': self.protokoll_id.id,
            'user_id': self.env.uid,
            'partner_id': self.partner_id.id,
            'company_id': firma.id,
            'res_model': self.res_model,
            'res_id': self.res_id,
            'art': 'gespraech',
            'anbieter_id': anbieter.id,
            # sudo: Standard-Zusammenfasser der Firma (Feldgruppe Manager)
            'zusammenfasser_id': firma.sudo().wb_voip_transkript_zusammenfasser_id.id,
            'einwilligung_id': nachweis.id,
            'zustand': 'aufnahme',
            'format': format_,
            'kanaele': 2 if format_ == 'kanaele' else 1,
        })

    @nur_voip_benutzer
    def wb_voip_transkript_ablehnung_loeschen(self):
        """After a permanent refusal in the consent dialog of this own call: delete the existing
        recordings of the contact too (decision 06.12.2026).

        Transcript managers delete right away (Art. 17 GDPR, as ``Delete call recordings`` at the
        contact; the consent records stay). Other users cannot delete; the transcript managers of
        the company get a to-do at the contact instead (no content). No licence check: deleting must
        always work.

        :return: ``{'geloescht': <number of jobs>}`` or ``{'gemeldet': True}``
        """
        if not self.env.user.has_group(GRUPPE_BENUTZER):
            raise AccessError(self.env._("Call recording is not enabled for you."))
        anruf = self._wb_voip_eigener()
        # sudo: Kontakt des eigenen Anrufs; geprüft wird nur, ob er abgelehnt hat
        partner = anruf.partner_id
        if not partner or partner.wb_voip_aufnahme_einwilligung != 'abgelehnt':
            raise UserError(self.env._("The contact has not refused call recording."))
        if self.env.user.has_group(GRUPPE_MANAGER):
            # mit den Rechten des Managers (Leserecht am Kontakt, Datensatzregeln der Aufträge)
            kontakt = self.env['res.partner'].browse(partner.id)
            return {'geloescht': kontakt._wb_voip_transkript_inhalte_loeschen()}
        partner._wb_voip_transkript_loeschen_erbitten(anruf._wb_voip_transkript_firma())
        return {'gemeldet': True}

    @api.model
    @nur_voip_benutzer
    def wb_voip_transkript_ende(self, auftrag_id, grund):
        """End the caller's recording ``auftrag_id``; ``grund`` is one of ``aufgelegt``, ``stopp``,
        ``konferenz``, ``uebergabe``, ``zweite_leitung``, ``max_dauer``, ``upload_fehler``.

        No licence check: it only finishes a recording already started. Repeating it changes nothing.

        :return: ``{'zustand': <state of the job>}``
        """
        if grund not in ENDE_GRUENDE:
            raise UserError(self.env._("Invalid reason for ending the recording."))
        auftrag = self.env['wb.voip.transkript.auftrag']._eigener_auftrag(auftrag_id)
        if auftrag.zustand == 'aufnahme':
            auftrag._aufnahme_beenden(grund)
        return {'zustand': auftrag.zustand}

    @api.model
    @nur_voip_benutzer
    def wb_voip_transkript_lebenszeichen(self, auftrag_id, token):
        """Keep the caller's recording ``auftrag_id`` alive while it is paused (call on hold, no
        chunks), so that it is not ended as abandoned. ``token`` is the upload token of the
        recording. No licence check: it only keeps a recording already started.

        :return: ``{'zustand': <state of the job>}``
        """
        auftrag = self.env['wb.voip.transkript.auftrag']._eigener_auftrag(auftrag_id)
        if auftrag.zustand == 'aufnahme':
            if not isinstance(token, str) or not auftrag._upload_token_gueltig(token):
                raise AccessError(self.env._("This is not your recording."))
            # sudo: Serverfeld; Besitz und Token oben geprüft
            auftrag.sudo().write({'letztes_lebenszeichen_am': fields.Datetime.now()})
        return {'zustand': auftrag.zustand}

    @api.model
    @nur_voip_benutzer
    def wb_voip_transkript_widerruf(self, auftrag_id):
        """Revoke the consent of the caller's recording ``auftrag_id``: stop it and delete its audio.

        No licence check: a revocation must always work (Art. 7(3) GDPR).

        :return: ``True``
        """
        self.env['wb.voip.transkript.auftrag']._eigener_auftrag(auftrag_id)._widerrufen()
        return True

    @api.model
    def _wb_voip_transkript_ansage_firma(self, anruf_id):
        """Return the company (sudo) whose announcement audio the caller may hear for call
        ``anruf_id``, or ``None``: own call, transcript user group."""
        if not (self.env.user.has_group(GRUPPE_BENUTZER) and ist_ganzzahl(anruf_id)):
            return None
        # sudo: Besitz wird direkt geprüft; fremde Anrufe gelten als nicht vorhanden
        anruf = self.sudo().browse(anruf_id).exists()
        if not anruf or anruf.user_id != self.env.user:
            return None
        return anruf._wb_voip_transkript_firma().sudo()
