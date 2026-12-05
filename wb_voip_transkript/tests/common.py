from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from odoo import fields

from odoo.addons.wb_voip.tests.common import WbVoipCase


class TranskriptCase(WbVoipCase):
    """Base class for transcription tests: a cleared user, a manager and a call helper."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env['res.users'].with_context(no_reset_password=True, lang='en_US')
        basis = cls.env.ref('base.group_user')
        benutzer = cls.env.ref('wb_voip_transkript.group_wb_voip_transkript_user')
        manager = cls.env.ref('wb_voip_transkript.group_wb_voip_transkript_manager')
        # Transkript-Benutzer mit Einweisung und Freigabe (setzt sonst nur der Administrator)
        cls.user_t = Users.create({
            'name': 'Transkript Benutzer', 'login': 'wb_voip_transkript_t', 'lang': 'en_US',
            'email': 'wb_voip_transkript_t@example.com',
            'group_ids': [(6, 0, [basis.id, benutzer.id])],
            'wb_voip_transkript_einweisung_am': fields.Date.today() - timedelta(days=1),
            'wb_voip_transkript_freigabe': True,
        })
        cls.user_tm = Users.create({
            'name': 'Transkript Manager', 'login': 'wb_voip_transkript_tm', 'lang': 'en_US',
            'email': 'wb_voip_transkript_tm@example.com',
            'group_ids': [(6, 0, [basis.id, manager.id])],
        })

    def _lizenz_vtrs(self, gueltig=True):
        """Patch the licence check: ``VOIP`` always valid, ``VTRS`` valid as given."""
        def info(code, **_kw):
            ok = gueltig or code != 'VTRS'
            return SimpleNamespace(is_valid=ok, max_users=0,
                                   user_message='' if ok else 'Lizenz fehlt oder abgelaufen')
        patcher = patch.object(type(self.env['wb.license.client']), 'check_license', side_effect=info)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _bereit(self, firma=None):
        """Make ``firma`` ready for recording; return its default provider (with API key)."""
        firma = firma or self.env.company
        firma.write({
            'wb_voip_transkript_avv_bestaetigt': True,
            'wb_voip_transkript_dsfa_bestaetigt': True,
            'wb_voip_transkript_betriebsrat': 'keiner',
            'wb_voip_transkript_datenschutz_url': 'https://firma.example/datenschutz',
            'wb_voip_transkript_ansage_text': '<p>{company} möchte aufnehmen: {privacy_url}</p>',
        })
        anbieter = self.env['wb.voip.transkript.anbieter'].create({
            'name': 'Test Anbieter', 'art': 'transkription', 'company_id': firma.id,
            'standard': True})
        anbieter.api_key = 'test-schluessel'
        firma.wb_voip_transkript_anbieter_id = anbieter
        return anbieter

    def _anruf(self, user, zustand='laeuft', partner=None):
        """Create a call of ``user`` in state ``zustand`` (server fields, hence sudo)."""
        return self.env['wb.voip.anruf'].sudo().create({
            'user_id': user.id, 'richtung': 'ausgehend', 'zustand': zustand,
            'nummer': '+49 170 1234567', 'partner_id': partner.id if partner else False,
            'company_id': user.company_id.id,
        })
