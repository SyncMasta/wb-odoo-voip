---
id: "create-pbx"
slug: "/wb-voip/create-pbx"
title: "Anlage anlegen"
sidebar_label: "Anlage anlegen"
sidebar_position: 2
---

# Anlage anlegen

Einstellungen › Technisch › WB VoIP › **Telefonanlagen**. Anlegen und die Verbindungsdaten ändern darf nur die
Systemverwaltung, weil sich der Browser an der eingetragenen Adresse anmeldet und eine falsche Adresse die Zugangsdaten
aller Benutzer abgreifen würde.

| Feld | Bedeutung |
|---|---|
| Name | frei wählbar |
| WebSocket-URL | muss mit `wss://` beginnen, z. B. `wss://pbx.example.com/ws` |
| SIP-Domain | z. B. `pbx.example.com` |
| Land | gilt als Inland bei der Prüfung von Weiterleitungszielen (Anlagen-Anbindung) und der Rufnummernnormalisierung |
| ICE-Server (STUN) | optional, eine URL je Zeile, nur `stun:`, z. B. `stun:stun.example.org:3478`, höchstens 10 Zeilen. Leer reicht, wenn die Anlage die Medien selbst vermittelt. |
| Modus | **Test** simuliert die Gegenstelle ohne echte Anlage (zum Ausprobieren); **Produktiv** meldet sich an der Anlage an |
| Heranholen-Präfix | optional, Wahlpräfix der Anlage zum Heranholen eines klingelnden Kollegen (z. B. `**` bei Asterisk-Anlagen), höchstens 8 Zeichen aus `0-9`, `*`, `#`; leer = Heranholen aus |
| TURN-Server | optional, eine URL je Zeile (höchstens 5), `turn:` oder `turns:`, z. B. `turn:turn.example.com:3478?transport=udp` oder `turns:turn.example.com:5349?transport=tcp`; `turns:` nur über TCP. Leer = kein TURN. |
| TURN-Geheimnis | gemeinsames Geheimnis des TURN-Servers (coturn: `static-auth-secret`). Nur schreibbar, verschlüsselt gespeichert (Fernet), nie wieder angezeigt; „TURN-Geheimnis gespeichert“ zeigt, dass eines vorliegt. Ein leerer Wert ändert nichts; entfernen nur mit dem Knopf „TURN-Geheimnis entfernen“ (Systemverwaltung). |
| Wählformat | wie das Softphone internationale Nummern wählt: **+ als 00** (Standard, `+49 30 …` → `0049 30 …`), **E.164 mit +** (das `+` bleibt) oder **National mit Amtsholung** (Nummern im Land der Anlage national mit `0`, andere Länder mit `00`, beides hinter der Amtsholung). Interne Nebenstellen (ohne führende `0`) und Codes mit `*` oder `#` werden immer unverändert gewählt, auch ohne Amtsholung davor. Grenze von „National“: Die Landesvorwahl wird durch `0` ersetzt. Länder, die die führende `0` auch international behalten (z. B. Italien `+39 06 …`), oder mit anderer nationaler Vorwahl (z. B. Nordamerika/NANP `+1`) brauchen „+ als 00“ oder „E.164 mit +“. |
| Amtsholung | nur beim Wählformat „National mit Amtsholung“: Ziffer(n), die die Anlage vor einer externen Nummer erwartet, z. B. `0`, höchstens 4 Ziffern; leer = keine |
| Abweisen-Code | SIP-Status beim Ablehnen eines eingehenden Anrufs: **603 Decline** (Standard) oder **486 Busy Here** (manche Anlagen leiten nur 486 an Anrufer oder Mailbox weiter). In beiden Fällen steht der Anruf in der Anrufliste als „abgelehnt“ (nicht „besetzt“). |
| Erkennung „anderswo angenommen“ | Standard an: Ein CANCEL mit `Reason: SIP;cause=200;text="Call completed elsewhere"` (RFC 3326) gilt als „anderswo angenommen“, z. B. bei Rufgruppen. Aus, wenn die Anlage diesen Header falsch sendet; der Anruf zählt dann als verpasst. |
| Übergabe mit Rückfrage (REFER mit Replaces) | Standard an. Aus blendet „Mit Rückfrage“ und „Verbinden“ aus (für Anlagen ohne REFER mit Replaces, RFC 3891); blindes Übergeben und die Konferenz im Browser bleiben. |
| DTMF-Verfahren | **RTP (RFC 4733) zuerst** (Standard), Rückfall auf SIP INFO; oder **SIP INFO zuerst**, Rückfall auf RTP |
| Prüfnummer | Nummer, die der Selbsttest „Anlage prüfen“ anruft ([Anlage prüfen](04-check-pbx.md)). Höchstens 16 Zeichen aus `0-9`, `*`, `#`, nicht mit `0` oder `+` am Anfang; die Prüfung weist nur externe Formate ab. Der Prüfanruf geht an der Zielprüfung des Servers und am Anrufprotokoll vorbei: Eine interne Prüfnummer (z. B. Echo- oder Ansage-Nebenstelle) zu wählen, liegt in der Verantwortung der Verwaltung; nie Notruf- oder Kurzwahlnummern und keine `*`-/`#`-Codes, die nach außen weiterleiten; leer = kein Prüfanruf |

Name, Modus, Heranholen-Präfix, Wählformat, Amtsholung, die Schalter unter „Verhalten der Anlage“ und die Prüfnummer
darf auch ein VoIP-Administrator ändern; STUN, TURN-Server und TURN-Geheimnis nur die Systemverwaltung. Neue Anlagen
stehen zunächst auf „Test“; erst nach der Einrichtung der Benutzer auf „Produktiv“ stellen.

:::note Die Einstellungen wirken, sobald das Telefon neu verbindet

Odoo neu laden oder im Softphone „Neu verbinden“.
Bis dahin arbeitet ein offener Tab mit dem alten Stand. Welche Werte für welche Anlage passen, steht in
[Kompatibilität](../../hilfe/02-compatibility.md).

:::
