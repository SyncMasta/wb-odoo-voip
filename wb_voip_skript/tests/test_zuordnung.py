from odoo.addons.wb_voip_skript.tools import zuordnung

from .common import SkriptCase


class TestZuordnung(SkriptCase):

    def test_zuordnung_sperrfeld(self):
        for modell, feld in [('crm.lead', 'user_id'), ('crm.lead', 'company_id'),
                             ('res.partner', 'active'), ('res.partner', 'message_ids'),
                             ('res.partner', 'create_date'), ('crm.lead', 'id'),
                             ('res.partner', 'display_name')]:
            self.assertFalse(zuordnung.erlaubt(self.env, modell, feld, 'text'), feld)

    def test_zuordnung_erlaubte_felder(self):
        self.assertTrue(zuordnung.erlaubt(self.env, 'res.partner', 'function', 'text'))
        self.assertTrue(zuordnung.erlaubt(self.env, 'res.partner', 'country_id', 'auswahl'))
        self.assertTrue(zuordnung.erlaubt(self.env, 'crm.lead', 'expected_revenue', 'zahl'))

    def test_zuordnung_typ_und_art(self):
        # Typ passt nicht, relational, unbekannt, fremdes Modell, Feld mit groups
        self.assertFalse(zuordnung.erlaubt(self.env, 'res.partner', 'function', 'zahl'))
        self.assertFalse(zuordnung.erlaubt(self.env, 'crm.lead', 'partner_id', 'auswahl'))
        self.assertFalse(zuordnung.erlaubt(self.env, 'crm.lead', 'gibt_es_nicht', 'text'))
        self.assertFalse(zuordnung.erlaubt(self.env, 'res.users', 'name', 'text'))
        self.assertFalse(zuordnung.erlaubt(self.env, 'res.partner', 'function', 'unbekannt'))
        mit_gruppe = [name for name, feld in self.env['res.partner']._fields.items()
                      if feld.groups and feld.store and not feld.readonly]
        for name in mit_gruppe:
            self.assertFalse(zuordnung.erlaubt(self.env, 'res.partner', name, 'text'), name)

    def test_zuordnung_strukturfelder(self):
        gesperrt = {
            'res.partner': ['is_company', 'company_type', 'type', 'parent_id',
                            'commercial_partner_id', 'active'],
            'crm.lead': ['type', 'probability', 'stage_id', 'team_id', 'won_status', 'active'],
        }
        for modell, felder in gesperrt.items():
            for feld in felder:
                for typ in (None, 'text', 'auswahl', 'zahl', 'janein'):
                    self.assertFalse(zuordnung.erlaubt(self.env, modell, feld, typ), (modell, feld))
