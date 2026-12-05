"""Flow editor and preview of call script versions (public RPC methods for the Owl editor)."""
import re

from odoo import models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import SQL

from odoo.addons.wb_voip.tools.lizenz import lizenz_erforderlich
from odoo.addons.wb_voip.models import PRODUKT_CODE as VOIP_CODE
from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

from . import PRODUKT_CODE
from .frage import MAX_OPTIONEN, TYPEN_MIT_OPTIONEN
from .lauf import _antwort_normalisieren, _id_pruefen
from ..tools import bedingung, hilfe, zeichen, zuordnung

GRUPPE_EDITOR = 'wb_voip_skript.group_editor'
# Vorläufige Ids neuer Datensätze aus dem Editor (z. B. „neu_3“)
NEU_ID = re.compile(r'neu_[0-9]{1,9}')
# Grenzen gegen übergroße Anfragen
MAX_SCHRITTE = 200
MAX_FRAGEN = 50
MAX_UEBERGAENGE = 30
MAX_EINWAENDE = 100
# Summe über alle Schritte (die Grenzen je Schritt allein ließen sehr große Fassungen zu)
MAX_FRAGEN_GESAMT = 1000
MAX_UEBERGAENGE_GESAMT = 1000
# Textlängen gemeinsam mit den Modell-Constraints (tools/zeichen.py)
MAX_NAME = zeichen.MAX_NAME
MAX_HTML = zeichen.MAX_HTML
MAX_KURZ = zeichen.MAX_KURZ
MAX_FRAGE_TEXT = zeichen.MAX_FRAGE_TEXT
MAX_POSITION = 100000

SCHRITT_FELDER = frozenset({
    'id', 'name', 'text', 'ist_ende', 'abschluss_vorschlag', 'standard_nachfolger_id',
    'sichtbar_wenn', 'pos_x', 'pos_y', 'fragen', 'uebergaenge'})
FRAGE_FELDER = frozenset({
    'id', 'key', 'text', 'typ', 'optionen', 'pflicht', 'sichtbar_wenn', 'besondere_kategorie',
    'ziel_modell', 'ziel_feld'})
UEBERGANG_FELDER = frozenset({'id', 'ziel_id', 'bedingung', 'knopf_text', 'pflicht_ignorieren'})
EINWAND_FELDER = frozenset({'id', 'name', 'antwort', 'sprung_id'})
OBERSTE_FELDER = frozenset({'stand', 'start_schritt_id', 'schritte', 'einwaende'})


class EditorKonflikt(UserError):
    """The editor works on an outdated draft (changed or published meanwhile); reloading helps."""


class _Eingabe:
    """Validation of the editor payload; every deviation raises ``UserError``."""

    def __init__(self, env):
        self.env = env

    def fehler(self):
        return UserError(self.env._("Invalid editor data."))

    def objekt(self, wert, felder):
        if not isinstance(wert, dict) or set(wert) != felder:
            raise self.fehler()
        return wert

    def liste(self, wert, maximum):
        if not isinstance(wert, list) or len(wert) > maximum:
            raise self.fehler()
        return wert

    def text(self, wert, maximum, pflicht=False, html=False):
        """Return ``wert`` as text; no control characters (plain texts: no bidi characters either)."""
        if wert is False or wert is None:
            wert = ''
        if not isinstance(wert, str) or len(wert) > maximum:
            raise self.fehler()
        if (zeichen.HTML_STEUERZEICHEN if html else zeichen.STEUERZEICHEN).search(wert):
            raise UserError(self.env._("Texts must not contain control characters."))
        if pflicht and not wert.strip():
            raise UserError(self.env._("Please fill in all names and texts."))
        return wert

    def optionen(self, typ, wert):
        """Return the options of a question (list of distinct texts, only for choice types)."""
        if typ not in TYPEN_MIT_OPTIONEN:
            if wert not in (None, False, []):
                raise self.fehler()
            return False
        if (not isinstance(wert, list) or not 1 <= len(wert) <= MAX_OPTIONEN
                or not all(isinstance(o, str) and o.strip() and len(o) <= bedingung.MAX_TEXT
                           for o in wert)
                or len(set(wert)) != len(wert)):
            raise UserError(self.env._(
                "A choice question needs 1 to %(max)s different options, each a text of at "
                "most %(laenge)s characters.", max=MAX_OPTIONEN, laenge=bedingung.MAX_TEXT))
        for option in wert:
            self.text(option, bedingung.MAX_TEXT)
        return wert

    def wahr(self, wert):
        if not isinstance(wert, bool):
            raise self.fehler()
        return wert

    def position(self, wert):
        if isinstance(wert, bool) or not isinstance(wert, int) or not 0 <= wert <= MAX_POSITION:
            raise self.fehler()
        return wert

    def ref(self, wert, leer_erlaubt=True):
        """Return an id (int) or a temporary id (``neu_<n>``); ``False`` for none."""
        if wert is False or wert is None:
            if not leer_erlaubt:
                raise self.fehler()
            return False
        if isinstance(wert, str):
            if not NEU_ID.fullmatch(wert):
                raise self.fehler()
            return wert
        return _id_pruefen(self.env, wert, pflicht=True)

    def bedingung(self, wert, keys):
        baum = bedingung.aus_feld(wert)
        try:
            bedingung.validieren(baum, keys)
        except ValidationError as fehler:
            raise UserError(bedingung.meldung(fehler, self.env)) from None
        return baum


class WbVoipSkriptFassungEditor(models.Model):
    _inherit = 'wb.voip.skript.fassung'

    # --- Rechte ---------------------------------------------------------------------------------

    def _editor_pruefen(self):
        """Raise ``AccessError`` unless the user is a script editor who may read this version."""
        self.ensure_one()
        if not self.env.user.has_group(GRUPPE_EDITOR):
            raise AccessError(self.env._("For call script editors only."))
        self.check_access('read')

    # --- Laden ----------------------------------------------------------------------------------

    def _editor_daten(self):
        """Return the version for the editor: steps with position, questions, transitions,
        objections, findings of the check and the fields questions may write to."""
        self.ensure_one()
        schritte = []
        for schritt in self.schritt_ids.sorted(lambda s: (s.sequence, s.id)):
            schritte.append({
                'id': schritt.id,
                'name': schritt.name,
                'text': str(schritt.text or ''),
                'ist_ende': schritt.ist_ende,
                'abschluss_vorschlag': schritt.abschluss_vorschlag or False,
                'standard_nachfolger_id': schritt.standard_nachfolger_id.id or False,
                'sichtbar_wenn': bedingung.aus_feld(schritt.sichtbar_wenn),
                'pos_x': schritt.pos_x,
                'pos_y': schritt.pos_y,
                'fragen': [{
                    'id': frage.id,
                    'key': frage.key,
                    'text': frage.text,
                    'typ': frage.typ,
                    'optionen': frage.optionen or None,
                    'pflicht': frage.pflicht,
                    'sichtbar_wenn': bedingung.aus_feld(frage.sichtbar_wenn),
                    'besondere_kategorie': frage.besondere_kategorie,
                    'ziel_modell': frage.ziel_modell or False,
                    'ziel_feld': frage.ziel_feld or False,
                } for frage in schritt.frage_ids.sorted(lambda f: (f.sequence, f.id))],
                'uebergaenge': [{
                    'id': uebergang.id,
                    'ziel_id': uebergang.ziel_id.id,
                    'bedingung': bedingung.aus_feld(uebergang.bedingung),
                    'knopf_text': uebergang.knopf_text or False,
                    'pflicht_ignorieren': uebergang.pflicht_ignorieren,
                } for uebergang in schritt.uebergang_ids.sorted(lambda u: (u.sequence, u.id))],
            })
        einwaende = [{
            'id': einwand.id,
            'name': einwand.name,
            'antwort': str(einwand.antwort or ''),
            'sprung_id': einwand.sprung_id.id or False,
        } for einwand in self.einwand_ids.sorted(lambda e: (e.sequence, e.id))]
        return {
            'fassung': {
                'id': self.id,
                'name': self.display_name,
                'zustand': self.zustand,
                'bearbeitbar': self.zustand == 'entwurf' and self.has_access('write'),
                'start_schritt_id': self.start_schritt_id.id or False,
                'stand': self._editor_stand(),
            },
            'schritte': schritte,
            'einwaende': einwaende,
            'befunde': self._befunde(),
            'felder': self._editor_felder(),
            'hilfe_url': hilfe.anleitung_url(self.env.lang),
        }

    def _editor_stand(self):
        """Return a token for the current content of the version (optimistic locking).

        Jede Inhaltsänderung erhöht ``inhalt_stand`` (``fassungen_sperren``, per SQL); gelesen
        ebenfalls per SQL, damit der Wert nicht aus dem Cache kommt.
        """
        self.flush_recordset()
        self.env.cr.execute(SQL(
            'SELECT inhalt_stand FROM wb_voip_skript_fassung WHERE id = %s', self.id))
        zeile = self.env.cr.fetchone()
        return str(zeile[0] or 0) if zeile else ''

    def _editor_felder(self):
        """Return the fields answers may be written to, per model, with the fitting question types."""
        felder = {}
        for modell in zuordnung.MODELLE:
            if modell not in self.env:
                felder[modell] = []
                continue
            liste = []
            for name, feld in sorted(self.env[modell]._fields.items()):
                if not zuordnung.erlaubt(self.env, modell, name):
                    continue
                typen = sorted(t for t, arten in zuordnung.FELDARTEN.items() if feld.type in arten)
                liste.append({'name': name, 'string': feld._description_string(self.env),
                              'typen': typen})
            felder[modell] = liste
        return felder

    @nur_voip_benutzer
    @lizenz_erforderlich(VOIP_CODE)
    @lizenz_erforderlich(PRODUKT_CODE)
    def wb_voip_skript_editor_laden(self):
        """Return the version for the flow editor (editors only), see ``_editor_daten``."""
        self._editor_pruefen()
        return self._editor_daten()

    # --- Speichern ------------------------------------------------------------------------------

    @nur_voip_benutzer
    @lizenz_erforderlich(VOIP_CODE)
    @lizenz_erforderlich(PRODUKT_CODE)
    def wb_voip_skript_editor_speichern(self, aenderungen):
        """Save the complete content of a draft as edited in the flow editor.

        :param aenderungen: ``{'start_schritt_id', 'schritte', 'einwaende'}`` with every step
            (including its ``fragen`` and ``uebergaenge``) and objection of the version, in display
            order. Existing records carry their id, new ones a temporary id ``neu_<n>``; records of
            the version that are missing are deleted. References may use both kinds of ids.
        :return: the saved version like ``wb_voip_skript_editor_laden`` plus ``ids`` (temporary id →
            new id)
        """
        self._editor_pruefen()
        self.check_access('write')
        # Wie beim Veröffentlichen: Fassung sperren, dann Zustand prüfen (kein Speichern in eine
        # gerade veröffentlichte Fassung)
        self.env.cr.execute(SQL(
            'SELECT id FROM wb_voip_skript_fassung WHERE id = %s FOR UPDATE', self.id))
        self.invalidate_recordset(['zustand'])
        if self.zustand != 'entwurf':
            raise EditorKonflikt(self.env._(
                "A published version of a call script cannot be changed. Create a new draft instead."))
        if not isinstance(aenderungen, dict) or not isinstance(aenderungen.get('stand'), str):
            raise _Eingabe(self.env).fehler()
        # Optimistische Sperre: nur auf den Stand speichern, den der Editor geladen hat
        if aenderungen['stand'] != self._editor_stand():
            raise EditorKonflikt(self.env._(
                "The draft has been changed in the meantime. Please reload it."))
        plan = self._editor_plan(aenderungen)
        ids = self._editor_anwenden(plan)
        daten = self._editor_daten()
        daten['ids'] = ids
        return daten

    def _editor_plan(self, aenderungen):
        """Validate the editor payload completely before anything is written."""
        eingabe = _Eingabe(self.env)
        eingabe.objekt(aenderungen, OBERSTE_FELDER)
        roh_schritte = eingabe.liste(aenderungen['schritte'], MAX_SCHRITTE)
        roh_einwaende = eingabe.liste(aenderungen['einwaende'], MAX_EINWAENDE)

        vorhanden = {
            'schritt': {s.id: s for s in self.schritt_ids},
            'frage': {f.id: f for f in self.schritt_ids.frage_ids},
            'uebergang': {u.id: u for u in self.schritt_ids.uebergang_ids},
            'einwand': {e.id: e for e in self.einwand_ids},
        }
        # Ids je Art (Schritt-, Frage-, … Ids überschneiden sich); vorläufige Ids über alle Arten
        gesehen = {art: set() for art in vorhanden}
        neu_gesehen = set()

        def eigene_id(art, wert):
            ref = eingabe.ref(wert, leer_erlaubt=False)
            if isinstance(ref, int):
                # Jede Id nur einmal; bestehende Ids nur aus dieser Fassung
                if ref in gesehen[art] or ref not in vorhanden[art]:
                    raise eingabe.fehler()
                gesehen[art].add(ref)
            else:
                if ref in neu_gesehen:
                    raise eingabe.fehler()
                neu_gesehen.add(ref)
            return ref

        schritte = []
        alle_keys = []
        for roh in roh_schritte:
            eingabe.objekt(roh, SCHRITT_FELDER)
            schritt = {'id': eigene_id('schritt', roh['id']), 'roh': roh}
            schritt['fragen'] = []
            for roh_frage in eingabe.liste(roh['fragen'], MAX_FRAGEN):
                eingabe.objekt(roh_frage, FRAGE_FELDER)
                frage_id = eigene_id('frage', roh_frage['id'])
                # Fragen wechseln den Schritt nicht (das Sperr-Mixin verbietet es ohnehin)
                if isinstance(frage_id, int) and vorhanden['frage'][frage_id].schritt_id.id != schritt['id']:
                    raise eingabe.fehler()
                key = eingabe.text(roh_frage['key'], 40, pflicht=True)
                alle_keys.append(key)
                schritt['fragen'].append({'id': frage_id, 'roh': roh_frage, 'key': key})
            schritt['uebergaenge'] = []
            for roh_uebergang in eingabe.liste(roh['uebergaenge'], MAX_UEBERGAENGE):
                eingabe.objekt(roh_uebergang, UEBERGANG_FELDER)
                uebergang_id = eigene_id('uebergang', roh_uebergang['id'])
                if (isinstance(uebergang_id, int)
                        and vorhanden['uebergang'][uebergang_id].schritt_id.id != schritt['id']):
                    raise eingabe.fehler()
                schritt['uebergaenge'].append({'id': uebergang_id, 'roh': roh_uebergang})
            schritte.append(schritt)
        if (len(alle_keys) > MAX_FRAGEN_GESAMT
                or sum(len(s['uebergaenge']) for s in schritte) > MAX_UEBERGAENGE_GESAMT):
            raise eingabe.fehler()
        if len(set(alle_keys)) != len(alle_keys):
            raise UserError(self.env._("Each question key may be used only once per version."))
        keys = set(alle_keys)
        schritt_refs = {schritt['id'] for schritt in schritte}

        def schritt_ref(wert, leer_erlaubt=True):
            ref = eingabe.ref(wert, leer_erlaubt=leer_erlaubt)
            if ref and ref not in schritt_refs:
                raise eingabe.fehler()
            return ref

        for schritt in schritte:
            roh = schritt['roh']
            nachfolger = schritt_ref(roh['standard_nachfolger_id'])
            if nachfolger and nachfolger == schritt['id']:
                raise UserError(self.env._("A step cannot be its own default next step."))
            schritt['vals'] = {
                'name': eingabe.text(roh['name'], MAX_NAME, pflicht=True),
                'text': eingabe.text(roh['text'], MAX_HTML, html=True),
                'ist_ende': eingabe.wahr(roh['ist_ende']),
                'abschluss_vorschlag': eingabe.text(roh['abschluss_vorschlag'], MAX_KURZ) or False,
                'sichtbar_wenn': eingabe.bedingung(roh['sichtbar_wenn'], keys),
                'pos_x': eingabe.position(roh['pos_x']),
                'pos_y': eingabe.position(roh['pos_y']),
            }
            schritt['nachfolger'] = nachfolger
            for frage in schritt['fragen']:
                frage['vals'] = self._editor_frage_vals(eingabe, frage['roh'], frage['key'], keys)
            for uebergang in schritt['uebergaenge']:
                roh_uebergang = uebergang['roh']
                uebergang['ziel'] = schritt_ref(roh_uebergang['ziel_id'], leer_erlaubt=False)
                uebergang['vals'] = {
                    'bedingung': eingabe.bedingung(roh_uebergang['bedingung'], keys),
                    'knopf_text': eingabe.text(roh_uebergang['knopf_text'], MAX_KURZ) or False,
                    'pflicht_ignorieren': eingabe.wahr(roh_uebergang['pflicht_ignorieren']),
                }

        einwaende = []
        for roh in roh_einwaende:
            eingabe.objekt(roh, EINWAND_FELDER)
            einwaende.append({
                'id': eigene_id('einwand', roh['id']),
                'sprung': schritt_ref(roh['sprung_id']),
                'vals': {
                    'name': eingabe.text(roh['name'], MAX_NAME, pflicht=True),
                    'antwort': eingabe.text(roh['antwort'], MAX_HTML, html=True),
                },
            })
        return {
            'start': schritt_ref(aenderungen['start_schritt_id']),
            'schritte': schritte,
            'einwaende': einwaende,
            'vorhanden': vorhanden,
            'gesehen': gesehen,
        }

    def _editor_frage_vals(self, eingabe, roh, key, keys):
        typ = roh['typ']
        # Erst Typ prüfen, dann vergleichen (Listen/Objekte sind nicht hashbar)
        if not isinstance(typ, str) or typ not in dict(
                self.env['wb.voip.skript.frage']._fields['typ'].selection):
            raise eingabe.fehler()
        optionen = eingabe.optionen(typ, roh['optionen'])
        ziel_modell = roh['ziel_modell'] or False
        if ziel_modell is not False and not isinstance(ziel_modell, str):
            raise eingabe.fehler()
        ziel_feld = eingabe.text(roh['ziel_feld'], zeichen.MAX_FELDNAME) or False
        besondere = eingabe.wahr(roh['besondere_kategorie'])
        if ziel_feld:
            if besondere:
                raise UserError(self.env._(
                    "Answers of special categories (Art. 9 GDPR) must not be written to a field."))
            if not zuordnung.erlaubt(self.env, ziel_modell, ziel_feld, typ):
                raise UserError(self.env._(
                    'The field "%(feld)s" cannot be used for this question.', feld=ziel_feld))
        elif ziel_modell not in (False, *zuordnung.MODELLE):
            raise eingabe.fehler()
        return {
            'key': key,
            'text': eingabe.text(roh['text'], MAX_FRAGE_TEXT, pflicht=True),
            'typ': typ,
            'optionen': optionen,
            'pflicht': eingabe.wahr(roh['pflicht']),
            'sichtbar_wenn': eingabe.bedingung(roh['sichtbar_wenn'], keys),
            'besondere_kategorie': besondere,
            'ziel_modell': ziel_modell,
            'ziel_feld': ziel_feld,
        }

    def _editor_anwenden(self, plan):
        """Write the validated plan (one transaction: any error rolls everything back)."""
        Schritt = self.env['wb.voip.skript.schritt']
        Frage = self.env['wb.voip.skript.frage']
        Uebergang = self.env['wb.voip.skript.uebergang']
        Einwand = self.env['wb.voip.skript.einwand']
        vorhanden, gesehen = plan['vorhanden'], plan['gesehen']

        def weg(art, modell):
            return modell.browse([i for i in vorhanden[art] if i not in gesehen[art]])

        # Inhalte zuerst löschen (frei werdende Keys). Schritte erst am Ende: ihr Löschen kaskadiert
        # auf Übergänge, die auf sie zeigen; gehaltene Übergänge sind bis dahin umgehängt
        weg('uebergang', Uebergang).unlink()
        weg('frage', Frage).unlink()
        weg('einwand', Einwand).unlink()

        neu = {}
        schritte = {}
        for reihe, schritt in enumerate(plan['schritte']):
            vals = dict(schritt['vals'], sequence=(reihe + 1) * 10)
            if isinstance(schritt['id'], int):
                datensatz = vorhanden['schritt'][schritt['id']]
                datensatz.write(vals)
            else:
                datensatz = Schritt.create(dict(vals, fassung_id=self.id))
                neu[schritt['id']] = datensatz.id
            schritte[schritt['id']] = datensatz

        def aufloesen(ref):
            return schritte[ref].id if ref else False

        for schritt in plan['schritte']:
            datensatz = schritte[schritt['id']]
            datensatz.write({'standard_nachfolger_id': aufloesen(schritt['nachfolger'])})
            for reihe, frage in enumerate(schritt['fragen']):
                vals = dict(frage['vals'], sequence=(reihe + 1) * 10)
                if isinstance(frage['id'], int):
                    vorhanden['frage'][frage['id']].write(vals)
                else:
                    neu[frage['id']] = Frage.create(dict(vals, schritt_id=datensatz.id)).id
            for reihe, uebergang in enumerate(schritt['uebergaenge']):
                vals = dict(uebergang['vals'], sequence=(reihe + 1) * 10,
                            ziel_id=aufloesen(uebergang['ziel']))
                if isinstance(uebergang['id'], int):
                    vorhanden['uebergang'][uebergang['id']].write(vals)
                else:
                    neu[uebergang['id']] = Uebergang.create(
                        dict(vals, schritt_id=datensatz.id)).id
        for reihe, einwand in enumerate(plan['einwaende']):
            vals = dict(einwand['vals'], sequence=(reihe + 1) * 10,
                        sprung_id=aufloesen(einwand['sprung']))
            if isinstance(einwand['id'], int):
                vorhanden['einwand'][einwand['id']].write(vals)
            else:
                neu[einwand['id']] = Einwand.create(dict(vals, fassung_id=self.id)).id
        self.write({'start_schritt_id': aufloesen(plan['start'])})
        weg('schritt', Schritt).unlink()
        return neu

    # --- Vorschau -------------------------------------------------------------------------------

    @nur_voip_benutzer
    @lizenz_erforderlich(VOIP_CODE)
    @lizenz_erforderlich(PRODUKT_CODE)
    def wb_voip_skript_vorschau(self, schritt_id, antworten, knopf_uebergang_id=False,
                                weiter=False):
        """Compute a step of a test run without storing anything (no run, no answers, no fields).

        The browser keeps path and answers. Published versions may be tested by every user who can
        read them, drafts only by editors.

        :param schritt_id: step to show (``False``: start step); with ``weiter`` the step that is left
        :param antworten: all answers of the test run so far ``{question key: value}``
        :param knopf_uebergang_id: pressed button transition (with ``weiter``)
        :param weiter: go on from ``schritt_id`` like "Next" in a real run
        :return: state dict like a run (``lauf_id`` is ``False``) plus ``vorschau.antworten`` (the
            answers after this step) and ``sprung_id`` for each objection
        """
        self.ensure_one()
        self.check_access('read')
        if self.zustand == 'entwurf':
            if not self.env.user.has_group(GRUPPE_EDITOR):
                raise AccessError(self.env._("For call script editors only."))
        elif self.zustand != 'veroeffentlicht':
            raise UserError(self.env._("Only the draft or the published version can be tested."))
        if not isinstance(weiter, bool):
            raise UserError(self.env._("Invalid request."))
        schritt_id = _id_pruefen(self.env, schritt_id)
        knopf_uebergang_id = _id_pruefen(self.env, knopf_uebergang_id)
        if schritt_id:
            schritt = self.schritt_ids.filtered(lambda s: s.id == schritt_id)
        else:
            schritt = self.start_schritt_id
        if not schritt:
            raise UserError(self.env._("The step was not found in this version."))

        fragen = self.schritt_ids.frage_ids
        nach_key = {frage.key: frage for frage in fragen}
        if not isinstance(antworten, dict) or len(antworten) > len(nach_key):
            raise UserError(self.env._("Invalid answers."))
        werte = {}
        for key, wert in antworten.items():
            frage = nach_key.get(key) if isinstance(key, str) else None
            if not frage:
                raise UserError(self.env._("Invalid answers."))
            try:
                normal = _antwort_normalisieren(frage, wert)
            except ValueError:
                raise UserError(self.env._(
                    'Invalid answer to the question "%(frage)s".', frage=frage.text)) from None
            if normal is not None:
                werte[key] = normal

        Lauf = self.env['wb.voip.skript.lauf']
        beendet = False
        if weiter:
            # Wie Weiter im echten Lauf (wb_voip_skript_weiter), nur ohne Speichern
            knopf = schritt.uebergang_ids.filtered(
                lambda u: u.id == knopf_uebergang_id and u.knopf_text)
            if knopf_uebergang_id and not knopf:
                raise UserError(self.env._("This button cannot be used in this step."))
            offen = []
            for frage in schritt.frage_ids.sorted(lambda f: (f.sequence, f.id)):
                if not Lauf._sichtbar(frage.sichtbar_wenn, werte):
                    werte.pop(frage.key, None)
                elif frage.pflicht and frage.key not in werte:
                    offen.append(frage.text)
            if offen and not knopf.pflicht_ignorieren:
                raise UserError(self.env._(
                    "Please answer the required questions: %(fragen)s", fragen=', '.join(offen)))
            ziel = Lauf._naechster_schritt(schritt, werte, knopf_uebergang_id)
            if ziel:
                schritt = ziel
            else:
                beendet = True

        # Ohne Vorgang und Kontakt: Platzhalter bleiben leer (außer {agent})
        daten = Lauf._schritt_daten(
            schritt, werte, werte, self.env['crm.lead'], self.env['res.partner'])
        einwaende = [
            {'id': e.id, 'name': e.name, 'antwort': str(e.antwort or ''),
             'sprung_id': e.sprung_id.id or False}
            for e in self.einwand_ids.sorted(lambda e: (e.sequence, e.id))
        ]
        return {
            'lauf_id': False,
            'beendet': beendet,
            'schritt': daten['schritt'],
            'einwaende': einwaende,
            'antworten_frueher': daten['antworten_frueher'],
            'antworten_unlesbar': [],
            'pflicht_offen': [],
            'kann_zurueck': False,
            'vorschau': {'antworten': werte},
        }


class WbVoipSkriptEditor(models.Model):
    _inherit = 'wb.voip.skript'

    @nur_voip_benutzer
    @lizenz_erforderlich(VOIP_CODE)
    @lizenz_erforderlich(PRODUKT_CODE)
    def action_ablauf_bearbeiten(self):
        """Open the flow editor on the draft of this script (created from the published version)."""
        self.ensure_one()
        if not self.env.user.has_group(GRUPPE_EDITOR):
            raise AccessError(self.env._("For call script editors only."))
        entwurf = self._entwurf_anlegen()
        return {
            'type': 'ir.actions.client',
            'tag': 'wb_voip_skript.editor',
            'name': self.name,
            'params': {'fassung_id': entwurf.id},
        }

    @nur_voip_benutzer
    def action_hilfe_oeffnen(self):
        """Open the online user guide in a new browser tab (language of the user)."""
        # Ohne Lizenzprüfung und ohne sudo: die Adresse ist fest und öffentlich
        return {
            'type': 'ir.actions.act_url',
            'url': hilfe.anleitung_url(self.env.lang),
            'target': 'new',
        }
