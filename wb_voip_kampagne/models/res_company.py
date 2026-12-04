from odoo import fields, models

# Arbeitsplatz-Varianten (Spec 7.7): A Vollbild, B Softphone-Reiter, C Leiste am Vorgang
VARIANTEN = [
    ('voll', 'Full screen'),
    ('reiter', 'Softphone tab "Lists"'),
    ('leiste', 'Bar on the opportunity'),
]


class ResCompany(models.Model):
    _inherit = 'res.company'

    wb_voip_kampagne_agent_auswertung = fields.Boolean(
        string='Agent statistics in campaigns',
        help='If set, managers may see call results per agent. Off by default: a per-person '
             'performance view needs a works council agreement where one exists.',
        default=False)
    # Arbeitsplatz-Variante für Benutzer ohne eigene Wahl (Spec 7.7: Firmenstandard A). Nicht
    # required: eine NOT-NULL-Spalte an res.company ließe das Anlegen von Firmen scheitern, solange
    # dieses Modul im Register noch nicht geladen ist (Tests der Basismodule); leer gilt als „voll“
    wb_voip_kampagne_arbeitsplatz = fields.Selection(
        VARIANTEN, string='Call list workplace', default='voll',
        help='Default workplace for call lists of users without their own choice.')
