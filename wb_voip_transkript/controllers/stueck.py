import logging

from odoo import http
from odoo.http import request

from ..models import MAX_STUECK_BYTES

_logger = logging.getLogger(__name__)

# Längstes angenommenes Upload-Token (token_urlsafe(32) hat 43 Zeichen)
TOKEN_MAX = 128


class TranskriptStueck(http.Controller):
    """Audio chunks of a running recording and the announcement audio of the consent dialog."""

    @staticmethod
    def _antwort(status):
        return request.make_json_response({'ok': status == 200}, status=status)

    @http.route('/wb_voip_transkript/stueck', type='http', auth='user', methods=['POST'], csrf=True,
                max_content_length=MAX_STUECK_BYTES + 4096)
    def stueck(self, auftrag_id=None, token=None, folge=None, spur=None, daten=None, **_rest):
        """Receive one chunk (form fields ``auftrag_id``, ``token``, ``folge``, ``spur``, file
        ``daten``). Answers ``{'ok': bool}``: 403 wrong token or foreign job, 409 job not
        recording, 413 too large, 400 invalid fields. Content and token are never logged."""
        try:
            auftrag_id, folge = int(auftrag_id), int(folge)
        except (TypeError, ValueError):
            return self._antwort(400)
        if (not isinstance(token, str) or not 0 < len(token) <= TOKEN_MAX
                or not isinstance(spur, str) or not hasattr(daten, 'read')):
            return self._antwort(400)
        inhalt = daten.read(MAX_STUECK_BYTES + 1)
        if len(inhalt) > MAX_STUECK_BYTES:
            return self._antwort(413)
        if not inhalt:
            return self._antwort(400)
        status = request.env['wb.voip.transkript.auftrag']._stueck_annehmen(
            auftrag_id, token, folge, spur, inhalt)
        return self._antwort(status)

    @http.route('/wb_voip_transkript/widerruf', type='http', auth='public', methods=['POST'], csrf=False,
                max_content_length=4096)
    def widerruf(self, auftrag_id=None, token=None, **_rest):
        """Revoke a recording with its token when the session is gone (form fields ``auftrag_id``,
        ``token``). No session and no CSRF token: the secret token of the job alone authorises it
        (it is never in a cookie, so a foreign page cannot send it). Answers ``{'ok': bool}`` with
        200, 400, 403 or 409 (see ``_widerruf_per_token``). The token is never logged."""
        try:
            auftrag_id = int(auftrag_id)
        except (TypeError, ValueError):
            return self._antwort(400)
        status = request.env['wb.voip.transkript.auftrag']._widerruf_per_token(auftrag_id, token)
        return self._antwort(status)

    @http.route('/wb_voip_transkript/ansage/<int:anruf_id>', type='http', auth='user', methods=['GET'])
    def ansage(self, anruf_id):
        """Play the announcement audio of the company of the caller's own call ``anruf_id``."""
        firma = request.env['wb.voip.anruf']._wb_voip_transkript_ansage_firma(anruf_id)
        # ohne hinterlegtes Audio gar nicht erst streamen
        if not firma or not firma.with_context(bin_size=True).wb_voip_transkript_ansage_audio:
            raise request.not_found()
        stream = request.env['ir.binary']._get_stream_from(firma, 'wb_voip_transkript_ansage_audio')
        # nur Audio ausliefern: eine hochgeladene HTML-Datei liefe sonst im Odoo-Ursprung
        if not (stream.mimetype or '').startswith('audio/'):
            raise request.not_found()
        return stream.get_response(as_attachment=False)
