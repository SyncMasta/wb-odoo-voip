---
id: "turn"
slug: "/wb-voip/turn"
title: "TURN (coturn mit use-auth-secret)"
sidebar_label: "TURN"
sidebar_position: 3
---

# TURN (coturn mit `use-auth-secret`)

TURN braucht man nur, wenn Browser und Anlage keinen direkten Medienweg finden (z. B. symmetrisches NAT, gesperrte
UDP-Ports) und die Anlage die Medien nicht selbst vermittelt. WB VoIP nutzt das Verfahren der TURN-REST-API: Odoo
erzeugt je Benutzer Zugangsdaten, die 12 Stunden gelten. Der Benutzername ist `<Ablaufzeit>:<Kennung>`, das
Passwort `base64(HMAC-SHA1(Geheimnis, Benutzername))`. Das Geheimnis verlässt den Server nie; ein offener Tab holt
sich vor dem Ablauf neue Zugangsdaten (ohne SIP-Passwort). Zugangsdaten gibt es nur für Benutzer mit Anlage und
SIP-Benutzer an einer Anlage im Modus „prod“; sonst erhält der Browser nur die STUN-Server.

Beispiel für coturn (`/etc/turnserver.conf`, Werte anpassen):

```ini
listening-port=3478
tls-listening-port=5349
realm=turn.example.com
use-auth-secret
static-auth-secret=<Geheimnis, z. B. aus: openssl rand -hex 32>
cert=/etc/ssl/turn.example.com.crt
pkey=/etc/ssl/turn.example.com.key
fingerprint
no-cli
# Relay nicht in interne Netze; die Adresse der Anlage bei Bedarf mit allowed-peer-ip freigeben
denied-peer-ip=10.0.0.0-10.255.255.255
denied-peer-ip=172.16.0.0-172.31.255.255
denied-peer-ip=192.168.0.0-192.168.255.255
```

An der Anlage in Odoo: TURN-Server `turn:turn.example.com:3478?transport=udp` (und bei Bedarf
`turns:turn.example.com:5349?transport=tcp`), TURN-Geheimnis = `static-auth-secret`. Danach Odoo neu laden.

- **Datenschutz:** Der TURN-Server sieht die IP-Adressen der Browser und je Benutzer eine pseudonyme Kennung
  (16 Hexadezimalzeichen, abgeleitet aus Geheimnis, Datenbank-UUID und Benutzer-ID), nie Namen oder die Odoo-ID. Die
  Kennung steht in seinen Logs. Betreibt ein Dritter den TURN-Server, ist ein Vertrag zur Auftragsverarbeitung nötig
  (Art. 28 DSGVO).
- **Sperren:** Ausgegebene Zugangsdaten gelten bis zu 12 Stunden weiter. Wer einen Benutzer deaktiviert oder ihm die
  Nebenstelle nimmt, sperrt TURN für ihn also erst nach höchstens 12 Stunden. Im Notfall das Geheimnis auf dem
  TURN-Server und in Odoo gleichzeitig wechseln: Dann werden alle ausgegebenen Zugangsdaten sofort ungültig, die
  übrigen Benutzer bekommen beim nächsten Neuladen neue.
- **Audit-Log:** Module, die Schreibzugriffe mitschreiben (z. B. OCA `auditlog`), können das Geheimnis aus den
  geschriebenen Werten im Klartext speichern. Die Felder `turn_geheimnis` (Anlage) und `wb_voip_sip_passwort`
  (Benutzer) dort von der Protokollierung ausnehmen.
