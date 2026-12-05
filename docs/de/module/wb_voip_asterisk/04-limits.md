---
id: "limits"
slug: "/wb-voip-asterisk/limits"
title: "Grenzen und Hinweise"
sidebar_label: "Grenzen und Hinweise"
sidebar_position: 4
---

# Grenzen und Hinweise

- **Kein Anrufbeantworter:** FreePBX hat für „AB an/aus“ weder AstDB-Schlüssel noch Kennziffer. Die AB-Taste wird an
  Asterisk-Anlagen nicht angezeigt (nicht grau, sondern ausgeblendet).
- **Kennung = Endpunktname = Nebenstelle.** So ist es bei FreePBX im Modus „Extensions“. Benannte Endpunkte ohne passende
  Nebenstelle (z. B. FreePBX „Device and User“) liefern keine Kennung; die Tasten bleiben dann grau, Odoo schreibt nie
  einen geratenen Schlüssel.
- **Nur die Sofort-Umleitung** (`CF`). Umleitung bei besetzt (`CFB`) und bei nicht erreichbar (`CFU`) bleiben unberührt.
- **Zeitzone:** „Zeitzone der CDR-Daten“ muss zu `/etc/localtime` der Anlage passen, denn Asterisk nimmt die Zeitzone
  von dort und nicht aus der Umgebungsvariable `TZ`. Asterisk liest sie nur beim Start: Nach einer Änderung der
  Zeitzone der Anlage Asterisk neu starten. Schreibt Asterisk UTC (`usegmtime = yes` in `cdr_adaptive_odbc.conf` oder
  `timezone = UTC` in `cdr_pgsql.conf`), in Odoo „UTC“ wählen. Eine falsche Zone verschiebt die Anrufe um Stunden, der
  Abgleich findet dann nichts.
- **Hosts:** nur ASCII-Namen (internationale Domains als `xn--…`), keine IPv6-Zonen-IDs. Private Netze (RFC 1918, ULA)
  sind erlaubt. Gesperrt sind Loopback, Link-Local (auch 169.254.169.254), Multicast und reservierte Adressen. Loopback
  gibt nur der Systemparameter **`wb_voip_asterisk.loopback_erlaubt` = `1`** frei. Bekannte Grenze: NAT64- und
  6to4-Adressen werden nicht entpackt und auf ihr IPv4-Ziel geprüft.
- **TLS zur CDR-Datenbank:**
  - MySQL/MariaDB: Mit TLS lehnt Odoo einen Server ab, der kein TLS anbietet („TLS zur CDR-Datenbank gescheitert (nicht
    angeboten oder Zertifikat ungültig).“). Ohne TLS verbindet Odoo mit der geprüften IP (kein DNS-Rebinding). Mit TLS
    prüft PyMySQL den Hostnamen und verbindet deshalb über den Namen; zwischen Prüfung und Verbindung bleibt ein kleines
    Rebinding-Fenster.
  - PostgreSQL: Mit TLS `sslmode=verify-full` gegen das eingetragene CA-Zertifikat (sonst die CAs des Systems). Ein
    Zertifikatsfehler erscheint derzeit nur als „Die CDR-Datenbank ist nicht erreichbar.“. PostgreSQL mit TLS ist nicht
    im Labor geprüft.
  - Ohne TLS lässt sich das Passwort der CDR-Datenbank im Netz abfangen; bei MySQL mit `caching_sha2_password` holt der
    Client sogar den Server-Schlüssel ungeschützt. Das Formular warnt deshalb, sobald ein CDR-Host eingetragen und TLS
    aus ist. TLS nur im abgeschotteten Netz (eigenes VLAN, Firewall) ausschalten.
- **Abgleich:** Wie bei Ansitel ([Abgleich mit der Anrufliste](../wb_voip_anlagen/04-call-list-sync.md): Fenster, Ruhezeit, Zuordnung, Datenschutz). Reines Asterisk ruft die
  Mitglieder einer Warteschlange direkt an, FreePBX über `Local`-Kanäle; beides wird erkannt. Eine Handy-Mailbox hinter
  einer Weiterleitung zählt als Weiterleitung (wie bei Ansitel). Abweichende Wählplan-Formen ergeben im Zweifel
  „verpasst“ statt „anderswo angenommen“, keinen Fehler.
- **Zugangsdaten schützen sich selbst:** Ändert jemand ohne Systemrecht über anderen Code (Superuser-Rechte) ein
  Verbindungsfeld (Host, Port, TLS, CA-Zertifikat, bei der CDR-Datenbank auch Art und Datenbank), verwirft Odoo das
  gespeicherte Secret bzw. Passwort mit Absicht. Es ist dann neu einzutragen.
- Meldungen und Log nennen nie Host, Benutzer, Secret oder Passwort, nur Aktionsname und Fehlerart.

Geprüft im eigenen Testaufbau gegen reines Asterisk 22.10.1 (Debian-Paket; CDR in MariaDB 11.4 und PostgreSQL 17) und
FreePBX 17 mit Asterisk 22.12.0 (MariaDB), siehe [Kompatibilität](../../hilfe/02-compatibility.md).
