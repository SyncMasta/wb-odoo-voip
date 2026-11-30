"""Per-worker caches of the PBX adapters (peer ids, key states).

Neither keys nor values ever hold a token or other secret.
"""
import copy
import time

PEER_CACHE_SEKUNDEN = 600
# Gerät eines ``Local/…``-Kanals: über eine Weiterleitung nach außen (kein Peer-Name, enthält ':')
WEITERLEITUNG = ':weiterleitung'
# Je Worker-Prozess. Schlüssel tragen einen Hash aus Zugangsdaten und Schreibdatum der Anlage, damit eine
# Änderung die Einträge in allen Workern ungültig macht.
# (database, Methode, Anlagen-ID, …, Hash) -> (monotonic time, Wert)
_PEER_CACHE = {}
# Zustand der Tasten je Benutzer, kurz zwischengespeichert (Abfrage alle 60 s je Tab, mehrere Tabs):
# (database, user id, PBX id, write date of the PBX) -> (monotonic time, state without secrets)
TASTEN_CACHE_SEKUNDEN = 10
_TASTEN_CACHE = {}


def cache_leeren():
    """Drop all cached peer ids and key states of this worker."""
    _PEER_CACHE.clear()
    _TASTEN_CACHE.clear()


def peer_cache_holen(schluessel):
    """Return the cached peer value or ``None`` (missing or older than the lifetime)."""
    treffer = _PEER_CACHE.get(schluessel)
    if treffer and time.monotonic() - treffer[0] < PEER_CACHE_SEKUNDEN:
        return treffer[1]
    return None


def cache_setzen(schluessel, wert):
    """Store a peer entry and drop expired ones (the cache would grow without bound)."""
    jetzt = time.monotonic()
    for alt in [k for k, (zeit, _wert) in _PEER_CACHE.items() if jetzt - zeit >= PEER_CACHE_SEKUNDEN]:
        del _PEER_CACHE[alt]
    _PEER_CACHE[schluessel] = (jetzt, wert)


def tasten_cache_holen(schluessel):
    """Return a copy of the cached key state or ``None`` (missing or older than the lifetime)."""
    treffer = _TASTEN_CACHE.get(schluessel)
    if treffer and time.monotonic() - treffer[0] < TASTEN_CACHE_SEKUNDEN:
        return copy.deepcopy(treffer[1])
    return None


def tasten_cache_setzen(schluessel, zustand):
    """Store a key state and drop expired entries (the cache would grow without bound)."""
    if TASTEN_CACHE_SEKUNDEN <= 0:
        return
    jetzt = time.monotonic()
    for alt in [k for k, (zeit, _wert) in _TASTEN_CACHE.items() if jetzt - zeit >= TASTEN_CACHE_SEKUNDEN]:
        del _TASTEN_CACHE[alt]
    _TASTEN_CACHE[schluessel] = (jetzt, copy.deepcopy(zustand))


def tasten_cache_leeren(datenbank, benutzer_id):
    """Drop the cached key states of one user (after switching)."""
    for alt in [k for k in _TASTEN_CACHE if k[0] == datenbank and k[1] == benutzer_id]:
        del _TASTEN_CACHE[alt]
