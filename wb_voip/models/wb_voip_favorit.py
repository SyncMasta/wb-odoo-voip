import ast
import logging
import re

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain

from ..tools.rechte import GRUPPE_BENUTZER, GRUPPE_MANAGER

_logger = logging.getLogger(__name__)

# Grenzen je Benutzer und je Gruppe
GRUPPEN_HOECHSTENS = 20
FAVORITEN_HOECHSTENS = 100
NAME_LAENGE = 40
FARBE_MAXIMUM = 11
DYNAMISCH_MAXIMUM = 200
FILTER_LAENGE = 2000
NUMMER_LAENGE = 32
NUMMER_ZEICHEN = re.compile(r'^\+?[0-9 ()/*#.\-]+$')

# Quellen dynamischer Gruppen im Kern; Brückenmodule (wb_voip_hr, wb_voip_project) ergänzen
# per selection_add und überschreiben ``_wb_voip_dynamisch_datensaetze``.
QUELLEN_KERN = [
    ('kollegen', 'VoIP colleagues'),
    ('kontakt_tags', 'Contacts with tags'),
    ('filter', 'Filter'),
]
FILTER_MODELLE = [('res.partner', 'Contacts'), ('res.users', 'Users')]

# Ändern sie Besitzer oder Sichtbarkeit, wäre ein eigener Datensatz plötzlich fremd oder global
_BESITZ_FELDER = ('user_id', 'global_')
_FILTER_FELDER = ('filter_modell', 'filter_domain')


def _ist_manager(env):
    return env.su or env.user.has_group(GRUPPE_MANAGER)


def _besitz_pruefen(datensaetze, vals):
    """Raise unless ``vals`` keeps owner and global flag of ``datensaetze`` (outside superuser)."""
    if datensaetze.env.su or not set(vals) & set(_BESITZ_FELDER):
        return
    for satz in datensaetze:
        if 'user_id' in vals and (vals['user_id'] or False) != (satz.user_id.id or False):
            raise UserError(datensaetze.env._("The owner cannot be changed."))
        if 'global_' in vals and bool(vals['global_']) != satz.global_:
            raise UserError(datensaetze.env._("A personal entry cannot become global or vice versa."))


def _global_ohne_besitzer(env, vals_list):
    """Check that only managers create global records; global records get no owner."""
    if any(vals.get('global_') for vals in vals_list) and not _ist_manager(env):
        raise AccessError(env._("Only VoIP administrators may create global favourites and groups."))
    # Der Standard (aktueller Benutzer) gilt nur für eigene
    for vals in vals_list:
        if vals.get('global_') and 'user_id' not in vals:
            vals['user_id'] = False
    return vals_list


def _sichtbar_fuer(gruppen, benutzer):
    """Return the groups of ``gruppen`` that ``benutzer`` may see (own, or global for his groups)."""
    eigene_gruppen = set(benutzer.sudo().all_group_ids.ids)
    return gruppen.filtered(lambda g: g.user_id == benutzer or (
        g.global_ and (not g.group_ids or set(g.group_ids.ids) & eigene_gruppen)))


class WbVoipFavoritGruppe(models.Model):
    _name = 'wb.voip.favorit.gruppe'
    _description = 'WB VoIP favourite group'
    _order = 'sequence, name, id'

    name = fields.Char(string='Name', required=True, translate=False)
    sequence = fields.Integer(string='Sequence', default=10)
    active = fields.Boolean(string='Active', default=True)
    farbe = fields.Integer(string='Colour', default=0)
    user_id = fields.Many2one(
        'res.users', string='Owner', index=True, ondelete='cascade',
        default=lambda self: False if self.env.context.get('default_global_') else self.env.user)
    global_ = fields.Boolean(string='Global', default=False, index=True)
    group_ids = fields.Many2many(
        'res.groups', 'wb_voip_favorit_gruppe_res_groups_rel', 'gruppe_id', 'group_id',
        string='Visible for', help='Empty: all VoIP users.')
    art = fields.Selection(
        [('manuell', 'Manual'), ('dynamisch', 'Dynamic')], string='Type', required=True,
        default='manuell')
    quelle = fields.Selection(QUELLEN_KERN, string='Source')
    kategorie_ids = fields.Many2many(
        'res.partner.category', 'wb_voip_favorit_gruppe_partner_category_rel', 'gruppe_id', 'category_id',
        string='Contact tags')
    filter_modell = fields.Selection(FILTER_MODELLE, string='Filter on', groups=GRUPPE_MANAGER)
    filter_domain = fields.Char(string='Filter', groups=GRUPPE_MANAGER)
    hoechstens = fields.Integer(string='At most', default=50)

    # --- Prüfungen ---

    @api.constrains('name')
    def _check_name(self):
        for gruppe in self:
            if len(gruppe.name or '') > NAME_LAENGE:
                raise ValidationError(self.env._("The name may have at most %s characters.", NAME_LAENGE))

    @api.constrains('farbe')
    def _check_farbe(self):
        for gruppe in self:
            if not 0 <= gruppe.farbe <= FARBE_MAXIMUM:
                raise ValidationError(self.env._("The colour must be between 0 and %s.", FARBE_MAXIMUM))

    @api.constrains('hoechstens')
    def _check_hoechstens(self):
        for gruppe in self:
            if not 1 <= gruppe.hoechstens <= DYNAMISCH_MAXIMUM:
                raise ValidationError(self.env._(
                    "The maximum number of members must be between 1 and %s.", DYNAMISCH_MAXIMUM))

    @api.constrains('user_id', 'global_', 'art', 'quelle', 'active')
    def _check_besitz_und_art(self):
        for gruppe in self:
            if bool(gruppe.user_id) == bool(gruppe.global_):
                raise ValidationError(self.env._("A group is either personal or global."))
            if gruppe.user_id and gruppe.art != 'manuell':
                raise ValidationError(self.env._("Personal groups cannot be dynamic."))
            # Archivierte dürfen ohne Quelle bleiben (Quelle eines deinstallierten Brückenmoduls)
            if gruppe.art == 'dynamisch' and gruppe.active and not gruppe.quelle:
                raise ValidationError(self.env._("A dynamic group needs a source."))
            if gruppe.art == 'dynamisch' and self.env['wb.voip.favorit'].sudo().with_context(
                    active_test=False).search_count([('gruppe_ids', 'in', gruppe.id)], limit=1):
                raise ValidationError(self.env._("Favourites can only be put into manual groups."))

    @api.constrains('user_id')
    def _check_grenze(self):
        besitzer = self.mapped('user_id')
        if not besitzer:
            return
        anzahl = dict(self.sudo().with_context(active_test=False)._read_group(
            [('user_id', 'in', besitzer.ids)], ['user_id'], ['__count']))
        if any(n > GRUPPEN_HOECHSTENS for n in anzahl.values()):
            raise ValidationError(self.env._(
                "At most %s personal favourite groups per user.", GRUPPEN_HOECHSTENS))

    @api.constrains('art', 'quelle', 'filter_modell', 'filter_domain')
    def _check_filter(self):
        for gruppe in self.sudo():
            if gruppe.art == 'dynamisch' and gruppe.quelle == 'filter':
                gruppe._wb_voip_filter_domain()

    def _wb_voip_filter_domain(self):
        """Return the validated filter domain as ``Domain`` (raises ``ValidationError``).

        Only literals are accepted (``ast.literal_eval``, no evaluation context, no ``uid``);
        the domain is checked against the chosen model, which must be one of ``FILTER_MODELLE``.
        """
        self.ensure_one()
        satz = self.sudo()
        if satz.filter_modell not in dict(FILTER_MODELLE):
            raise ValidationError(self.env._("Please choose the model of the filter."))
        text = satz.filter_domain
        if not isinstance(text, str) or not text.strip() or len(text) > FILTER_LAENGE:
            raise ValidationError(self.env._("The filter must be a domain of at most %s characters.",
                                             FILTER_LAENGE))
        try:
            wert = ast.literal_eval(text.strip())
            if not isinstance(wert, list):
                raise ValueError("no list")
            domain = Domain(wert)
            domain.validate(self.env[satz.filter_modell].sudo())
        except Exception as fehler:  # noqa: BLE001 - jede Art ungültiger Domain ist ein Eingabefehler
            raise ValidationError(self.env._("The filter is not a valid domain: %s", fehler)) from None
        return domain

    # --- Schreiben ---

    def _wb_voip_filter_recht(self, vals_list):
        # Filter (Domain) nur für Administratoren; das Feld trägt zusätzlich groups=
        if _ist_manager(self.env):
            return
        if any(vals.get('quelle') == 'filter' or set(vals) & set(_FILTER_FELDER) for vals in vals_list):
            raise AccessError(self.env._("Only VoIP administrators may define filters."))

    @api.model_create_multi
    def create(self, vals_list):
        self._wb_voip_filter_recht(vals_list)
        return super().create(_global_ohne_besitzer(self.env, vals_list))

    def write(self, vals):
        self._wb_voip_filter_recht([vals])
        _besitz_pruefen(self, vals)
        return super().write(vals)

    # --- Mitglieder dynamischer Gruppen ---

    def _wb_voip_dynamisch_datensaetze(self):
        """Return the members of this dynamic group as ``res.partner`` or ``res.users`` records.

        Runs in the environment of the reading user: every search applies his access rights
        and record rules (never sudo for contacts). At most ``hoechstens`` records, sorted by
        name. Bridge modules extend this per ``quelle`` via ``super()``; an unknown source
        yields no members.
        """
        self.ensure_one()
        konfig = self.sudo()
        if self.quelle == 'kollegen':
            mitglieder = self.env.user._wb_voip_team_mitglieder(self.env.company)
            return mitglieder.with_env(self.env)[:konfig.hoechstens]
        if self.quelle == 'kontakt_tags':
            if not konfig.kategorie_ids:
                return self.env['res.partner']
            return self.env['res.partner'].search([
                ('category_id', 'in', konfig.kategorie_ids.ids), ('wb_voip_nummern_e164', '!=', False),
            ], order='name, id', limit=konfig.hoechstens)
        if self.quelle == 'filter':
            domain = konfig._wb_voip_filter_domain()
            modell = konfig.filter_modell
            if modell == 'res.partner':
                domain &= Domain('wb_voip_nummern_e164', '!=', False)
            else:
                domain &= self.env['wb.voip.favorit']._wb_voip_kollegen_domain()
            return self.env[modell].search(domain, order='name, id', limit=konfig.hoechstens)
        return self.env['res.partner']

    def _wb_voip_dynamisch_eintraege(self):
        """Return the entries of this dynamic group for the reading user; never raises."""
        self.ensure_one()
        try:
            with self.env.cr.savepoint():
                datensaetze = self._wb_voip_dynamisch_datensaetze()
                if datensaetze._name == 'res.users':
                    return self.env['wb.voip.favorit']._wb_voip_kollegen_eintraege(datensaetze, self.farbe)
                return self.env['wb.voip.favorit']._wb_voip_kontakt_eintraege(datensaetze, self.farbe)
        except Exception:  # noqa: BLE001 - eine kaputte Gruppe darf das Laden nie verhindern
            _logger.warning("[wb_voip] Dynamische Favoriten-Gruppe %s nicht ladbar", self.id, exc_info=True)
            return [self.env['wb.voip.favorit']._wb_voip_eintrag(
                name=self.env._("Not available"), art='nummer', farbe=self.farbe,
                hinweis=self.env._("This group could not be loaded."))]


class WbVoipFavorit(models.Model):
    _name = 'wb.voip.favorit'
    _description = 'WB VoIP favourite'
    _order = 'sequence, id'

    name = fields.Char(string='Name', help='Empty: name of the contact or colleague.')
    art = fields.Selection(
        [('kontakt', 'Contact'), ('kollege', 'Colleague'), ('nummer', 'Number')],
        string='Type', required=True, default='kontakt')
    partner_id = fields.Many2one('res.partner', string='Contact', ondelete='set null')
    kollege_user_id = fields.Many2one(
        'res.users', string='Colleague', ondelete='set null', domain=[('share', '=', False)])
    nummer = fields.Char(string='Number')
    farbe = fields.Integer(string='Colour', default=0)
    sequence = fields.Integer(string='Sequence', default=10)
    active = fields.Boolean(string='Active', default=True)
    user_id = fields.Many2one(
        'res.users', string='Owner', index=True, ondelete='cascade',
        default=lambda self: False if self.env.context.get('default_global_') else self.env.user)
    global_ = fields.Boolean(string='Global', default=False, index=True)
    gruppe_ids = fields.Many2many(
        'wb.voip.favorit.gruppe', 'wb_voip_favorit_gruppe_rel', 'favorit_id', 'gruppe_id',
        string='Groups', domain="[('art', '=', 'manuell'), '|', ('global_', '=', True), ('user_id', '=', user_id)]",
        help='Without a group the favourite appears under “General”.')

    @api.depends('name', 'art', 'partner_id', 'kollege_user_id', 'nummer')
    def _compute_display_name(self):
        for favorit in self:
            ziel = {'kontakt': favorit.partner_id, 'kollege': favorit.kollege_user_id}.get(favorit.art)
            # Name des Ziels nur mit Leserecht (globale Favoriten auf fremde Kontakte)
            if ziel is not None:
                name = ziel.display_name if ziel and ziel.has_access('read') else ''
            else:
                name = favorit.nummer
            favorit.display_name = favorit.name or name or ''

    # --- Prüfungen ---

    @api.constrains('art', 'partner_id', 'kollege_user_id', 'nummer')
    def _check_ziel(self):
        for favorit in self:
            if favorit.art == 'kontakt' and not favorit.partner_id:
                raise ValidationError(self.env._("Please choose a contact."))
            if favorit.art == 'kollege' and not favorit.kollege_user_id:
                raise ValidationError(self.env._("Please choose a colleague."))
            if favorit.art == 'nummer':
                nummer = (favorit.nummer or '').strip()
                if not nummer or len(nummer) > NUMMER_LAENGE or not NUMMER_ZEICHEN.match(nummer) \
                        or not re.search(r'\d', nummer):
                    raise ValidationError(self.env._("Please enter a valid phone number."))

    @api.constrains('farbe')
    def _check_farbe(self):
        for favorit in self:
            if not 0 <= favorit.farbe <= FARBE_MAXIMUM:
                raise ValidationError(self.env._("The colour must be between 0 and %s.", FARBE_MAXIMUM))

    @api.constrains('user_id', 'global_')
    def _check_besitz(self):
        for favorit in self:
            if bool(favorit.user_id) == bool(favorit.global_):
                raise ValidationError(self.env._("A favourite is either personal or global."))
        besitzer = self.mapped('user_id')
        if besitzer:
            anzahl = dict(self.sudo().with_context(active_test=False)._read_group(
                [('user_id', 'in', besitzer.ids)], ['user_id'], ['__count']))
            if any(n > FAVORITEN_HOECHSTENS for n in anzahl.values()):
                raise ValidationError(self.env._(
                    "At most %s personal favourites per user.", FAVORITEN_HOECHSTENS))

    @api.constrains('gruppe_ids', 'user_id', 'global_')
    def _check_gruppen(self):
        for favorit in self.sudo():
            gruppen = favorit.with_context(active_test=False).gruppe_ids
            if gruppen.filtered(lambda g: g.art != 'manuell'):
                raise ValidationError(self.env._("Favourites can only be put into manual groups."))
            if favorit.global_:
                erlaubt = gruppen.filtered('global_')
            else:
                erlaubt = _sichtbar_fuer(gruppen, favorit.user_id)
            if gruppen - erlaubt:
                raise ValidationError(self.env._(
                    "Personal favourites go into own or global groups, global favourites only into "
                    "global groups."))

    # --- Schreiben ---

    def _wb_voip_ziel_lesbar(self, vals_list):
        # Kein Favorit auf einen Kontakt oder Benutzer, den der Anlegende nicht lesen darf
        if self.env.su:
            return
        for vals in vals_list:
            for feld, modell in (('partner_id', 'res.partner'), ('kollege_user_id', 'res.users')):
                if vals.get(feld):
                    self.env[modell].browse(vals[feld]).check_access('read')

    @api.model_create_multi
    def create(self, vals_list):
        self._wb_voip_ziel_lesbar(vals_list)
        return super().create(_global_ohne_besitzer(self.env, vals_list))

    def write(self, vals):
        _besitz_pruefen(self, vals)
        self._wb_voip_ziel_lesbar([vals])
        return super().write(vals)

    # --- Einträge für das Softphone ---

    @api.model
    def _wb_voip_eintrag(self, **werte):
        """Return one entry for the softphone with all keys (defaults: invalid, nothing to dial)."""
        eintrag = {
            'id': False, 'name': '', 'art': 'nummer', 'farbe': 0, 'ziel': False, 'partner_id': False,
            'kollege_user_id': False, 'nebenstelle': False, 'gueltig': False, 'hinweis': False}
        eintrag.update(werte)
        return eintrag

    @api.model
    def _wb_voip_waehlnummer(self, partner):
        felder = self.env['res.partner']._wb_voip_nummernfelder()
        return next((partner[feld] for feld in felder if partner[feld]), False)

    @api.model
    def _wb_voip_kontakt_eintraege(self, partner, farbe):
        """Return entries of readable contacts (dynamic groups: no id, not editable)."""
        eintraege = []
        for kontakt in partner:
            nummer = self._wb_voip_waehlnummer(kontakt)
            eintraege.append(self._wb_voip_eintrag(
                art='kontakt', name=kontakt.name or kontakt.display_name, farbe=farbe, partner_id=kontakt.id,
                ziel=nummer, gueltig=bool(nummer),
                hinweis=False if nummer else self.env._("The contact has no phone number.")))
        return eintraege

    @api.model
    def _wb_voip_kollegen_domain(self):
        """Return the ``res.users`` domain of callable colleagues of the current user.

        Active internal VoIP users with an extension at the caller's PBX sharing the active
        company, never the caller. Searched with the caller's rights (dynamic groups), so the
        limit counts only colleagues.
        """
        leser = self.env.user.sudo()
        return Domain([
            ('id', '!=', leser.id), ('active', '=', True), ('share', '=', False),
            ('all_group_ids', 'in', self.env.ref(GRUPPE_BENUTZER).ids),
            ('wb_voip_anlage_id', '=', leser.wb_voip_anlage_id.id or -1),
            ('wb_voip_sip_benutzer', '!=', False), ('company_ids', 'in', self.env.company.ids),
        ])

    @api.model
    def _wb_voip_kollegen(self, benutzer):
        """Return (sudo) those of ``benutzer`` who are callable colleagues of the current user.

        Same rules as the team overview: active internal VoIP users with an extension at the
        caller's PBX that share the active company, never the caller himself. Only name and
        extension are used.
        """
        return self.env['res.users'].sudo().search(
            Domain('id', 'in', benutzer.ids) & self._wb_voip_kollegen_domain(), order='name, id')

    @api.model
    def _wb_voip_kollegen_eintraege(self, benutzer, farbe):
        """Return entries of the callable colleagues among ``benutzer`` (order kept)."""
        kollegen = self._wb_voip_kollegen(benutzer)
        return [self._wb_voip_eintrag(
            art='kollege', name=k.name, farbe=farbe, kollege_user_id=k.id, ziel=k.wb_voip_sip_benutzer,
            nebenstelle=k.wb_voip_sip_benutzer, gueltig=True)
            for k in benutzer.sudo() if k in kollegen]

    def _wb_voip_eintraege(self):
        """Return the entries of these favourites for the current user; invalid targets never raise.

        Contacts are read with the user's rights (one search for all); colleagues only by
        name and extension, as in the team overview.
        """
        partner_ids = self.mapped('partner_id').ids
        lesbar = self.env['res.partner'].with_context(active_test=False).search([('id', 'in', partner_ids)])
        kollegen = self._wb_voip_kollegen(self.sudo().mapped('kollege_user_id'))
        # Ungültige Kollegen in einem Rutsch lesen (Hinweis je Favorit ohne weitere Abfragen)
        self.sudo().mapped('kollege_user_id').read(['active', 'wb_voip_anlage_id', 'wb_voip_sip_benutzer', 'name'])
        ergebnis = []
        for favorit in self:
            basis = {'id': favorit.id, 'art': favorit.art, 'farbe': favorit.farbe}
            if favorit.art == 'kontakt':
                ergebnis.append(self._wb_voip_kontakt_eintrag(favorit, lesbar, basis))
            elif favorit.art == 'kollege':
                ergebnis.append(self._wb_voip_kollege_eintrag(favorit, kollegen, basis))
            else:
                ergebnis.append(self._wb_voip_eintrag(
                    **basis, name=favorit.name or favorit.nummer, ziel=favorit.nummer or False,
                    gueltig=bool(favorit.nummer),
                    hinweis=False if favorit.nummer else self.env._("No number entered.")))
        return ergebnis

    def _wb_voip_kontakt_eintrag(self, favorit, lesbar, basis):
        # Ohne Leserecht weder Name noch Nummer des Kontakts preisgeben
        ersatz = favorit.name or self.env._("Contact")
        partner_id = favorit.sudo().partner_id
        if not partner_id:
            return self._wb_voip_eintrag(**basis, name=ersatz, hinweis=self.env._("The contact no longer exists."))
        partner = lesbar.filtered(lambda p: p.id == partner_id.id)
        if not partner:
            return self._wb_voip_eintrag(**basis, name=ersatz, hinweis=self.env._("You have no access to this contact."))
        name = favorit.name or partner.name or partner.display_name
        if not partner.active:
            return self._wb_voip_eintrag(**basis, name=name, partner_id=partner.id,
                                         hinweis=self.env._("The contact is archived."))
        nummer = self._wb_voip_waehlnummer(partner)
        return self._wb_voip_eintrag(
            **basis, name=name, partner_id=partner.id, ziel=nummer, gueltig=bool(nummer),
            hinweis=False if nummer else self.env._("The contact has no phone number."))

    def _wb_voip_kollege_eintrag(self, favorit, kollegen, basis):
        kollege = favorit.sudo().with_context(active_test=False).kollege_user_id
        if not kollege:
            return self._wb_voip_eintrag(**basis, name=favorit.name or self.env._("Colleague"),
                                         hinweis=self.env._("The colleague no longer exists."))
        name = favorit.name or kollege.name
        if kollege in kollegen:
            return self._wb_voip_eintrag(
                **basis, name=name, kollege_user_id=kollege.id, ziel=kollege.wb_voip_sip_benutzer,
                nebenstelle=kollege.wb_voip_sip_benutzer, gueltig=True)
        if not kollege.active:
            hinweis = self.env._("The colleague is deactivated.")
        elif not kollege.wb_voip_sip_benutzer or not kollege.has_group(GRUPPE_BENUTZER):
            hinweis = self.env._("The colleague has no extension.")
        elif kollege.wb_voip_anlage_id != self.env.user.sudo().wb_voip_anlage_id:
            hinweis = self.env._("The colleague uses another PBX.")
        else:
            hinweis = self.env._("The colleague is not in your company.")
        return self._wb_voip_eintrag(**basis, name=name, kollege_user_id=kollege.id, hinweis=hinweis)
