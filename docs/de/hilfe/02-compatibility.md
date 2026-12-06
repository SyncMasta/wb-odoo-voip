---
id: "compatibility"
slug: "/compatibility"
title: "Kompatibilität mit Telefonanlagen"
sidebar_label: "Kompatibilität"
sidebar_position: 2
---

# Kompatibilität mit Telefonanlagen

Welche Telefonanlagen mit dem Browser-Softphone von WB VoIP geprüft sind, mit welchen Einstellungen an der Anlage in
Odoo (Einstellungen › Technisch › WB VoIP › Telefonanlagen) und was dabei auffiel. Die Felder sind in
[Anlage anlegen](../module/wb_voip/02-create-pbx.md) beschrieben (englisch: [Create the PBX](../../en/module/wb_voip/02-create-pbx.md)).

*English: list of PBXs tested with the WB VoIP browser softphone, the PBX settings used in Odoo and notes. Field
descriptions: [Create the PBX](../../en/module/wb_voip/02-create-pbx.md).*

Die Softphone-Anbindung (Registrierung, Anrufe, Übergabe) gilt für jede Anlage mit WebRTC über WSS. **Schnelltasten und
Anrufabgleich** hängen zusätzlich vom Adapter ab (Einrichtung: [Anlagen-Anbindung](../module/wb_voip_anlagen/01-overview.md)):

| Anlage | Adapter (Modul) | Schnelltasten | Zustand lesen | Anrufabgleich | Stand der Prüfung |
|---|---|---|---|---|---|
| Ansitel | Ansitel (`wb_voip_ansitel`) | Weiterleitung, Nicht stören, Anrufbeantworter | ja | ja | nur mit simulierter Anlage |
| Asterisk / FreePBX | Asterisk / FreePBX (`wb_voip_asterisk`), AMI und CDR-Datenbank | Weiterleitung (nur sofort), Nicht stören; kein Anrufbeantworter | ja (AstDB) | ja (CDR in MySQL/MariaDB oder PostgreSQL) | im Labor: reines Asterisk 22.10.1 (CDR MariaDB und PostgreSQL), FreePBX 17 mit Asterisk 22.12.0 (CDR MariaDB); 01.12.2026 |
| Asterisk / FreePBX ohne AMI | Kennziffern (`wb_voip_anlagen`), Vorlage „Asterisk / FreePBX“ | Weiterleitung `*72{ziel}`/`*73`, Nicht stören `*78`/`*79` | nein („Nicht von der Anlage bestätigt“) | nein | Codes gegen Herstellerdoku; Wählen im Labor gegen Asterisk 22 mit eigenem Wählplan |
| Auerswald COMpact | Kennziffern, Vorlage „Auerswald COMpact“ | Weiterleitung `*21*{ziel}#`/`#21#`, Nicht stören `##8*211#`/`##8*210#` | nein | nein | nur nach Herstellerdoku, nicht an einer echten Anlage |
| AVM FRITZ!Box | Kennziffern, Vorlage „AVM FRITZ!Box“ | nur Weiterleitung `*21*{ziel}*#`/`*21**#` | nein | nein | nur nach Herstellerdoku, nicht an einer echten Anlage |
| andere Anlage mit Kennziffern | Kennziffern, eigene Codes | je nach eingetragenen Codes | nein | nein | Codes selbst prüfen |
| andere Anlage mit Schnittstelle | Adaptermodul (Vertrag `wb.voip.adapter`), falls vorhanden | je Adapter | je Adapter | je Adapter | |

Der Adapter „Kennziffern“ wählt die Codes aus dem Softphone: Er braucht keine Schnittstelle, kann aber den Zustand nicht von
der Anlage lesen (die Tasten zeigen den zuletzt über Odoo geschalteten Zustand, „Nicht von der Anlage bestätigt“), kennt
keine Klingelzeit, keine internen Weiterleitungsziele und keine Anrufliste. Die Vorlagen stammen aus der verlinkten
Herstellerdokumentation und müssen an der eigenen Anlage getestet werden.

*English: the softphone works with any PBX offering SIP over WSS with WebRTC. Quick keys and call-list sync depend on the
adapter: Ansitel (REST interface, state readable, call list) via `wb_voip_ansitel`; Asterisk / FreePBX (AMI and CDR
database, forwarding and Do not disturb with readable state, no voicemail, call list) via `wb_voip_asterisk`, tested in
the lab with plain Asterisk 22.10.1 and FreePBX 17 (Asterisk 22.12.0); "Feature codes" (no interface, state
not readable, shown as "Not confirmed by the PBX") via `wb_voip_anlagen` with templates for Asterisk / FreePBX, Auerswald
COMpact and AVM FRITZ!Box (forwarding only), taken from manufacturer documentation and not tried on real Auerswald or
FRITZ!Box PBXs. Details: [PBX integration](../../en/module/wb_voip_anlagen/01-overview.md).*

Eine Anlage, die hier nicht steht, kann trotzdem funktionieren, wenn sie SIP über WebSocket mit TLS (`wss://`,
RFC 7118) und WebRTC-Nebenstellen (DTLS-SRTP, ICE) anbietet. Vor dem Produktiveinsatz „Anlage prüfen“ laufen lassen
und die Punkte unten mit echten Gesprächen nachstellen.

## Geprüfte Anlagen

| Anlage | Version | geprüft am | Selbsttest | Einstellungen | Hinweise |
|---|---|---|---|---|---|
| Asterisk (PJSIP, Debian-Paket) | 22.10.1 | 28.11.2026 | 4 von 4 grün (Prüfnummer: Echo-Test, mit Testton aus dem Browser) | Wählformat „+ als 00“, Abweisen-Code 603, Erkennung „anderswo angenommen“ an, Übergabe mit Rückfrage an, DTMF „RTP (RFC 4733) zuerst“; kein STUN/TURN | Asterisk-22-Testinstallation mit Chromium 156. Geprüft: Anmelden, Anruf zwischen zwei Nebenstellen mit Ton in beide Richtungen, DTMF (RFC 4733) an eine Ansage mit Ziffernabfrage, blindes Übergeben, Übergeben mit Rückfrage (REFER mit Replaces), Protokoll „erreicht“, Rufgruppe mit CANCEL `Reason: SIP;cause=200;text="Call completed elsewhere"` → „anderswo angenommen“, Schalter aus → „verpasst“ (der erste Lauf deckte einen Fehler im Softphone auf, behoben in 19.0.6.0.0 und danach gegen die Anlage bestätigt). Siehe unten. |

## Asterisk

Getestet mit Asterisk 22.10.1 (Debian-Paket) und `chan_pjsip`. Einstellungen der Nebenstellen in `pjsip.conf`:

```ini
[transport-wss]
type=transport
protocol=wss
bind=0.0.0.0

[1001]
type=endpoint
transport=transport-wss
context=intern
webrtc=yes              ; ICE, DTLS-SRTP, AVPF, rtcp_mux
media_encryption=dtls
dtls_auto_generate_cert=yes
dtls_verify=fingerprint
dtls_setup=actpass
disallow=all
allow=ulaw,alaw
dtmf_mode=rfc4733
direct_media=no
auth=1001
aors=1001

[1001]
type=auth
auth_type=userpass
username=1001
password=<SIP-Passwort>

[1001]
type=aor
max_contacts=1          ; eine Registrierung je Nebenstelle (WB VoIP meldet nur einen Tab an)
remove_existing=yes
```

Den WebSocket mit TLS stellt `http.conf` bereit (`tlsenable=yes`, `tlsbindaddr=0.0.0.0:8089`, Zertifikat einer
Zertifizierungsstelle, der die Browser vertrauen). WebSocket-URL in Odoo: `wss://<anlage>:8089/ws`.

- **„Anderswo angenommen“:** Asterisk sendet beim Abbruch der übrigen Ziele einer Rufgruppe (`Dial(PJSIP/1001&PJSIP/1002)`)
  ein CANCEL mit `Reason: SIP;cause=200;text="Call completed elsewhere"` und zusätzlich `Reason: Q.850;cause=26`
  (im SIP-Mitschnitt geprüft). Die Erkennung kann an bleiben.
- **Übergeben:** Blind (REFER) und mit Rückfrage (REFER mit Replaces) funktionieren mit den Standardwerten
  (`allow_transfer=yes`). Das Ziel wird im Kontext der übergebenden Nebenstelle gewählt.
- **DTMF:** `dtmf_mode=rfc4733` an der Nebenstelle; Einstellung „RTP (RFC 4733) zuerst“.
- **Codecs:** Getestet nur mit G.711 (ulaw/alaw). Opus ist nicht geprüft.
- **Rufgruppe:** Ruft eine Nebenstelle eine Gruppe an, in der sie selbst steht, klingelt es bei ihr nicht.
- **Selbsttest:** Mit einer Echo-Nummer (`Echo()`) braucht Punkt 3 Ton vom Mikrofon. Empfohlen ist eine Ansage
  (`Playback()`), die ohne Sprechen Ton liefert. Der Echo-Test mit Testton aus dem Browser (künstliches Mikrofon)
  belegt den Medienweg in beide Richtungen, nicht die Sprachqualität mit echtem Mikrofon und echter Sprache.

**Nicht geprüft** (Stand 28.11.2026): TURN, STUN, Heranholen (`**`), Konferenz im Browser, zweite Leitung/Anklopfen,
Abweisen-Code 486, DTMF über SIP INFO, Wählformate „E.164 mit +“ und „National mit Amtsholung“, Anlagen hinter NAT,
Firefox und Edge.

## Adapter Asterisk / FreePBX (`wb_voip_asterisk`)

Schnelltasten über AMI (AstDB-Schlüssel `DND/<Nebenstelle>` und `CF/<Nebenstelle>`), Geräte über
`PJSIPShowEndpoints` und Abgleich mit der Anrufliste aus der CDR-Datenbank. Einrichtung und Grenzen:
[Adapter Asterisk/FreePBX](../module/wb_voip_asterisk/01-overview.md) (englisch: [Asterisk/FreePBX adapter](../../en/module/wb_voip_asterisk/01-overview.md)).

| Anlage | Version | geprüft am | CDR-Datenbank | Ergebnis |
|---|---|---|---|---|
| Asterisk (Profil „Asterisk“, Debian-Paket, eigener Wählplan) | 22.10.1 | 01.12.2026 | MariaDB 11.4 (`cdr_adaptive_odbc`, Ortszeit) und PostgreSQL 17 (`cdr_pgsql`, `timestamptz`) | AMI mit TLS, Geräte laden, Nicht stören und Weiterleitung per Taste und per Kennziffer `*78`, Abgleich: Rufgruppe („anderswo angenommen“ mit Gerät), Klingeln mit Mailbox („verpasst“), Warteschlange mit direkt gerufenen Mitgliedern („anderswo angenommen“) |
| FreePBX 17 (Profil „FreePBX“, Installationsskript von Sangoma, nur Open-Source-Module) | FreePBX 17.0 (core 17.0.18.54, callforward 17.0.1.8, donotdisturb 17.0.2.3, cdr 17.0.11.3), Asterisk 22.12.0 | 01.12.2026 | MariaDB (`asteriskcdrdb.cdr`), TLS | AMI-Benutzer in `manager_custom.conf` mit TLS, Lampen (`Custom:DND…`/`Custom:CF…`, `write = system,call`), Kennziffern `*78` und `*72…` zeigen denselben Zustand wie die Tasten, Abgleich: Rufgruppe, Follow-me mit Mailbox („verpasst“), Warteschlange mit `Local`-Mitgliedern („anderswo angenommen“), DID als angerufene Nummer |

Nicht geprüft: Trunks, die in FreePBX unter Connectivity › Trunks angelegt sind (geprüft wurde ein PJSIP-Endpunkt als
Amt), FreePBX im Modus „Device and User“, Umleitung bei besetzt/nicht erreichbar, MySQL statt MariaDB, PostgreSQL mit
TLS, ältere Asterisk- und FreePBX-Versionen.

*English: the `wb_voip_asterisk` adapter was tested in the lab on 01.12.2026 against plain Asterisk 22.10.1 (Debian
package, CDR in MariaDB 11.4 and PostgreSQL 17) and FreePBX 17.0 with Asterisk 22.12.0 (Sangoma install script, open
source modules only, CDR in MariaDB with TLS): AMI with TLS, device loading, Do not disturb and forwarding by key and by
feature code, lamps (FreePBX), and the call-list sync for ring group, ringing with mailbox and queue. Not tested: trunks
created under FreePBX Connectivity › Trunks, FreePBX "Device and User" mode, forwarding on busy/unavailable, MySQL
instead of MariaDB, PostgreSQL with TLS, older versions. Setup and limits: [Asterisk/FreePBX adapter](../../en/module/wb_voip_asterisk/01-overview.md).*

## Browser für Gesprächsaufnahme und Diktat (`wb_voip_transkript`)

Aufnahme und Diktat nutzen `MediaRecorder` mit `audio/webm;codecs=opus` (32 kbit/s, 10-Sekunden-Stücke) und für die
Gesprächsaufnahme zwei Spuren aus dem WebRTC-Gespräch (eigenes Mikrofon und Gegenseite) über einen `AudioContext`.

| Browser | WebM/Opus per MediaRecorder | Stand |
|---|---|---|
| Chrome / Chromium | ja | automatische Tests (Chrome headless, simulierte Tonquellen); Labortest mit Anlage ausstehend |
| Edge | ja (Chromium) | Labortest ausstehend |
| Firefox | ja | Labortest ausstehend |
| Safari | nicht geprüft | ohne Unterstützung des Formats startet keine Aufnahme („Dieser Browser kann keinen Ton aufnehmen.“) |

Der Ton der Gegenseite kommt aus dem Gespräch selbst, nicht vom Lautsprecher: Headsets beeinflussen nur die eigene Spur.

*English: recording and dictation use `MediaRecorder` with `audio/webm;codecs=opus`. Chrome/Chromium, Edge and Firefox
support it (automated tests in headless Chrome only, lab test with a PBX pending); Safari is not tested, without support
for the format recording does not start.*
