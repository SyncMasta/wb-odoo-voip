import hashlib
import hmac
import secrets
from datetime import timedelta

from odoo import fields, models

from ..tools.adapter import AdapterFehler
from .wb_voip_anlage import KZ_FELDER, KZ_MUSTER, KZ_PLATZHALTER

# Kontextschlüssel, unter dem der Kern die Wählaufträge eines Schaltvorgangs sammelt
KONTEXT_AUFTRAG = 'wb_voip_waehlauftrag'
# So lange darf der Browser nach dem Schalten melden, was er gewählt hat (je Code höchstens 10 s)
AUFTRAG_GUELTIG = timedelta(minutes=2)
# Höchstlänge eines fertigen Wählstrings (wie im Browser geprüft)
NUMMER_MAX = 64


class WbVoipKennziffernVorlage(models.Model):
    """Feature codes of one PBX type from the manufacturer's documentation (``data/kennziffern_vorlagen.xml``)."""

    _name = 'wb.voip.kennziffern.vorlage'
    _description = 'Feature code template'
    _order = 'sequence, name'

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    quelle = fields.Char(string='Source', help="Manufacturer documentation the codes come from.")
    kz_weiterleitung_an = fields.Char(string='Code: forwarding on')
    kz_weiterleitung_aus = fields.Char(string='Code: forwarding off')
    kz_anrufschutz_an = fields.Char(string='Code: do not disturb on')
    kz_anrufschutz_aus = fields.Char(string='Code: do not disturb off')
    kz_ab_an = fields.Char(string='Code: voicemail on')
    kz_ab_aus = fields.Char(string='Code: voicemail off')


class WbVoipKennziffernZustand(models.Model):
    """Last switched state of the feature-code keys per user and PBX, plus the open switching order.

    The PBX never reports the state; this is what the softphone dialled successfully. Only the
    server writes it (sudo); no access rights for users.
    """

    _name = 'wb.voip.kennziffern.zustand'
    _description = 'Feature code state'

    user_id = fields.Many2one('res.users', string='User', required=True, ondelete='cascade', index=True)
    anlage_id = fields.Many2one('wb.voip.anlage', string='PBX', required=True, ondelete='cascade')
    weiterleitung = fields.Char(string='Forwarding target', help="Forwarding target as dialled (digits), empty = off.")
    anrufschutz = fields.Boolean(string='Do not disturb')
    ab_an = fields.Boolean(string='Voicemail on')
    ab_modus = fields.Char(string='Voicemail mode')
    ab_sekunden = fields.Integer(string='Voicemail ring time')
    # Offener Auftrag: nur der Hash des Kennworts wird gespeichert
    auftrag_hash = fields.Char(string='Order key (hash)')
    auftrag_zeit = fields.Datetime(string='Order time')
    auftrag_schritte = fields.Json(string='Order steps')

    _eindeutig = models.UniqueIndex('(user_id, anlage_id)')


class WbVoipAdapterKennziffern(models.AbstractModel):
    """Built-in adapter for PBXs without interface: the softphone dials feature codes.

    Capabilities follow the codes maintained at the PBX (on and off code per feature). Switching
    does not reach the PBX from the server: every ``_..._setzen`` adds one dial order to the list
    the core passes in the context (``wb_voip_waehlauftrag``); the browser dials them as short calls
    and reports how many connected (``_waehlauftrag_ergebnis``). The state is the last successfully
    dialled one and is shown as not confirmed by the PBX.
    """

    _name = 'wb.voip.adapter.kennziffern'
    _inherit = ['wb.voip.adapter']
    _description = 'PBX adapter: feature codes'

    # --- Hilfen ---

    def _codes(self, anlage):
        anlage = anlage.sudo()
        if anlage.adapter_typ != 'kennziffern':
            return {}
        return {art: (anlage[an], anlage[aus]) for art, (an, aus) in KZ_FELDER.items()}

    def _benutzer(self, anlage, kennung):
        """Return the user (sudo) with extension ``kennung`` on ``anlage`` (unique per PBX)."""
        return self.env['res.users'].sudo().search(
            [('wb_voip_anlage_id', '=', anlage.id), ('wb_voip_nebenstelle', '=', kennung)], limit=1)

    def _zustand(self, anlage, user):
        Zustand = self.env['wb.voip.kennziffern.zustand'].sudo()
        return Zustand.search([('user_id', '=', user.id), ('anlage_id', '=', anlage.id)], limit=1)

    def _zustand_holen(self, anlage, user):
        return self._zustand(anlage, user) or self.env['wb.voip.kennziffern.zustand'].sudo().create(
            {'user_id': user.id, 'anlage_id': anlage.id})

    def _ziel_fuer_code(self, anlage, ziel):
        """Return ``ziel`` (digits, external numbers in 00 form) in the dial format of the PBX.

        A code cannot carry a ``+``: 'E.164 with +' dials the 00 form. 'National with trunk
        prefix': numbers of the own country nationally, other countries with 00, both after the
        trunk prefix; internal numbers (no leading 0) unchanged.
        """
        anlage = anlage.sudo()
        ziel = ''.join(ch for ch in (ziel or '') if ch.isdigit())
        if anlage.waehlformat != 'national' or not ziel.startswith('0'):
            return ziel
        amt = anlage.amtsholung or ''
        land = str(anlage.country_id.phone_code or '')
        if land and ziel.startswith('00' + land):
            return amt + '0' + ziel[2 + len(land):]
        return amt + ziel

    def _auftrag_anhaengen(self, art, nummer, wert):
        auftrag = self.env.context.get(KONTEXT_AUFTRAG)
        if not isinstance(auftrag, list):
            raise AdapterFehler(self.env._("Feature codes can only be switched from the softphone."))
        # Der fertige Wählstring ist nie eine gewöhnliche Rufnummer: erneut prüfen, bevor ihn ein Browser bekommt
        if not (isinstance(nummer, str) and len(nummer) <= NUMMER_MAX and KZ_MUSTER.fullmatch(nummer)):
            raise AdapterFehler(self.env._("The feature code is not valid for dialling."))
        auftrag.append({'nummer': nummer, 'art': art, 'wert': wert})

    def _code(self, anlage, art, an):
        code = self._codes(anlage).get(art, (False, False))[0 if an else 1]
        if not code:
            raise AdapterFehler(self.env._("No feature code is set for this key."))
        return code

    # --- Vertrag ---

    def _faehigkeiten(self, anlage):
        return {art for art, (an, aus) in self._codes(anlage).items() if an and aus}

    def _verbindung_testen(self, anlage):
        return self.env._("Feature codes are dialled by the softphone; there is no connection to test.")

    def _nebenstelle_kennung(self, anlage, nebenstelle):
        return (nebenstelle or '').strip() or None

    def _weiterleitung_lesen(self, anlage, kennung):
        return self._zustand(anlage, self._benutzer(anlage, kennung)).weiterleitung or None

    def _weiterleitung_setzen(self, anlage, kennung, ziel):
        if ziel:
            nummer = self._code(anlage, 'weiterleitung', True).replace(
                KZ_PLATZHALTER, self._ziel_fuer_code(anlage, ziel))
            self._auftrag_anhaengen('weiterleitung', nummer, ziel)
        else:
            self._auftrag_anhaengen('weiterleitung', self._code(anlage, 'weiterleitung', False), False)

    def _anrufschutz_lesen(self, anlage, kennung):
        return bool(self._zustand(anlage, self._benutzer(anlage, kennung)).anrufschutz)

    def _anrufschutz_setzen(self, anlage, kennung, an):
        self._auftrag_anhaengen('anrufschutz', self._code(anlage, 'anrufschutz', an), bool(an))

    def _ab_zugang(self, user):
        # Der „Zugang“ ist nur der Benutzer selbst: Codes wählt sein eigenes Softphone
        return user.id or None

    def _ab_lesen(self, anlage, zugang):
        zustand = self._zustand(anlage, self.env['res.users'].sudo().browse(zugang))
        nach_rufzeit = zustand.ab_modus == 'nach_rufzeit'
        return {'an': bool(zustand.ab_an), 'sofort': not nach_rufzeit, 'nach_rufzeit': nach_rufzeit,
                'sekunden': str(zustand.ab_sekunden or 20)}

    def _ab_setzen(self, anlage, zugang, an, modus, sekunden, daten=None):
        # Die Codes kennen keine Rufzeit: Modus und Sekunden der Taste werden nur für die Anzeige gemerkt
        self._auftrag_anhaengen('anrufbeantworter', self._code(anlage, 'anrufbeantworter', an),
                                {'an': bool(an), 'modus': modus or 'sofort', 'sekunden': int(sekunden or 20)})

    def _zustand_bestaetigt(self, anlage):
        return False

    def _waehlauftrag_merken(self, anlage, user, schritte):
        """Store the open order and return its random key.

        While a fresh order of the user is still open (being dialled, at most ``AUFTRAG_GUELTIG``), a new
        one is refused: replacing it would make the result of the first order invalid although the
        PBX may already have switched. The row is locked so that two parallel requests cannot both pass.
        """
        zustand = self._zustand_holen(anlage, user)
        self.env.cr.execute('SELECT id FROM wb_voip_kennziffern_zustand WHERE id = %s FOR UPDATE', [zustand.id])
        zustand.invalidate_recordset()
        if (zustand.auftrag_hash and zustand.auftrag_zeit
                and fields.Datetime.now() - zustand.auftrag_zeit <= AUFTRAG_GUELTIG):
            raise AdapterFehler(self.env._("A feature code is still being dialled – please wait a moment."))
        kennwort = secrets.token_urlsafe(24)
        zustand.write({
            'auftrag_hash': hashlib.sha256(kennwort.encode()).hexdigest(),
            'auftrag_zeit': fields.Datetime.now(),
            'auftrag_schritte': [{'art': s['art'], 'wert': s['wert']} for s in schritte],
        })
        return kennwort

    def _waehlauftrag_ergebnis(self, anlage, user, kennwort, gewaehlt):
        """Apply the first ``gewaehlt`` steps of the open order; return ``(valid, number of steps)``.

        The order is valid once, only for its user and only for ``AUFTRAG_GUELTIG``.
        """
        zustand = self._zustand(anlage, user)
        if not zustand or not zustand.auftrag_hash or not zustand.auftrag_zeit:
            return False, 0
        gleich = hmac.compare_digest(zustand.auftrag_hash, hashlib.sha256(kennwort.encode()).hexdigest())
        schritte = zustand.auftrag_schritte or []
        frisch = fields.Datetime.now() - zustand.auftrag_zeit <= AUFTRAG_GUELTIG
        if not gleich:
            return False, 0
        werte = {'auftrag_hash': False, 'auftrag_zeit': False, 'auftrag_schritte': False}
        if not frisch or gewaehlt > len(schritte):
            zustand.write(werte)
            return False, len(schritte)
        for schritt in schritte[:gewaehlt]:
            if schritt['art'] == 'weiterleitung':
                werte['weiterleitung'] = schritt['wert'] or False
            elif schritt['art'] == 'anrufschutz':
                werte['anrufschutz'] = bool(schritt['wert'])
            else:
                ab = schritt['wert'] or {}
                werte['ab_an'] = bool(ab.get('an'))
                if ab.get('an'):
                    werte['ab_modus'] = ab.get('modus') or 'sofort'
                    werte['ab_sekunden'] = int(ab.get('sekunden') or 20)
        zustand.write(werte)
        return True, len(schritte)
