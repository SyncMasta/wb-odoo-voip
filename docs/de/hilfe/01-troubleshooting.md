---
id: "troubleshooting"
slug: "/troubleshooting"
title: "Fehlersuche"
sidebar_label: "Fehlersuche"
sidebar_position: 1
---

# Fehlersuche

## Verbindung und Anmeldung

| Symptom | Ursache und Abhilfe |
|---|---|
| Symbol gelb, „Telefon läuft in einem anderen Tab“ | Die Anlage nimmt je Nebenstelle nur eine Registrierung an; nur ein Odoo-Tab hält das Telefon. Die anderen Tabs geben Wählen an ihn weiter. Schließt der Tab, übernimmt der nächste. Der Browser muss `navigator.locks` und `BroadcastChannel` unterstützen. |
| Symbol rot, „Nicht verbunden“, Registrierung abgelehnt | Falsches SIP-Passwort oder falsche Nebenstelle, Nebenstelle ist schon an anderer Stelle angemeldet, oder die Anlage lehnt die Registrierung ab. Passwort neu eingeben und Anlage-Log prüfen. WB VoIP versucht es nach 3, 10, 30 Sekunden und danach jede Minute erneut; „Neu verbinden“ im Softphone löst sofort einen Versuch aus. |
| Sofort „Nicht verbunden“ ohne Meldung der Anlage | `wss://`-Adresse falsch oder nicht erreichbar, Zertifikat der Anlage ungültig (siehe unten), Firewall oder Proxy sperrt WebSocket. In der Browser-Konsole (Netzwerk) die Fehlermeldung des WebSocket ansehen. |
| „Telefonie ist noch nicht eingerichtet.“ oder „Softphone ist auf dem Server nicht konfiguriert.“ | Zweite Meldung: `WB_VOIP_FERNET_KEY` fehlt am Odoo-Prozess ([Server-Schlüssel](../erste-schritte/05-server-key.md)). Erste Meldung: Telefonie ist für den Benutzer noch nicht fertig eingerichtet ([Benutzer einrichten](../module/wb_voip/05-users.md)). |
| „Telefon ist für diesen Benutzer nicht eingerichtet.“ | Anlage und SIP-Benutzer am Benutzer eintragen; Gruppe „WB VoIP / Benutzer“ prüfen. |
| Zertifikatsfehler bei `wss://` | Der Browser prüft das TLS-Zertifikat der Anlage wie bei jeder Webseite: gültig, nicht abgelaufen, Name passt zum Host der URL, vollständige Kette. Selbstsignierte Zertifikate lehnt der Browser ab. Zertifikat auf der Anlage erneuern; zum Prüfen die `https://`-Adresse desselben Hosts im Browser öffnen. |
| Mikrofon wird nicht gefragt oder „Browser unterstützt das Softphone nicht“ | Odoo läuft nicht über HTTPS (kein sicherer Kontext) oder der Browser ist zu alt. |

## Ton, Wählen und Übergabe

| Symptom | Ursache und Abhilfe |
|---|---|
| Kein Ton oder einseitiger Ton | Medien kommen nicht durch (ICE). Prüfen: Mikrofon im Browser erlaubt; die Anlage vermittelt Medien selbst oder ein erreichbarer `stun:`-Server ist an der Anlage eingetragen; Firewall lässt die Medienports (UDP, Bereich der Anlage) zu. Hinter symmetrischem NAT ohne Medienvermittlung durch die Anlage einen TURN-Server eintragen ([TURN](../module/wb_voip/03-turn.md)). „Anlage prüfen“ zeigt, ob Ton ankommt. |
| Anruf steht als „verpasst“, obwohl ein Kollege angenommen hat (Rufgruppe) | Die Anlage sendet beim Abbruch keinen Reason-Header „Call completed elsewhere“, oder die Erkennung ist an der Anlage ausgeschaltet. Umgekehrt (alles „anderswo“): Erkennung ausschalten. Danach neu verbinden. |
| Tastentöne (DTMF) kommen nicht an | DTMF-Verfahren an der Anlage umstellen (RTP zuerst bzw. SIP INFO zuerst), dann neu verbinden. |
| „Verbinden“ (Übergabe mit Rückfrage) scheitert | Die Anlage unterstützt REFER mit Replaces nicht. „Übergabe mit Rückfrage“ an der Anlage ausschalten; blindes Übergeben bleibt. |
| Externe Nummern werden falsch gewählt | Wählformat und Amtsholung an der Anlage prüfen ([Anlage anlegen](../module/wb_voip/02-create-pbx.md)); Einstellungen wirken nach dem Neuverbinden. |

## Lizenz

| Symptom | Ursache und Abhilfe |
|---|---|
| „Lizenzpaket zu klein“ | Die Datenbank hat mehr aktive interne Benutzer, als das Paket erlaubt ([Benutzergrenze](../erste-schritte/04-license.md#benutzergrenze)). Lizenz erweitern oder Benutzer archivieren. |
| „Lizenz fehlt oder abgelaufen“ | Lizenz nicht aktiviert, abgelaufen oder die Datenbank passt nicht zur lizenzierten Instanz ([Lizenz aktivieren](../erste-schritte/04-license.md)). Anrufen und Anmelden sind gesperrt, Protokolle bleiben les- und bearbeitbar. Schalter der Schnelltasten bleiben grau. Der Lizenz-Status unter Einstellungen › WB Lizenzen zeigt die Meldung des Lizenzservers. |

## Team und verpasste Anrufe

| Symptom | Ursache und Abhilfe |
|---|---|
| Team zeigt „Die Team-Übersicht ist ausgeschaltet.“ | Schalter je Firma unter Einstellungen › WB VoIP (aktive Firma beachten). |
| Anruf klingelte, aber nichts in „Verpasst“ | Ist gar kein Odoo-Tab mit dem Telefon offen, erfährt Odoo vom Anruf nichts (außer über den Abgleich eines Adapters mit Anrufliste, z. B. Ansitel oder Asterisk/FreePBX). Wird der Tab während des Klingelns geschlossen, beendet der Aufräum-Lauf den Anruf nach 4 Stunden als „fehlgeschlagen“. |

## Adapter „Kennziffern“

| Symptom | Ursache und Abhilfe |
|---|---|
| Kennziffern: Taste meldet, dass der Anruf nicht zustande kam | Die Anlage hat den Code nicht angenommen: Code gegen die Anleitung der Anlage prüfen, Nebenstelle darf den Code wählen (Berechtigung für externe Ziele), das Softphone ist verbunden und gerade frei (sonst 480). Tasten zeigen „Nicht von der Anlage bestätigt“: Der Zustand ist der zuletzt über Odoo geschaltete und kann vom echten abweichen; bei Zweifel am Tischtelefon prüfen. |
| Kennziffern: Eine Taste fehlt | Es braucht Ein- und Ausschaltcode; die Vorlage hat für diese Taste keinen Code (z. B. Anrufbeantworter). |

## Adapter Ansitel

| Symptom | Ursache und Abhilfe |
|---|---|
| Ansitel: Tasten grau, Hinweis, dass die Anlage nicht erreichbar ist | URL und Token an der Anlage prüfen, „Verbindung testen“. Nur `https` mit gültigem Zertifikat; Zeitlimit 10 s, keine Weiterleitungen, keine Proxys. Bei Anlagenfehlern entfallen weitere Aufrufe, bis die Anlage antwortet. |
| Ansitel: Taste grau mit Hinweis „Bitte unter Meine Präferenzen › Telefonie Ihr Handy eintragen.“ | „Mein Handy“ fehlt oder besteht die Zielprüfung nicht (Mehrwert-, Notruf-, Auslandsnummer, [Weiterleitungsziele](../module/wb_voip_anlagen/03-forwarding-targets.md)). |
| Ansitel: AB-Taste grau | Kein persönlicher Token und keine Freigabe für den zentralen Token ([Ansitel einrichten](../module/wb_voip_ansitel/02-setup.md), Punkt 3). |
| Ansitel: Anrufe fehlen im Abgleich | Cron aktiv? Nebenstelle und Gerätezuordnung am Benutzer prüfen; Zeitzone der Anrufliste; Log nach übersprungenen Fenstern durchsuchen. |

## Adapter Asterisk/FreePBX

| Symptom | Ursache und Abhilfe |
|---|---|
| Asterisk: „Asterisk lehnt die AMI-Anmeldung ab.“ oder „Asterisk ist nicht erreichbar.“ | AMI-Benutzer, Secret und `permit` (IP, die die Anlage von Odoo sieht) prüfen; Firewall für 5038/5039; bei TLS Zertifikat, Hostname und CA-Zertifikat. „Die Adresse der Anlage ist nicht erlaubt.“ bzw. „… der CDR-Datenbank …“: Loopback oder gesperrter Adressbereich ([Grenzen und Hinweise](../module/wb_voip_asterisk/04-limits.md)). |
| Asterisk: „TLS zu Asterisk gescheitert (Zertifikat ungültig oder auf diesem Port kein TLS).“ | „AMI mit TLS“ ist an, aber der Port spricht kein TLS (5038 statt 5039, `tlsenable` fehlt), das Zertifikat ist abgelaufen oder von einer unbekannten CA (CA-Zertifikat im PEM-Format eintragen), oder der Hostname im Feld passt nicht zum Zertifikat. Ein neuer Versuch hilft nicht, die Einrichtung ändern. |
| Asterisk: „Asterisk hat die Aktion abgelehnt (Rechte des AMI-Benutzers prüfen: Klasse system, für die Lampen call).“ | Dem AMI-Benutzer fehlt `write = system` (Lampen: `system,call`), oder die Anlage lehnt die Aktion aus einem anderen Grund ab (Modul nicht geladen, z. B. `res_pjsip` für `PJSIPShowEndpoints`). Nach einer Änderung an `manager.conf` bzw. `manager_custom.conf` `manager reload`. |
| Asterisk: „Asterisk hat unverständlich geantwortet.“ | Am eingetragenen Port antwortet kein AMI (anderer Dienst, z. B. SSH oder HTTP), oder ein Proxy verändert die Antwort. Host und Port prüfen (AMI: 5038, mit TLS 5039). |
| Asterisk: „Das Ziel der Rufumleitung ist für Asterisk nicht gültig.“ | Das Ziel der Taste bzw. „Mein Handy“ hat nach dem Umwandeln in die Wählform mehr als 32 Zeichen oder andere Zeichen als Ziffern, `*`, `#` und `+`. Ziel an der Taste oder am Benutzer korrigieren. |
| Asterisk: „Die CDR-Zeitzone ist auf dem Server unbekannt.“ | Auf dem Odoo-Server fehlt die gewählte Zeitzone (Paket `tzdata` bzw. Python-Paket `tzdata`). Paket installieren oder eine andere Zone wählen. |
| Asterisk: „TLS zur CDR-Datenbank gescheitert (nicht angeboten oder Zertifikat ungültig).“ | MySQL/MariaDB bietet kein TLS an (`have_ssl`, Zertifikat in der Serverkonfiguration), das Zertifikat ist abgelaufen oder von einer unbekannten CA, oder der Hostname passt nicht. Odoo sendet dann keine Anmeldedaten. PostgreSQL meldet Zertifikatsfehler derzeit als „nicht erreichbar“. |
| Asterisk: Tasten grau | Nebenstelle am Benutzer entspricht keinem PJSIP-Endpunkt (Kennung = Endpunktname), oder das AMI ist nicht erreichbar. Eine AB-Taste gibt es bei Asterisk nicht. |
| Asterisk: Anrufe fehlen im Abgleich | Amtsleitungen eingetragen? „Verbindung testen“ meldet „Anrufliste lesbar“? Zeitzone der CDR-Daten gegen `/etc/localtime` der Anlage prüfen (nach einer Änderung Asterisk neu starten); bei MySQL/MariaDB PyMySQL auf dem Server. |

Bei Problemen mit der Lizenz oder dem Produkt: support@wissen-beratung.de. Das Odoo-Log enthält nie Zugangsdaten; für eine
Fehlermeldung genügen Zeitpunkt, Benutzer und die Meldung im Softphone.
