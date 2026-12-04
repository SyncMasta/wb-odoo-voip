from collections import deque

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import SQL

from odoo.addons.wb_license_client.models.wb_license_client import license_required
from odoo.addons.wb_voip.models import PRODUKT_CODE as VOIP_CODE
from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

from . import PRODUKT_CODE
from ..tools import bedingung, zeichen, zuordnung

# Felder, die nur der Server beim Anlegen und Veröffentlichen setzt
ZUSTANDSFELDER = frozenset({'skript_id', 'company_id', 'nummer', 'zustand',
                            'veroeffentlicht_am', 'veroeffentlicht_von', 'inhalt_stand'})


def nur_entwurf(fassungen):
    """Raise ``UserError`` unless all ``fassungen`` are drafts (published versions are frozen)."""
    if any(fassung.zustand != 'entwurf' for fassung in fassungen):
        raise UserError(fassungen.env._(
            "A published version of a call script cannot be changed. Create a new draft instead."))


def fassungen_sperren(env, fassung_ids):
    """Serialize changes of version content with publishing (row update on the versions).

    Inhaltsänderungen schreiben die Fassungszeile selbst (nicht nur eine Sperre): Odoo arbeitet mit
    REPEATABLE READ, und nur eine *geänderte* Zeile lässt eine gleichzeitige Transaktion scheitern
    (Serialisierungsfehler, Odoo wiederholt die Anfrage). So sieht Veröffentlichen (sperrt dieselbe
    Zeile FOR UPDATE vor der Prüfung) immer den vollständigen Inhalt, und eine Änderung nach dem
    Veröffentlichen sieht beim Wiederholen den Zustand „veröffentlicht“ und wird abgewiesen.
    """
    ids = tuple(sorted(set(fassung_ids)))
    if not ids:
        return
    # inhalt_stand zählt jede Inhaltsänderung (optimistische Sperre des Editors; write_date ist
    # innerhalb einer Transaktion immer gleich)
    env.cr.execute(SQL(
        "UPDATE wb_voip_skript_fassung SET write_uid = %s, write_date = (now() at time zone 'UTC'), "
        "inhalt_stand = COALESCE(inhalt_stand, 0) + 1 WHERE id IN %s", env.uid, ids))
    env['wb.voip.skript.fassung'].browse(ids).invalidate_recordset(
        ['write_uid', 'write_date', 'inhalt_stand'])


def bedingung_struktur(datensatz, wert):
    """Raise a translated ``ValidationError`` if the stored condition ``wert`` is malformed."""
    try:
        bedingung.verwendete_keys(bedingung.aus_feld(wert))
    except ValidationError as fehler:
        raise ValidationError(bedingung.meldung(fehler, datensatz.env)) from None


def _komponenten(knoten, kanten):
    """Return the strongly connected components of the graph (iterative Tarjan)."""
    index, tief = {}, {}
    stapel, auf_stapel, ergebnis = [], set(), []
    zaehler = 0
    for wurzel in knoten:
        if wurzel in index:
            continue
        index[wurzel] = tief[wurzel] = zaehler
        zaehler += 1
        stapel.append(wurzel)
        auf_stapel.add(wurzel)
        arbeit = [(wurzel, iter(kanten[wurzel]))]
        while arbeit:
            v, nachfolger = arbeit[-1]
            for w in nachfolger:
                if w not in index:
                    index[w] = tief[w] = zaehler
                    zaehler += 1
                    stapel.append(w)
                    auf_stapel.add(w)
                    arbeit.append((w, iter(kanten[w])))
                    break
                if w in auf_stapel:
                    tief[v] = min(tief[v], index[w])
            else:
                arbeit.pop()
                if arbeit:
                    u = arbeit[-1][0]
                    tief[u] = min(tief[u], tief[v])
                if tief[v] == index[v]:
                    komponente = []
                    while True:
                        w = stapel.pop()
                        auf_stapel.discard(w)
                        komponente.append(w)
                        if w == v:
                            break
                    ergebnis.append(komponente)
    return ergebnis


def _erreichbar(anfang, kanten):
    """Return all nodes reachable from the nodes in ``anfang`` (breadth-first search)."""
    gesehen = set(anfang)
    schlange = deque(anfang)
    while schlange:
        for w in kanten[schlange.popleft()]:
            if w not in gesehen:
                gesehen.add(w)
                schlange.append(w)
    return gesehen


class WbVoipSkriptEntwurfMixin(models.AbstractModel):
    """Content of a script version: changeable only while the version is a draft."""

    _name = 'wb.voip.skript.entwurf.mixin'
    _description = 'Call script draft content'

    def _wb_voip_fassungen(self):
        return self.mapped('fassung_id')

    @api.model_create_multi
    def create(self, vals_list):
        datensaetze = super().create(vals_list)
        fassungen = datensaetze._wb_voip_fassungen()
        # Nur in Fassungen, die der Benutzer bearbeiten darf (Rechte, Firma), und nur in Entwürfe
        fassungen.check_access('write')
        fassungen_sperren(self.env, fassungen.ids)
        nur_entwurf(fassungen)
        return datensaetze

    def write(self, vals):
        if {'fassung_id', 'schritt_id'} & set(vals):
            # Inhalte wandern nie in eine andere Fassung (auch nicht über das related-Feld)
            raise UserError(self.env._("Content cannot be moved to another version or step."))
        # Erst Rechte prüfen, dann die Fassungszeile sperren (keine Sperre ohne Schreibrecht)
        self.check_access('write')
        fassungen_sperren(self.env, self._wb_voip_fassungen().ids)
        nur_entwurf(self._wb_voip_fassungen())
        return super().write(vals)

    def unlink(self):
        self.check_access('unlink')
        fassungen_sperren(self.env, self._wb_voip_fassungen().ids)
        nur_entwurf(self._wb_voip_fassungen())
        return super().unlink()

    def _texte_pruefen(self, grenzen):
        """Raise ``ValidationError`` if a text field is too long or contains forbidden characters.

        Same limits as the flow editor (``editor._Eingabe.text``), so that direct ``create``/``write``
        (form, RPC) cannot store what the editor refuses.

        :param grenzen: ``{field name: (maximum length, html)}``; HTML texts allow line breaks and
            tabs only, plain texts no control or bidi characters at all
        """
        for datensatz in self:
            for feld, (maximum, html) in grenzen.items():
                wert = datensatz[feld]
                if not wert:
                    continue
                fehler = zeichen.text_fehler(str(wert), maximum, html=html)
                if fehler == 'zeichen':
                    raise ValidationError(self.env._("Texts must not contain control characters."))
                if fehler == 'laenge':
                    raise ValidationError(self.env._(
                        'The field "%(feld)s" is too long (at most %(max)s characters).',
                        feld=datensatz._fields[feld]._description_string(self.env), max=maximum))


class WbVoipSkriptFassung(models.Model):
    """A version of a call script: edited as draft, frozen once published."""

    _name = 'wb.voip.skript.fassung'
    _description = 'Call script version'
    _order = 'skript_id, nummer desc'

    skript_id = fields.Many2one(
        'wb.voip.skript', string='Script', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(
        related='skript_id.company_id', string='Company', store=True, index=True)
    nummer = fields.Integer(string='Number', readonly=True, copy=False)
    zustand = fields.Selection(
        [('entwurf', 'Draft'), ('veroeffentlicht', 'Published'), ('alt', 'Old')],
        string='State', required=True, default='entwurf', readonly=True, copy=False, index=True)
    start_schritt_id = fields.Many2one(
        'wb.voip.skript.schritt', string='Start step', ondelete='set null',
        domain="[('fassung_id', '=', id)]")
    schritt_ids = fields.One2many('wb.voip.skript.schritt', 'fassung_id', string='Steps')
    einwand_ids = fields.One2many('wb.voip.skript.einwand', 'fassung_id', string='Objections')
    veroeffentlicht_am = fields.Datetime(string='Published on', readonly=True, copy=False)
    veroeffentlicht_von = fields.Many2one(
        'res.users', string='Published by', readonly=True, copy=False, ondelete='set null')
    # Zähler jeder Inhaltsänderung (nur per SQL in fassungen_sperren geschrieben)
    inhalt_stand = fields.Integer(string='Content revision', readonly=True, copy=False)

    _nummer_eindeutig = models.Constraint(
        'UNIQUE(skript_id, nummer)', "Each version number exists only once per script.")
    _ein_entwurf = models.UniqueIndex(
        "(skript_id) WHERE zustand = 'entwurf'", "A script can have only one draft.")
    _eine_veroeffentlichte = models.UniqueIndex(
        "(skript_id) WHERE zustand = 'veroeffentlicht'",
        "A script can have only one published version.")

    @api.depends('skript_id.name', 'nummer', 'zustand')
    def _compute_display_name(self):
        zustaende = dict(self._fields['zustand']._description_selection(self.env))
        for fassung in self:
            fassung.display_name = self.env._(
                "%(skript)s – version %(nummer)s (%(zustand)s)",
                skript=fassung.skript_id.name or '', nummer=fassung.nummer,
                zustand=zustaende.get(fassung.zustand, ''))

    @api.model_create_multi
    def create(self, vals_list):
        naechste = {}
        for vals in vals_list:
            if not self.env.su:
                if set(vals) & (ZUSTANDSFELDER - {'skript_id'}):
                    raise UserError(self.env._("The state of a version is set by publishing."))
            skript_id = vals.get('skript_id')
            if skript_id and 'nummer' not in vals:
                if skript_id not in naechste:
                    # sudo: nur die höchste vergebene Nummer, auch unsichtbarer Fassungen
                    letzte = self.sudo().search(
                        [('skript_id', '=', skript_id)], order='nummer desc', limit=1)
                    naechste[skript_id] = letzte.nummer + 1
                vals['nummer'] = naechste[skript_id]
                naechste[skript_id] += 1
        # Offene Zustandswechsel zuerst in die Datenbank, sonst greift der Index „ein Entwurf“ zu früh
        self.flush_model(['zustand'])
        fassungen = super().create(vals_list)
        # Fassungen nur zu Skripten, die der Benutzer bearbeiten darf (z. B. eigene Firma)
        fassungen.skript_id.check_access('write')
        return fassungen

    def write(self, vals):
        if set(vals) & ZUSTANDSFELDER and not self.env.su:
            raise UserError(self.env._("The state of a version is set by publishing."))
        inhalt = bool(set(vals) - ZUSTANDSFELDER)
        if inhalt:
            nur_entwurf(self)
        ergebnis = super().write(vals)
        if inhalt:
            fassungen_sperren(self.env, self.ids)
        return ergebnis

    def unlink(self):
        nur_entwurf(self)
        return super().unlink()

    def copy(self, default=None):
        raise UserError(self.env._(
            "Versions cannot be copied. Use \"Create new draft\" on the script instead."))

    @api.constrains('start_schritt_id')
    def _check_start(self):
        for fassung in self:
            if fassung.start_schritt_id and fassung.start_schritt_id.fassung_id != fassung:
                raise ValidationError(self.env._("The start step must belong to the same version."))

    # --- Veröffentlichen ------------------------------------------------------------------------

    @nur_voip_benutzer
    @license_required(VOIP_CODE)
    @license_required(PRODUKT_CODE)
    def action_veroeffentlichen(self):
        """Check the draft and publish it; the previously published version becomes old."""
        self.ensure_one()
        self.check_access('write')
        self.skript_id._sperren()
        # Vor der Prüfung die Fassung sperren: gleichzeitige Inhaltsänderungen (fassungen_sperren)
        # warten bzw. scheitern, die Prüfung sieht damit den endgültigen Inhalt
        self.env.cr.execute(SQL(
            'SELECT id FROM wb_voip_skript_fassung WHERE id = %s FOR UPDATE', self.id))
        self.invalidate_recordset(['zustand'])
        if self.zustand != 'entwurf':
            raise UserError(self.env._("Only a draft can be published."))
        self._pruefen()
        bisher = self.skript_id.fassung_ids.filtered(lambda f: f.zustand == 'veroeffentlicht')
        # sudo: Zustandsfelder schreibt nur der Server; Schreibrecht an dieser Fassung (und damit
        # am Skript derselben Firma) ist oben geprüft, die Prüfung der Fassung ist bestanden
        bisher.sudo().write({'zustand': 'alt'})
        bisher.flush_recordset(['zustand'])
        self.sudo().write({
            'zustand': 'veroeffentlicht',
            'veroeffentlicht_am': fields.Datetime.now(),
            'veroeffentlicht_von': self.env.uid,
        })
        self.flush_recordset(['zustand'])
        return True

    def _kopieren_nach(self, ziel):
        """Copy steps, questions, transitions and objections of this version into ``ziel``."""
        self.ensure_one()
        schritte = {}
        for alt in self.schritt_ids:
            schritte[alt.id] = alt.copy({'fassung_id': ziel.id, 'standard_nachfolger_id': False})
        for alt in self.schritt_ids:
            neu = schritte[alt.id]
            for frage in alt.frage_ids:
                frage.copy({'schritt_id': neu.id})
            for uebergang in alt.uebergang_ids:
                uebergang.copy({'schritt_id': neu.id, 'ziel_id': schritte[uebergang.ziel_id.id].id})
            if alt.standard_nachfolger_id:
                neu.standard_nachfolger_id = schritte[alt.standard_nachfolger_id.id]
        for einwand in self.einwand_ids:
            einwand.copy({
                'fassung_id': ziel.id,
                'sprung_id': einwand.sprung_id and schritte[einwand.sprung_id.id].id,
            })
        if self.start_schritt_id:
            ziel.start_schritt_id = schritte[self.start_schritt_id.id]

    # --- Prüfung --------------------------------------------------------------------------------

    def _pruefen(self):
        """Raise ``ValidationError`` listing every problem that prevents publishing this version."""
        befunde = self._befunde()
        if befunde:
            raise ValidationError('\n'.join(
                [self.env._("The version cannot be published:")]
                + ['• ' + befund['text'] for befund in befunde]))

    def _befunde(self):
        """Return every problem that prevents publishing as ``[{'schritt_id', 'text'}]``.

        ``schritt_id`` is the step the problem belongs to (``False`` for the whole version).
        """
        self.ensure_one()
        _ = self.env._
        befunde = []

        def befund(schritt, text):
            befunde.append({'schritt_id': schritt.id if schritt else False, 'text': text})

        schritte = self.schritt_ids
        ids = set(schritte.ids)
        # Kanten: Standard-Nachfolger und Übergänge (Einwand-Sprünge sind kein verlässlicher Weg)
        kanten = {
            s.id: sorted({z for z in (s.standard_nachfolger_id | s.uebergang_ids.ziel_id).ids
                          if z in ids})
            for s in schritte
        }
        if not schritte:
            befund(None, _("The version has no steps."))
        if not self.start_schritt_id:
            befund(None, _("No start step is set."))
        for schritt in schritte:
            if not schritt.ist_ende and not kanten[schritt.id]:
                befund(schritt, _('Step "%(schritt)s" has no successor and is not an end step.',
                                  schritt=schritt.name))
        if self.start_schritt_id:
            # Einwand-Sprünge sind von jedem Schritt aus möglich, ihre Ziele also erreichbar
            anfang = {self.start_schritt_id.id} | (set(self.einwand_ids.sprung_id.ids) & ids)
            erreichbar = _erreichbar(anfang, kanten)
            for schritt in schritte:
                if schritt.id not in erreichbar:
                    befund(schritt, _('Step "%(schritt)s" cannot be reached from the start step.',
                                      schritt=schritt.name))
        ende = set(schritte.filtered('ist_ende').ids)
        for komponente in _komponenten(schritte.ids, kanten):
            menge = set(komponente)
            schleife = len(komponente) > 1 or komponente[0] in kanten[komponente[0]]
            ausgang = any(z not in menge for k in komponente for z in kanten[k])
            if schleife and not ausgang and not (menge & ende):
                schleife_schritte = schritte.browse(sorted(komponente))
                befund(schleife_schritte[:1], _("Loop without a way to an end step: %(schritte)s",
                                                schritte=', '.join(schleife_schritte.mapped('name'))))
        befunde += self._pruefen_bedingungen(schritte, kanten)
        befunde += self._pruefen_fragen(schritte.frage_ids)
        return befunde

    def _pruefen_bedingungen(self, schritte, kanten):
        """Return findings (see ``_befunde``) for conditions that use questions not asked before."""
        _ = self.env._
        befunde = []
        vorgaenger = {s: set() for s in kanten}
        for s, ziele in kanten.items():
            for z in ziele:
                vorgaenger[z].add(s)
        keys = {s.id: set(s.frage_ids.mapped('key')) for s in schritte}

        def pruefe(schritt, wert, erlaubt):
            try:
                verwendet = bedingung.verwendete_keys(bedingung.aus_feld(wert))
            except ValidationError as fehler:
                befunde.append({'schritt_id': schritt.id, 'text': _(
                    'Step "%(schritt)s": %(fehler)s', schritt=schritt.name,
                    fehler=bedingung.meldung(fehler, self.env))})
                return
            for key in sorted(verwendet - erlaubt):
                befunde.append({'schritt_id': schritt.id, 'text': _(
                    'Step "%(schritt)s": the condition uses question "%(frage)s", '
                    'which is not asked before.', schritt=schritt.name, frage=key)})

        for schritt in schritte:
            # Fragen aller Schritte, von denen aus dieser Schritt erreichbar ist (auch über Schleifen)
            vorher_schritte = _erreichbar(vorgaenger[schritt.id], vorgaenger)
            vorher = set().union(*(keys[s] for s in vorher_schritte))
            pruefe(schritt, schritt.sichtbar_wenn, vorher)
            # Im selben Schritt nur Fragen davor (Reihenfolge, dann id): keine gegenseitige Abhängigkeit
            davor = set()
            for frage in schritt.frage_ids.sorted(lambda f: (f.sequence, f.id)):
                pruefe(schritt, frage.sichtbar_wenn, vorher | davor)
                davor.add(frage.key)
            for uebergang in schritt.uebergang_ids:
                pruefe(schritt, uebergang.bedingung, vorher | keys[schritt.id])
        return befunde

    def _pruefen_fragen(self, fragen):
        """Return findings (see ``_befunde``) for field mappings that are not allowed."""
        _ = self.env._
        befunde = []
        for frage in fragen:
            if not frage.ziel_feld:
                continue
            if frage.besondere_kategorie:
                # Heute unerreichbar: WbVoipSkriptFrage._check_zuordnung lehnt Art.-9-Fragen mit
                # Feld schon beim Speichern ab. Bleibt als Absicherung vor dem Veröffentlichen,
                # falls die Prüfung umgangen wird (SQL, Erweiterung)
                text = _('Question "%(frage)s": answers of special categories must not be '
                         'written to a field.', frage=frage.key)
            elif not zuordnung.erlaubt(self.env, frage.ziel_modell, frage.ziel_feld, frage.typ):
                text = _('Question "%(frage)s": field "%(feld)s" cannot be used.',
                         frage=frage.key, feld=frage.ziel_feld)
            else:
                continue
            befunde.append({'schritt_id': frage.schritt_id.id, 'text': text})
        return befunde
