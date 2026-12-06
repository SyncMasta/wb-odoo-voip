"""Check of network targets that adapters connect to (e.g. PBX, CDR database, Whisper server).

Only the system administration enters targets, but the check keeps adapters away from
services of the Odoo host itself (database, cache, cloud metadata): loopback, link-local,
multicast, unspecified and reserved addresses are blocked, also as IPv4-mapped IPv6. Private
networks (RFC 1918, ULA) stay allowed, because such services usually sit in the LAN or a VPN.
"""
import ipaddress
import re
import socket

HOST_MAX = 253
# Ein Namensteil nach RFC 1123: Buchstaben, Ziffern, Bindestrich, nicht am Rand
LABEL = re.compile(r'[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?')
# „Dieses Netz“ (RFC 791): ipaddress zählt es zu den privaten Netzen, erreichbar ist dort nichts
DIESES_NETZ = ipaddress.ip_network('0.0.0.0/8')


class ZielGesperrt(Exception):
    """The target is invalid or resolves to an address the adapter must not connect to."""


def host_gueltig(host):
    """Return True if ``host`` is a plain host name or IP address.

    No scheme, port, path, user, brackets, whitespace or line break; at most 253 characters.
    """
    if not isinstance(host, str) or not host or len(host) > HOST_MAX:
        return False
    # Keine IPv6-Zonenangabe (fe80::1%eth0): dahinter erlaubt ipaddress beliebige Zeichen, auch
    # Zeilenumbrüche; Link-Local ist ohnehin gesperrt. Nur sichtbare ASCII-Zeichen.
    if '%' in host or not all('!' <= zeichen <= '~' for zeichen in host):
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    name = host[:-1] if host.endswith('.') else host
    return bool(name) and all(LABEL.fullmatch(teil) for teil in name.split('.'))


def _gesperrt(adresse, loopback_erlaubt):
    """Return True if the adapter must not connect to ``adresse`` (``ipaddress`` object)."""
    if isinstance(adresse, ipaddress.IPv6Address) and adresse.ipv4_mapped:
        adresse = adresse.ipv4_mapped
    if adresse.is_loopback:
        return not loopback_erlaubt
    if isinstance(adresse, ipaddress.IPv4Address) and adresse in DIESES_NETZ:
        return True
    return adresse.is_link_local or adresse.is_multicast or adresse.is_unspecified or adresse.is_reserved


def adressen_pruefen(host, port, loopback_erlaubt=False):
    """Resolve ``host`` once and return ``[(family, ip)]`` of all its addresses.

    Every address is checked; one blocked address blocks the whole target (a name must not
    switch between an allowed and a blocked address). The caller connects to the returned IPs,
    not to the name again. Raises ``ZielGesperrt`` for an invalid host or port or a blocked
    address; DNS errors propagate as ``OSError`` (``socket.gaierror``).
    """
    if not host_gueltig(host):
        raise ZielGesperrt("invalid host")
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ZielGesperrt("invalid port")
    ergebnis = []
    for familie, _typ, _proto, _name, sockaddr in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        if familie not in (socket.AF_INET, socket.AF_INET6):
            raise ZielGesperrt("unsupported address family")
        ip = sockaddr[0]
        # Zonenangabe (fe80::1%eth0, nur aus der Auflösung eines Namens) gehört nicht zur Adresse
        adresse = ipaddress.ip_address(ip.split('%', 1)[0])
        if _gesperrt(adresse, loopback_erlaubt):
            raise ZielGesperrt("blocked address")
        if (familie, ip) not in ergebnis:
            ergebnis.append((familie, ip))
    if not ergebnis:
        raise ZielGesperrt("no address")
    return ergebnis
