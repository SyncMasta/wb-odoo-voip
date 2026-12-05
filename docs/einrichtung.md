# WB VoIP einrichten

Diese Anleitung führt durch die Einrichtung von `wb_voip`, `wb_voip_crm` und der Anlagen-Anbindung (`wb_voip_anlagen`, bei Ansitel-Anlagen mit `wb_voip_ansitel`) in Odoo 19; Abschnitt 9a beschreibt die Anruflisten (`wb_voip_kampagne`). Sie richtet sich
an die Person, die Odoo betreibt (Zugriff auf Server und Systemverwaltung). Die englische Fassung steht in
[setup.md](setup.md). Funktionsumfang und Stand: [README](../README.md).

Oberfläche: Englisch und Deutsch (die Bezeichnungen in dieser Anleitung sind die deutschen).

Beispieladressen in dieser Anleitung (`pbx.example.com`, Nummern im Bereich `030 23125 xxx`) sind erfunden.

## 1. Voraussetzungen

| | |
|---|---|
| Odoo | 19.0, Community oder Enterprise. In Enterprise darf das Odoo-Modul `voip` nicht installiert sein (`wb_voip` schließt es aus). |
| Odoo-Module | `mail`, `phone_validation`, `bus`, `web` (Standard), `wb_license_client` (Lizenz-Client); für `wb_voip_crm` zusätzlich `crm` |
| Python | `cryptography` (im offiziellen Odoo-Image enthalten); `phonenumbers` (**Pflicht**: Rufnummernprüfung und Gebührensperre; ohne das Paket werden alle Zielnummern abgelehnt, die Manifeste fordern es) |
| Odoo-Adresse | **HTTPS mit gültigem Zertifikat.** Der Browser gibt Mikrofon und WebRTC nur in einem sicheren Kontext frei. |
| Telefonanlage | SIP über WebSocket mit TLS (`wss://`, RFC 7118) und WebRTC-fähigen Nebenstellen, eine Nebenstelle je Benutzer |
| Netzwerk | Der Browser jedes Benutzers erreicht die `wss://`-Adresse der Anlage und deren Medienports. |
| ICE | Optional: eigene STUN-Server (`stun:`) und ein eigener TURN-Server mit zeitlich begrenzten Zugangsdaten (Abschnitt 5, „TURN“). Ohne Eintrag fragt der Browser keinen fremden STUN- oder TURN-Server. |
| Browser | aktueller Chrome, Edge oder Firefox |
| Lizenz | gültiger Lizenzschlüssel für den Produktcode `VOIP`, Paket für alle aktiven internen Odoo-Benutzer |

## 2. Installation

1. `wb_voip` und `wb_license_client` in den Addons-Pfad legen. Für die CRM-Anbindung auch `wb_voip_crm`, für Schnelltasten und
   Anrufabgleich `wb_voip_anlagen`, für eine Ansitel-Anlage zusätzlich `wb_voip_ansitel` (das `wb_voip_anlagen` mitbringt).
2. Apps-Liste aktualisieren (Entwicklermodus) und **WB VoIP** installieren. `wb_license_client` wird als Abhängigkeit
   mit installiert.
3. `wb_voip_crm` installiert sich selbst, sobald `crm` und `wb_voip` installiert sind (`auto_install`). Es hat keine
   eigene Einrichtung.
4. `wb_voip_anlagen` und `wb_voip_ansitel` installieren sich nicht selbst. `wb_voip_anlagen` (kostenlos) bringt Schnelltasten
   und den Adapter „Kennziffern“ für Anlagen ohne Schnittstelle; `wb_voip_ansitel` (kostenlos) wird nur gebraucht, wenn
   die Anlage von Ansitel stammt (Abschnitt 10). Beide setzen `wb_voip` ab 19.0.9.2.0 voraus; Odoo prüft Modulversionen
   nicht, `wb_voip` also gemeinsam aktualisieren.

Die Menüs unter Einstellungen › Technisch erscheinen nur im Entwicklermodus (Einstellungen › „Entwicklermodus aktivieren“).

Beim Installieren von `wb_voip` werden die Benutzer `base.user_root` und `base.user_admin` einmalig in die Gruppe
„WB VoIP: Administrator“ aufgenommen. Weitere Benutzer ordnet man selbst zu (Abschnitt 6).

## 3. Lizenz aktivieren

`wb_voip` prüft über `wb_license_client` die Lizenz für den Produktcode `VOIP`. Aktivieren (nur Systemverwaltung):

1. Einstellungen › **WB Lizenzen** › **Lizenz aktivieren**.
2. Produktcode `VOIP`, Lizenzschlüssel (Format `WB-XXXX-…`) und Aktivierungs-Code (25 Zeichen in 5er-Gruppen, aus dem
   Portal-Download) eintragen. Das API-Secret (`WBS-…`) ist optional und kommt mit dem Schlüssel, falls eines
   ausgegeben wurde. Die Pflichtbestätigungen (EULA, AGB, Datenschutzhinweis) setzen und bestätigen.
3. Unter **Lizenz-Status** prüfen, dass die Lizenz „aktiv“ ist. Ein täglicher Lauf gleicht sie mit dem Lizenzserver
   ab; ist der Server kurz nicht erreichbar, gilt die Lizenz zunächst weiter.

Testsysteme (eine Datenbank, die nicht die lizenzierte Produktivinstanz ist) laufen zeitlich begrenzt zur Probe; danach
braucht die Datenbank eine DEV-Lizenz, und eine kopierte Datenbank sollte neutralisiert werden. Nach einem Umzug auf eine
andere Domain oder Datenbank beantragt man unter **Migration beantragen** die Umstellung. Fragen zur Lizenz:
support@wissen-beratung.de.

Ohne gültige Lizenz zeigt das Softphone „Lizenz fehlt oder abgelaufen“. Anrufen und Anmelden an der Anlage sind dann
gesperrt; Listen, Formulare und bereits erfasste Protokolle bleiben les- und bearbeitbar.

**Benutzergrenze.** Lizenziert werden alle aktiven internen Odoo-Benutzer, auch solche ohne Telefon. Nicht mit zählen
Portal- und öffentliche Benutzer, archivierte Benutzer und der Systembenutzer (`__system__`/OdooBot). Hat die Datenbank
mehr aktive interne Benutzer, als das Paket erlaubt, ist alles Neue gesperrt wie ohne Lizenz: Anrufe beginnen oder
annehmen, Schnelltasten schalten, Skripte starten, Leads holen. Begonnenes lässt sich beenden: laufende Gespräche
weiterführen und auflegen, Protokoll und Notiz speichern, Anrufer zuordnen und Vorgang setzen (bis 24 Stunden nach dem
Ende des Anrufs), im laufenden Skript weiter- und zurückblättern, ein Kampagnen-Ergebnis buchen oder einen gehaltenen
Lead freigeben. Nach dem letzten Gespräch meldet sich das Softphone ab und zeigt „Lizenzpaket zu klein“. Administratoren
(Gruppe Einstellungen) sehen die Zahlen („Ihr Paket „WB VoIP“ erlaubt 5 Benutzer, diese Datenbank hat 6 aktive Benutzer.
Bitte Lizenz erweitern.“), alle anderen „Ihr WB-VoIP-Lizenzpaket ist zu klein. Bitte informieren Sie Ihren
Administrator.“ Fehlt die Lizenz oder ist sie abgelaufen, gilt diese Ausnahme nicht. Dasselbe gilt für die
Zusatzlizenzen `VSKR` (Gesprächsskripte) und `VKMP` (Anruflisten). Das Anlegen von Benutzern bleibt immer möglich;
überschreitet ein neuer, reaktivierter oder vom Portal- zum internen Benutzer gewechselter Benutzer (auch über das
Gruppenformular) eine installierte WB-VoIP-Lizenz, erscheint ein Hinweis. Er nutzt den zuletzt gespeicherten Lizenzstand
und fragt den Lizenzserver nicht ab. Den Stand zeigt Einstellungen › WB VoIP › **Lizenzierte Benutzer**. Abhilfe: Lizenz
erweitern oder nicht mehr benötigte Benutzer archivieren.

## 4. Server-Schlüssel `WB_VOIP_FERNET_KEY`

SIP-Passwörter (und bei Ansitel die API-Token) speichert WB VoIP nur als Fernet-Chiffrat. Der Schlüssel liegt **nicht**
in Odoo, sondern nur in der Umgebung des Odoo-Prozesses.

1. Schlüssel erzeugen:

   ```bash
   python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

2. Ergebnis als Umgebungsvariable `WB_VOIP_FERNET_KEY` für den Odoo-Prozess setzen (Systemd-Unit, Container-Umgebung
   oder Ihre Verwaltung der Umgebungsvariablen) und Odoo neu starten. Bei mehreren Odoo-Workern oder -Servern auf derselben
   Datenbank muss überall derselbe Schlüssel stehen.
3. Schlüssel geheim halten: nie in die Datenbank, in Systemparameter, Logs, Tickets oder ein Repository. Eine Kopie
   gehört in den Passwortspeicher des Betreibers.

Fehlt der Schlüssel, lässt sich kein Passwort speichern und das Softphone meldet, dass es auf dem Server nicht konfiguriert ist.

**Schlüsselwechsel und Verlust:** Mit einem neuen Schlüssel lassen sich die gespeicherten Chiffrate nicht mehr lesen.
Alle SIP-Passwörter müssen dann neu eingegeben werden (jeder Benutzer unter Meine Präferenzen › Telefonie oder ein
VoIP-Administrator am Benutzer); bei Ansitel auch der zentrale und alle persönlichen Token. Einen Schlüssel also nur
bewusst wechseln.

## 5. Anlage anlegen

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
| Prüfnummer | Nummer, die der Selbsttest „Anlage prüfen“ anruft (unten). Höchstens 16 Zeichen aus `0-9`, `*`, `#`, nicht mit `0` oder `+` am Anfang; die Prüfung weist nur externe Formate ab. Der Prüfanruf geht an der Zielprüfung des Servers und am Anrufprotokoll vorbei: Eine interne Prüfnummer (z. B. Echo- oder Ansage-Nebenstelle) zu wählen, liegt in der Verantwortung der Verwaltung; nie Notruf- oder Kurzwahlnummern und keine `*`-/`#`-Codes, die nach außen weiterleiten; leer = kein Prüfanruf |

Name, Modus, Heranholen-Präfix, Wählformat, Amtsholung, die Schalter unter „Verhalten der Anlage“ und die Prüfnummer
darf auch ein VoIP-Administrator ändern; STUN, TURN-Server und TURN-Geheimnis nur die Systemverwaltung. Neue Anlagen
stehen zunächst auf „Test“; erst nach der Einrichtung der Benutzer auf „Produktiv“ stellen.

**Die Einstellungen wirken, sobald das Telefon neu verbindet:** Odoo neu laden oder im Softphone „Neu verbinden“.
Bis dahin arbeitet ein offener Tab mit dem alten Stand. Welche Werte für welche Anlage passen, steht in
[kompatibilitaet.md](kompatibilitaet.md).

### TURN (coturn mit `use-auth-secret`)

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

### Anlage prüfen (Selbsttest)

Der Knopf **Anlage prüfen** im Formular der Anlage prüft die Verbindung aus dem Browser heraus. Er erscheint nur für
VoIP-Administratoren, die selbst eine Nebenstelle an dieser Anlage haben, und muss im Tab laufen, der das Telefon hält.
Auf der Seite „Prüfung starten“ drücken; die Prüfung dauert etwa 15 Sekunden und zeigt vier Punkte:

1. an der Anlage registriert;
2. Prüfanruf auf die Prüfnummer binnen 10 s angenommen;
3. Ton binnen 5 s empfangen;
4. DTMF „1“ gesendet.

- **Prüfnummer:** Empfohlen ist eine Ansage der Anlage (Playback): Sie sendet Ton, ohne dass jemand spricht. Bei einem
  Echo-Test bitte etwas sagen, sobald der Anruf angenommen ist.
- Punkt 3 ist eine Schätzung: Er misst nur, ob der Pegel der Empfangsspur eine Schwelle (etwa −46 dBFS) überschreitet,
  nicht die Sprachqualität.
- Punkt 4 bestätigt nur den Versand auf SIP-Ebene (RTP-Ton vom Browser angenommen bzw. SIP INFO mit 2xx beantwortet),
  nicht, dass die Anlage die Ziffer erkannt hat.
- Während der Prüfung werden eingehende Anrufe abgewiesen (480) und erscheinen als verpasst.
- Das Ergebnis steht an der Anlage im Reiter „Prüfungen“: Benutzer, Zeitpunkt, die vier Punkte, Meldung und die
  Browser-Kennung (User-Agent, höchstens 200 Zeichen). Lesen dürfen VoIP-Administratoren, löschen nur die
  Systemverwaltung.

## 6. Benutzer einrichten

1. **Gruppe zuweisen:** Benutzerformular › Zugriffsrechte: „WB VoIP: Benutzer“ für alle, die telefonieren, „WB VoIP:
   Administrator“ für die Pflege von Anlagen, Nebenstellen und Einstellungen. Der Administrator schließt die
   Benutzergruppe ein. **Systemadministratoren (Gruppe „Administration: Einstellungen“) bekommen die VoIP-Gruppen nicht
   automatisch:** Für die VoIP-Menüs und -Einstellungen brauchen auch sie die Gruppe „WB VoIP: Administrator“.
2. **Nebenstelle:** Benutzerformular, Reiter „Telefonie“ (ändern dürfen nur VoIP-Administratoren, alle anderen sehen die Felder nur schreibgeschützt): Telefonanlage und SIP-Benutzer (die Nebenstelle auf
   der Anlage) wählen. Jede Nebenstelle gehört genau einem Benutzer und einer Anlage.
3. **SIP-Passwort:** setzt der Benutzer selbst unter Meine Präferenzen › **Telefonie** (Feld „SIP-Passwort“) oder ein
   VoIP-Administrator im Benutzerformular. Das Feld ist nur schreibbar, nie lesbar; die Anzeige „Gespeichert – zum Ändern
   neu eingeben“ zeigt, dass eines vorliegt. Entschlüsselt wird es nur bei der Anmeldung des Benutzers selbst.
4. Der Benutzer lädt Odoo neu. Das Telefonsymbol in der Kopfzeile zeigt den Zustand: grün verbunden, grau aus, gelb in
   einem anderen Tab, rot getrennt, ohne Lizenz oder nicht eingerichtet. Beim ersten eingehenden Anruf fragt der Browser
   nach der Erlaubnis für Benachrichtigungen und Mikrofon.

### Favoriten, Fenster und Kontaktkarte

- **Fenster:** Das Softphone-Fenster zieht der Benutzer am Kopf an eine Ecke (rastet im Abstand von 48 px ein) oder an
  eine freie Stelle; Breite und Höhe ändert er an den Griffen oder mit den Pfeiltasten. Das Menü „Fensterposition“ im Kopf bietet
  die vier Ecken und „Position zurücksetzen“. Gespeichert wird je Benutzer, nichts davon braucht Einrichtung. Unter
  576 px Breite bleibt das Vollbild-Blatt.
- **Eigene Favoriten:** Jeder Benutzer pflegt sie unter Meine Präferenzen › Telefonie › „Meine Favoriten“ und „Meine
  Favoriten-Gruppen“ (Kontakt, Kollege oder Rufnummer; höchstens 100 Favoriten und 20 Gruppen). Dort steht auch die
  „Übergabe“ (blind oder mit Rückfrage, Standard mit Rückfrage; das Update auf 19.0.9.2.1 stellt „direkt“ bei allen Benutzern auf „mit Rückfrage“ um), die ein Klick auf einen Favoriten im Gespräch auslöst.
- **Globale Favoriten und Gruppen** (Einstellungen › Technisch › WB VoIP › Favoriten bzw. Favoriten-Gruppen, nur VoIP-
  Administratoren): Globale Favoriten sieht jeder VoIP-Benutzer, es sei denn, sie stehen in einer globalen Gruppe; dann gilt die
  Sichtbarkeit der Gruppe. Eine globale Gruppe sehen nur die unter „Sichtbar für“ gewählten Benutzergruppen (leer: alle);
  ein Favorit, der nur in für den Benutzer verborgenen Gruppen steht, bleibt ebenfalls verborgen.
- **Dynamische globale Gruppen** füllen sich beim Laden, immer mit den Rechten des Lesenden und höchstens mit der
  eingestellten Zahl (1 bis 200, Standard 50): VoIP-Kollegen, Kontakte mit gewählten Schlagwörtern, ein Filter auf Kontakten
  oder Benutzern (nur Administratoren, nur Literale). Mit `wb_voip_hr` kommen Abteilungen dazu, mit `wb_voip_project` die
  Kunden von Projekten und Aufgaben; beide Module installieren sich selbst, sobald Mitarbeiter bzw. Projekt und `wb_voip`
  vorhanden sind. Eintrag „übernehmen“ macht daraus einen eigenen Favoriten.
- **Favoriten-Fenster:** Der Stern im Kopf des Softphones öffnet es, angedockt (rechts, links, oben, unten) oder schwebend.
  In der Standardecke öffnet es links vom Softphone. Bei offenem Anrufer-Fenster rückt das Softphone zur Seite, das
  angedockte Favoriten-Fenster folgt und liegt über dem Anrufer-Fenster. Im Gespräch bietet der Stern in der
  Anrufansicht die Favoriten bei jeder Breite an; die Übergabe per Favorit hängt also nie vom Fenster ab. Unter 576 px ist es ein Reiter im Softphone.
- **Datenschutz bei Kollegen:** Ein Statuspunkt (frei, telefoniert, klingelt) erscheint nur bei eingeschalteter
  Team-Übersicht der Firma, deren Vorgaben (Abschnitt 8) deshalb auch für Favoriten gelten. Ohne sie zeigt ein Kollegen-
  Favorit nur Name und Nebenstelle und lässt sich weiter anrufen und für Übergaben nutzen, aber nicht heranholen.
- **Kontaktkarte:** Das Karten-Symbol in den Listen Anrufe, Verpasst, Kontakte und bei Kontakten in den Favoriten öffnet
  den Kontakt mit Kontaktkopf, Kontaktfeldern, letzten Protokollen und offenen Aufgaben (ohne Notiz, es läuft kein
  Gespräch). Der Aufbau ist das Fenster „Kontaktkarte“ im Layout-Designer (Einstellungen › Technisch › WB VoIP ›
  Layout-Designer); mit `wb_voip_crm` gibt es zusätzlich den Block „Vorgänge“. Wer den Kontakt nicht lesen darf, sieht
  „Kein Zugriff“. Pflegbare Serverbuttons gibt es auf der Kontaktkarte nicht, sie gehören zu einem Anruf.

### Tastenkürzel, Übergabe bei Annahme und Headset

- **Tastenkürzel:** Meine Präferenzen › Telefonie › „Tastenkürzel“. Standard: Annehmen `Alt+Umschalt+Y`, Auflegen
  `Alt+Umschalt+E`, Halten `Alt+Umschalt+H`, Stumm `Alt+Umschalt+S`, Übergabe `Alt+Umschalt+R`, Softphone öffnen
  `Alt+Umschalt+P`, Favoriten 1 bis 9 `Strg+Umschalt+1` bis `9`. „Zuordnen“ nimmt die nächste Tastenkombination auf
  (Escape bricht ab), „Zurücksetzen“ stellt eine Zeile oder alle auf den Standard. Abgelehnt werden reservierte
  Kürzel (Browser und Odoo), Doppelbelegungen und `Strg+Alt` (AltGr). In Eingabefeldern wirken nur Annehmen und
  Auflegen, im Telefon-Tab nur, wenn ein Anruf klingelt bzw. die Leitung belegt ist; sonst geht die Taste an das Feld.
  In einem Neben-Tab ist der Anrufzustand nicht bekannt, dort fangen die beiden Kürzel die Taste auch ohne Anruf ab (am
  Mac sind `Wahl+Umschalt+Y`/`E` dort beim Tippen verloren; bei Bedarf andere Kürzel wählen). Das Kürzel gilt in jedem
  Odoo-Tab; ein Neben-Tab leitet es an den Telefon-Tab weiter, außer „Übergabe“: Die Eingabe der Zielnummer erscheint
  im Telefon-Tab, deshalb meldet ein Neben-Tab nur, dass die Übergabe dort zu finden ist.
  Grenzen: Windows kann `Alt+Umschalt` oder `Strg+Umschalt` zum Umschalten der Tastaturbelegung verwenden (dann in den
  Systemeinstellungen abschalten oder ein anderes Kürzel wählen); am Mac trifft `Alt+Umschalt+Y` bei deutscher
  Tastatur unter Umständen Z; Tastenkürzel von Odoo Enterprise oder Fremdmodulen kennt WB VoIP nicht.
- **Übergabe:** Dieselbe Seite wählt die Art, die ein Klick auf einen Favoriten im Gespräch auslöst: „direkt“, „mit
  Rückfrage“ oder „bei Annahme“. Bei „bei Annahme“ gilt die Wartezeit (5 bis 120 s, Standard 20 s): Der Anrufer bleibt
  in der Warteschleife beim Übergebenden, bis der Dritte annimmt; nimmt er nicht an (Zeit, besetzt, abgelehnt), ist der
  Anrufer wieder beim Übergebenden. Eine Mailbox des Dritten zählt als angenommen. Mit „Erst selbst sprechen“ spricht der
  Übergebende vorher mit dem Dritten, „Übergabe abbrechen“ holt den Anrufer zurück. Voraussetzung ist „Übergabe mit
  Rückfrage“ an der Anlage (Abschnitt 5). **Hinweis zu „direkt“:** Was geschieht, wenn niemand annimmt, bestimmt der
  Wählplan der Telefonanlage, nicht WB VoIP (bei einer Asterisk-Testanlage wurde der Anrufer nach dem Zeitablauf getrennt,
  ohne Rückruf zum Übergebenden). Wer den Anrufer zurückbekommen will, nimmt „bei Annahme“.
- **Headset (Modul `wb_voip_headset`, optional):** Modul installieren, Odoo neu laden. Unter Meine Präferenzen ›
  Telefonie › Headset auf „Headset verbinden“ klicken und im Browser-Dialog das Headset wählen (nur nach einem Klick
  fragt der Browser). Voraussetzungen: Chrome oder Edge (WebHID; Firefox und Safari bieten es nicht), Odoo über HTTPS,
  ein Headset der HID-Klasse „Telephony“; Bluetooth-Headsets nur mit ihrem USB-Dongle. Der Selbsttest unter dem Knopf
  zeigt jeden erkannten Tastendruck. Danach verbindet sich das Telefon selbst; die Freigabe merkt sich nur der Browser
  (Knopf „Trennen“ widerruft sie), Gerätedaten gehen nie an Odoo. Es wirkt nur im Telefon-Tab; ein zweiter Tab meldet
  das. Ohne passende Tasten oder LEDs funktioniert das Telefon wie bisher.

## 7. Rechte

Geprüft gegen Zugriffsrechte (`ir.model.access.csv`), Datensatzregeln und die Prüfungen im Code. „VoIP-Administrator“
ist die Gruppe „WB VoIP: Administrator“. **Die Systemverwaltung (Gruppe „Administration: Einstellungen“) schließt die
VoIP-Gruppen nicht ein.** Wer beides braucht, gehört beiden Gruppen an; nur `admin` und der Systembenutzer werden bei der
Installation in die VoIP-Gruppe aufgenommen.

| Aktion | Benutzer | VoIP-Administrator | Systemverwaltung |
|---|---|---|---|
| Softphone nutzen, anrufen, Anrufe annehmen | ja (mit Lizenz) | ja | nur mit VoIP-Gruppe |
| Eigene Anrufe und Protokolle sehen, anlegen, ändern | ja | ja | nur mit VoIP-Gruppe |
| Fremde Anrufe und Protokolle sehen | nein | ja, alle | nur mit VoIP-Gruppe |
| Anrufe und Protokolle löschen | nein | ja | nur mit VoIP-Gruppe |
| Eigenes SIP-Passwort setzen | ja | ja | nur mit VoIP-Gruppe |
| SIP-Passwort anderer Benutzer setzen | nein | ja | nur mit VoIP-Gruppe |
| SIP-Passwort lesen | nie | nie | nie (nur Chiffrat in der Datenbank) |
| Telefonanlage und Nebenstelle am Benutzer lesen | ja (VoIP-Benutzer) | ja | ja |
| Telefonanlage und Nebenstelle am Benutzer setzen | nein | ja | nur mit VoIP-Gruppe |
| Persönliche Einstellungen (Fenster, Favoriten, Kürzel, Wartezeit) lesen und ändern | nur die eigenen | nur die eigenen | bei allen Benutzern |
| Anlage lesen | ja | ja | ja |
| Anlage: Name, Modus, Heranholen-Präfix ändern | nein | ja | ja |
| Anlage anlegen, löschen; WebSocket-URL, SIP-Domain, ICE-Server, Land ändern | nein | nein (ohne Systemrecht) | ja |
| Anruf-Buttons und Assistent-Buttons ansehen | ja (nur Lesen) | ja, anlegen, ändern, löschen | nur mit VoIP-Gruppe |
| Buttons mit Python-Code anlegen oder ändern (Assistent) | nein | nein (ohne Systemrecht) | ja (mit VoIP-Administrator) |
| Fenster-Layouts und Layout-Designer | nein | ja (Menü nur mit Zugang zu den Einstellungen) | nur mit VoIP-Gruppe |
| Löschfrist, Team-Übersicht, Gesprächsdauer einstellen | nein | ja (Einstellungsseite braucht Zugang zu den Einstellungen) | nur mit VoIP-Gruppe |
| Lizenz aktivieren, Migration beantragen | nein | nein | ja |
| Anlagen-Anbindung: Schnittstelle (Typ, aktiv, Kennziffern), Ansitel-URL, zentraler Token, Zeitzone | nein | nein (ohne Systemrecht) | ja |
| Anlagen-Anbindung: Nebenstelle am Benutzer lesen (Block im Benutzerformular) | nein | ja | ja (mit VoIP-Administrator) |
| Anlagen-Anbindung: Nebenstelle, persönlicher Token, AB-Freigabe setzen | nein | nein (ohne Systemrecht) | ja (mit VoIP-Administrator) |
| Anlagen-Anbindung: Geräte lesen (Menü) | nein | ja | ja (Menü nur mit VoIP-Administrator) |
| Anlagen-Anbindung: Geräte ändern, „Geräte aus Anlage laden“, weitere interne Ziele | nein | nein (ohne Systemrecht) | ja |
| Anlagen-Anbindung: Tasten ansehen | ja (nur Lesen) | ja, Beschriftung, Art, Reihenfolge pflegen | nur mit VoIP-Gruppe |
| Anlagen-Anbindung: feste und interne Tastenziele setzen | nein | nein (ohne Systemrecht) | ja (mit VoIP-Administrator) |
| Ansitel: „Verbindung testen“ (bei „Kennziffern“ gibt es sie nicht) | nein | ja | ja (mit VoIP-Administrator) |
| Anlagen-Anbindung: Tasten schalten | ja, nur für sich | ja | nur mit VoIP-Gruppe |
| Anlagen-Anbindung: „Mein Handy“ setzen | ja, nur für sich | ja | ja |
| CRM: Anrufe und Protokolle am Vorgang sehen | eigene | alle | nur mit VoIP-Gruppe |
| CRM: technisches Feld Anruf → Vorgang lesen | nein | nein | ja (mit VoIP-Gruppe, sonst kein Zugriff auf Anrufe) |

Hinweis zu den Menüs: Das Menü „WB VoIP“ unter Einstellungen › Technisch ist für VoIP-Administratoren sichtbar, aber nur
im Entwicklermodus.

## 8. Team-Übersicht, Datenschutz und Betriebsrat

Der Reiter „Team“ im Softphone zeigt Kollegen mit Status frei, telefoniert, klingelt oder abgemeldet. Das ist eine
Verarbeitung personenbezogener Daten von Beschäftigten (Anwesenheit und Telefonstatus).

- **Standard: eingeschaltet.** Ab Version 19.0.4.5.0 ist die Übersicht für alle Firmen an; das Update schaltet sie für
  vorhandene Firmen ein. Die Gesprächsdauer ist standardmäßig **aus**.
- **Verantwortung beim Betreiber.** Die datenschutzfreundliche Voreinstellung (Art. 25 DSGVO) liegt beim Betreiber:
  Schalten Sie die Übersicht **aus, bis die Beschäftigten informiert sind** (Informationspflicht Art. 13 DSGVO), und prüfen
  Sie, ob eine Datenschutz-Folgenabschätzung (Art. 35 DSGVO) nötig ist.
- **Betriebsrat.** Ist ein Betriebsrat vorhanden, ist die Einführung einer technischen Einrichtung, die geeignet ist,
  Verhalten oder Leistung zu überwachen, mitbestimmungspflichtig (§ 87 Abs. 1 Nr. 6 BetrVG). Nutzen Sie die Übersicht erst
  nach dessen Zustimmung (in der Regel Betriebsvereinbarung); bis dahin ausschalten. Das gilt ebenso für den Abgleich mit
  der Anrufliste der Anlage (Abschnitt 10).
- **Schalter je Firma:** Einstellungen › **WB VoIP** › „Team-Übersicht anzeigen“ und „Gesprächsdauer im Team anzeigen“.
  Maßgeblich ist die Firma, in der die Person gerade arbeitet (aktive Firma). Beim Ausschalten löscht Odoo die gespeicherten
  Lebenszeichen aller Benutzer dieser Firma.
- **Was Kollegen sehen:** nur Name, Nebenstelle, Status und bei „telefoniert“ (wenn eingeschaltet) die Dauer; nie
  Gegennummer, Kontakt oder Notiz. Als Anwesenheit speichert Odoo nur den Zeitpunkt des letzten Lebenszeichens des
  Telefon-Tabs; nach 150 Sekunden ohne Meldung gilt der Kollege als „abgemeldet“, beim Abmelden wird es gelöscht.
- **Verpasste Anrufe:** Kollegen derselben Firma sehen bei einem von ihnen angenommenen Anruf Name, Dauer und Notiz des
  Annehmenden. Das Notizfeld eingehender Anrufe weist darauf hin.

**Löschfrist.** Einstellungen › **WB VoIP** › „Löschfrist für Anrufdaten“ (Systemparameter `wb_voip.aufbewahrung_monate`):
Standard **12 Monate**, `0` = nie löschen. Ein täglicher Lauf entfernt beendete Anrufe, die älter sind; die
Anrufprotokolle bleiben erhalten. Legen Sie die Frist passend zu Ihrem Löschkonzept fest und dokumentieren Sie sie im
Verzeichnis von Verarbeitungstätigkeiten (Art. 30 DSGVO).

Buttons vom Typ „Webadresse“ geben Rufnummer und Kontakt-ID an den Betreiber der Adresse weiter: Bei externen Diensten
einen Vertrag zur Auftragsverarbeitung (Art. 28 DSGVO) schließen und bei Anbietern außerhalb der EU/des EWR die
Drittlandübermittlung prüfen.

### Datenschutz am Benutzer (ab 19.0.9.0.0)

Nebenstelle und Telefonanlage am Benutzer sehen nur VoIP-Benutzer und Systemadministratoren; wer nur das Recht
„Zugriffsrechte“ hat, bekommt beim Lesen oder Schreiben per RPC einen Zugriffsfehler. Persönliche Einstellungen (Fenster,
Favoriten, Tastenkürzel, Wartezeit) liest und ändert der Benutzer selbst; daneben nur Systemadministratoren (Gruppe
„Administration: Einstellungen“), und zwar bei allen Benutzern. Setzen können Nebenstelle und Anlage weiter nur
VoIP-Administratoren.

### Grenzen bei gemeldeten Anrufen (ab 19.0.9.0.0)

Anrufe, die der Browser meldet, kann der Server nicht gegen die Anlage prüfen (ohne Abgleich mit der Anrufliste der Anlage, Abschnitt 10). Deshalb gilt:

- höchstens 30 gemeldete Anrufe je Benutzer und Minute (Konstante `ANRUFE_JE_MINUTE` in `wb_voip/models/wb_voip_anruf.py`;
  der Abgleich mit der Anlage zählt nicht). Jeder eingehende Anruf, der im Browser klingelt, zählt mit: Eine Rufgruppe
  „alle gleichzeitig“ mit mehr als 30 Anrufen pro Minute je Mitarbeiter kann die Grenze erreichen, darüber hinaus
  gemeldete Anrufe werden nicht protokolliert;
- Rufnummern nur mit Wählzeichen (`0-9 + * # ( ) / -`, Leerzeichen), Buchstaben und `. _ ~` für SIP-Benutzer wie `TelB`
  (nicht reservierte Zeichen nach RFC 3261) oder `anonymous`; Werte mit Buchstaben werden keinem Kontakt zugeordnet;
- Schließt ein Anruf „Verpasst“-Einträge von Kollegen, steht das im Eintrag und als Notiz mit dem Namen des Benutzers.
  Dauerte der Anruf serverseitig gemessen unter 5 Sekunden, öffnen sich die Einträge mit neuer Rückruf-Aktivität und
  Notiz wieder. Ausnahmen (ab 19.0.9.1.0): Das Gespräch endete mit einer gelungenen Übergabe (blind, mit Rückfrage oder
  bei Annahme; das Softphone meldet das beim Beenden), oder dieselbe Nummer wurde danach in derselben Firma erneut
  angenommen (dann entscheidet das Ende dieses Anrufs). Der Aufräumlauf für verwaiste Anrufe öffnet nichts wieder, weil
  das Ende dort nur aus dem letzten Lebenszeichen geschätzt ist. Wurde die Annahme erst beim Beenden gemeldet, bleiben
  Einträge von Kollegen offen; der Abgleich mit der Anlage kann sie in Rufgruppen später schließen. Ein von Hand gesetztes
  Ergebnis „erreicht“ ohne solches Gespräch schließt nur eigene Einträge; wird „erreicht“ zurückgenommen, öffnen sich die
  Einträge wieder, bei Kollegen mit Notiz;
- 5 Sekunden und das Übergabe-Kennzeichen sind Hürden, kein Beweis. Sicher bestätigt nur der Abgleich mit der Anrufliste (Abschnitt 10).

## 9. CRM-Anbindung (`wb_voip_crm`)

Ohne eigene Einrichtung; Rechte und Anlage richten sich nach `wb_voip`.

- Anrufe werden beim Beginn dem **offenen Vorgang** zugeordnet: aktiv, Wahrscheinlichkeit unter 100 %, zur aktuellen
  Firma oder ohne Firma, am Kontakt oder an dessen Firma. Gesucht wird mit den Rechten des Benutzers.
- **Zuordnungsregel:** Ein Vorgang, von dem aus angerufen wurde, hat Vorrang. Sonst gilt bei mehreren der zuletzt
  geänderte unter den dem Anrufer zugewiesenen Vorgängen; gibt es keinen eigenen, wird keiner zugeordnet (lieber keine
  als eine falsche). Manuell zuordnen und lösen geht im Block „Vorgänge“ des Anrufer-Fensters.
- Am Vorgang: Smart-Button „Anrufe“ und Reiter „Anrufprotokolle“, jeweils nur mit den Rechten des Benutzers.
- **Rückruf-Aktivität** bei verpassten Anrufen am offenen Vorgang (sonst am Kontakt).
- **Anruf-Button „Vorgang anlegen“** (Einstellungen › Technisch › WB VoIP › Anruf-Buttons) mit Titel-Vorlage
  (`{kontakt}`, `{nummer}`, `{datum}`) und optional Verkaufsteam; angelegt mit den Rechten des Benutzers.
- Bekannte Grenze: Vorgänge an Mitarbeitern eines Firmenkontakts findet das Modul nicht, wenn die Firma selbst anruft.

## 9a. Anruflisten (`wb_voip_kampagne`)

Anruflisten mit Power- und Preview-Dialer: Leads aus einem CRM-Filter oder einem Webhook werden Agent für Agent
abtelefoniert. Das Modul braucht `wb_voip_skript` (Gesprächsskripte, das wiederum `wb_voip_crm` braucht), die
Lizenzprodukte `VOIP`, `VSKR` und `VKMP` und ist nicht automatisch installiert. Es gibt **keinen Predictive Dialer**: Ein
Agent hat immer nur einen Anruf. **Ohne gültige Lizenz geht kein Lead verloren:** Webhook und Filterabgleich laufen
weiter, gesperrt sind nur Holen, Wählen, Buchen und der Arbeitsplatz („License expired.“). Das gilt auch, wenn das Paket
zu wenige Benutzer erlaubt (Abschnitt 3, Benutzergrenze).

Gesprächsskripte und Einwände anlegen und bearbeiten: [Anleitung Gesprächsskripte](anleitung-skripte.md).

**Rechte.** Gruppe „WB VoIP Campaigns: Agent“ holt und wählt Leads (und schließt die VoIP-Benutzergruppe und „Verkauf ›
Benutzer: Nur eigene Dokumente“ ein). Gruppe „WB VoIP Campaigns: Manager“ pflegt Listen, Zuordnungsgruppen, Abschlusscodes und die
Sperrliste, liest die Auswertung und schließt „Verkauf › Benutzer: Alle Dokumente“ ein; ist das Modul `sale` installiert, sehen
Verwalter damit **alle Angebote und Aufträge**. Agenten lesen alle Einträge ihrer Listen **samt Rufnummern**; einen
Vorgang sehen sie nur, solange sie ihn gerade bearbeiten (Bearbeitungssperre) oder für seinen Rückruf zuständig sind,
dazu kommt, was die Regeln des CRM ohnehin erlauben (z. B. Vorgänge ohne Verkäufer). Listen sind je Firma getrennt; ein
Vorgang ohne Firma, der in den Listen mehrerer Firmen steht, ist nur durch die Sperre je Rufnummer geschützt.

### Liste anlegen

1. Menü **Anruflisten › Konfiguration › Anruflisten › Neu**. Name, Firma, optional Gesprächsskript und Verwalter.
2. **Modus:** *Preview* zeigt den Lead und wartet auf „Anrufen“. *Power* startet nach jedem Ergebnis einen Countdown
   (Nachbearbeitungszeit, Standard 15 s) und wählt dann den nächsten Lead selbst.
3. Reiter **Quelle:** Filter auf Vorgänge (Domain-Editor). Passende Vorgänge werden regelmäßig als Einträge übernommen,
   „Filter jetzt abgleichen“ stößt es an. Einträge lassen sich auch von Hand hinzufügen und entfernen.
4. Reiter **Agenten:** Benutzer und/oder Verkaufsteams.
5. Reiter **Anrufregeln:** Anruftage und -zeiten in der Zeitzone der Firma (Standard Mo bis Fr, 09:00 bis 20:00),
   höchste Zahl der Versuche (Standard 5), Sperrfrist der Liste (Standard 3 Tage, je Ergebnis überschreibbar, z. B.
   besetzt 30 Minuten) und die Einwilligungsarten, die zum Wählen reichen (Standard: nur „Ausdrückliche Einwilligung“).
   Unter „Bei Ausschöpfung“ lassen sich eine Phase und Tags setzen, wenn alle Versuche verbraucht sind.
6. Reiter **Abschlusscodes:** je Code ein Grundergebnis (erreicht, nicht erreicht, Mailbox, besetzt, falsche Nummer) und
   eine Folge: zurück in den Topf, Rückruf, nächste Phase (löst die Verkäuferzuordnung aus), als verloren markieren,
   nicht mehr anrufen oder aus der Liste entfernen. Rückrufe bleiben beim Agenten (mit einer Aktivität, die mit der
   Buchung des Rückrufs erledigt ist); ist einer einen Werktag (Mo bis Fr) überfällig, geht er zurück in den Topf, und
   seine Aktivität wird gelöscht.
7. Ein Lead wird immer nur an **einen** Agenten gegeben und beim Holen kurz gesperrt (10 Minuten ohne Aktion, solange
   die Karte offen ist, erneuert der Arbeitsplatz die Sperre alle 4 Minuten). Unmittelbar vor dem Wählen fragt der
   Arbeitsplatz beim Server, ob der Agent den Lead noch hält und anrufen darf; sonst und bei laufendem Anruf wählt er
   nicht. Läuft die Lizenz während eines Gesprächs ab, lässt sich das Ergebnis nicht buchen; die Sperre endet dann mit
   dem Cron nach höchstens 10 Minuten.

**Power und Überspringen.** Power holt den nächsten Lead schon zu Beginn des Countdowns, damit Karte und „Überspringen“
bereitstehen. Pause, ein verdeckter Tab, ein eingehender Anruf oder das Verlassen des Arbeitsplatzes geben den Lead
sofort frei. „Überspringen“ in der Preview fragt keinen Grund ab (Freitext würde sonst am Vorgang landen). Ein
freigegebener oder übersprungener Eintrag ruht 10 Minuten, damit er nicht sofort wieder kommt. Das Telefon läuft nur im
Telefon-Tab; in anderen Tabs weist der Arbeitsplatz darauf hin.

**Arbeitsplatz-Varianten.** A: Vollbild (Menü „Anruflisten“), B: Reiter „Listen“ im Softphone (die Vorschau ist
eingeklappt), C: Leiste am Vorgangsformular (die Leiste kann von selbst zum nächsten Lead wechseln). Jeder Benutzer wählt
unter „Meine Präferenzen › Telefonie“, den Firmenstandard stellen **nur Administratoren** unter Einstellungen › **WB
VoIP** › „Anruflisten“ ein (Standard: Vollbild). Eine Änderung wirkt erst nach dem Neuladen der Seite.

### Einwilligung und Sperrliste

Die Einwilligung ist eine **harte Prüfung** in Power und Preview: Ein Lead ohne eine von der Liste anerkannte Einwilligung
wird nie geholt, „Anrufen“ ist gesperrt. Die Art „Keine“ lässt sich für eine Liste nicht wählen; „mündlich im Gespräch“
gibt es nicht.

- **UWG.** Werbeanrufe bei Verbrauchern brauchen die vorherige ausdrückliche Einwilligung (§ 7 Abs. 2 Nr. 1 UWG); der
  Nachweis ist aufzubewahren (§ 7a UWG). „Bestandskunde“ und „B2B mutmaßlich“ gelten nur bei Firmen (oder Ansprechpartnern
  einer Firma) und sind sonst nicht wählbar. Art, Zeitpunkt, Wortlaut und Quelle stehen am Vorgang (mit
  Änderungsverfolgung). Bevor eine Einwilligung überschrieben wird (von Hand oder durch eine neue Einreichung per Webhook)
  und wenn der Vorgang gelöscht wird, bleibt ein Mindestnachweis (Rufnummer nur als Hash mit Schlüssel, Art, Zeitpunkt,
  Wortlaut, Quelle) fünf Jahre nach der Einwilligung oder ihrer letzten Verwendung, je nachdem, was später liegt; jede
  Buchung und jeder Anruf der Nummer verlängert ihn. Ein täglicher Lauf löscht ihn danach. Eine neue Art ohne Datum
  bekommt den Zeitpunkt der Änderung, „Keine“ hat kein Datum.
- **Rufnummer nie unterdrücken.** Werbeanrufe mit unterdrückter Rufnummer sind verboten und bußgeldbewehrt. Stellen Sie
  in der Anlage sicher, dass der Anschluss die Nummer sendet; das Modul prüft es nicht.
- **Sperrliste** (Anruflisten › Konfiguration › Sperrliste): normalisierte Rufnummern je Firma. „Nicht mehr anrufen“ trägt
  dort ein; gesperrte Nummern werden nie geholt, auch nicht in der Preview.
- Dieser Abschnitt ersetzt keine Rechtsberatung; für rechtmäßige Anrufe ist der Betreiber verantwortlich.

### Webhook (Beispiel Meta Lead Ads über Zapier oder Make)

Im Reiter **Webhook** der Liste „Webhook-URL erzeugen“, die URL sofort kopieren (sie wird nur einmal angezeigt, Odoo
speichert nur einen Hash) und „Webhook aktiv“ setzen. Die URL hat die Form `https://<ihr-odoo>/wb_voip/kampagne/eingang/<Geheimnis>`.

- **Die URL enthält das Geheimnis: behandeln Sie sie wie ein Passwort.** Das Zugriffsprotokoll von Odoo zeigt den Pfad
  maskiert (`/wb_voip/kampagne/eingang/***`), Protokolle des Absenders oder eines Proxys vor Odoo nicht. Taucht sie
  irgendwo auf, erzeugen Sie mit „Neue Webhook-URL erzeugen“ eine neue; die alte gilt dann nicht mehr.
- Angenommen werden nur `POST` mit JSON (`application/json`) oder Formular (`application/x-www-form-urlencoded`);
  `multipart/form-data` wird mit 400 abgelehnt. Antwort immer nur `{"ok": true}` oder `{"ok": false}` mit Status 200, 400,
  404, 413, 429 oder 500, nie mit Details. Grenzen: 64 KiB je Anfrage, 200 Felder, 60 Anfragen je Minute und Liste, 20 je
  Minute und IP. Steuerzeichen (außer Tabulator und Zeilenumbruch) und einzelne UTF-16-Surrogates werden aus Feldnamen
  und Werten entfernt.
- Es braucht mindestens Rufnummer oder E-Mail-Adresse, sonst 400.

Einrichtung in Zapier („Webhooks by Zapier › POST“) oder Make („HTTP › Make a request“), Auslöser „Neuer Lead“ von
Facebook Lead Ads, Nutzdaten als **JSON**:

| Feld im Webhook | Inhalt aus dem Lead |
|---|---|
| `id` | Lead-ID von Meta (Idempotenzschlüssel) |
| `name` | vollständiger Name |
| `telefon` | Rufnummer |
| `email` | E-Mail-Adresse |
| `firma` | Firmenname (falls das Formular ihn abfragt) |
| `einwilligung_text` | Einwilligungstext des Formulars, **Wort für Wort** |
| `einwilligung_art` | `ausdruecklich`, wenn das Formular die Einwilligung ausdrücklich abfragt |
| `einwilligung_zeit` | Zeitpunkt der Einreichung (ISO 8601 oder Unix-Sekunden) |
| `utm_source`, `utm_campaign` | z. B. `meta` und der Kampagnenname |

**Feldzuordnung.** Ohne Zuordnung gilt ein Eingangsfeld, das den Namen des Ziels trägt (`vorname`, `nachname`, `name`,
`telefon`, `email`, `firma`, `einwilligung_art`, `einwilligung_text`, `einwilligung_zeit`, `utm_source`, `utm_campaign`,
`notiz`). Heißen die Felder bei Ihnen anders (z. B. `full_name`, `phone_number`), tragen Sie unter „Feldzuordnung des
Webhooks“ je Zeile Eingangsfeld und Ziel ein. Die Notiz und Felder ohne Ziel landen unter „Angaben aus dem Webhook“ am
Vorgang: lesbar nur für Verwalter, auf der Karte für den Agenten, der den Lead gerade hält; übergibt ein Abschlusscode den
Lead an einen Verkäufer, werden sie an die Beschreibung angehängt (sie können besondere Kategorien enthalten, und Vorgänge
ohne Verkäufer sehen alle Agenten). Hat der Vorgang schon einen Verkäufer, gehen sie direkt in die Beschreibung.

**Einwilligung mitschicken.** Schicken Sie den **Einwilligungstext des Formulars** mit jedem Lead mit: Er ist Ihr Nachweis.
`einwilligung_art` nimmt nur `ausdruecklich`, `bestandskunde` oder `b2b_mutmasslich`; fehlt sie oder ist sie ungültig,
gilt „Einwilligung ohne Angabe“ der Liste (Standard „Keine“, dann wird der Lead nicht angerufen).

**Idempotenz und Dubletten.**

- Senden Sie den Kopf `Idempotency-Key` oder das Feld `id` (höchstens 128 Zeichen): Ein wiederholter Schlüssel legt nichts
  Neues an. Schlüssel werden **30 Tage** gemerkt, so lange wie das Eingangsprotokoll (Anruflisten › Konfiguration ›
  Webhook-Eingang) aufbewahrt wird.
- **Kontakte werden nie geändert.** Ein Kontakt wird über Rufnummer oder E-Mail-Adresse gefunden und nur verknüpft. Passt die
  E-Mail-Adresse, die Rufnummer aber nicht, entsteht der Vorgang ohne Kontakt mit dem Hinweis „Möglicherweise doppelter
  Kontakt.“; ein Verwalter verknüpft ihn von Hand.
- Reicht jemand erneut ein, dessen Vorgang noch auf der Liste steht, wird nur eine Notiz angehängt (und eine neue gültige
  Einwilligung übernommen). Ist sein Eintrag **ausgeschöpft** und bringt die Einreichung eine gültige Einwilligung außer
  „Keine“, wird er wieder geöffnet (offen, Versuche auf null, ohne Sperrfrist der Nummer). Ein Vorgang, dessen Eintrag aus
  der Liste **entfernt** wurde, wird **nicht** wieder geöffnet: Es kommt nur eine Notiz hinzu, der Verwalter entscheidet.
- Gleichzeitige Einreichungen derselben Person ohne Idempotenzschlüssel: Solange eine verarbeitet wird (je Liste und
  Rufnummer oder E-Mail), wiederholt Odoo die andere automatisch (ganze Anfrage, bis zu fünf Versuche mit wachsenden
  Pausen); der Wiederholungslauf findet den ersten Vorgang. Eine kleine Lücke bleibt: Eine Einreichung, die kurz vor dem
  Ende der ersten begonnen hat, kann noch einen zweiten Vorgang anlegen. Wo das Werkzeug Einreichungen wiederholt, einen
  Idempotenzschlüssel mitsenden (Kopfzeile `Idempotency-Key` oder Feld `id`).

### Zuordnungsgruppen (Verkäuferzuordnung)

Rutscht die Phase durch einen Abschlusscode weiter, geht der Lead an einen Verkäufer; der Agent ist nicht automatisch
Verkäufer. Reiter **Zuordnung** der Liste: *Agent selbst* (der Agent wird Verkäufer), *Dynamisch* (eine Gruppe ohne
Agenten verteilt nach Zufall), *1:1* (je Agent eine Gruppe mit einem Verkäufer) oder *n:m* (Gruppen aus Agenten und
Verkäufern). Je Gruppe gilt die Verteilung *Zufall*, *Reihum* oder *Auslastung* (offene Vorgänge des Verkäufers, optional
mit Gewicht); mit „Nimmt Leads an“ nehmen Sie einen Verkäufer vorübergehend heraus. Ein Agent steht je Liste in höchstens
einer Gruppe; Agenten ohne Gruppe nutzen die **Standardgruppe** (Gruppe ohne Agenten). Ist kein Verkäufer verfügbar, wird
der Agent selbst Verkäufer und die Verwalter erhalten einen Hinweis. Der Verkäufer bekommt eine Aktivität „Neuer Lead
von …“ mit festem Text; die Notiz des Agenten steht nur im Anrufprotokoll.

Der Filter einer Liste wird beim Speichern mit den Rechten des Bearbeiters geprüft, der regelmäßige Abgleich läuft aber
mit erhöhten Rechten: Ein Filter kann später mehr Vorgänge treffen als beim Speichern. Prüfen Sie Filter sorgfältig und
halten Sie den Kreis der Verwalter klein.

### Auswertung, Betriebsrat und Aufbewahrung

Anruflisten › Konfiguration › **Auswertung** (Pivot und Grafik, nur Verwalter): offene Einträge, erreicht, Abschlüsse,
Versuche und durchschnittliche Gesprächsdauer der erreichten Anrufe. Die Dauer kommt aus dem Anrufprotokoll; mit
`wb_voip_ansitel` stammt sie aus der Anrufliste der Anlage, diese Quelle gilt aber erst nach einem Update
(`-u wb_voip_kampagne`). Die **Einwand-Häufigkeit** zählt je Skript der Liste, nicht je Liste: Listen mit demselben Skript
teilen sie.

- **Auswertung je Agent** gibt es nur mit dem Firmenschalter „Auswertung je Agent“ unter Einstellungen › **WB VoIP** ›
  „Anruflisten“ (nur Administratoren, Standard aus). Ohne ihn enthält die Auswertung keinen Agenten; eingeschaltet werden
  die Daten je Agent für die ganze Aufbewahrungsfrist der Buchungen sichtbar, nicht nur neue. **Eine Liste mit nur einem Agenten ist auch ohne den Schalter einer Person zuzuordnen.**
- Eine Leistungsauswertung einzelner Beschäftigter ist eine technische Einrichtung zur Verhaltens- und Leistungskontrolle
  und bei vorhandenem Betriebsrat mitbestimmungspflichtig (§ 87 Abs. 1 Nr. 6 BetrVG); datenschutzrechtlich brauchen
  Sie dafür eine Rechtsgrundlage und die Information der Beschäftigten (Art. 6, 13 DSGVO). Binden Sie den Betriebsrat ein,
  bevor Sie den Schalter setzen oder Listen für einzelne Agenten anlegen.
- **Aufbewahrung.** Die Buchungszeilen der Auswertung (eine je gebuchtem Ergebnis) löscht ein täglicher Lauf nach
  `wb_voip_kampagne.buchung_tage` Tagen (Systemparameter, Standard **365**; ungültige Werte zählen als 365). Das
  Eingangsprotokoll des Webhooks wird nach 30 Tagen gelöscht, Einwilligungsnachweise nach fünf Jahren.

## 10. Anlagen-Anbindung (`wb_voip_anlagen`, Adapter)

`wb_voip_anlagen` liefert Schnelltasten (Weiterleitung, Nicht stören, Anrufbeantworter), Geräte und den Abgleich mit der
Anrufliste unabhängig vom Anlagentyp. Wie die Anlage angesprochen wird, bestimmt ein **Adapter** (Vertrag
`wb.voip.adapter`). An der Anlage (Einstellungen › Technisch › WB VoIP › Telefonanlagen, Gruppe „PBX-Schnittstelle“) wählt
die Systemverwaltung den Typ:

| Typ | Modul | Schnelltasten | Zustand lesen | Anrufliste (Abgleich) |
|---|---|---|---|---|
| leer (keine Schnittstelle) | | nein | | nein |
| Kennziffern (ohne Schnittstelle) | `wb_voip_anlagen` | ja, das Softphone wählt Codes | nein, nur zuletzt über Odoo Geschaltetes | nein |
| Ansitel | `wb_voip_ansitel` | ja, über die REST-Schnittstelle | ja | ja |
| Asterisk / FreePBX | `wb_voip_asterisk` | Weiterleitung und Nicht stören über AMI (AstDB), kein Anrufbeantworter | ja | ja, aus der CDR-Datenbank |

Alle Schritte außer dem Test macht die Systemverwaltung. Für „Interne Nebenstelle“ als Ziel und die Prüfung der
Weiterleitungsziele (Gebührenschutz) gilt bei jedem Typ derselbe Unterabschnitt unten.

### Adapter „Kennziffern“ (Anlage ohne Schnittstelle)

Für Anlagen, die Weiterleitung, Nicht stören oder Anrufbeantworter über Kennziffern (Sterncodes) schalten, aber keine
Schnittstelle anbieten. Odoo ruft die Anlage nicht auf; **das Softphone des Benutzers wählt die Kennziffer** als kurzen Anruf
ohne Anrufprotokoll und ohne Eintrag in der Anrufliste und legt nach der Ansage oder nach 10 Sekunden auf.

1. **Typ:** An der Anlage „PBX-Schnittstelle“ auf „Kennziffern (ohne Schnittstelle)“ stellen und „Schnittstelle aktiv“ setzen.
2. **Codes:** Entweder eine **Kennziffern-Vorlage** wählen (füllt die Felder; im Formular noch ändern und dann speichern)
   oder die Codes eintragen. Je Taste gibt es „Code: … an“ und „Code: … aus“. `{ziel}` steht für das Weiterleitungsziel
   (genau einmal im Code). Erlaubt sind nur Ziffern, `*` und `#`, der Code beginnt mit `*` oder `#`. **Eine Taste gibt es nur,
   wenn Ein- und Ausschaltcode gesetzt sind.**
3. **Vorlagen** (jede mit Herstellerquelle; gegen die Doku geprüft, nicht an einer echten Anlage ausprobiert, bitte vor dem
   Einsatz an der eigenen Anlage testen):

   | Vorlage | Weiterleitung an / aus | Nicht stören an / aus | Anrufbeantworter |
   |---|---|---|---|
   | Asterisk / FreePBX | `*72{ziel}` / `*73` | `*78` / `*79` | keine Codes |
   | Auerswald COMpact | `*21*{ziel}#` / `#21#` | `##8*211#` / `##8*210#` | keine Codes |
   | AVM FRITZ!Box | `*21*{ziel}*#` / `*21**#` | keine Codes | keine Codes |

   Ohne bestätigten Code bleibt das Feld leer, die Taste gibt es dann an dieser Anlage nicht. Die Anlage verlangt für externe
   Ziele oft eine Berechtigung des Teilnehmers (Auerswald) bzw. lässt mit IP-Telefonen nur wenige Tastencodes zu (FRITZ!Box,
   Handbuch beachten).
4. **Nebenstellen, „Mein Handy“, Tasten:** wie bei Ansitel (unten, Schritte 2 und 5); eine Ansitel-Nebenstelle oder Token
   braucht es nicht. Zum Schalten prüft der Server wie bei einer Schnittstelle Rechte, Ziel und Gebührenschutz und übergibt
   den Code dem eigenen Softphone des Benutzers. **Der Schutz gilt nur für das Schalten über die Tasten:** Wer
   `*72…` von Hand im Wählfeld oder am Tischtelefon wählt, wird von Odoo nicht geprüft. Weiterleitungsziele und Kennziffern
   müssen Administratoren deshalb zusätzlich je Nebenstelle an der Anlage selbst einschränken (Mehrwert- und Auslandsziele sperren).

**Grenzen:**

- **Der Zustand ist an der Anlage nicht lesbar.** Die Tasten zeigen den zuletzt über Odoo geschalteten Zustand, gekennzeichnet
  mit „Nicht von der Anlage bestätigt“. Eine Änderung am Tischtelefon, durch ein anderes System oder die Anlage selbst
  sieht Odoo nicht. Ein Code zählt als geschaltet, wenn die Anlage den Anruf annimmt; sonst meldet die Taste, dass der
  Anruf nicht zustande kam.
- Die Codes kennen keine Klingelzeit: Eine AB-Taste „nach Klingelzeit“ wählt denselben Code wie „sofort“.
- Interne Weiterleitungsziele (Nebenstellen, Rufgruppen) und die Anrufliste (Abgleich, „anderswo angenommen“ mit Gerät)
  gibt es ohne Schnittstelle nicht.
- Während ein Code gewählt wird (höchstens 10 s je Code), ist das Softphone belegt: Eingehende Anrufe werden mit 480
  abgewiesen.

### Adapter Ansitel (`wb_voip_ansitel`)

Für Anlagen von Ansitel über deren REST-Schnittstelle: Schnelltasten mit echtem Zustand und Abgleich mit der Anrufliste.
Installiert sich nicht selbst, hängt an `wb_voip_anlagen`.

1. **Schnittstelle:** An der Anlage „PBX-Schnittstelle“ auf „Ansitel“ stellen, „Schnittstelle aktiv“ setzen, REST-URL
   eintragen (nur `https`, z. B. `https://pbx.example.com/awi/api/rest`) und den **zentralen Token** (er wird nur als
   Chiffrat gespeichert, nie angezeigt). Zeitzone der Anrufliste prüfen (Standard Europe/Berlin). Dann „Verbindung
   testen“ (liest die Geräteliste).
2. **Nebenstellen:** Am Benutzer (Reiter „Telefonie“) die **Nebenstelle** setzen; je Anlage eindeutig. Wer den
   Anrufbeantworter über einen eigenen Zugang schalten soll, bekommt einen **persönlichen Token**. Die Anlage des
   Benutzers wechseln löscht Nebenstelle und persönlichen Token, ändert jemand ohne Systemrecht die URL einer Anlage, werden
   deren Token gelöscht.
3. **Anrufbeantworter-Token:** Reihenfolge: persönlicher Token; sonst zentraler Token, wenn die Systemverwaltung „AB über
   zentralen Token schalten“ am Benutzer gesetzt hat und die Nebenstelle zum zentralen Token gehört; sonst zentraler
   Token, wenn dieser genau eine Nebenstelle hat und es die des Benutzers ist. Sonst bleibt die AB-Taste grau mit Hinweis.
4. **Geräte:** An der Anlage „Geräte aus Anlage laden“ (legt fehlende Geräte aus der Geräteliste an) und die Zuordnung zu
   den Benutzern prüfen (Einstellungen › Technisch › WB VoIP › Geräte). **Die Amtsleitung nie als Gerät eintragen.**
5. **Tasten:** Einstellungen › Technisch › WB VoIP › Softphone-Tasten. Mitgeliefert sind „→ Handy“, „Nicht stören“ und
   „AB“. Jeder Benutzer trägt unter Meine Präferenzen › Telefonie „Mein Handy“ ein. Anzeige je Benutzer (Einstellung
   „Schnelltasten“): im Softphone, als schmale Leiste am Rand oder beides; die Änderung wirkt nach dem Neuladen. AB,
   Weiterleitung und Nicht stören schließen sich aus.

### Update von `wb_voip_ansitel` 19.0.2.x auf 19.0.3.0.0

Mit 19.0.3.0.0 zieht der neutrale Teil nach `wb_voip_anlagen` um. Beim Aktualisieren von `wb_voip_ansitel` wird
`wb_voip_anlagen` als neue Abhängigkeit zuerst installiert; dessen `pre_init_hook` übernimmt den Bestand (Tasten, Geräte,
Nebenstellen, Tastenleiste, „Mein Handy“, Stand des Abgleichs, Anrufe, Parameter), setzt den Typ der Anlage auf „Ansitel“ und
stellt Tasten und Cron wieder her. Daten gehen dabei nicht verloren.

| bisher (bis 19.0.2.x) | jetzt |
|---|---|
| `ansitel_aktiv` (Anlage) | `adapter_aktiv` |
| `ansitel_cdr_stand`, `ansitel_cdr_ab` | `abgleich_stand`, `abgleich_ab` |
| `ansitel_geraet_ids` | `geraet_ids` |
| `ansitel_interne_ziele` | `interne_ziele` |
| `wb_voip_ansitel_nebenstelle` (Benutzer) | `wb_voip_nebenstelle` |
| `wb_voip_ansitel_tastenleiste` (Benutzer) | `wb_voip_tastenleiste` |
| `wb_voip_cdr_linkedid` (Anruf) | `wb_voip_abgleich_gruppe` |
| Systemparameter `wb_voip_ansitel.ausland_erlaubt` | `wb_voip_anlagen.ausland_erlaubt` |
| Cron „WB VoIP Ansitel: Abgleich mit der Anrufliste“ | „WB VoIP: Abgleich mit der Anrufliste“ |

Die **alten Feldnamen** (`ansitel_aktiv`, `ansitel_cdr_stand`, `ansitel_cdr_ab`, `ansitel_geraet_ids`,
`ansitel_interne_ziele`, `wb_voip_ansitel_nebenstelle`, `wb_voip_ansitel_tastenleiste`, `wb_voip_cdr_linkedid` am Anruf) **entfielen mit
`wb_voip_ansitel` 19.0.4.0.0** (vorher leiteten sie auf die neuen weiter). Das Update stellt gespeicherte Filter,
Exportvorlagen, Fensteraktionen und Datensatzregeln auf die neuen Namen um; Kundenansichten (ohne XML-ID) werden mitumgestellt, ebenso Standardwerte (`ir.default`), Aktionen „Datensatz
aktualisieren“ (Feld und Pfad), Auslösefelder und Filterdomänen von Automationen sowie `related`/`depends` manueller Felder;
Python-Code (Serveraktionen, `compute`) wird **nicht** umgeschrieben und nur mit seinen IDs im Log genannt; was sich nicht
zuordnen lässt, steht im Log, nichts fällt still weg. Serveraktionen mit Python-Code werden nur im
Log genannt (`wb_voip_ansitel 19.0.4.0.0 ... server actions with code`), sie und eigene Skripte sind von Hand
anzupassen. Zum Einschalten der Schnittstelle den Typ „Ansitel“ und `adapter_aktiv` setzen.

**Vorgehen beim Update:** Odoo-Server und Crons vor dem `-u` anhalten und das Update ohne Pause ausführen, den Server danach
sofort neu starten (sonst läuft alter Code gegen umbenannte Spalten; ein laufender Cron kann die Installation mit einem
Serialisierungsfehler abbrechen, dann ist nichts geschrieben, und der Lauf wird wiederholt). Zuvor sichern (Datenbank, Code,
Dateispeicher); `wb_voip` und `wb_voip_ansitel` gemeinsam aktualisieren, weitere installierte `wb_voip_*`-Module in die
Liste der `-u`-Module. Der Rückweg ist nur die Wiederherstellung der Sicherung mit altem Code; ein `-u` mit altem Code
macht die Umbenennungen nicht rückgängig.

### Weiterleitungsziele (Schutz vor Gebührenbetrug)

Eine Weiterleitung lässt die Anlage auf Kosten des Anschlusses nach außen wählen. Deshalb prüft WB VoIP jedes Ziel beim
Speichern und bei jedem Schalten:

- nur Ziffern 0–9, mindestens 6 Ziffern, gültige Rufnummer; gespeichert wird die Normalform (`+49…`);
- keine Notruf-, Kurzwahl- und Auskunftsnummern (110, 112, 115, 116xxx, 118xx);
- keine Sonder- und Mehrwertnummern (Deutschland u. a. 0137, 0138, 0180–0194, 0700, 0900; Österreich 0900, 0901, 0930,
  0939; Schweiz 0900, 0901, 0906), Satellitendienste (+881, +882, +883) immer gesperrt;
- Ziele mit anderer Ländervorwahl als das Land der Anlage nur, wenn der Systemparameter
  **`wb_voip_anlagen.ausland_erlaubt` den Wert `1`** hat (Standard: gesperrt). Mehrwert- und Notrufsperre gelten weiter,
  fremde Mehrwertnummern sind damit aber nicht ausgeschlossen.

**Grenze:** Odoo sichert das Schalten über seine Tasten, nicht die Anlage. Direkt gewählte Kennziffern (Wählfeld,
Tischtelefon) und Weiterleitungen, die an der Anlage selbst eingerichtet werden, prüft Odoo nicht. Beschränken Sie
Weiterleitungsziele und Kennziffern deshalb je Nebenstelle an der Anlage (Mehrwert- und Auslandsziele sperren).

**Interne Nebenstelle oder Rufgruppe** (Zielart „Interne Nebenstelle“): 2 bis 6 Ziffern, keine führende 0, keine
Notruf-/Kurzwahlnummern. Gültig nur, wenn das Ziel unter „Weitere interne Ziele“ an der Anlage steht (Rufgruppen,
Warteschlangen; eine Nummer je Zeile) oder die Anlage einen Teilnehmer mit genau dieser internen Nummer kennt. Die
Geräteliste wird bis zu 10 Minuten zwischengespeichert. Die eigene Nebenstelle ist als Ziel gesperrt. Eine Rufgruppe, in
der der Benutzer selbst Mitglied ist, erkennt das Modul nicht als Schleife.

Feste und interne Tastenziele setzt nur die Systemverwaltung; VoIP-Administratoren pflegen Beschriftung, Art und
Reihenfolge. Gewählt wird nur mit Ziffern; ein führendes „+“ wird zu „00“.

### Abgleich mit der Anrufliste (Adapter Ansitel)

Der Cron „WB VoIP: Abgleich mit der Anrufliste“ läuft alle 5 Minuten je aktiver Anlage mit Adapter, der die Anrufliste liefert (Ansitel: mit Token; Asterisk/FreePBX: siehe unten), und liest die
Anrufliste (`getcdr`, höchstens 1000 Zeilen je Abruf). So erscheinen auch Anrufe, die Odoo nicht gesehen hat (Odoo war
geschlossen), und Anrufe, die an einem Tischtelefon oder per Weiterleitung angenommen wurden („anderswo angenommen“ mit
Gerät und Dauer).

Die Anrufliste ist maßgeblich: Ein Anruf, den nur der Browser als „anderswo angenommen“ gemeldet hat (CANCEL mit
Reason-Header, ohne Gerät und ohne Kollegen), den laut Anrufliste aber niemand angenommen hat, wird „verpasst“ (Protokoll
„nicht erreicht“, Rückruf-Aktivität, Eintrag in „Verpasst“). Nennt die Anrufliste ein Gerät oder einen Kollegen, bleibt
er „anderswo angenommen“.

Warteschlangen (ab `wb_voip_ansitel` 19.0.2.0.4, Ansitel): Nimmt ein Mitglied an, steht der Anruf bei den anderen Mitgliedern als
„anderswo angenommen“ mit Gerät (kein „verpasst“, keine Rückruf-Aktivität). Hat kein Mitglied angenommen (Anrufer legt
auf, Anrufbeantworter), bleibt er „verpasst“.

- Fenster: von = Stand − 4 Stunden, bis = jetzt − 60 Sekunden, höchstens 6 Stunden je Lauf; der erste Lauf liest die
  letzten 30 Minuten.
- Der Abgleich läuft auch ohne gültige Lizenz (er liest nur und schaltet nichts an der Anlage).
- Grenzen: Liefert die Anlage mehr als 50 Seiten je Abruf, wird das Fenster halbiert; reicht das nicht, wird dieses
  Stück übersprungen (Fehler im Log, Anrufe fehlen dann). Die doppelte Stunde im Herbst berücksichtigt nur die Zuordnung zu
  Softphone-Anrufen. Eine Handy-Mailbox hinter einer Weiterleitung zählt als Weiterleitung. Der Team-Status der Tischtelefone
  kommt nicht von der Anlage und fehlt daher.
- Datenschutz: importiert werden Zeitpunkt, Dauer, Gerät und Gegennummer (auch unbekannter Nummern, ohne Zuordnung). Es
  gilt die Löschfrist aus Abschnitt 8. Beschäftigte sind zu informieren (Art. 13 DSGVO), die Mitbestimmung ist zu beachten
  (§ 87 Abs. 1 Nr. 6 BetrVG).
- Neue Anlagen: Nach dem Einrichten die ersten Läufe beobachten; Fehler stehen im Odoo-Log (nur Kennungen und
  Fehlertypen, nie Token oder URL).

### Adapter Asterisk/FreePBX (`wb_voip_asterisk`)

Für Asterisk- und FreePBX-Anlagen: Weiterleitung und Nicht stören mit echtem Zustand über das Asterisk Manager Interface
(AMI), Geräte aus den PJSIP-Endpunkten und Abgleich mit der Anrufliste aus der CDR-Datenbank (MySQL/MariaDB oder
PostgreSQL). Kostenlos, es gilt die WB-VoIP-Lizenz. Installiert sich nicht selbst, hängt an `wb_voip_anlagen`.

Odoo schreibt die Zustände in die AstDB unter den Schlüsseln der FreePBX-Kennziffern: `DND/<Nebenstelle>` = `YES`
(Nicht stören) und `CF/<Nebenstelle>` = Ziel (Sofort-Umleitung); ausschalten löscht den Schlüssel. Taste, Kennziffer am
Tischtelefon (`*72`/`*73`, `*78`/`*79`) und Wählplan zeigen so denselben Zustand. FreePBX wertet diese Schlüssel selbst
aus. Bei reinem Asterisk (Profil „Asterisk“) muss der eigene Wählplan dieselben Schlüssel auswerten (z. B.
`DB_EXISTS(DND/${EXTEN})`); Odoo setzt nur die Schlüssel.

**1. AMI-Benutzer an der Anlage.** Bei reinem Asterisk in `manager.conf`, bei FreePBX in `manager_custom.conf` (nicht in
der von FreePBX erzeugten `manager.conf`, die FreePBX beim Übernehmen der Konfiguration neu schreibt):

```ini
[wbvoip]
secret = <lang, zufällig>
deny = 0.0.0.0/0.0.0.0
permit = <IP des Odoo-Servers>/255.255.255.255
read =
write = system        ; nur mit eingeschalteten Lampen: write = system,call
```

- **Restrisiko:** Mit `write = system` erlaubt Asterisk auch Aktionen wie `GetConfig` (liest Konfigurationsdateien,
  also auch SIP-Passwörter) und `ModuleLoad`; einzelne Aktionen lassen sich in Asterisk nicht sperren. Odoo sendet nur
  `DBGet`, `DBPut`, `DBDel`, `PJSIPShowEndpoints` und `Ping` (dazu `Challenge`, `Login`, `Logoff`), mit eingeschalteten
  Lampen zusätzlich `Setvar`, und nie eine andere Aktion (Positivliste im Code).
- Den Zugang deshalb wie ein Administratorkennwort behandeln: `permit` nur für die IP des Odoo-Servers (läuft Odoo in
  Docker hinter NAT, sieht die Anlage die Adresse des Hosts), TLS einschalten (`[general]`: `tlsenable = yes`,
  üblich Port 5039, Zertifikat der Anlage). In Odoo ist TLS deshalb Standard (Port 5039); ohne TLS warnt das Formular.
  In Odoo liegt das Secret verschlüsselt und nur für die Systemverwaltung.
- Die **Lampen am Tischtelefon** (Schalter „Lampen am Telefon (Gerätestatus)“ an der Anlage, nur Profil FreePBX,
  Standard aus) setzen `Custom:DND<Nebenstelle>` und `Custom:CF<Nebenstelle>` und brauchen zusätzlich `write = call`.
  Sie gehen nur für rein numerische Nebenstellen mit höchstens 20 Ziffern. Scheitert das Setzen, schreibt das Log eine
  Warnung; maßgeblich bleibt die AstDB.

**2. Nur-Lese-Benutzer für die CDR-Datenbank.** Nur `SELECT` auf die eine Tabelle:

- MySQL/MariaDB (FreePBX: Datenbank `asteriskcdrdb`, Tabelle `cdr`):

  ```sql
  CREATE USER 'wbvoip_cdr'@'<Odoo-IP>' IDENTIFIED BY '<lang, zufällig>';
  GRANT SELECT ON asteriskcdrdb.cdr TO 'wbvoip_cdr'@'<Odoo-IP>';
  ```

  Mit TLS zusätzlich `ALTER USER 'wbvoip_cdr'@'<Odoo-IP>' REQUIRE SSL;`.
- PostgreSQL (`cdr_pgsql`):

  ```sql
  CREATE ROLE wbvoip_cdr LOGIN PASSWORD '<lang, zufällig>';
  GRANT CONNECT ON DATABASE <cdr-datenbank> TO wbvoip_cdr;
  GRANT USAGE ON SCHEMA public TO wbvoip_cdr;
  GRANT SELECT ON public.cdr TO wbvoip_cdr;
  ```

  In `pg_hba.conf` nur eine Zeile `hostssl <cdr-datenbank> wbvoip_cdr <Odoo-IP>/32 scram-sha-256`.

Odoo setzt die Sitzung selbst auf nur lesend und begrenzt jede Abfrage: PostgreSQL 15 Sekunden (`statement_timeout`),
MariaDB/MySQL 12 Sekunden (`max_statement_time` bzw. `max_execution_time`), also vor dem Lese-Zeitlimit von 15 Sekunden
auf der Odoo-Seite. Bricht der Server ab, verkleinert der Abgleich das Zeitfenster. Bei einer selbst angelegten
CDR-Tabelle einen **Index auf `calldate`** anlegen (die Abfrage filtert und sortiert danach), z. B.
`CREATE INDEX cdr_calldate ON cdr (calldate);`, falls er fehlt. Ohne Index liest der Server bei jedem Lauf die ganze
Tabelle und erreicht bei großen Tabellen das Zeitlimit.

**3. Firewall:** AMI (5038/5039) und Datenbank (3306/5432) nur von der IP des Odoo-Servers erreichbar machen, nie aus
dem Internet.

**4. In Odoo** (Systemverwaltung, Anlage › „PBX-Schnittstelle“ = „Asterisk / FreePBX“, „Schnittstelle aktiv“):

1. **Asterisk-Profil:** „FreePBX“ oder „Asterisk“ (reines Asterisk mit eigenem Wählplan).
2. **AMI:** Host (Name oder IP, ohne Schema und Port), Port, „AMI mit TLS“ (Standard an, Port 5039; Zertifikat und
   Hostname werden geprüft, für eine eigene CA das CA-Zertifikat im PEM-Format eintragen), AMI-Benutzer und AMI-Secret.
   Wer TLS ausschaltet, bekommt im Formular den Port 5038 vorgeschlagen (nur, solange noch 5039 eingetragen ist) und eine
   Warnung: Ohne TLS gehen die AMI-Anmeldung und alle Weiterleitungsziele ungeschützt über das Netz.
3. **Amtsleitungen:** die Namen der PJSIP-Endpunkte der Trunks, einer je Zeile (FreePBX: Connectivity › Trunks).
   Kanäle der Techniken `DAHDI` und `IAX2` zählen immer als Amt. **Ohne Eintrag gibt es keinen Abgleich mit der
   Anrufliste**, denn die CDR-Zeilen von Asterisk nennen keine Richtung.
4. **CDR-Datenbank:** Art (MySQL/MariaDB oder PostgreSQL), Host, Port, Datenbank, Tabelle (wahlweise mit Schema, z. B.
   `public.cdr`), Benutzer, Passwort, TLS (Standard an) mit optionalem CA-Zertifikat und die **Zeitzone der CDR-Daten**
   (unten).
5. **„Verbindung testen“** (auch VoIP-Administratoren): meldet sich am AMI an, zählt die Endpunkte und liest danach die
   CDR-Tabelle. Den CDR-Teil prüft Odoo auch, wenn das AMI nicht eingerichtet ist oder scheitert; die Meldung nennt dann
   beide Teile, z. B. „AMI: Asterisk lehnt die AMI-Anmeldung ab. Anrufliste lesbar.“ Ist nur die CDR-Datenbank
   eingerichtet (kein AMI), gilt „AMI: Asterisk ist nicht eingerichtet. Anrufliste lesbar.“ als Erfolg; sind die AMI-Felder nur teilweise
   ausgefüllt (z. B. Host ohne Secret), erscheint dieselbe Meldung als Warnung.
6. **„Geräte aus der Anlage laden“** (nur Systemverwaltung): legt für jeden PJSIP-Endpunkt außer den Amtsleitungen ein
   Gerät an und ordnet es über SIP-Benutzer oder Nebenstelle einem Benutzer zu.
7. **Nebenstellen und Tasten** wie bei Ansitel (oben, Schritte 2 und 5). Die Nebenstelle am Benutzer muss der
   **Name des PJSIP-Endpunkts** sein.
8. **PyMySQL** (nur für MySQL/MariaDB): Das Python-Paket muss auf dem Odoo-Server installiert sein (`pip install
   PyMySQL`, Debian/Ubuntu `python3-pymysql`, im eigenen Docker-Image per Dockerfile). Ohne das Paket lässt sich das
   Modul installieren und die Tasten gehen; nur der Abgleich fehlt, und „Verbindung testen“ meldet „Python-Paket
   PyMySQL fehlt auf dem Server.“. PostgreSQL nutzt das in Odoo enthaltene `psycopg2`.

**Grenzen und Hinweise:**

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
- **Abgleich:** Wie bei Ansitel (Abschnitt oben: Fenster, Ruhezeit, Zuordnung, Datenschutz). Reines Asterisk ruft die
  Mitglieder einer Warteschlange direkt an, FreePBX über `Local`-Kanäle; beides wird erkannt. Eine Handy-Mailbox hinter
  einer Weiterleitung zählt als Weiterleitung (wie bei Ansitel). Abweichende Wählplan-Formen ergeben im Zweifel
  „verpasst“ statt „anderswo angenommen“, keinen Fehler.
- **Zugangsdaten schützen sich selbst:** Ändert jemand ohne Systemrecht über anderen Code (Superuser-Rechte) ein
  Verbindungsfeld (Host, Port, TLS, CA-Zertifikat, bei der CDR-Datenbank auch Art und Datenbank), verwirft Odoo das
  gespeicherte Secret bzw. Passwort mit Absicht. Es ist dann neu einzutragen.
- Meldungen und Log nennen nie Host, Benutzer, Secret oder Passwort, nur Aktionsname und Fehlerart.

Geprüft im eigenen Testaufbau gegen reines Asterisk 22.10.1 (Debian-Paket; CDR in MariaDB 11.4 und PostgreSQL 17) und
FreePBX 17 mit Asterisk 22.12.0 (MariaDB), siehe [kompatibilitaet.md](kompatibilitaet.md).

## 11. Fehlersuche

| Symptom | Ursache und Abhilfe |
|---|---|
| Symbol gelb, „Telefon läuft in einem anderen Tab“ | Die Anlage nimmt je Nebenstelle nur eine Registrierung an; nur ein Odoo-Tab hält das Telefon. Die anderen Tabs geben Wählen an ihn weiter. Schließt der Tab, übernimmt der nächste. Der Browser muss `navigator.locks` und `BroadcastChannel` unterstützen. |
| Symbol rot, „Nicht verbunden“, Registrierung abgelehnt | Falsches SIP-Passwort oder falsche Nebenstelle, Nebenstelle ist schon an anderer Stelle angemeldet, oder die Anlage lehnt die Registrierung ab. Passwort neu eingeben und Anlage-Log prüfen. WB VoIP versucht es nach 3, 10, 30 Sekunden und danach jede Minute erneut; „Neu verbinden“ im Softphone löst sofort einen Versuch aus. |
| Sofort „Nicht verbunden“ ohne Meldung der Anlage | `wss://`-Adresse falsch oder nicht erreichbar, Zertifikat der Anlage ungültig (siehe unten), Firewall oder Proxy sperrt WebSocket. In der Browser-Konsole (Netzwerk) die Fehlermeldung des WebSocket ansehen. |
| „Telefonie ist noch nicht eingerichtet.“ oder „Softphone ist auf dem Server nicht konfiguriert.“ | Zweite Meldung: `WB_VOIP_FERNET_KEY` fehlt am Odoo-Prozess (Abschnitt 4). Erste Meldung: Telefonie ist für den Benutzer noch nicht fertig eingerichtet (Abschnitt 6). |
| „Telefon ist für diesen Benutzer nicht eingerichtet.“ | Anlage und SIP-Benutzer am Benutzer eintragen; Gruppe „WB VoIP: Benutzer“ prüfen. |
| Kein Ton oder einseitiger Ton | Medien kommen nicht durch (ICE). Prüfen: Mikrofon im Browser erlaubt; die Anlage vermittelt Medien selbst oder ein erreichbarer `stun:`-Server ist an der Anlage eingetragen; Firewall lässt die Medienports (UDP, Bereich der Anlage) zu. Hinter symmetrischem NAT ohne Medienvermittlung durch die Anlage einen TURN-Server eintragen (Abschnitt 5). „Anlage prüfen“ zeigt, ob Ton ankommt. |
| Anruf steht als „verpasst“, obwohl ein Kollege angenommen hat (Rufgruppe) | Die Anlage sendet beim Abbruch keinen Reason-Header „Call completed elsewhere“, oder die Erkennung ist an der Anlage ausgeschaltet. Umgekehrt (alles „anderswo“): Erkennung ausschalten. Danach neu verbinden. |
| Tastentöne (DTMF) kommen nicht an | DTMF-Verfahren an der Anlage umstellen (RTP zuerst bzw. SIP INFO zuerst), dann neu verbinden. |
| „Verbinden“ (Übergabe mit Rückfrage) scheitert | Die Anlage unterstützt REFER mit Replaces nicht. „Übergabe mit Rückfrage“ an der Anlage ausschalten; blindes Übergeben bleibt. |
| Externe Nummern werden falsch gewählt | Wählformat und Amtsholung an der Anlage prüfen (Abschnitt 5); Einstellungen wirken nach dem Neuverbinden. |
| Zertifikatsfehler bei `wss://` | Der Browser prüft das TLS-Zertifikat der Anlage wie bei jeder Webseite: gültig, nicht abgelaufen, Name passt zum Host der URL, vollständige Kette. Selbstsignierte Zertifikate lehnt der Browser ab. Zertifikat auf der Anlage erneuern; zum Prüfen die `https://`-Adresse desselben Hosts im Browser öffnen. |
| Mikrofon wird nicht gefragt oder „Browser unterstützt das Softphone nicht“ | Odoo läuft nicht über HTTPS (kein sicherer Kontext) oder der Browser ist zu alt. |
| „Lizenzpaket zu klein“ | Die Datenbank hat mehr aktive interne Benutzer, als das Paket erlaubt (Abschnitt 3, Benutzergrenze). Lizenz erweitern oder Benutzer archivieren. |
| „Lizenz fehlt oder abgelaufen“ | Lizenz nicht aktiviert, abgelaufen oder die Datenbank passt nicht zur lizenzierten Instanz (Abschnitt 3). Anrufen und Anmelden sind gesperrt, Protokolle bleiben les- und bearbeitbar. Schalter der Schnelltasten bleiben grau. Der Lizenz-Status unter Einstellungen › WB Lizenzen zeigt die Meldung des Lizenzservers. |
| Kennziffern: Taste meldet, dass der Anruf nicht zustande kam | Die Anlage hat den Code nicht angenommen: Code gegen die Anleitung der Anlage prüfen, Nebenstelle darf den Code wählen (Berechtigung für externe Ziele), das Softphone ist verbunden und gerade frei (sonst 480). Tasten zeigen „Nicht von der Anlage bestätigt“: Der Zustand ist der zuletzt über Odoo geschaltete und kann vom echten abweichen; bei Zweifel am Tischtelefon prüfen. |
| Kennziffern: Eine Taste fehlt | Es braucht Ein- und Ausschaltcode; die Vorlage hat für diese Taste keinen Code (z. B. Anrufbeantworter). |
| Ansitel: Tasten grau, Hinweis, dass die Anlage nicht erreichbar ist | URL und Token an der Anlage prüfen, „Verbindung testen“. Nur `https` mit gültigem Zertifikat; Zeitlimit 10 s, keine Weiterleitungen, keine Proxys. Bei Anlagenfehlern entfallen weitere Aufrufe, bis die Anlage antwortet. |
| Ansitel: Taste grau mit Hinweis „Bitte unter Meine Präferenzen › Telefonie Ihr Handy eintragen.“ | „Mein Handy“ fehlt oder besteht die Zielprüfung nicht (Mehrwert-, Notruf-, Auslandsnummer, Abschnitt 10). |
| Ansitel: AB-Taste grau | Kein persönlicher Token und keine Freigabe für den zentralen Token (Abschnitt 10, Punkt 3). |
| Ansitel: Anrufe fehlen im Abgleich | Cron aktiv? Nebenstelle und Gerätezuordnung am Benutzer prüfen; Zeitzone der Anrufliste; Log nach übersprungenen Fenstern durchsuchen. |
| Asterisk: „Asterisk lehnt die AMI-Anmeldung ab.“ oder „Asterisk ist nicht erreichbar.“ | AMI-Benutzer, Secret und `permit` (IP, die die Anlage von Odoo sieht) prüfen; Firewall für 5038/5039; bei TLS Zertifikat, Hostname und CA-Zertifikat. „Die Adresse der Anlage ist nicht erlaubt.“ bzw. „… der CDR-Datenbank …“: Loopback oder gesperrter Adressbereich (Abschnitt 10). |
| Asterisk: „TLS zu Asterisk gescheitert (Zertifikat ungültig oder auf diesem Port kein TLS).“ | „AMI mit TLS“ ist an, aber der Port spricht kein TLS (5038 statt 5039, `tlsenable` fehlt), das Zertifikat ist abgelaufen oder von einer unbekannten CA (CA-Zertifikat im PEM-Format eintragen), oder der Hostname im Feld passt nicht zum Zertifikat. Ein neuer Versuch hilft nicht, die Einrichtung ändern. |
| Asterisk: „Asterisk hat die Aktion abgelehnt (Rechte des AMI-Benutzers prüfen: Klasse system, für die Lampen call).“ | Dem AMI-Benutzer fehlt `write = system` (Lampen: `system,call`), oder die Anlage lehnt die Aktion aus einem anderen Grund ab (Modul nicht geladen, z. B. `res_pjsip` für `PJSIPShowEndpoints`). Nach einer Änderung an `manager.conf` bzw. `manager_custom.conf` `manager reload`. |
| Asterisk: „Asterisk hat unverständlich geantwortet.“ | Am eingetragenen Port antwortet kein AMI (anderer Dienst, z. B. SSH oder HTTP), oder ein Proxy verändert die Antwort. Host und Port prüfen (AMI: 5038, mit TLS 5039). |
| Asterisk: „Das Ziel der Rufumleitung ist für Asterisk nicht gültig.“ | Das Ziel der Taste bzw. „Mein Handy“ hat nach dem Umwandeln in die Wählform mehr als 32 Zeichen oder andere Zeichen als Ziffern, `*`, `#` und `+`. Ziel an der Taste oder am Benutzer korrigieren. |
| Asterisk: „Die CDR-Zeitzone ist auf dem Server unbekannt.“ | Auf dem Odoo-Server fehlt die gewählte Zeitzone (Paket `tzdata` bzw. Python-Paket `tzdata`). Paket installieren oder eine andere Zone wählen. |
| Asterisk: „TLS zur CDR-Datenbank gescheitert (nicht angeboten oder Zertifikat ungültig).“ | MySQL/MariaDB bietet kein TLS an (`have_ssl`, Zertifikat in der Serverkonfiguration), das Zertifikat ist abgelaufen oder von einer unbekannten CA, oder der Hostname passt nicht. Odoo sendet dann keine Anmeldedaten. PostgreSQL meldet Zertifikatsfehler derzeit als „nicht erreichbar“. |
| Asterisk: Tasten grau | Nebenstelle am Benutzer entspricht keinem PJSIP-Endpunkt (Kennung = Endpunktname), oder das AMI ist nicht erreichbar. Eine AB-Taste gibt es bei Asterisk nicht. |
| Asterisk: Anrufe fehlen im Abgleich | Amtsleitungen eingetragen? „Verbindung testen“ meldet „Anrufliste lesbar“? Zeitzone der CDR-Daten gegen `/etc/localtime` der Anlage prüfen (nach einer Änderung Asterisk neu starten); bei MySQL/MariaDB PyMySQL auf dem Server. |
| Team zeigt „Die Team-Übersicht ist ausgeschaltet.“ | Schalter je Firma unter Einstellungen › WB VoIP (aktive Firma beachten). |
| Anruf klingelte, aber nichts in „Verpasst“ | Ist gar kein Odoo-Tab mit dem Telefon offen, erfährt Odoo vom Anruf nichts (außer über den Abgleich eines Adapters mit Anrufliste, z. B. Ansitel oder Asterisk/FreePBX). Wird der Tab während des Klingelns geschlossen, beendet der Aufräum-Lauf den Anruf nach 4 Stunden als „fehlgeschlagen“. |

Bei Problemen mit der Lizenz oder dem Produkt: support@wissen-beratung.de. Das Odoo-Log enthält nie Zugangsdaten; für eine
Fehlermeldung genügen Zeitpunkt, Benutzer und die Meldung im Softphone.
