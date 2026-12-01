"""REST client for the Ansitel PBX.

``_aufruf`` is the only place that talks to the network. The token and the
URL stay on the server; error messages and logs never contain them.
"""
import functools
import hashlib
import logging
import time  # noqa: F401 - Tests ersetzen ``ansitel_api.time.monotonic``
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from cryptography.fernet import InvalidToken

from odoo import models

from odoo.addons.wb_voip.tools import geheimnis
from odoo.addons.wb_voip_anlagen.tools.adapter import (
    WEITERLEITUNG, WIEDERHOLBAR, AdapterFehler, AdapterNichtErreichbar, AdapterZuVieleAnfragen)
# Gemeinsame Zwischenspeicher der Adapter; unter den bisherigen Namen weiter erreichbar
from odoo.addons.wb_voip_anlagen.tools.cache import (  # noqa: F401
    _PEER_CACHE, PEER_CACHE_SEKUNDEN, cache_leeren, cache_setzen, peer_cache_holen)

from ..tools.adresse import url_ist_https

_logger = logging.getLogger(__name__)

TIMEOUT = 10  # seconds
# Anrufliste (getcdr): höchstens so viele Zeilen je Abruf (Obergrenze der Anlage), geblättert wird
# über ``linepos``; mehr als CDR_MAX_SEITEN Seiten je Fenster gelten als Fehler (Endlosschleife)
CDR_SEITE = 1000
CDR_MAX_SEITEN = 50
CDR_FORMAT = '%Y-%m-%d %H:%M:%S'
# Nur diese Kanaltechniken sind Geräte (Telefone); andere (IAX2, DAHDI …) nennen kein Gerät
GERAETE_TECHNIK = ('PJSIP', 'SIP')
# Unterdrückte Rufnummer in der Anrufliste
OHNE_NUMMER = ('anonymous', 'unknown', 'restricted')
# Anwendungen, mit denen ein Gerät einen Anruf annimmt: direkt (Dial) oder als Mitglied einer
# Warteschlange (Queue); der Antwortzweig der Warteschlange selbst hat keinen Zielkanal
ANNAHME_APPS = ('Dial', 'Queue')
# Höchstlänge der ``linkedid`` (fremde Daten)
MAX_LINKEDID = 128
# Alle Fähigkeiten der Ansitel-Schnittstelle (Vertrag ``wb.voip.adapter``)
FAEHIGKEITEN = frozenset({'weiterleitung', 'anrufschutz', 'anrufbeantworter', 'geraete', 'anrufliste', 'intern'})
# Schlüssel des Peer-Caches: (database, 'getpeer', PBX id, URL, hash) -> peers als Tupel aus
# Kennung, Name und interner Nummer; der Hash aus Token-Chiffrat und Schreibdatum macht einen
# Tokenwechsel in allen Workern wirksam. Weder Schlüssel noch Werte enthalten den Token.


class AnsitelFehler(AdapterFehler):
    """PBX not reachable or refuses; the message is safe to show (no token, no URL)."""


class AntwortFormFehler(Exception):
    """The PBX answered with an unexpected shape (internal, becomes ``AnsitelFehler``)."""


class AnsitelZuVieleAnrufe(AnsitelFehler, AdapterZuVieleAnfragen):
    """``getcdr`` needs more than ``CDR_MAX_SEITEN`` pages for the window (caller may shrink it)."""


class AnsitelNichtErreichbar(AnsitelFehler, AdapterNichtErreichbar):
    """PBX not reachable (network error, time-out, server error): further calls would only wait."""


def _robust(methode):
    """Turn unexpected answer shapes into ``AnsitelFehler``.

    Only ``AntwortFormFehler`` (explicit shape checks), ``KeyError`` and ``ValueError`` (missing
    keys, unparsable values) count; programming errors (``AttributeError``, ``TypeError`` ...)
    propagate.
    """
    @functools.wraps(methode)
    def huelle(self, *args, **kwargs):
        try:
            return methode(self, *args, **kwargs)
        except (AntwortFormFehler, KeyError, ValueError) as exc:
            _logger.warning("[wb_voip_ansitel] %s: unerwartete Antwort (%s)", methode.__name__, type(exc).__name__)
        # außerhalb des except-Blocks: keine verkettete Ausnahme mit Antwortinhalt
        raise AnsitelFehler(self.env._("Ansitel sent an unintelligible response."))
    return huelle


def _anlage_hash(anlage):
    """Short hash of the token ciphertext and the write date (never the plain token)."""
    anlage = anlage.sudo()
    roh = f'{anlage.ansitel_token_enc or ""}|{anlage.write_date or ""}'
    return hashlib.sha256(roh.encode()).hexdigest()[:16]


def _ganzzahl(wert):
    """Return a number of the call list (the PBX sends text); unreadable counts as 0."""
    try:
        return max(int(wert or 0), 0)
    except (TypeError, ValueError):
        return 0


def zweig_ende(zweig):
    """End of a CDR leg (UTC): start plus total duration.

    The PBX writes a leg only when it hangs up, so "group finished" depends on this end,
    not on ``calldate``.
    """
    return zweig['zeit_utc'] + timedelta(seconds=_ganzzahl(zweig.get('duration')))


def _annahmezeit(zweig):
    """Answer time of a leg (UTC): start plus ringing time (``duration`` − ``billsec``)."""
    klingeln = max(_ganzzahl(zweig.get('duration')) - _ganzzahl(zweig.get('billsec')), 0)
    return zweig['zeit_utc'] + timedelta(seconds=klingeln)


class WbVoipAnsitel(models.AbstractModel):
    """Ansitel REST client; implements the adapter contract ``wb.voip.adapter``."""

    _name = 'wb.voip.ansitel'
    _inherit = ['wb.voip.adapter']
    _description = 'Ansitel REST client'

    def _token_lesen(self, anlage):
        """Return the central token of ``anlage`` in plain text or ``None`` if none is stored."""
        return self._entschluesseln(anlage.sudo().ansitel_token_enc)

    def _entschluesseln(self, chiffrat):
        """Return the plain text of a stored token ciphertext or ``None`` if empty."""
        if not chiffrat:
            return None
        fernet = geheimnis.pruefen(self.env)
        try:
            return fernet.decrypt(chiffrat.encode()).decode()
        except (InvalidToken, ValueError, TypeError):
            pass  # Inhalt nie ausgeben
        raise AnsitelFehler(self.env._("Ansitel token unreadable, please enter it again."))

    def _aufruf(self, anlage, aktion, token=None, **werte):
        """POST ``{token, action, ...}`` to the REST URL of ``anlage``; return the JSON answer (dict).

        ``token`` overrides the central token (personal token). Raises ``AnsitelFehler``
        for every failure; the message contains neither token nor URL.
        """
        anlage = anlage.sudo()
        url = (anlage.ansitel_api_url or '').strip()
        if not (anlage._ansitel_aktiv() and url):
            raise AnsitelFehler(self.env._("Ansitel is not set up."))
        # Nur https: auch Bestandsdaten, die am Feld vorbei geschrieben wurden
        if not url_ist_https(url):
            raise AnsitelFehler(self.env._("Ansitel is not set up."))
        token = token or self._token_lesen(anlage)
        if not token:
            raise AnsitelFehler(self.env._("Ansitel is not set up."))

        nutzdaten = {**werte, 'token': token, 'action': aktion}
        nicht_erreichbar = self.env._("Ansitel is unreachable.")
        fehler = None
        daten = None
        try:
            # Keine Umgebungs-Proxys, -CA-Pakete oder .netrc; Zertifikat wird geprüft; keine Weiterleitung,
            # sonst ginge der Token an eine fremde Adresse
            with requests.Session() as sitzung:
                sitzung.trust_env = False
                antwort = sitzung.post(
                    url, json=nutzdaten, timeout=TIMEOUT, allow_redirects=False, verify=True)
            fehler, daten = self._antwort_pruefen(aktion, antwort)
        except (requests.RequestException, ValueError, UnicodeError) as exc:
            # Nur der Typ ins Log: Text und URL der Ausnahme können Token/Query enthalten
            _logger.warning("[wb_voip_ansitel] %s: %s", aktion, type(exc).__name__)
            fehler = nicht_erreichbar
        if fehler:
            raise (AnsitelNichtErreichbar if fehler == nicht_erreichbar else AnsitelFehler)(fehler)
        return daten

    def _antwort_pruefen(self, aktion, antwort):
        """Return ``(fehlertext, daten)``: the user message if ``antwort`` is unusable, else the parsed dict."""
        code = antwort.status_code
        if code != 200:
            _logger.warning("[wb_voip_ansitel] %s: HTTP %s", aktion, code)
            if code in (401, 403):
                return self.env._("Ansitel rejects the token."), None
            if code == 400:
                return self.env._("Ansitel rejects the request."), None
            return self.env._("Ansitel is unreachable."), None
        try:
            daten = antwort.json()
        except ValueError:
            daten = None
        if not isinstance(daten, dict):
            _logger.warning("[wb_voip_ansitel] %s: Antwort unverständlich", aktion)
            return self.env._("Ansitel sent an unintelligible response."), None
        # Fehlt `status` im Body, gilt allein der HTTP-Status
        status = daten.get('status')
        if status is not None and str(status) != '200':
            _logger.warning("[wb_voip_ansitel] %s: Status %s im Antworttext", aktion, str(status)[:20])
            return self.env._("Ansitel rejects the request."), None
        return None, daten

    def _peers(self, anlage):
        """Return the peers of ``anlage`` as ``((peer id, peerName, peerInternalCallerId), ...)``.

        One ``getpeer`` per PBX, cached per worker (``PEER_CACHE_SEKUNDEN``); the key carries the
        hash of token ciphertext and write date, the value only ids and numbers (no token).
        """
        anlage = anlage.sudo()
        schluessel = (self.env.cr.dbname, 'getpeer', anlage.id, anlage.ansitel_api_url, _anlage_hash(anlage))
        treffer = peer_cache_holen(schluessel)
        if treffer is not None:
            return treffer
        try:
            liste = self._aufruf(anlage, 'getpeer').get('data') or []
        except AttributeError:
            liste = None
        if not isinstance(liste, list):
            _logger.warning("[wb_voip_ansitel] getpeer: unerwartete Antwort")
            raise AnsitelFehler(self.env._("Ansitel sent an unintelligible response."))
        # Kaputte Einträge überspringen, die übrigen Nebenstellen bleiben nutzbar
        peers = []
        kaputt = 0
        for peer in liste:
            kennung = peer.get('pk_peerId') if isinstance(peer, dict) else None
            if isinstance(kennung, bool) or not isinstance(kennung, (int, str)) \
                    or not str(kennung).strip().isdigit() or not str(kennung).isascii():
                kaputt += 1
                continue
            peers.append((int(kennung), str(peer.get('peerName') or '').strip(),
                          str(peer.get('peerInternalCallerId') or '').strip()))
        if kaputt:
            # nur die Anzahl, keine Werte (Nummern, Namen)
            _logger.warning("[wb_voip_ansitel] getpeer: %s unverständliche Einträge übersprungen", kaputt)
        peers = tuple(peers)
        cache_setzen(schluessel, peers)
        return peers

    def _peer_id(self, anlage, nebenstelle):
        """Return the peer id of the user's extension (internal number or peer name) or ``None``."""
        nebenstelle = (nebenstelle or '').strip()
        if not nebenstelle:
            return None
        for peer_id, name, intern in self._peers(anlage):
            if nebenstelle in (intern, name):
                return peer_id
        return None

    def _peer_intern(self, anlage, nummer):
        """Return the peer id whose internal number (``peerInternalCallerId``) is ``nummer``, or ``None``.

        Forwarding targets match only the internal number: a numeric peer name (SIP user) could
        lead the dial plan elsewhere.
        """
        nummer = (nummer or '').strip() if isinstance(nummer, str) else ''
        if not nummer:
            return None
        for peer_id, _name, intern in self._peers(anlage):
            if intern == nummer:
                return peer_id
        return None

    def _peer_interne_nummer(self, anlage, peer_id):
        """Return the internal number of peer ``peer_id`` or ``None``."""
        for kennung, _name, intern in self._peers(anlage):
            if kennung == peer_id:
                return intern or None
        return None

    # --- Weiterleitung ---

    @_robust
    def _weiterleitung_lesen(self, anlage, peer_id):
        """Return the forwarding target of the peer as text, ``None`` if there is none."""
        daten = self._aufruf(anlage, 'getcallfordwardingonpeer', pk_peerId=peer_id).get('data')
        if isinstance(daten, dict):
            daten = daten.get('destination')
        if not isinstance(daten, (str, int, type(None))) or isinstance(daten, bool):
            raise AntwortFormFehler('getcallfordwardingonpeer')
        ziel = str(daten).strip() if daten is not None else ''
        return ziel if ziel and ziel != '0' else None

    def _weiterleitung_setzen(self, anlage, peer_id, ziel):
        """Set the forwarding target (dialling form); empty or ``None`` switches forwarding off."""
        self._aufruf(anlage, 'setcallfordwardingonpeer', pk_peerId=peer_id, destination=(ziel or '0'))

    # --- Anrufschutz (Nicht stören) ---

    @_robust
    def _dnd_lesen(self, anlage, peer_id):
        """Return True if do-not-disturb is on for the peer."""
        daten = self._aufruf(anlage, 'getdndonpeer', pk_peerId=peer_id).get('data')
        if isinstance(daten, dict):
            daten = daten.get('dnd')
        if not isinstance(daten, (str, int, type(None))):
            raise AntwortFormFehler('getdndonpeer')
        return daten is not None and str(daten) == '1'

    def _dnd_setzen(self, anlage, peer_id, an):
        """Switch do-not-disturb of the peer on or off."""
        self._aufruf(anlage, 'setdndonpeer', pk_peerId=peer_id, dnd='1' if an else '0')

    # --- Anrufbeantworter (hängt am Ansitel-Benutzer des Tokens) ---

    def _ab_token(self, benutzer):
        """Return the token for the answering machine of ``benutzer`` or ``None``.

        Order: 1. personal token; 2. central token if the administrator allowed it
        (``wb_voip_ansitel_ab_zentral``) and the extension belongs to the central Ansitel user;
        3. central token if its Ansitel user owns exactly one extension and that is the
        user's; otherwise ``None``. Only "fits / does not fit" is cached, never a token.
        """
        benutzer = benutzer.sudo()
        persoenlich = self._entschluesseln(benutzer.wb_voip_ansitel_token_enc)
        if persoenlich:
            return persoenlich
        anlage = benutzer.wb_voip_anlage_id
        nebenstelle = (benutzer.wb_voip_nebenstelle or '').strip()
        if not (anlage and nebenstelle and anlage.ansitel_token_enc):
            return None
        genau_eine = not benutzer.wb_voip_ansitel_ab_zentral
        # Je Benutzer und dessen Schreibdatum: eine entfernte oder umgehängte Nebenstelle erbt kein „passt“
        schluessel = (self.env.cr.dbname, 'ab', anlage.id, anlage.ansitel_api_url, _anlage_hash(anlage),
                      benutzer.id, str(benutzer.write_date or ''), nebenstelle, genau_eine)
        passt = peer_cache_holen(schluessel)
        if passt is None:
            passt = self._zentraler_token_passt(anlage, nebenstelle, genau_eine)
            cache_setzen(schluessel, passt)
        return self._token_lesen(anlage) if passt else None

    @_robust
    def _zentraler_token_passt(self, anlage, nebenstelle, genau_eine=True):
        """Return True if the extension belongs to the Ansitel user of the central token.

        With ``genau_eine`` only if it is that user's only extension.
        """
        peer_id = self._peer_id(anlage, nebenstelle)
        info = self._aufruf(anlage, 'getinfooncuserbytoken').get('data') or {}
        if not isinstance(info, dict):
            raise AntwortFormFehler('getinfooncuserbytoken')
        peers = info.get('peer') or {}
        if not isinstance(peers, dict):
            raise AntwortFormFehler('getinfooncuserbytoken')
        if not all(isinstance(peer, dict) for peer in peers.values()):
            raise AntwortFormFehler('getinfooncuserbytoken')
        if genau_eine and len(peers) != 1:
            return False
        return any(
            (peer_id is not None and str(peer.get('peerId')) == str(peer_id))
            or str(peer.get('peerName')) == nebenstelle
            for peer in peers.values())

    @_robust
    def _ab_roh(self, anlage, token):
        """Return the voicemail settings (dict as Ansitel sends them) of the Ansitel user of ``token``."""
        daten = self._aufruf(anlage, 'getvoicemailoncuserbytoken', token=token).get('data') or {}
        if not isinstance(daten, dict):
            raise AntwortFormFehler('getvoicemailoncuserbytoken')
        return daten

    def _ab_lesen(self, anlage, zugang):
        """Return the answering machine state of the contract; ``roh`` keeps the Ansitel settings."""
        roh = self._ab_roh(anlage, zugang)
        return {
            'an': str(roh.get('active')) == '1',
            'sofort': str(roh.get('option_immediately_check')) == '1',
            'nach_rufzeit': str(roh.get('option_ringtime_check')) == '1',
            'sekunden': roh.get('option_ringtime_seconds'),
            'roh': roh,
        }

    @_robust
    def _ab_setzen(self, anlage, token, an, modus='sofort', sekunden=20, daten=None):
        """Switch the answering machine on or off.

        Only the known fields (``active``, ``option_*``) of ``daten`` (else read fresh) go back,
        so the other options stay as they are and ids like ``id``/``user`` stay out. ``daten``
        is the state from ``_ab_lesen`` (its ``roh`` part) or the Ansitel settings themselves.
        """
        if isinstance(daten, dict) and isinstance(daten.get('roh'), dict):
            daten = daten['roh']
        quelle = daten if daten is not None else self._ab_roh(anlage, token)
        werte = {k: v for k, v in quelle.items() if k == 'active' or str(k).startswith('option_')}
        werte['active'] = '1' if an else '0'
        if an:
            sofort = modus != 'nach_rufzeit'
            werte['option_immediately_check'] = '1' if sofort else '0'
            werte['option_ringtime_check'] = '0' if sofort else '1'
            if not sofort:
                werte['option_ringtime_seconds'] = str(int(sekunden))
        self._aufruf(anlage, 'setvoicemailoncuserbytoken', token=token, **werte)

    # --- Anrufliste (CDR) ---

    @_robust
    def _cdr_lesen(self, anlage, von_utc, bis_utc):
        """Return all CDR legs of ``anlage`` with ``calldate`` in ``[von_utc, bis_utc]`` (naive UTC).

        The PBX works in the local time of ``ansitel_tz``; every leg gets ``zeit_utc`` (naive UTC
        from ``calldate``). ``getcdr`` returns at most ``CDR_SEITE`` legs per call, so it pages
        with ``linepos``. Numbers and token never reach the log.
        """
        zone = ZoneInfo(anlage.sudo().ansitel_tz or 'Europe/Berlin')
        utc = ZoneInfo('UTC')

        def lokal(zeit):
            return zeit.replace(tzinfo=utc).astimezone(zone).strftime(CDR_FORMAT)

        zeilen = []
        linepos = 0
        for _seite in range(CDR_MAX_SEITEN):
            antwort = self._aufruf(anlage, 'getcdr', datetimefrom=lokal(von_utc),
                                   datetimeto=lokal(bis_utc), linepos=str(linepos))
            daten = antwort.get('data')
            gesamt = antwort.get('resultcount')
            if isinstance(daten, dict):
                gesamt = daten.get('resultcount', gesamt)
                daten = daten.get('cdr')
            daten = daten or []
            if not isinstance(daten, list):
                raise AntwortFormFehler('getcdr')
            for roh in daten:
                if not isinstance(roh, dict):
                    raise AntwortFormFehler('getcdr')
                zeile = dict(roh)
                # Ortszeit -> UTC; in der doppelten Stunde im Herbst gilt das erste Vorkommen,
                # das zweite steht in ``zeit_utc_alt`` (für die Zuordnung zu Softphone-Anrufen)
                ortszeit = datetime.strptime(str(zeile['calldate']), CDR_FORMAT).replace(tzinfo=zone)
                zeile['zeit_utc'] = ortszeit.astimezone(utc).replace(tzinfo=None)
                alt = ortszeit.replace(fold=1).astimezone(utc).replace(tzinfo=None)
                zeile['zeit_utc_alt'] = alt if alt != zeile['zeit_utc'] else None
                zeilen.append(zeile)
            linepos += CDR_SEITE
            # Ohne ``resultcount`` weiterblättern, solange volle Seiten kommen
            if len(daten) < CDR_SEITE or (gesamt is not None and linepos >= int(gesamt)):
                break
        else:
            raise AnsitelZuVieleAnrufe(self.env._("Ansitel returns too many calls at once."))
        _logger.debug("[wb_voip_ansitel] getcdr: %s Zeilen", len(zeilen))
        return zeilen

    def _kanal_geraet(self, kanal):
        """Return the device (peer name) of a channel: ``PJSIP/Tel51-000000a1`` -> ``Tel51``.

        ``Local/...`` gives ``WEITERLEITUNG``; other techniques than ``GERAETE_TECHNIK`` (e.g.
        ``IAX2``, ``DAHDI``) and empty channels give ``None``.
        """
        kanal = str(kanal or '').strip()
        if not kanal:
            return None
        technik, _trenner, rest = kanal.partition('/')
        if technik == 'Local':
            return WEITERLEITUNG
        if technik not in GERAETE_TECHNIK:
            return None
        name = rest.rsplit('-', 1)[0] if '-' in rest else rest
        return name.strip() or None

    # --- Vertrag ``wb.voip.adapter`` ---

    def _faehigkeiten(self, anlage):
        """All capabilities once the interface is switched on with URL and central token, else none."""
        anlage = anlage.sudo()
        if anlage._ansitel_aktiv() and anlage.ansitel_api_url and anlage.ansitel_token_enc:
            return set(FAEHIGKEITEN)
        return set()

    def _verbindung_testen(self, anlage):
        """Read the peer list as a harmless call; raises ``AnsitelFehler`` on failure."""
        self._aufruf(anlage, 'getpeer')
        return self.env._("Connection to the PBX established.")

    def _nebenstelle_kennung(self, anlage, nebenstelle):
        return self._peer_id(anlage, nebenstelle)

    def _interne_nummer(self, anlage, kennung):
        return self._peer_interne_nummer(anlage, kennung)

    def _ist_intern(self, anlage, nummer):
        """Return the internal number if a peer has it as ``peerInternalCallerId``, else ``None``."""
        if self._peer_intern(anlage, nummer) is None:
            return None
        return nummer.strip()

    def _anrufschutz_lesen(self, anlage, kennung):
        return self._dnd_lesen(anlage, kennung)

    def _anrufschutz_setzen(self, anlage, kennung, an):
        self._dnd_setzen(anlage, kennung, an)

    def _ab_zugang(self, user):
        # Der Token bleibt im Speicher dieses Aufrufs: nie in Bus, Log oder Zwischenspeicher
        return self._ab_token(user)

    def _geraete(self, anlage):
        """Return the peers of the PBX as devices (``getpeer``, not cached)."""
        liste = self._aufruf(anlage, 'getpeer').get('data') or []
        if not isinstance(liste, list):
            raise AnsitelFehler(self.env._("Ansitel sent an unintelligible response."))
        geraete = []
        for peer in liste:
            if not isinstance(peer, dict):
                continue
            peer_name = str(peer.get('peerName') or '').strip()[:128]
            if not peer_name:
                continue
            intern = str(peer.get('peerInternalCallerId') or '').strip()[:64]
            geraete.append({'peer_name': peer_name, 'nebenstelle': intern or False,
                            'name': str(peer.get('peerDisplayName') or '').strip()[:128] or peer_name})
        return geraete

    def _anrufgruppen(self, anlage, von_utc, bis_utc):
        """Return the call groups (one per ``linkedid``) of the CDR legs in the window."""
        gruppen = {}
        for zeile in self._cdr_lesen(anlage, von_utc, bis_utc):
            lid = str(zeile.get('linkedid') or '').strip()[:MAX_LINKEDID]
            if lid:
                gruppen.setdefault(lid, []).append(zeile)
        ergebnis = []
        for lid, zweige in gruppen.items():
            try:
                ergebnis.append(self._anrufgruppe(anlage, lid, zweige))
            except (*WIEDERHOLBAR, AdapterFehler):
                raise
            except Exception as fehler:  # noqa: BLE001 - eine Gruppe hält den Abgleich nicht auf
                # nur der Typ: Zeilen enthalten Rufnummern
                _logger.warning("[wb_voip_ansitel] Anrufliste: Anruf der Anlage %s nicht gedeutet (%s)",
                                anlage.id, type(fehler).__name__)
        return ergebnis

    def _anrufgruppe(self, anlage, lid, zweige):
        """Interpret the legs of one ``linkedid`` as call group of the contract.

        Start: first leg by time and ``sequence``; caller: ``src`` of the first incoming leg
        (suppressed numbers count as none); who answered: ``_annahme``.
        """
        zweige = sorted(zweige, key=lambda z: (z['zeit_utc'], _ganzzahl(z.get('sequence'))))
        erster = zweige[0]
        # eingehende Zweige zuerst, sonst in der Reihenfolge der Anlage (stabil sortiert)
        zweige = sorted(zweige, key=lambda z: z.get('direction') != 'incoming')
        src = str(zweige[0].get('src') or '').strip()
        if src.lower() in OHNE_NUMMER:
            src = ''
        eingehend = any(z.get('direction') == 'incoming' for z in zweige)
        # Nur eingehende Gruppen gleicht der Kern ab: Annahme sonst nicht deuten (wie bisher)
        geraet, dauer, zeit = self._annahme(anlage, zweige) if eingehend else (None, 0, None)
        weiterleitung = geraet == WEITERLEITUNG
        return {
            'gruppe': lid,
            'beginn': erster['zeit_utc'],
            'beginn_alt': erster.get('zeit_utc_alt') or None,
            'ende': max(zweig_ende(z) for z in zweige),
            'richtung': 'eingehend' if eingehend else 'ausgehend',
            'von': src,
            'an': str(zweige[0].get('dst') or '').strip(),
            'ziele': sorted({str(z.get('dst') or '').strip() for z in zweige} - {''}),
            'geraete': sorted({self._kanal_geraet(z.get('dstchannel')) for z in zweige} - {None, WEITERLEITUNG}),
            'annahmen': [{'geraet': geraet, 'dauer_s': dauer, 'zeit': zeit}] if geraet else [],
            'weiterleitung': weiterleitung,
        }

    def _annahme(self, anlage, zweige):
        """Return ``(device, talk seconds, answer time)``; device ``WEITERLEITUNG`` or ``None``.

        Answer time (UTC) = ``calldate`` + (``duration`` − ``billsec``) of the answering leg.

        ``zweige``: incoming legs first.

        * Answered on a device: leg with ``ANSWERED`` and ``lastapp`` ``Dial`` or ``Queue`` on a
          device that is not the trunk (the queue's own answer leg has no ``dstchannel`` and
          therefore no device).
        * Forwarding: a ``Local/...`` leg or an incoming leg on the trunk, and an outgoing leg
          on the trunk with ``ANSWERED`` and ``billsec`` > 0 in the same group.
        * Otherwise (voicemail, queue nobody answered, ``Local`` without answered trunk leg):
          not answered.

        Trunk = device of an outgoing leg that is neither in the device table nor a SIP user of
        the PBX. Known limit: a mobile mailbox behind a forwarding answers from the PBX's point
        of view and counts as forwarding.
        """
        def geraet_von(zweig):
            return self._kanal_geraet(zweig.get('dstchannel'))

        geraete = {geraet_von(z) for z in zweige} - {None, WEITERLEITUNG}
        # Nur lesen, um Geräte von der Amtsleitung zu unterscheiden (Cron, keine Ausgabe an Benutzer)
        bekannt = set(self.env['wb.voip.geraet'].sudo().with_context(active_test=False).search([
            ('anlage_id', '=', anlage.id), ('peer_name', 'in', list(geraete)),
        ]).mapped('peer_name')) | set(self.env['res.users'].sudo().with_context(active_test=False).search([
            ('wb_voip_anlage_id', '=', anlage.id), ('wb_voip_sip_benutzer', 'in', list(geraete)),
        ]).mapped('wb_voip_sip_benutzer'))
        amt = {geraet_von(z) for z in zweige if z.get('direction') != 'incoming'} \
            - {None, WEITERLEITUNG} - bekannt
        for zweig in zweige:
            geraet = geraet_von(zweig)
            if geraet and geraet != WEITERLEITUNG and geraet not in amt \
                    and zweig.get('disposition') == 'ANSWERED' \
                    and zweig.get('lastapp') in ANNAHME_APPS:
                return geraet, _ganzzahl(zweig.get('billsec')), _annahmezeit(zweig)
        umgeleitet = any(
            geraet_von(z) == WEITERLEITUNG
            or (z.get('direction') == 'incoming' and geraet_von(z) in amt)
            for z in zweige)
        if umgeleitet:
            for zweig in zweige:
                if zweig.get('direction') != 'incoming' and geraet_von(zweig) in amt \
                        and zweig.get('disposition') == 'ANSWERED' \
                        and _ganzzahl(zweig.get('billsec')) > 0:
                    return WEITERLEITUNG, _ganzzahl(zweig.get('billsec')), _annahmezeit(zweig)
        return None, 0, None
