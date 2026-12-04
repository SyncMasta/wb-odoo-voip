import random

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain
from odoo.tools import SQL

from .holen import _jetzt

VERKAUF = 'sales_team.group_sale_salesman'
VERTEILUNGEN = [('zufall', 'Random'), ('reihum', 'Round robin'), ('last', 'Workload')]
# Zufall aus dem Betriebssystem: Agenten sollen die Zuteilung nicht vorhersagen können
_ZUFALL = random.SystemRandom()


class WbVoipKampagneGruppe(models.Model):
    """Assignment group of a call list: which seller gets the leads its agents move on.

    A group without agents stands for "all agents of the list" and counts as the list's standard
    group (agents without a group of their own end up there).
    """

    _name = 'wb.voip.kampagne.gruppe'
    _description = 'Seller assignment group'
    _order = 'liste_id, id'

    liste_id = fields.Many2one(
        'wb.voip.kampagne.liste', string='Call list', required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(related='liste_id.company_id', store=True, index=True)
    name = fields.Char(string='Name', required=True)
    agent_ids = fields.Many2many(
        'res.users', 'wb_voip_kampagne_gruppe_agent_rel', 'gruppe_id', 'user_id', string='Agents',
        domain=[('share', '=', False)], help='Empty: all agents of the list without a group of their own.')
    mitglied_ids = fields.One2many('wb.voip.kampagne.gruppe_vk', 'gruppe_id', string='Sellers')
    verteilung = fields.Selection(VERTEILUNGEN, string='Distribution', required=True, default='zufall')
    rr_zeiger = fields.Integer(
        string='Last assignment', readonly=True, copy=False,
        help='ID of the seller line that got the last lead (any distribution); round robin continues '
             'with the next line.')
    ist_standard = fields.Boolean(
        string='Standard group', compute='_compute_ist_standard', store=True,
        help='Agents without a group of their own use this group.')

    # Gruppen ohne Agenten sind Standardgruppen; die Datenbank lässt je Liste nur eine zu,
    # auch bei gleichzeitigem Speichern
    _standard_je_liste = models.UniqueIndex(
        '(liste_id) WHERE ist_standard', "A call list can only have one standard group (group without agents).")

    @api.depends('agent_ids')
    def _compute_ist_standard(self):
        for gruppe in self:
            gruppe.ist_standard = not gruppe.agent_ids

    @api.constrains('agent_ids', 'liste_id')
    def _check_agent_einmal(self):
        for gruppe in self:
            if not gruppe.agent_ids:
                continue
            andere = self.search([('liste_id', '=', gruppe.liste_id.id), ('id', '!=', gruppe.id),
                                  ('agent_ids', 'in', gruppe.agent_ids.ids)], limit=1)
            if andere:
                doppelt = gruppe.agent_ids & andere.agent_ids
                raise ValidationError(self.env._(
                    "An agent can only be in one assignment group per call list: %(agenten)s (%(gruppe)s).",
                    agenten=", ".join(doppelt.mapped('name')), gruppe=andere.name))

    def _waehlen(self, kandidaten):
        """Return the member of ``kandidaten`` (members of this group taking leads) next in line.

        Serialized per group: the group row is locked (``NOWAIT``) and always written (``rr_zeiger`` =
        chosen member). A concurrent booking then fails with ``LockNotAvailable`` (lock still held) or,
        under Odoo's REPEATABLE READ, with ``SerializationFailure`` (other booking committed after its
        snapshot, e.g. its load count would be stale); Odoo retries the RPC with fresh data.
        """
        self.ensure_one()
        tabelle = SQL.identifier(self._table)
        self.flush_recordset(['rr_zeiger'])
        # NOWAIT: nie im Request auf eine andere Buchung warten (keine Verklemmung mit anderen Sperren)
        self.env.cr.execute(SQL("SELECT rr_zeiger FROM %s WHERE id = %s FOR UPDATE NOWAIT", tabelle, self.id))
        zeiger = self.env.cr.fetchone()[0] or 0
        if self.verteilung == 'zufall':
            mitglied = _ZUFALL.choice(list(kandidaten))
        elif self.verteilung == 'reihum':
            reihe = kandidaten.sorted('id')
            mitglied = reihe.filtered(lambda m: m.id > zeiger)[:1] or reihe[:1]
        else:
            mitglied = self._am_wenigsten_belastet(kandidaten)
        # Immer schreiben, auch bei gleichem Wert: erst das Schreiben der Zeile lässt eine Buchung mit
        # älterem Snapshot scheitern (sonst zählte „last“ nach dem Commit der anderen aus altem Stand)
        self.env.cr.execute(SQL("UPDATE %s SET rr_zeiger = %s WHERE id = %s", tabelle, mitglied.id, self.id))
        self.invalidate_recordset(['rr_zeiger'])
        return mitglied

    def _am_wenigsten_belastet(self, kandidaten):
        """Return the member with the fewest open leads per weight; ties: longest without a lead, then id.

        Open = active, neither won nor lost (``won_status`` pending), any type and pipeline, of the
        list's company or without company.
        """
        firma = self.liste_id.company_id
        domain = Domain.AND([
            Domain('user_id', 'in', kandidaten.user_id.ids),
            Domain('company_id', 'in', [firma.id, False]),
            # Gewonnen/verloren wie Odoo selbst (won_status); nicht über probability, die Vorhersage
            # gibt auch offenen Vorgängen oft 0 %
            Domain('won_status', '=', 'pending'),
        ])
        # sudo: Verkäufer sehen sich gegenseitig keine Vorgänge, Agenten erst recht nicht; gelesen wird
        # nur die Anzahl je Verkäufer, nichts davon geht an den Aufrufer
        zahlen = dict(self.env['crm.lead'].sudo()._read_group(domain, ['user_id'], ['__count']))
        anfang = fields.Datetime.to_datetime('1970-01-01')

        def schluessel(mitglied):
            return (zahlen.get(mitglied.user_id, 0) / mitglied.gewicht,
                    mitglied.letzte_zuteilung or anfang, mitglied.id)

        return min(kandidaten, key=schluessel)


class WbVoipKampagneGruppeVk(models.Model):
    """Seller of an assignment group."""

    _name = 'wb.voip.kampagne.gruppe_vk'
    _description = 'Seller of an assignment group'
    _rec_name = 'user_id'
    _order = 'gruppe_id, id'

    gruppe_id = fields.Many2one(
        'wb.voip.kampagne.gruppe', string='Group', required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(related='gruppe_id.company_id', store=True, index=True)
    user_id = fields.Many2one(
        'res.users', string='Seller', required=True, ondelete='cascade',
        domain=lambda self: [('share', '=', False), ('all_group_ids', 'in', self.env.ref(VERKAUF).ids)])
    nimmt_leads = fields.Boolean(string='Takes leads', default=True)
    gewicht = fields.Float(
        string='Weight', default=1.0, help='Workload distribution: open leads are divided by this weight.')
    letzte_zuteilung = fields.Datetime(string='Last lead', readonly=True, copy=False)

    _verkaeufer_je_gruppe = models.UniqueIndex(
        '(gruppe_id, user_id)', "This seller is already in the group.")

    @api.constrains('gewicht')
    def _check_gewicht(self):
        for mitglied in self:
            if mitglied.gewicht <= 0:
                raise ValidationError(self.env._("The weight must be greater than 0."))


class WbVoipKampagneListeZuordnung(models.Model):
    """Seller assignment of a call list."""

    _inherit = 'wb.voip.kampagne.liste'

    zuordnung_art = fields.Selection(
        [('agent', 'Agent himself'), ('dynamisch', 'Dynamic'), ('eins_zu_eins', '1:1'), ('n_zu_m', 'n:m')],
        string='Seller assignment', required=True, default='agent',
        help='Agent himself: the agent becomes the seller. Dynamic: one group without agents hands out '
             'at random. 1:1: one group per agent with one seller. n:m: groups of agents and sellers.')
    gruppe_ids = fields.One2many(
        'wb.voip.kampagne.gruppe', 'liste_id', string='Assignment groups', groups='wb_voip_kampagne.group_manager')

    def _verkaeufer_fuer(self, agent):
        """Return ``(seller, hint)`` for a lead ``agent`` moves on to the next stage.

        "Agent himself": the agent, no hint. Otherwise the agent's group, else the standard group;
        among its members taking leads (active users with CRM rights in the list's company) the
        distribution of the group decides. Without group or available seller: the agent and a hint
        (fixed text) for the managers of the list. Writes pointer and time of the assignment.
        """
        self.ensure_one()
        if self.zuordnung_art == 'agent':
            return agent, False
        # sudo: Agenten lesen keine Gruppen; aufgerufen nur aus der Buchung des Agenten (eigene Sperre
        # geprüft), zurück geht nur der gewählte Verkäufer
        liste = self.sudo()
        gruppen = liste.gruppe_ids
        gruppe = gruppen.filtered(lambda g: agent in g.agent_ids)[:1] or gruppen.filtered('ist_standard')[:1]
        if not gruppe:
            return agent, self.env._(
                "Call list %(liste)s has no assignment group for %(agent)s: the lead was assigned to the "
                "agent. Please check the seller assignment.", liste=self.name, agent=agent.name)
        kandidaten = gruppe.mitglied_ids.filtered(
            lambda m: m.nimmt_leads and m.user_id.active and self.company_id in m.user_id.company_ids
            and m.user_id.has_group(VERKAUF))
        if not kandidaten:
            return agent, self.env._(
                "No seller of group %(gruppe)s in call list %(liste)s takes leads: the lead was assigned to "
                "%(agent)s. Please check the seller assignment.", gruppe=gruppe.name, liste=self.name,
                agent=agent.name)
        mitglied = gruppe._waehlen(kandidaten)
        mitglied.letzte_zuteilung = _jetzt()
        return mitglied.user_id.with_env(self.env), False
