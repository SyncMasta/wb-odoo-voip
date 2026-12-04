from markupsafe import Markup

from odoo.addons.wb_voip_skript.tools import platzhalter

from .common import SkriptCase


class TestPlatzhalter(SkriptCase):

    def test_platzhalter_ersetzt_und_escaped(self):
        self.kontakt.name = '<b>Max</b> Muster'
        ergebnis = platzhalter.ersetzen(
            '<p>Hallo {name}, hier {agent} zu {vorgang} ({liste})</p>',
            self.lead, self.kontakt, {'agent': 'Anna & Co', 'liste': 'Herbst'})
        self.assertIsInstance(ergebnis, Markup)
        self.assertEqual(
            str(ergebnis),
            '<p>Hallo &lt;b&gt;Max&lt;/b&gt; Muster, hier Anna &amp; Co zu Skript Vorgang (Herbst)</p>')

    def test_platzhalter_gross_geschrieben(self):
        ergebnis = platzhalter.ersetzen('{Name}/{AGENT}', self.lead, self.kontakt, {'agent': 'Anna'})
        self.assertEqual(str(ergebnis), 'Skript Kontakt/Anna')

    def test_platzhalter_nur_lesbare_felder(self):
        # Benutzer B hat kein CRM-Recht: Vorgang leer, Kontakt (lesbar) bleibt
        lead = self.lead.with_user(self.user_b)
        kontakt = self.kontakt.with_user(self.user_b)
        self.assertFalse(lead.has_access('read'))
        ergebnis = platzhalter.ersetzen('[{vorgang}|{name}]', lead, kontakt, {})
        self.assertEqual(str(ergebnis), '[|Skript Kontakt]')
        # sudo-Datensätze umgehen die Prüfung nicht
        ergebnis = platzhalter.ersetzen('[{vorgang}]', lead.sudo(), kontakt, {})
        self.assertEqual(str(ergebnis), '[]')

    def test_platzhalter_unbekannt_bleibt_leer(self):
        ergebnis = platzhalter.ersetzen(
            '<p>{__class__}{env}{passwort}x</p>', self.lead, self.kontakt,
            {'agent': 'A', 'password': 'geheim'})
        self.assertEqual(str(ergebnis), '<p>x</p>')

    def test_platzhalter_ein_durchlauf(self):
        self.kontakt.name = '{agent}'
        ergebnis = platzhalter.ersetzen('{name}-{agent}', self.lead, self.kontakt,
                                        {'agent': '{name}'})
        self.assertEqual(str(ergebnis), '{agent}-{name}')

    def test_platzhalter_ohne_datensaetze(self):
        ergebnis = platzhalter.ersetzen('<p>{name}{vorgang}{agent}</p>', None, None, None)
        self.assertEqual(str(ergebnis), '<p></p>')
        self.assertEqual(str(platzhalter.ersetzen(False, None, None, None)), '')

    def test_platzhalter_nicht_in_attributen(self):
        # Nur Textknoten: ein Kontaktname „javascript:…“ landet nie in href, src, title oder alt
        self.kontakt.name = 'javascript:alert(1)'
        ergebnis = str(platzhalter.ersetzen(
            '<p><a href="{name}" title="{name}">Link {name}</a>'
            '<img src="{name}" alt="{Name}" onerror="{name}"><!-- {name} -->Ende {name}</p>',
            self.lead, self.kontakt, {}))
        self.assertNotIn('="javascript', ergebnis)
        self.assertNotIn('alert(1)"', ergebnis)
        self.assertIn('<a href="%7Bname%7D" title="{name}">Link javascript:alert(1)</a>', ergebnis)
        self.assertIn('<!-- {name} -->Ende javascript:alert(1)</p>', ergebnis)

    def test_platzhalter_text_vor_und_nach_elementen(self):
        self.kontakt.name = 'Erika & "Max"'
        ergebnis = platzhalter.ersetzen(
            'Vorne {name} <b>fett {name}</b> hinten {name}', self.lead, self.kontakt, {})
        self.assertEqual(str(ergebnis), 'Vorne Erika &amp; "Max" <b>fett Erika &amp; "Max"</b> '
                                        'hinten Erika &amp; "Max"')
