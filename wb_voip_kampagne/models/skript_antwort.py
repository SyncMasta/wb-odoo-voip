from odoo import api, models
from odoo.fields import Domain

GRUPPE_AGENT = 'wb_voip_kampagne.group_agent'


class WbVoipSkriptAntwort(models.Model):
    """Agents of call lists read special-category answers of the leads they work on (spec 8.4)."""

    _inherit = 'wb.voip.skript.antwort'

    @api.model
    def _wb_voip_leser_domain(self):
        """Add: the lead has an entry of an active call list locked by the user or held as his callback.

        Same condition as the lead rule for agents (no time limit: the cron ends expired locks,
        overdue callbacks go back to the pool and with them the access).
        """
        domain = super()._wb_voip_leser_domain()
        # Nur Agenten halten Sperren oder Wiedervorlagen; das Feld am Vorgang ist auf sie beschränkt
        if not self.env.user.has_group(GRUPPE_AGENT):
            return domain
        uid = self.env.uid
        # 'any!': nur Vergleich mit dem eigenen Benutzer, ohne Datensatzregeln auf Vorgang und Eintrag;
        # dass der Vorgang lesbar ist, verlangt der Kern zusätzlich (_wb_voip_zugriff_domain)
        # Nur aktive Listen (K32), wie die Regel für Agenten auf crm.lead
        eigener_eintrag = Domain('liste_id.active', '=', True) & (
            Domain('sperre_user_id', '=', uid) | Domain('zustaendig_id', '=', uid))
        return domain | Domain('lead_id', 'any!', Domain('wb_voip_kampagne_eintrag_ids', 'any!', eigener_eintrag))
