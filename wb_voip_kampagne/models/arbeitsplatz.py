import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from odoo import api, fields, models

from odoo.addons.wb_voip.tools.lizenz import lizenz_erforderlich
from odoo.addons.wb_voip.models import PRODUKT_CODE as VOIP_CODE
from odoo.addons.wb_voip.tools.rechte import nur_voip_benutzer

from . import PRODUKT_CODE
from .holen import NIE_ERLAUBT, _id_pruefen, _jetzt, _zeitzone
from .res_users import GRUPPE_AGENT
# Vorschau: so viele Karten zeigt der Arbeitsplatz; Kandidaten mehr, weil Python noch die Firmenregel
# der Einwilligung prüft
VORSCHAU_ANZAHL = 5
VORSCHAU_KANDIDATEN = 20
# Block im Anrufer-Fenster: höchstens so viele Einträge
BLOCK_MAX = 5
# Einträge, die im Anrufer-Fenster nicht mehr interessieren
NICHT_ZEIGEN = ('entfernt',)


def _benutzer_zeitzone(env):
    """Return the time zone of the current user (context, then user), else the company's."""
    name = env.context.get('tz') or env.user.tz
    if name:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return _zeitzone(env.company)


def _vorschau_name(lead):
    """Name of ``lead`` in the preview: contact, company or contact name, else a fixed text.

    Never the lead title: it is free text and may hint at special categories of personal data.
    """
    name = (lead.partner_id.display_name if lead.partner_id else False) or lead.partner_name or lead.contact_name
    return name or lead.env._("Unnamed lead")


class WbVoipKampagneEintragArbeitsplatz(models.Model):
    """Data for the workplace: own lists, preview of the queue and the agent's figures of the day."""

    _inherit = 'wb.voip.kampagne.eintrag'

    @api.model
    @nur_voip_benutzer
    @lizenz_erforderlich(VOIP_CODE)
    @lizenz_erforderlich(PRODUKT_CODE)
    def wb_voip_kampagne_listen(self):
        """Return the active lists the caller works on as agent.

        :return: ``[{id, name, modus, offen, gesperrt, mit_skript, abschluesse}]``; ``offen`` counts
            entries waiting in the pool, ``gesperrt`` entries currently locked by an agent,
            ``abschluesse`` the closing codes ``{id, name, code, folge, braucht_pflichtfragen}``
        """
        user = self.env.user
        if not user.has_group(GRUPPE_AGENT):
            return []
        # sudo: Listen über Teams ermittelt _agenten() genauer als die Datensatzregel (nur Agenten, aktive
        # Benutzer); hinaus gehen nur Name, Modus, Zahlen und Abschlusscodes der eigenen Listen
        listen = self.env['wb.voip.kampagne.liste'].sudo().search(
            [('active', '=', True), ('company_id', 'in', user.company_ids.ids)], order='name, id')
        listen = listen.filtered(lambda liste: user in liste._agenten())
        if not listen:
            return []
        zahlen = {}
        for liste, zustand, anzahl in self.sudo()._read_group(
                [('liste_id', 'in', listen.ids), ('zustand', 'in', ('offen', 'in_arbeit'))],
                ['liste_id', 'zustand'], ['__count']):
            zahlen[liste.id, zustand] = anzahl
        return [{
            'id': liste.id,
            'name': liste.name,
            'modus': liste.modus,
            'offen': zahlen.get((liste.id, 'offen'), 0),
            'gesperrt': zahlen.get((liste.id, 'in_arbeit'), 0),
            'mit_skript': bool(liste.skript_id.active and liste.skript_id.aktuelle_id),
            'abschluesse': [{
                'id': abschluss.id,
                'name': abschluss.name,
                'code': abschluss.code,
                'folge': abschluss.folge,
                'braucht_pflichtfragen': abschluss.braucht_pflichtfragen,
            } for abschluss in liste.abschluss_ids],
        } for liste in listen]

    @api.model
    @nur_voip_benutzer
    @lizenz_erforderlich(VOIP_CODE)
    @lizenz_erforderlich(PRODUKT_CODE)
    def wb_voip_kampagne_vorschau(self, liste_id):
        """Return the next cards of the list (at most 5) in fetch order, without locking any.

        Only what the agent could fetch (same conditions as ``wb_voip_kampagne_holen``) and only the
        name and the reason (``wiedervorlage`` due callback, ``neu``, ``erneut`` further attempt): no
        number, no free text, no consent text.
        """
        liste = self._liste_des_agenten(_id_pruefen(self.env, liste_id))
        erlaubte = liste._einwilligung_codes() - NIE_ERLAUBT
        if not erlaubte:
            return []
        # sudo (K38, K30-Ausnahme): der Agent sieht die Vorgänge erst mit der Sperre; oben ist geprüft,
        # dass er Agent dieser Liste ist. Gelesen wird ohne Sperre, hinaus gehen nur Name und Grund
        Eintrag = self.sudo()
        Eintrag._flushen()
        self.env.cr.execute(Eintrag._auswahl_sql(
            liste, _jetzt(), erlaubte, [], limit=VORSCHAU_KANDIDATEN, sperren=False))
        kandidaten = Eintrag.browse([zeile[0] for zeile in self.env.cr.fetchall()])
        vorschau = []
        for eintrag in kandidaten:
            if not eintrag.lead_id._wb_voip_einwilligung_ok(erlaubte):
                continue
            if eintrag.zustand == 'wiedervorlage':
                grund = 'wiedervorlage'
            else:
                grund = 'erneut' if eintrag.versuche else 'neu'
            vorschau.append({'name': _vorschau_name(eintrag.lead_id), 'grund': grund})
            if len(vorschau) == VORSCHAU_ANZAHL:
                break
        return vorschau

    @api.model
    @nur_voip_benutzer
    @lizenz_erforderlich(VOIP_CODE)
    @lizenz_erforderlich(PRODUKT_CODE)
    def wb_voip_kampagne_tag(self):
        """Return the caller's own figures of today (user's time zone): outgoing calls, reached, Ø duration.

        Counted from the caller's own outgoing call logs; the average duration (seconds, rounded) over
        reached calls with a duration.

        :return: ``{"anrufe": int, "erreicht": int, "dauer_s": int}``
        """
        zone = _benutzer_zeitzone(self.env)
        heute = _jetzt().replace(tzinfo=datetime.timezone.utc).astimezone(zone).date()
        beginn = datetime.datetime.combine(heute, datetime.time.min, tzinfo=zone)
        ende = beginn + datetime.timedelta(days=1)

        def utc(zeit):
            return zeit.astimezone(datetime.timezone.utc).replace(tzinfo=None)

        # Mit den Rechten des Aufrufers und ausdrücklich nur eigene (Administratoren sehen alle)
        protokolle = self.env['wb.voip.protokoll'].search_fetch([
            ('user_id', '=', self.env.uid), ('richtung', '=', 'ausgehend'),
            ('datum', '>=', utc(beginn)), ('datum', '<', utc(ende)),
        ], ['ergebnis', 'dauer_sek'])
        erreicht = protokolle.filtered(lambda p: p.ergebnis == 'erreicht')
        dauern = [p.dauer_sek for p in erreicht if p.dauer_sek and p.dauer_sek > 0]
        return {
            'anrufe': len(protokolle),
            'erreicht': len(erreicht),
            'dauer_s': round(sum(dauern) / len(dauern)) if dauern else 0,
        }


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    # begonnenes=True: nur lesend für das Anrufer-Fenster eines laufenden Anrufs, Leserecht am Vorgang
    # wird geprüft; startet nichts Neues
    @api.model
    @nur_voip_benutzer
    @lizenz_erforderlich(VOIP_CODE, begonnenes=True)
    @lizenz_erforderlich(PRODUKT_CODE, begonnenes=True)
    def wb_voip_kampagne_info(self, lead_id):
        """Return the call list entries of a lead the caller may read, for the caller window.

        :return: ``{"eintraege": [{liste, zustand, ansprechpartner}]}`` (list name, state label, name
            of the responsible agent, else of the first-contact agent), or ``False`` if the caller
            may not read the lead or it is on no list
        """
        lead_id = _id_pruefen(self.env, lead_id)
        lead = self.browse(lead_id).exists()
        if not lead or not lead.has_access('read'):
            return False
        eintraege = lead._wb_voip_kampagne_info_eintraege()
        return {'eintraege': eintraege} if eintraege else False

    @api.model
    @nur_voip_benutzer
    @lizenz_erforderlich(VOIP_CODE, begonnenes=True)
    @lizenz_erforderlich(PRODUKT_CODE, begonnenes=True)
    def wb_voip_kampagne_leiste(self, lead_id):
        """Return the call list for the bar on the opportunity form, or ``False``.

        Only if the caller holds the edit lock of an entry of this lead or has a due callback of
        it, in an active list he works on as agent. Anything else gives ``False`` and reveals
        nothing about the lead, its entries or other agents.

        :return: ``{"liste_id": int, "gesperrt": bool}`` (``gesperrt``: own edit lock; the bar
            then fetches it again, ruling K11)
        """
        lead_id = _id_pruefen(self.env, lead_id)
        user = self.env.user
        if not user.has_group(GRUPPE_AGENT):
            return False
        jetzt = _jetzt()
        # sudo: gesucht werden nur Einträge dieses Vorgangs mit Sperre oder fälliger Wiedervorlage des
        # Aufrufers; hinaus gehen nur die Listen-Id und ob er die Sperre hält
        eintraege = self.env['wb.voip.kampagne.eintrag'].sudo().search([
            ('lead_id', '=', lead_id), ('liste_id.active', '=', True),
            ('company_id', 'in', user.company_ids.ids),
            '|',
            '&', '&', ('zustand', '=', 'in_arbeit'), ('sperre_user_id', '=', user.id), ('sperre_bis', '>', jetzt),
            '&', '&', ('zustand', '=', 'wiedervorlage'), ('zustaendig_id', '=', user.id),
            ('wiedervorlage_am', '<=', jetzt),
        ], order='id')
        eintraege = eintraege.filtered(lambda eintrag: user in eintrag.liste_id._agenten())
        gesperrt = eintraege.filtered(lambda eintrag: eintrag.zustand == 'in_arbeit')
        eintrag = (gesperrt or eintraege)[:1]
        if not eintrag:
            return False
        return {'liste_id': eintrag.liste_id.id, 'gesperrt': bool(gesperrt)}

    def _wb_voip_kampagne_info_eintraege(self):
        """Return list name, state and contact person of each entry of this lead (caller may read it).

        Callers check the read access on the lead first. Entries of inactive lists, removed entries
        and lists of other companies of the user are left out.
        """
        self.ensure_one()
        # sudo: Leserecht am Vorgang ist vom Aufrufer geprüft; Einträge, Listen und Agenten liest der
        # Server, hinaus gehen nur Listenname, Zustand und Name des Ansprechpartners (keine Nummer, Notiz)
        eintraege = self.env['wb.voip.kampagne.eintrag'].sudo().search([
            ('lead_id', '=', self.id), ('zustand', 'not in', NICHT_ZEIGEN), ('liste_id.active', '=', True),
            ('company_id', 'in', self.env.user.company_ids.ids)], order='id')
        zustaende = dict(eintraege._fields['zustand']._description_selection(self.env))
        erstkontakt = self.sudo().wb_voip_erstkontakt_id
        return [{
            'liste': eintrag.liste_id.name,
            'zustand': zustaende.get(eintrag.zustand, ''),
            'ansprechpartner': (eintrag.zustaendig_id or erstkontakt).name or False,
        } for eintrag in eintraege]


class WbVoipLayoutBlock(models.Model):
    _inherit = 'wb.voip.layout.block'

    # Ohne dieses Modul gibt es die Blockart nicht mehr: ihre Blöcke werden mit gelöscht
    art = fields.Selection(
        selection_add=[('listeneintrag', 'Call list entry')], ondelete={'listeneintrag': 'cascade'})


class WbVoipLayout(models.Model):
    _inherit = 'wb.voip.layout'

    @api.model
    def _wb_voip_erlaubte_arten(self):
        """Allow the block "Call list entry" in the caller window."""
        arten = super()._wb_voip_erlaubte_arten()
        arten['anrufer_fenster'] += ('listeneintrag',)
        return arten

    @api.model
    def _wb_voip_block_daten_listeneintrag(self, anruf, block, partner):
        """Return the call list entries of leads with the number of the caller's own call.

        Runs as the caller (hook contract, never sudo): only leads the caller may read count, and of
        their entries only list, state and contact person (see ``_wb_voip_kampagne_info_eintraege``).
        Empty in the designer preview (no call).
        """
        if self.env.su or not anruf:
            return []
        # Nummer des eigenen Anrufs (Vertrag des Hooks: ``anruf`` ist der Anruf des Aufrufers)
        nummer = anruf.sudo().nummer_e164
        if not nummer:
            return []
        # sudo: Suche über alle Listen nach der Nummer; welche Vorgänge zählen, entscheidet unten das
        # Leserecht des Aufrufers
        lead_ids = self.env['wb.voip.kampagne.eintrag'].sudo().search([
            ('nummer_e164', '=', nummer), ('zustand', 'not in', NICHT_ZEIGEN), ('liste_id.active', '=', True),
            ('company_id', 'in', self.env.user.company_ids.ids)], order='id').lead_id.ids
        ergebnis = []
        for lead in self.env['crm.lead'].browse(lead_ids):
            if not lead.has_access('read'):
                continue
            ergebnis.extend(lead._wb_voip_kampagne_info_eintraege())
            if len(ergebnis) >= BLOCK_MAX:
                break
        return ergebnis[:BLOCK_MAX]

