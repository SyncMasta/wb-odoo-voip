import functools
import logging

import psycopg2

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import escape_psql

from ..tools import zuordnung

_logger = logging.getLogger(__name__)

# Grenzen der Ganzzahlfelder in PostgreSQL (int4)
_INT4 = 2 ** 31
_MAX_HINWEIS = 250


class FeldwertFehler(UserError):
    """The answer cannot be converted for the target field; the message names no value."""


class WbVoipSkriptAntwort(models.Model):
    """The answer to one question of a script run, shown on the opportunity and contact.

    Access: an answer is readable by whoever may read its opportunity (or, without one, its contact;
    without both, its author). Answers of special categories (Art. 9 GDPR) additionally need
    :meth:`_wb_voip_leser_domain`. Both are enforced in :meth:`_search` and :meth:`_check_access`
    because rule domains are evaluated as superuser and cannot express "readable opportunity".
    """

    _name = 'wb.voip.skript.antwort'
    _description = 'Call script answer'
    _order = 'datum desc, id desc'
    _rec_name = 'frage_text'

    # Der Lauf ist nur Arbeitsstand des Gesprächs: wird er (oder sein Agent) gelöscht, bleiben die
    # Antworten als Gesprächsdaten am Vorgang. Gelöscht werden sie nur mit Vorgang bzw. Kontakt.
    lauf_id = fields.Many2one(
        'wb.voip.skript.lauf', string='Script run', readonly=True, ondelete='set null',
        index='btree_not_null')
    # Veröffentlichte Fassungen und ihre Fragen sind unveränderlich und nicht löschbar
    fassung_id = fields.Many2one(
        'wb.voip.skript.fassung', string='Version', required=True, readonly=True,
        ondelete='restrict', index=True)
    company_id = fields.Many2one(
        related='fassung_id.company_id', string='Company', store=True, index=True)
    frage_id = fields.Many2one(
        'wb.voip.skript.frage', string='Question', required=True, readonly=True,
        ondelete='restrict', index=True)
    # Kopien aus der Frage: Leser der Antwort brauchen kein Leserecht an Skripten
    key = fields.Char(string='Key', required=True, readonly=True)
    frage_text = fields.Char(string='Question text', readonly=True)
    typ = fields.Selection(
        selection=lambda self: self.env['wb.voip.skript.frage']._fields['typ'].selection,
        string='Type', required=True, readonly=True)
    besondere_kategorie = fields.Boolean(
        related='frage_id.besondere_kategorie', string='Special category', store=True,
        index=True)
    wert_text = fields.Text(string='Text value', readonly=True)
    wert_zahl = fields.Float(string='Number value', readonly=True)
    wert_datum = fields.Date(string='Date value', readonly=True)
    wert_json = fields.Json(string='Value', readonly=True)
    wert_anzeige = fields.Char(string='Answer', compute='_compute_wert_anzeige')
    lead_id = fields.Many2one(
        'crm.lead', string='Opportunity', readonly=True, ondelete='cascade',
        index='btree_not_null')
    partner_id = fields.Many2one(
        'res.partner', string='Contact', readonly=True, ondelete='cascade',
        index='btree_not_null')
    anruf_id = fields.Many2one(
        'wb.voip.anruf', string='Call', readonly=True, ondelete='set null',
        index='btree_not_null')
    user_id = fields.Many2one(
        'res.users', string='Agent', readonly=True, ondelete='set null', index=True)
    datum = fields.Datetime(string='Recorded on', readonly=True, default=fields.Datetime.now)
    feld_geschrieben = fields.Boolean(string='Written to field', readonly=True)
    feld_hinweis = fields.Char(string='Field note', readonly=True)

    _lauf_frage_eindeutig = models.UniqueIndex(
        '(lauf_id, frage_id) WHERE lauf_id IS NOT NULL',
        "A script run has only one answer per question.")

    @api.depends('typ', 'wert_text', 'wert_zahl', 'wert_datum', 'wert_json')
    def _compute_wert_anzeige(self):
        for antwort in self:
            wert = antwort._wert()
            if isinstance(wert, list):
                anzeige = ', '.join(wert)
            elif isinstance(wert, bool):
                anzeige = self.env._("Yes") if wert else self.env._("No")
            elif antwort.typ == 'datum' and antwort.wert_datum:
                anzeige = fields.Date.to_string(antwort.wert_datum)
            elif wert is None:
                anzeige = ''
            else:
                anzeige = str(wert)
            antwort.wert_anzeige = anzeige

    # --- Werte ----------------------------------------------------------------------------------

    @staticmethod
    def _werte_vals(typ, wert):
        """Return the value columns for the normalized answer ``wert`` of a question of ``typ``."""
        vals = {'wert_text': False, 'wert_zahl': 0.0, 'wert_datum': False, 'wert_json': None}
        if typ in ('janein', 'mehrfach'):
            vals['wert_json'] = wert
        elif typ == 'zahl':
            vals['wert_zahl'] = float(wert)
        elif typ == 'datum':
            vals['wert_datum'] = wert
        else:
            vals['wert_text'] = wert
        return vals

    def _wert(self):
        """Return the answer as the client and conditions see it (as normalized on input)."""
        self.ensure_one()
        if self.typ in ('janein', 'mehrfach'):
            return self.wert_json
        if self.typ == 'zahl':
            # Zahlen bis 2^53 sind als Float exakt; ganze Zahlen wieder als int liefern
            return int(self.wert_zahl) if self.wert_zahl.is_integer() else self.wert_zahl
        if self.typ == 'datum':
            return fields.Date.to_string(self.wert_datum) if self.wert_datum else None
        return self.wert_text or None

    # --- Zugriff --------------------------------------------------------------------------------

    @api.model
    def _wb_voip_leser_domain(self):
        """Return the domain of special-category answers the current user may read.

        Readers are the salesperson of the opportunity, script editors and the agent who recorded
        the answer while the run is open (runs end with the call or by the cron after
        ``lauf.LAUF_HOECHSTDAUER``). Extensions (e.g. call lists) add readers by OR-ing their own
        domain with ``super()``.
        """
        if self.env.user.has_group('wb_voip_skript.group_editor'):
            return Domain.TRUE
        uid = self.env.uid
        # 'any!': nur Vergleich mit dem eigenen Benutzer bzw. dem Zustand des Laufs; Läufe sind für
        # Verkäufer ohne VoIP-Recht nicht lesbar, das soll die Prüfung nicht scheitern lassen
        return (
            Domain('lead_id', 'any!', [('user_id', '=', uid)])
            | (Domain('user_id', '=', uid)
               & Domain('lauf_id', 'any!', [('beendet', '=', False)]))
        )

    @api.model
    def _wb_voip_zugriff_domain(self):
        """Return the domain of answers the current user may read (besides model access/rules)."""
        Lead = self.env['crm.lead'].with_context(active_test=False)
        Partner = self.env['res.partner'].with_context(active_test=False)
        # Vorgang bzw. Kontakt mit den Rechten des Benutzers suchen (Datensatzregeln von CRM/Kontakt)
        lead_lesbar = (Domain('lead_id', 'in', Lead._search([]))
                       if Lead.has_access('read') else Domain.FALSE)
        partner_lesbar = (Domain('partner_id', 'in', Partner._search([]))
                          if Partner.has_access('read') else Domain.FALSE)
        ohne_lead = Domain('lead_id', '=', False)
        normal = (
            (Domain('lead_id', '!=', False) & lead_lesbar)
            | (ohne_lead & Domain('partner_id', '!=', False) & partner_lesbar)
            | (ohne_lead & Domain('partner_id', '=', False) & Domain('user_id', '=', self.env.uid))
        )
        return normal & (Domain('besondere_kategorie', '=', False) | self._wb_voip_leser_domain())

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, *, active_test=True,
                bypass_access=False):
        if not (self.env.su or bypass_access):
            domain = Domain(domain) & self._wb_voip_zugriff_domain()
        return super()._search(domain, offset, limit, order, active_test=active_test,
                               bypass_access=bypass_access)

    def _check_access(self, operation):
        result = super()._check_access(operation)
        # Wie der Kern: neue Datensätze (NewId im onchange) nicht gegen die Datenbank prüfen
        if result or self.env.su or not any(self._ids):
            return result
        # _search ergänzt die Zugriffsdomain; was dort fehlt, ist verboten
        erlaubt = self.with_context(active_test=False).search([('id', 'in', self.ids)])
        verboten = self - erlaubt
        if verboten:
            return verboten, functools.partial(
                self.env['ir.rule']._make_access_error, operation, verboten)
        return None

    # --- Feldzuordnung --------------------------------------------------------------------------

    def _feld_schreiben(self, frage, wert, user):
        """Write the answer to the mapped field with the rights of ``user``; note the outcome.

        Never for special categories. Errors (rights, validation) are caught and noted in
        ``feld_hinweis``; the answer itself stays stored.
        """
        self.ensure_one()
        if not frage.ziel_feld or frage.besondere_kategorie or wert is None:
            return
        _ = self.env._
        ziel = self.lead_id if frage.ziel_modell == 'crm.lead' else self.partner_id
        hinweis = False
        if not ziel:
            hinweis = (_("No opportunity to write the field to.") if frage.ziel_modell == 'crm.lead'
                       else _("No contact to write the field to."))
        elif not zuordnung.erlaubt(self.env, frage.ziel_modell, frage.ziel_feld, frage.typ):
            hinweis = _("The field cannot be used.")
        else:
            ziel = ziel.with_user(user)
            try:
                feldwert = self._feldwert(ziel, frage, wert)
                # Flushender Savepoint: bei Fehler leert Odoo den Cache, nichts Halbes wird später
                # geschrieben; Tracking am Ziel (nur Felder ohne besondere Kategorie) ist gewollt
                with self.env.cr.savepoint():
                    ziel.write({frage.ziel_feld: feldwert})
                    ziel.flush_recordset([frage.ziel_feld])
            except AccessError:
                hinweis = _("You are not allowed to change this record.")
            except FeldwertFehler as fehler:
                # Eigene Meldung der Umwandlung, ohne Wert: bleibt für den Benutzer erhalten
                hinweis = str(fehler.args[0])
            except (UserError, ValidationError, ValueError, psycopg2.Error) as fehler:
                # Meldungen des Zielmodells bzw. der Datenbank können Werte enthalten (DSGVO):
                # nur ein allgemeiner Hinweis, ins Log nur die Art des Fehlers
                _logger.info("Skript-Antwort %s: Feld %s.%s nicht geschrieben (%s)", self.id,
                             frage.ziel_modell, frage.ziel_feld, type(fehler).__name__)
                hinweis = _("The value does not fit the field.")
        self.write({
            'feld_geschrieben': not hinweis,
            'feld_hinweis': hinweis[:_MAX_HINWEIS] if hinweis else False,
        })

    def _feldwert(self, ziel, frage, wert):
        """Convert ``wert`` for the target field; raise ``FeldwertFehler``/``ValueError`` if impossible."""
        definition = ziel._fields[frage.ziel_feld]
        _ = self.env._
        if isinstance(wert, list):
            wert = ', '.join(wert)
        if definition.type == 'integer':
            if not float(wert).is_integer() or abs(wert) >= _INT4:
                raise FeldwertFehler(_("Only whole numbers fit this field."))
            return int(wert)
        if definition.type in ('float', 'monetary'):
            return float(wert)
        if definition.type == 'char' and definition.size and len(wert) > definition.size:
            raise FeldwertFehler(_("The text is too long for this field."))
        if definition.type == 'selection':
            auswahl = dict(definition._description_selection(ziel.env))
            treffer = [k for k, label in auswahl.items() if wert in (k, label)]
            if len(treffer) != 1:
                raise FeldwertFehler(_("The value is not an option of this field."))
            return treffer[0]
        if definition.type == 'many2one':
            # Nur Länder und Bundesländer (zuordnung.erlaubt): per Code oder Name, mit Benutzerrechten
            muster = escape_psql(wert)
            treffer = ziel.env[definition.comodel_name].search(
                ['|', ('code', '=ilike', muster), ('name', '=ilike', muster)], limit=2)
            if len(treffer) != 1:
                raise FeldwertFehler(_("The value does not match exactly one entry."))
            return treffer.id
        return wert
