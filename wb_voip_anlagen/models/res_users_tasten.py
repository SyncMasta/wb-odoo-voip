import logging

from odoo import api, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.wb_license_client.models.wb_license_client import license_required
from odoo.addons.wb_voip.models import PRODUKT_CODE
from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

from ..tools import cache
from ..tools.adapter import AdapterFehler, AdapterNichtErreichbar

_logger = logging.getLogger(__name__)

# Fähigkeit des Adapters, die eine Taste der Art braucht
ART_FAEHIGKEIT = {
    'weiterleitung': 'weiterleitung',
    'anrufschutz': 'anrufschutz',
    'anrufbeantworter': 'anrufbeantworter',
}


class ResUsers(models.Model):
    """Quick keys of the softphone: state and switching through the adapter of the user's PBX."""

    _inherit = 'res.users'

    def _wb_voip_handy_normalisieren(self, vals, anlage):
        """Store a valid mobile in E.164 form; an invalid one stays for the constraint message."""
        if vals.get('wb_voip_handy'):
            land = anlage.sudo().country_id.code or 'DE'
            Taste = self.env['wb.voip.taste']
            if not Taste._ziel_pruefen(vals['wb_voip_handy'], land):
                vals['wb_voip_handy'] = Taste._ziel_e164(vals['wb_voip_handy'], land)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._wb_voip_anlagen_bereinigen(vals)
            self._wb_voip_handy_normalisieren(
                vals, self.env['wb.voip.anlage'].browse(self._wb_voip_wert(vals.get('wb_voip_anlage_id'))))
        return super().create(vals_list)

    def write(self, vals):
        if len(self) > 1 and vals.get('wb_voip_handy') and 'wb_voip_anlage_id' not in vals:
            # Die Normalform hängt vom Land der Anlage des jeweiligen Benutzers ab: je Datensatz schreiben
            ergebnis = True
            for benutzer in self:
                ergebnis = benutzer.write(dict(vals)) and ergebnis
            return ergebnis
        self._wb_voip_anlagen_bereinigen(vals)
        self._wb_voip_handy_normalisieren(vals, self.env['wb.voip.anlage'].browse(
            self._wb_voip_wert(vals['wb_voip_anlage_id'])) if 'wb_voip_anlage_id' in vals
            else self.sudo()[:1].wb_voip_anlage_id)
        return super().write(vals)

    @api.constrains('wb_voip_handy', 'wb_voip_anlage_id')
    def _check_wb_voip_handy(self):
        Taste = self.env['wb.voip.taste']
        for benutzer in self.sudo():
            if not benutzer.wb_voip_handy:
                continue
            fehler = Taste._ziel_pruefen(benutzer.wb_voip_handy, benutzer.wb_voip_anlage_id.country_id.code or 'DE')
            if fehler:
                raise ValidationError(fehler)

    # --- Schnelltasten ---
    # Alle Methoden wirken ausschließlich auf den angemeldeten Benutzer (`self.env.user`). Der Adapter
    # bekommt nur Anlage und Nebenstelle, die Administratoren gesetzt haben.

    def _wb_voip_tasten_texte(self):
        """Return the fixed user messages of the keys (translated); adapters may refine single texts."""
        _ = self.env._
        return {
            'allgemein': _("Quick keys are currently unavailable."),
            'handy': _("Please enter your mobile phone under My Preferences › Telephony."),
            'ab_token': _("Voicemail needs personal PBX access or approval – please ask an administrator."),
            'taste_fehlt': _("This key no longer exists."),
            'wunsch': _("Invalid requested state."),
            'nebenstelle': _("The extension does not exist on the PBX."),
            'ziel': _("No valid call forwarding target is set for this key."),
            'intern_unbekannt': _("Internal extension unknown – please ask the system administrators."),
            'intern_eigen': _("Your own extension cannot be the call forwarding target."),
            'ohne_adapter': _("Quick keys need an interface to your PBX – please ask the system administrators."),
            'unbestaetigt': _("Not confirmed by the PBX"),
            'nicht_verbunden': _("The feature code call did not connect."),
            'auftrag_ungueltig': _("This switching order is no longer valid."),
        }

    @api.model
    def _wb_voip_intern_pruefen(self, anlage, nebenstelle, ziel, eigene_kennung=None):
        """Return the message why ``ziel`` is no internal target for ``nebenstelle``, or ``False``.

        Order: own extension as entered (string), the additional targets the system administration
        listed at the PBX (ring groups, checked without asking the PBX), then extensions whose internal
        number is ``ziel`` (``_ist_intern`` of the adapter); never the own extension (loop, also
        compared with its internal number). Raises ``AdapterFehler`` if the PBX cannot be asked.
        """
        texte = self._wb_voip_tasten_texte()
        fehler = self.env['wb.voip.taste']._intern_format_fehler(ziel)
        if fehler:
            return fehler
        ziel = ziel.strip()
        if ziel == nebenstelle:
            return texte['intern_eigen']
        # Rufgruppen aus der Liste ohne Anlagenabfrage
        if ziel in anlage._wb_voip_interne_ziele_liste():
            return False
        adapter = anlage._wb_voip_adapter()
        if adapter is None or 'intern' not in adapter._faehigkeiten(anlage):
            return texte['intern_unbekannt']
        if eigene_kennung is None:
            eigene_kennung = adapter._nebenstelle_kennung(anlage, nebenstelle)
        if eigene_kennung is not None and ziel == adapter._interne_nummer(anlage, eigene_kennung):
            return texte['intern_eigen']
        if adapter._ist_intern(anlage, ziel) is not None:
            return False
        return texte['intern_unbekannt']

    @api.model
    def _wb_voip_tasten_leer(self, fehler=False):
        return {'verfuegbar': False, 'fehler': fehler, 'tasten': [], 'fremde_weiterleitung': False,
                'umgeleitet': False, 'hinweis': False}

    @api.model
    def _wb_voip_tasten_basis(self):
        """Return ``(user, PBX, extension)`` (sudo) of an internal user with extension, or ``None``."""
        benutzer = self.env.user.sudo()
        if benutzer.share:
            return None
        anlage = benutzer.wb_voip_anlage_id
        nebenstelle = (benutzer.wb_voip_nebenstelle or '').strip()
        if not (anlage and nebenstelle):
            return None
        return benutzer, anlage, nebenstelle

    @api.model
    def _wb_voip_tasten_kontext(self):
        """Return ``(user, PBX, extension)`` (sudo) or ``None`` if the user has no working keys.

        Working keys need an adapter that is switched on and reports capabilities (an adapter
        without its access data reports none).
        """
        basis = self._wb_voip_tasten_basis()
        if not basis:
            return None
        anlage = basis[1]
        adapter = anlage._wb_voip_adapter()
        if adapter is None or not anlage.adapter_aktiv or not adapter._faehigkeiten(anlage):
            return None
        return basis

    @api.model
    def _wb_voip_ohne_adapter(self):
        """True if the user has an extension, but the PBX has no installed adapter (grey keys with hint)."""
        basis = self._wb_voip_tasten_basis()
        return bool(basis) and basis[1]._wb_voip_adapter() is None

    @api.model
    def _wb_voip_tasten_sichtbar(self, anlage=None):
        """Return the active keys; forwarding keys with a fixed number need a valid target.

        With ``anlage``: only keys whose type the adapter of the PBX supports (without adapter all).
        """
        Taste = self.env['wb.voip.taste'].sudo()
        tasten = Taste.search([]).filtered(
            lambda t: t.art != 'weiterleitung' or t.ziel_art == 'handy'
            or (Taste._intern_gueltig(t.ziel) if t.ziel_art == 'intern' else Taste._ziel_gueltig(t.ziel)))
        adapter = anlage._wb_voip_adapter() if anlage else None
        if adapter is None:
            return tasten
        faehig = adapter._faehigkeiten(anlage)
        return tasten.filtered(lambda t: ART_FAEHIGKEIT[t.art] in faehig
                               and (t.art != 'weiterleitung' or t.ziel_art != 'intern' or 'intern' in faehig))

    @api.model
    def _wb_voip_tasten_grau(self, fehler):
        """Return the bar with all keys grey (``aktiv`` None) and ``fehler``; empty without keys."""
        try:
            kontext = self._wb_voip_tasten_kontext()
            if not kontext and not self._wb_voip_ohne_adapter():
                return self._wb_voip_tasten_leer()
            anlage = kontext[1] if kontext else None
            liste = [{'id': t.id, 'name': t.name, 'icon': t.icon or False, 'art': t.art, 'aktiv': None}
                     for t in self._wb_voip_tasten_sichtbar(anlage)]
        except Exception:  # noqa: BLE001 - Ersatzanzeige darf nie werfen
            _logger.exception("[wb_voip_anlagen] Schnelltasten: graue Ersatzanzeige fehlgeschlagen")
            return self._wb_voip_tasten_leer(fehler)
        return {'verfuegbar': True, 'fehler': fehler, 'tasten': liste, 'fremde_weiterleitung': False,
                'umgeleitet': False, 'hinweis': False}

    @api.model
    def _wb_voip_ab_passt(self, daten, taste):
        """Return True if the answering machine is on and in the mode of ``taste``.

        ``daten``: state from ``_ab_lesen`` of the adapter (``an``, ``sofort``, ``nach_rufzeit``,
        ``sekunden``).
        """
        if not daten.get('an'):
            return False
        if taste.ab_modus == 'nach_rufzeit':
            return (bool(daten.get('nach_rufzeit'))
                    and str(daten.get('sekunden')) == str(taste.ab_sekunden or 20))
        return bool(daten.get('sofort'))

    @api.model
    def _wb_voip_tasten_lesen(self):
        """Read the state fresh from the PBX; a failing part only greys its keys and sets ``fehler``."""
        kontext = self._wb_voip_tasten_kontext()
        if not kontext:
            if self._wb_voip_ohne_adapter():
                return self._wb_voip_tasten_grau(self._wb_voip_tasten_texte()['ohne_adapter'])
            return self._wb_voip_tasten_leer()
        benutzer, anlage, nebenstelle = kontext
        texte = self._wb_voip_tasten_texte()
        adapter = anlage._wb_voip_adapter()
        Taste = self.env['wb.voip.taste'].sudo()
        land = anlage.country_id.code or 'DE'
        tasten = self._wb_voip_tasten_sichtbar(anlage)
        arten = set(tasten.mapped('art'))
        fehler = []
        abbruch = []

        def versuch(funktion, *args):
            """Return ``(read, value)``; on a PBX error ``(False, None)`` and remember the message.

            If the PBX is not reachable, the remaining calls are skipped (each would wait for the time-out).
            """
            if abbruch:
                return False, None
            try:
                return True, funktion(*args)
            except UserError as exc:
                text = exc.args[0] if exc.args else texte['allgemein']
                if text not in fehler:
                    fehler.append(text)
                if isinstance(exc, AdapterNichtErreichbar):
                    abbruch.append(True)
                return False, None

        kennung_ok, kennung = versuch(adapter._nebenstelle_kennung, anlage, nebenstelle)
        if kennung_ok and kennung is None:
            return self._wb_voip_tasten_leer()  # Nebenstelle gibt es in dieser Anlage nicht
        # Eine fremd gesetzte Weiterleitung zeigen wir auch ohne Weiterleitungstaste
        fw_ok, ziel_ist = (versuch(adapter._weiterleitung_lesen, anlage, kennung)
                           if kennung_ok and 'weiterleitung' in adapter._faehigkeiten(anlage) else (False, None))
        dnd_ok, dnd = (versuch(adapter._anrufschutz_lesen, anlage, kennung)
                       if kennung_ok and 'anrufschutz' in arten else (False, None))
        ab_da, ab_daten = 'anrufbeantworter' in arten, None
        if ab_da:
            zugang_ok, zugang = versuch(adapter._ab_zugang, benutzer)
            if zugang_ok and zugang:
                ab_ok, daten = versuch(adapter._ab_lesen, anlage, zugang)
                ab_daten = daten if ab_ok else None
            elif zugang_ok and texte['ab_token'] not in fehler:
                fehler.append(texte['ab_token'])  # Hinweis steht schon vor dem Klick
        ab_sofort = ab_daten is not None and bool(ab_daten.get('an')) and bool(ab_daten.get('sofort'))
        liste = []
        passt = False
        for taste in tasten:
            if taste.art == 'weiterleitung':
                ziel = taste._ziel_fuer(benutzer)
                intern = taste.ziel_art == 'intern'
                if intern:
                    # Nebenstelle der eigenen Anlage oder gepflegte Rufgruppe, nie die eigene
                    pruef_ok, ziel_fehler = (versuch(self._wb_voip_intern_pruefen, anlage, nebenstelle, ziel,
                                                     kennung) if kennung_ok else (False, None))
                else:
                    pruef_ok = True
                    ziel_fehler = (texte['handy'] if taste.ziel_art == 'handy' and not ziel
                                   else Taste._ziel_pruefen(ziel, land))
                if ziel_fehler:
                    aktiv = None  # grau: kein Handy eingetragen oder Ziel nicht (mehr) erlaubt
                    if ziel_fehler not in fehler:
                        fehler.append(ziel_fehler)
                elif not (fw_ok and pruef_ok):
                    aktiv = None
                else:
                    gleich = (ziel_ist and (ziel_ist.strip() == ziel.strip() if intern
                                            else Taste._ziel_gleich(ziel, ziel_ist, land)))
                    aktiv = bool(ziel_ist and not passt and gleich)
                    passt = passt or aktiv
            elif taste.art == 'anrufschutz':
                aktiv = dnd if dnd_ok else None
            else:
                aktiv = None if ab_daten is None else self._wb_voip_ab_passt(ab_daten, taste)
            liste.append({'id': taste.id, 'name': taste.name, 'icon': taste.icon or False,
                          'art': taste.art, 'aktiv': aktiv})
        fremde = ziel_ist if (fw_ok and ziel_ist and not passt) else False
        return {
            'verfuegbar': True,
            'fehler': fehler[0] if fehler else False,
            'tasten': liste,
            'fremde_weiterleitung': fremde,
            # Der AB zählt nur, wenn er sofort annimmt (nicht „nach Rufzeit“)
            'umgeleitet': bool(fremde) or ab_sofort or any(
                t['aktiv'] for t in liste if t['art'] != 'anrufbeantworter'),
            # Anlage ohne Schnittstelle (Kennziffern): gezeigt wird der zuletzt geschaltete Zustand
            'hinweis': False if adapter._zustand_bestaetigt(anlage) else texte['unbestaetigt'],
        }

    @api.model
    def _wb_voip_tasten_senden(self, zustand):
        """Send the state (no credentials, URL or extension) to all tabs of the user; never raises."""
        try:
            self.env.user._bus_send('wb_voip/tasten', dict(zustand))
        except Exception:  # noqa: BLE001 - Zustand kommt trotzdem als Antwort an
            _logger.exception("[wb_voip_anlagen] Schnelltasten: Bus-Nachricht fehlgeschlagen")

    @api.model
    def _wb_voip_lizenz_meldung(self):
        """Return False with a valid licence, else the message for the grey bar."""
        try:
            info = self.env['wb.license.client'].check_license(PRODUKT_CODE)
            if info.is_valid:
                return False
            return info.user_message or self.env._("License missing or expired")
        except Exception:  # noqa: BLE001 - Lesen darf nie werfen
            _logger.exception("[wb_voip_anlagen] Lizenzprüfung für die Schnelltasten fehlgeschlagen")
            return self.env._("The license could not be checked.")

    @api.model
    @nur_voip_benutzer
    def wb_voip_tasten_zustand(self):
        """Return the key state of the current user, read fresh; never raises towards the browser.

        Without a valid licence the PBX is not asked: all keys grey with the licence message.
        """
        meldung = self._wb_voip_lizenz_meldung()
        if meldung:
            zustand = self._wb_voip_tasten_grau(meldung)
        else:
            schluessel = self._wb_voip_tasten_cache_schluessel()
            zustand = cache.tasten_cache_holen(schluessel) if schluessel else None
            if zustand is not None:
                return zustand  # höchstens 10 s alt: die Tabs holen nicht jeder die Anlage
            try:
                with self.env.cr.savepoint():
                    zustand = self._wb_voip_tasten_lesen()
                if schluessel:
                    cache.tasten_cache_setzen(schluessel, zustand)
            except Exception:  # noqa: BLE001
                _logger.exception("[wb_voip_anlagen] Schnelltasten: Zustand lesen fehlgeschlagen")
                zustand = self._wb_voip_tasten_grau(self._wb_voip_tasten_texte()['allgemein'])
        self._wb_voip_tasten_senden(zustand)
        return zustand

    @api.model
    def _wb_voip_tasten_cache_schluessel(self):
        """Return the cache key of the current user (database, user, PBX, write date) or ``None``.

        The write date of the PBX belongs to the key: a changed PBX (access data) never serves old states.
        """
        kontext = self._wb_voip_tasten_kontext()
        if not kontext:
            return None
        benutzer, anlage, _nebenstelle = kontext
        return (self.env.cr.dbname, benutzer.id, anlage.id, anlage.write_date)

    @api.model
    def _wb_voip_tasten_schalten(self, taste_id, an=None):
        """Switch a key. ``an`` None toggles; True/False establishes exactly that state.

        If the wished state is already there, nothing is sent, so a second tab or a double click
        does not switch back.
        """
        texte = self._wb_voip_tasten_texte()
        if an is not None and not isinstance(an, bool):
            raise AdapterFehler(texte['wunsch'])
        kontext = self._wb_voip_tasten_kontext()
        if not kontext:
            return
        benutzer, anlage, nebenstelle = kontext
        if type(taste_id) is not int or taste_id <= 0:
            raise AdapterFehler(texte['taste_fehlt'])
        taste = self.env['wb.voip.taste'].sudo().browse(taste_id).exists()
        if not taste or not taste.active:
            raise AdapterFehler(texte['taste_fehlt'])
        adapter = anlage._wb_voip_adapter()
        # Kann der Adapter diese Art nicht schalten, gibt es die Taste für diese Anlage nicht
        faehig = adapter._faehigkeiten(anlage)
        if ART_FAEHIGKEIT[taste.art] not in faehig or (taste.ziel_art == 'intern' and taste.art == 'weiterleitung'
                                                        and 'intern' not in faehig):
            raise AdapterFehler(texte['taste_fehlt'])
        if taste.art == 'anrufbeantworter':
            zugang = adapter._ab_zugang(benutzer)
            if not zugang:
                raise AdapterFehler(texte['ab_token'])
            daten = adapter._ab_lesen(anlage, zugang)
            ist = self._wb_voip_ab_passt(daten, taste)
            wunsch = (not ist) if an is None else an
            if wunsch and not ist:  # an bzw. in den Modus dieser Taste wechseln
                self._wb_voip_andere_aus(benutzer, anlage, nebenstelle, 'anrufbeantworter')
                adapter._ab_setzen(anlage, zugang, True, taste.ab_modus or 'sofort', taste.ab_sekunden or 20,
                                   daten=daten)
            elif not wunsch and daten.get('an'):  # aus, gleich in welchem Modus
                adapter._ab_setzen(anlage, zugang, False, 'sofort', 20, daten=daten)
            return
        kennung = adapter._nebenstelle_kennung(anlage, nebenstelle)
        if kennung is None:
            raise AdapterFehler(texte['nebenstelle'])
        if taste.art == 'anrufschutz':
            ist = adapter._anrufschutz_lesen(anlage, kennung)
            wunsch = (not ist) if an is None else an
            if wunsch != ist:
                if wunsch:
                    self._wb_voip_andere_aus(benutzer, anlage, nebenstelle, 'anrufschutz', kennung)
                adapter._anrufschutz_setzen(anlage, kennung, wunsch)
            return
        ziel = taste._ziel_fuer(benutzer)
        land = anlage.country_id.code or 'DE'
        if not ziel:
            raise AdapterFehler(texte['handy'] if taste.ziel_art == 'handy' else texte['ziel'])
        # Jedes Mal prüfen: ein vor der Regel gespeichertes Ziel darf nicht gewählt werden
        if taste.ziel_art == 'intern':
            ziel_fehler = self._wb_voip_intern_pruefen(anlage, nebenstelle, ziel, kennung)
        else:
            ziel_fehler = taste._ziel_pruefen(ziel, land)
        if ziel_fehler:
            raise AdapterFehler(ziel_fehler)
        aktuell = adapter._weiterleitung_lesen(anlage, kennung)
        if taste.ziel_art == 'intern':
            # Nebenstelle wie eingegeben wählen (geprüft: nur Ziffern), keine 00-/E.164-Umwandlung
            senden = ziel.strip()
            ist = bool(aktuell and aktuell.strip() == senden)
        else:
            # Nur die geprüfte Normalform wählen
            senden = taste._ziel_senden(taste._ziel_e164(ziel, land))
            ist = bool(aktuell and taste._ziel_gleich(ziel, aktuell, land))
        wunsch = (not ist) if an is None else an
        if wunsch and not ist:
            self._wb_voip_andere_aus(benutzer, anlage, nebenstelle, 'weiterleitung', kennung)
            adapter._weiterleitung_setzen(anlage, kennung, senden)
        elif ist and not wunsch:
            adapter._weiterleitung_setzen(anlage, kennung, None)

    @api.model
    def _wb_voip_andere_aus(self, benutzer, anlage, nebenstelle, art, kennung=None):
        """Answering machine, forwarding and do-not-disturb exclude each other.

        Before ``art`` is switched on, the other two are switched off (as far as the adapter
        supports them); the answering machine only with fitting access (otherwise it cannot be
        switched).
        """
        adapter = anlage._wb_voip_adapter()
        faehig = adapter._faehigkeiten(anlage)
        if art != 'anrufbeantworter' and 'anrufbeantworter' in faehig:
            zugang = adapter._ab_zugang(benutzer)
            if zugang:
                daten = adapter._ab_lesen(anlage, zugang)
                if daten.get('an'):
                    adapter._ab_setzen(anlage, zugang, False, 'sofort', 20, daten=daten)
        if kennung is None:
            kennung = adapter._nebenstelle_kennung(anlage, nebenstelle)
            if kennung is None:
                return
        if art != 'weiterleitung' and 'weiterleitung' in faehig and adapter._weiterleitung_lesen(anlage, kennung):
            adapter._weiterleitung_setzen(anlage, kennung, None)
        if art != 'anrufschutz' and 'anrufschutz' in faehig and adapter._anrufschutz_lesen(anlage, kennung):
            adapter._anrufschutz_setzen(anlage, kennung, False)

    @api.model
    def _wb_voip_weiterleitung_aus(self):
        kontext = self._wb_voip_tasten_kontext()
        if not kontext:
            return
        _benutzer, anlage, nebenstelle = kontext
        adapter = anlage._wb_voip_adapter()
        if 'weiterleitung' not in adapter._faehigkeiten(anlage):
            return
        kennung = adapter._nebenstelle_kennung(anlage, nebenstelle)
        if kennung is None:
            raise AdapterFehler(self._wb_voip_tasten_texte()['nebenstelle'])
        adapter._weiterleitung_setzen(anlage, kennung, None)

    @api.model
    def _wb_voip_tasten_nach_aktion(self, methode, *args):
        """Run the method ``methode`` of this model, then read and distribute the state.

        If the PBX is not reachable, it is not read again (another time-out): the bar stays grey
        with the message. An adapter without interface (feature codes) adds dial orders to the list
        in the context ``wb_voip_waehlauftrag``; after a successful switching they are stored and
        returned only to the calling browser as ``waehlen`` (``{'auftrag', 'nummern'}``), never on the bus.
        """
        texte = self._wb_voip_tasten_texte()
        fehler = False
        nicht_erreichbar = False
        auftrag = []
        waehlen = None
        # Schalten ändert den Zustand: der Zwischenspeicher gilt nicht mehr (auch bei Fehler)
        cache.tasten_cache_leeren(self.env.cr.dbname, self.env.uid)
        try:
            with self.env.cr.savepoint():
                getattr(self.with_context(wb_voip_waehlauftrag=auftrag), methode)(*args)
                if auftrag:
                    waehlen = self._wb_voip_waehlauftrag_merken(auftrag)
        except UserError as exc:
            fehler = exc.args[0] if exc.args else texte['allgemein']
            nicht_erreichbar = isinstance(exc, AdapterNichtErreichbar)
        except Exception:  # noqa: BLE001
            _logger.exception("[wb_voip_anlagen] Schnelltasten: Schalten fehlgeschlagen")
            fehler = texte['allgemein']
        if nicht_erreichbar:
            zustand = self._wb_voip_tasten_grau(fehler)
        else:
            try:
                with self.env.cr.savepoint():
                    zustand = self._wb_voip_tasten_lesen()
            except Exception:  # noqa: BLE001
                _logger.exception("[wb_voip_anlagen] Schnelltasten: Zustand lesen fehlgeschlagen")
                zustand = self._wb_voip_tasten_grau(texte['allgemein'])
            if fehler:
                zustand['fehler'] = fehler
        self._wb_voip_tasten_senden(zustand)
        if waehlen and not fehler:
            # nur für den aufrufenden Browser des eigenen Benutzers, nicht über den Bus
            return dict(zustand, waehlen=waehlen)
        return zustand

    @api.model
    def _wb_voip_waehlauftrag_merken(self, schritte):
        """Store the dial orders of the current user at the adapter; return ``{'auftrag', 'nummern'}``."""
        benutzer, anlage, _nebenstelle = self._wb_voip_tasten_kontext()
        kennwort = anlage._wb_voip_adapter()._waehlauftrag_merken(anlage, benutzer, schritte)
        return {'auftrag': kennwort, 'nummern': [schritt['nummer'] for schritt in schritte]}

    @api.model
    @nur_voip_benutzer
    @license_required(PRODUKT_CODE)
    def wb_voip_waehlauftrag_ergebnis(self, auftrag, gewaehlt):
        """Report how many feature codes of the order ``auftrag`` connected; return the new state.

        Only the own open order counts, once; the steps after the first failure are not applied
        (``gewaehlt`` = number of connected calls from the start).
        """
        texte = self._wb_voip_tasten_texte()
        cache.tasten_cache_leeren(self.env.cr.dbname, self.env.uid)
        kontext = self._wb_voip_tasten_kontext()
        fehler = texte['auftrag_ungueltig']
        if (kontext and isinstance(auftrag, str) and 0 < len(auftrag) <= 64
                and type(gewaehlt) is int and gewaehlt >= 0):
            benutzer, anlage, _nebenstelle = kontext
            adapter = anlage._wb_voip_adapter()
            if not adapter._zustand_bestaetigt(anlage):
                gueltig, anzahl = adapter._waehlauftrag_ergebnis(anlage, benutzer, auftrag, gewaehlt)
                if gueltig:
                    fehler = texte['nicht_verbunden'] if gewaehlt < anzahl else False
        try:
            with self.env.cr.savepoint():
                zustand = self._wb_voip_tasten_lesen()
        except Exception:  # noqa: BLE001
            _logger.exception("[wb_voip_anlagen] Schnelltasten: Zustand lesen fehlgeschlagen")
            zustand = self._wb_voip_tasten_grau(texte['allgemein'])
        if fehler:
            zustand['fehler'] = fehler
        self._wb_voip_tasten_senden(zustand)
        return zustand

    @api.model
    @nur_voip_benutzer
    @license_required(PRODUKT_CODE)
    def wb_voip_taste_schalten(self, taste_id, an=None):
        """Switch a key of the current user; return the new state.

        ``an``: wished state (True/False); None toggles. With an adapter without interface the
        answer carries ``waehlen``: the feature codes the softphone of this user dials.
        """
        return self._wb_voip_tasten_nach_aktion('_wb_voip_tasten_schalten', taste_id, an)

    @api.model
    @nur_voip_benutzer
    @license_required(PRODUKT_CODE)
    def wb_voip_weiterleitung_aus(self):
        """Switch off a forwarding that matches no key; return the new state."""
        return self._wb_voip_tasten_nach_aktion('_wb_voip_weiterleitung_aus')
