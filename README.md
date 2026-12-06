# WB VoIP – Telefonie direkt in Odoo 19

**Softphone im Browser, Anrufprotokoll und Anbindung an SIP-Telefonanlagen für Odoo 19.**
Ein Produkt von [WISSEN BERATUNG](https://www.wissen-beratung.de).

Wer in Odoo arbeitet und daneben ein Tischtelefon oder eine zweite Telefon-App bedient, tippt Nummern ab, vergisst
Notizen und findet später nicht mehr, wer wann mit wem gesprochen hat. WB VoIP holt das Telefon in Odoo: anrufen per
Klick aus jedem Telefonfeld, eingehende Anrufe mit Namen des Kontakts, und nach jedem Gespräch ein Protokolleintrag
am richtigen Datensatz.

> **Stand:** `wb_voip` 19.0.9.2.0, `wb_voip_crm` 19.0.2.1.1, `wb_voip_anlagen` 19.0.1.0.0 (neu), `wb_voip_ansitel` 19.0.3.0.0,
> `wb_voip_hr`, `wb_voip_project` und `wb_voip_headset` 19.0.1.0.0, `wb_voip_asterisk` 19.0.1.0.0 (neu: Adapter für Asterisk und
> FreePBX, im Labor gegen Asterisk 22.10.1 und FreePBX 17 geprüft). Neu in 19.0.9.2.0/`wb_voip_anlagen`: Schnelltasten und
> Anrufabgleich unabhängig vom Anlagentyp, dazu der Adapter „Kennziffern“ für Anlagen ohne Schnittstelle (siehe
> „Anlagen-Anbindung“ und das Update unten). Neu in 19.0.9.0.0/19.0.9.1.0: Härtung nach einem Sicherheits-Audit (siehe „Datenschutz am Benutzer“ und „Grenzen bei
> gemeldeten Anrufen“). Zuvor neu in 19.0.8.0.0: Tastenkürzel je Benutzer, Übergabe bei Annahme und das
> kostenlose Zusatzmodul `wb_voip_headset` für Headset-Tasten (siehe unten; Headset-Tasten und Kürzel sind noch nicht
> mit echten Geräten abgenommen). Zuvor neu in 19.0.7.0.0: Favoriten mit Favoriten-Fenster, Kontaktkarte, frei verschiebbares
> und in der Größe änderbares Softphone-Fenster (siehe unten). Zuvor neu (19.0.6.0.0): Einstellungen je
> Anlage (Wählformat und Amtsholung, Abweisen-Code, Erkennung „anderswo angenommen“, Übergabe mit Rückfrage, DTMF-Verfahren),
> TURN mit zeitlich begrenzten Zugangsdaten und der Selbsttest „Anlage prüfen“. Alle Funktionen sind mit automatischen
> Tests abgesichert. **Gegen eine echte Anlage geprüft** (Asterisk 22.10.1 in einer Asterisk-22-Testinstallation,
> Chromium, 28.11.2026): Anmelden, Anruf mit Ton in beide Richtungen, DTMF, blindes Übergeben, Übergeben mit
> Rückfrage, Protokoll, Rufgruppe mit „anderswo angenommen“ und der Selbsttest; Ergebnis und Einstellungen in
> [Kompatibilität](docs/de/hilfe/02-compatibility.md). **Noch nicht gegen eine echte Anlage geprüft:** TURN, Heranholen,
> Konferenz, zweite Leitung, andere Anlagen und Browser; die Ansitel-Anbindung nur mit simulierter Anlage, der Adapter
> „Kennziffern“ nur gegen die Asterisk-Testanlage (Vorlagen für Auerswald und FRITZ!Box nach Herstellerdoku, nicht an einer
> echten Anlage). Die
> Team-Übersicht ist standardmäßig an (seit 19.0.4.5.0 auch für vorhandene Firmen; vor dem Produktiveinsatz prüfen,
> siehe Team).

> **Update 19.0.10.3.0 (`wb_voip`; `wb_voip_asterisk` 19.0.1.0.2, neu `wb_voip_transkript` 19.0.1.1.0 und
> `wb_voip_transkript_crm` 19.0.1.0.0): Grundlage für die Gesprächsaufnahme.** Keine Migration, keine Datenänderung.
>
> - Der Kern kennt den Lizenzcode `VTRS` (WB VoIP Transcripts) für die Benutzergrenze und den Hinweis beim Anlegen von
>   Benutzern.
> - Das Softphone ruft vor Rückfrage, zweiter Leitung, Konferenz und Übergabe registrierte Haken auf (eine laufende
>   Aufnahme stoppt so, bevor ein Dritter hörbar wird); Fehler eines Hakens werden protokolliert und halten das Telefon
>   nicht auf.
> - Die Netzprüfung für ausgehende Verbindungen (Loopback, Link-local, reservierte Adressen) liegt jetzt in
>   `wb_voip.tools.netz`; `wb_voip_asterisk` nutzt sie von dort, deshalb `wb_voip` und `wb_voip_asterisk` zusammen
>   aktualisieren.

> **Update 19.0.10.2.0 (`wb_voip`; `wb_voip_crm` 19.0.2.3.0, `wb_voip_skript` 19.0.1.2.1, `wb_voip_kampagne`
> 19.0.1.1.1): Rechte im Benutzerformular und Vorgänge im Anrufer-Fenster.** `wb_voip` und `wb_voip_crm` zusammen
> aktualisieren (`wb_voip_crm` braucht den neuen Kern).
>
> - Die Gruppen erscheinen ohne Debug-Modus im Benutzerformular (Zugriffsrechte, Bereich „Produktivität“) als
>   Auswahlfelder „WB VoIP“ (Benutzer/Administrator), „WB VoIP Skripte“ (Bearbeiter) und „WB VoIP Anruflisten“
>   (Agent/Verwalter). Die Gruppen heißen dafür kurz „Benutzer“, „Administrator“ usw.; das Update stellt auch die
>   deutschen Namen um, solange sie noch wie ausgeliefert lauten. XML-IDs, Stufen und Mitgliedschaften bleiben unverändert.
> - Das ausgelieferte Anrufer-Fenster enthält den Block „Vorgänge“ (direkt nach den Buttons): offene Vorgänge des
>   Kontakts und seiner Firma. Bisher war der Block nur im Layout-Designer wählbar, deshalb zeigte das Fenster ohne
>   eigenes Layout keine Vorgänge. Das Update ergänzt ihn einmal im Standard-Layout; hat es schon einen Block
>   „Vorgänge“, bleibt es unverändert. Eigene Layouts ändert das Update nicht. Ohne Leserecht auf Vorgänge oder ohne
>   offene Vorgänge bleibt der Block unsichtbar.

> **Update 19.0.10.1.0 (`wb_voip`; `wb_voip_skript` und `wb_voip_kampagne` 19.0.1.1.0, `wb_voip_crm` 19.0.2.2.0,
> `wb_voip_anlagen` 19.0.1.1.0): neue Lizenzregel.** Lizenziert werden alle aktiven internen Odoo-Benutzer, nicht mehr nur
> die VoIP-Benutzer mit SIP-Benutzer. Hat die Datenbank mehr aktive interne Benutzer, als das Paket (`VOIP`, `VSKR`,
> `VKMP`) erlaubt, ist alles Neue gesperrt wie ohne gültige Lizenz (Anruf beginnen oder annehmen, Taste schalten, Skript
> starten, Lead holen); Begonnenes lässt sich beenden (laufendes Gespräch, Protokoll, Skript-Lauf, Kampagnen-Ergebnis,
> Lead freigeben). Administratoren sehen „Ihr Paket „WB VoIP“ erlaubt 5 Benutzer, diese Datenbank hat 6 aktive Benutzer.
> Bitte Lizenz erweitern.“, alle anderen „Ihr WB-VoIP-Lizenzpaket ist zu klein. Bitte informieren Sie Ihren
> Administrator.“ Das Anlegen und Ändern von Benutzern wird nicht mehr gesperrt; überschreitet es eine Lizenz, erscheint
> ein Hinweis. **Vor dem Update prüfen**, ob das Paket zur Zahl der aktiven internen Benutzer passt (Einstellungen ›
> WB VoIP › Lizenzierte Benutzer); sonst ist WB VoIP nach dem Update gesperrt, bis die Lizenz erweitert oder Benutzer
> archiviert sind.

> **Update 19.0.3.0.0 (`wb_voip_ansitel`, neu `wb_voip_anlagen`):** Der neutrale Teil (Schnelltasten, Geräte, Nebenstellen,
> Abgleich mit der Anrufliste) wohnt jetzt in `wb_voip_anlagen`; `wb_voip_ansitel` ist nur noch der Adapter für Ansitel und
> hängt daran. Beim Aktualisieren wird `wb_voip_anlagen` als neue Abhängigkeit installiert und übernimmt den Bestand
> (Tasten, Geräte, Nebenstellen, Stand des Abgleichs) per `pre_init_hook`, ohne Datenverlust. **Umbenannt:**
> `ansitel_aktiv` → `adapter_aktiv`, `ansitel_cdr_stand`/`_ab` → `abgleich_stand`/`_ab`, `ansitel_geraet_ids` → `geraet_ids`,
> `ansitel_interne_ziele` → `interne_ziele`, `wb_voip_ansitel_nebenstelle` → `wb_voip_nebenstelle`,
> `wb_voip_ansitel_tastenleiste` → `wb_voip_tastenleiste`, `wb_voip_cdr_linkedid` → `wb_voip_abgleich_gruppe`, Parameter
> `wb_voip_ansitel.ausland_erlaubt` → `wb_voip_anlagen.ausland_erlaubt`. Die alten Feldnamen (Anlage, Benutzer und `wb_voip_cdr_linkedid` am Anruf) **entfallen
> mit `wb_voip_ansitel` 19.0.4.0.0**: gespeicherte Filter, Exporte, Fensteraktionen und Datensatzregeln werden beim Update
> auf die neuen Namen umgestellt, Kundenansichten (ohne XML-ID) mitumgestellt, Serveraktionen mit Code nur im Log genannt; ebenso Standardwerte (`ir.default`), Aktionen „Datensatz aktualisieren“ samt Pfad, Auslösefelder und Filterdomänen von Automationen und `related`/`depends` manueller Felder; **nicht** umgeschrieben werden Python-Code (Serveraktionen, `compute`) sie stehen mit ihren IDs im Log; eigene Skripte vorher umstellen. Beim Update den Odoo-Server und die Crons anhalten und den
> Server sofort danach neu starten; `wb_voip` ab 19.0.9.2.0 ist nötig (Details: [Update-Hinweise](docs/de/hilfe/03-update-notes.md)).

> **Update 19.0.6.0.0:** Anrufe, die in einer Rufgruppe ein Kollege angenommen hat, erscheinen jetzt als „anderswo
> angenommen“ statt als „verpasst“ (Schalter „Erkennung ‚anderswo angenommen‘“ je Anlage). Mit dem Zusatzmodul
> `wb_voip_ansitel` (Adapter für Ansitel, ab 19.0.3.0.0 über `wb_voip_anlagen`) bleibt die Anrufliste der Anlage maßgeblich: Hat laut Anrufliste niemand angenommen, wird ein solcher
> Anruf beim Abgleich wieder „verpasst“ (mit Protokoll und Rückruf-Aktivität). Ab `wb_voip_ansitel` 19.0.2.0.4 gilt
> das auch für Warteschlangen: Hat ein Kollege angenommen, steht der Anruf bei den anderen als „anderswo angenommen“
> mit Gerät.

---

## Funktionen

**Softphone in der Odoo-Kopfzeile**
- Telefonsymbol mit Statuspunkt: verbunden, aus, in anderem Tab, getrennt, ohne Lizenz, nicht eingerichtet
- Reiter „Wählen“, „Anrufe“, „Verpasst“, „Team“, „Kontakte“ und „Aufgaben“; weitere Reiter können Zusatzmodule einhängen; Stern im Kopf öffnet die Favoriten
- Im Gespräch: Stumm, Halten, Tastatur (DTMF), Weiterleiten, Rückfrage, Konferenz, Notiz, Auflegen
- Eingehend: Annehmen oder Ablehnen, auf Wunsch mit Desktop-Benachrichtigung
- Telefonsymbol neben jedem Odoo-Telefonfeld; der Anruf wird mit dem Datensatz verknüpft
- Mehrere Odoo-Tabs: Nur ein Tab meldet sich an der Anlage an (eine Registrierung je Nebenstelle), die anderen
  reichen Wählen an ihn weiter. Schließt der Tab, übernimmt der nächste.

**Fenster verschieben und Größe ändern**
- Das Softphone-Fenster lässt sich am Kopf ziehen: Es rastet in den vier Ecken ein (48 px Abstand) oder steht frei an
  jeder Stelle; Breite und Höhe sind über die Griffe an den Rändern oder per Pfeiltasten änderbar
- Menü „Fensterposition“ im Kopf: vier Ecken zur Auswahl und „Position zurücksetzen“; die Einstellung gilt je Benutzer und
  wird am Benutzer gespeichert (folgt auf jeden Rechner)
- Unter 576 px Breite (Telefon) bleibt es beim bisherigen Vollbild-Blatt

**Favoriten und Favoriten-Fenster**
- Favoriten sind Kontakte, Kollegen oder Rufnummern. Eigene Favoriten und Gruppen pflegt jeder Benutzer unter „Mein
  Profil“ › Telefonie › „Meine Favoriten“ (höchstens 100 eigene Favoriten, 20 eigene Gruppen); andere sehen sie nie
- Globale Favoriten und Gruppen pflegen VoIP-Administratoren (Einstellungen › Technisch › WB VoIP › Favoriten bzw.
  Favoriten-Gruppen); je globaler Gruppe lässt sich festlegen, für welche Benutzergruppen sie sichtbar ist
- Dynamische globale Gruppen füllen sich beim Laden mit den Rechten des Lesenden: VoIP-Kollegen, Kontakte mit
  Schlagwörtern, Filter (nur Administratoren), mit `wb_voip_hr` Abteilungen, mit `wb_voip_project` die Kunden von
  Projekten und Aufgaben; „Übernehmen“ macht aus einem dynamischen Eintrag einen eigenen Favoriten
- Favoriten-Fenster (Stern im Kopf des Softphones): angedockt rechts, links, oben oder unten am Softphone oder
  schwebend; einklappbare Gruppen, Suche über alle Gruppen, Größe frei ziehbar. In der Standardecke öffnet es links; bei
  offenem Anrufer-Fenster rückt das Softphone zur Seite, das Fenster folgt und liegt über dem Anrufer-Fenster, und im
  Gespräch bietet der Stern in der Anrufansicht die Favoriten bei jeder Breite an. Unter 576 px ist es ein Reiter im Softphone
- Klick auf einen Favoriten: ohne Gespräch wählen (klingelt ein Kollege: heranholen, wenn die Anlage es erlaubt), im
  Gespräch übergeben, blind oder mit Rückfrage (je Benutzer einstellbar, Standard mit Rückfrage)
- Statuspunkt bei Kollegen nur bei eingeschalteter Team-Übersicht der Firma (siehe Team und Datenschutz); von Kollegen
  erscheinen nur Name und Nebenstelle

**Kontaktkarte**
- Karten-Symbol in den Listen Anrufe, Verpasst, Kontakte und bei Kontakten in den Favoriten öffnet ein Fenster mit dem
  Kontakt: Kontaktkopf, Kontaktfelder, letzte Protokolle, offene Aufgaben; ohne laufendes Gespräch, also ohne Notiz
- Aufbau im Layout-Designer (Fenster „Kontaktkarte“), je Benutzergruppe; mit `wb_voip_crm` zusätzlich der Block
  „Vorgänge“ (offene Vorgänge des Kontakts)
- Zeigt nur, was der Benutzer am Kontakt lesen darf, sonst „Kein Zugriff“; Kollegen haben keine Kontaktkarte; keine
  pflegbaren Serverbuttons (Buttons gehören zu einem Anruf)

**Tastenkürzel (je Benutzer)**
- Annehmen, Auflegen/Ablehnen, Halten, Stumm, Übergabe, Softphone öffnen und Favorit 1 bis 9 per Tastatur, auch aus
  jeder Odoo-Seite; Belegung je Benutzer unter „Meine Präferenzen“ › Telefonie › Tastenkürzel (aufnehmen, zurücksetzen)
- Standard: Annehmen `Alt+Umschalt+Y`, Auflegen `Alt+Umschalt+E`, Halten `Alt+Umschalt+H`, Stumm `Alt+Umschalt+S`,
  Übergabe `Alt+Umschalt+R`, Softphone `Alt+Umschalt+P`, Favoriten `Strg+Umschalt+1` bis `9`
- In Eingabefeldern wirken nur Annehmen und Auflegen (alle anderen Kürzel bleiben beim Tippen unberührt); in einem
  Neben-Tab leitet der Tab die Befehle an den Telefon-Tab weiter
- Nicht belegbar sind reservierte Kürzel (Browser, Odoo) und Doppelte; `Strg+Alt` (AltGr) ist ausgeschlossen
- Grenzen: Unter Windows kann `Alt+Umschalt` oder `Strg+Umschalt` die Tastaturbelegung umschalten (Einstellung des
  Systems); am Mac kann `Alt+Umschalt+Y` bei deutscher Tastatur auf Z treffen; Tastenkürzel von Odoo Enterprise oder
  Fremdmodulen werden nicht geprüft, dann ein anderes Kürzel wählen

**Headset-Tasten (Zusatzmodul `wb_voip_headset`, kostenlos)**
- Hörer-Taste nimmt an und legt auf, Stumm-Taste schaltet Stumm, Flash-Taste hält; die LEDs am Headset zeigen
  Klingeln, Gespräch und Stumm
- Über WebHID, nur in Chrome und Edge (nicht Firefox, nicht Safari), Odoo über HTTPS; Bluetooth-Headsets brauchen ihren
  USB-Dongle; Geräte der HID-Klasse „Telephony“ (allgemeines Profil, dazu ein Profil für Yealink; die
  Hersteller-Kennung des Yealink-Profils ist noch nicht an einem Gerät bestätigt)
- Einmal unter „Meine Präferenzen“ › Telefonie › Headset verbinden (Browser-Dialog), danach verbindet sich das Telefon selbst;
  die Auswahl merkt sich nur der Browser, an Odoo gehen keine Gerätedaten. Der Selbsttest zeigt jeden erkannten
  Tastendruck
- Nur im Tab, der das Telefon hält; geteilte HID-Geräte werden zusammengefasst, Stumm als Taster oder Schalter erkannt.
  Bekannte Grenzen in [`wb_voip_headset/README.rst`](wb_voip_headset/README.rst)

**Team, zweite Leitung, Übergeben, Konferenz**
- Reiter „Team“: Kollegen mit Status frei, telefoniert (optional mit Dauer), klingelt oder abgemeldet. Angezeigt
  werden aktive interne Benutzer mit VoIP-Recht, SIP-Benutzer, derselben Firma und derselben Anlage, nicht man selbst
- Vor dem Produktiveinsatz: Die Übersicht ist der Bequemlichkeit halber standardmäßig an; für datenschutzfreundliche
  Voreinstellungen (Art. 25 DSGVO) ist der Betreiber verantwortlich. Ausschalten, bis die Beschäftigten informiert sind
  (Art. 13 DSGVO); prüfen, ob eine Datenschutz-Folgenabschätzung nötig ist. Ist ein Betriebsrat vorhanden, darf die Übersicht erst nach dessen Zustimmung (in der Regel Betriebsvereinbarung,
  § 87 Abs. 1 Nr. 6 BetrVG) genutzt werden; bis dahin ausschalten.
- Team-Übersicht standardmäßig eingeschaltet, Gesprächsdauer standardmäßig aus; je Firma unter Einstellungen › WB VoIP
  „Team-Übersicht anzeigen“ und „Gesprächsdauer im Team anzeigen“; maßgeblich ist die Firma, in der die Person gerade arbeitet (aktive Firma)
- Datenschutz: nur Name, Nebenstelle, Status und Dauer; nie Gegennummer, Kontakt oder Notiz. Als Anwesenheit
  steht nur der Zeitpunkt des letzten Lebenszeichens des Telefon-Tabs in Odoo (nach 150 s ohne Meldung
  „abgemeldet“, beim Abmelden gelöscht)
- Heranholen eines klingelnden Kollegen per Wahlpräfix der Anlage (Beispiel `**` bei Anlagen auf Asterisk-Basis);
  leeres Präfix blendet den Knopf aus
- Zweite Leitung: wartender Anruf mit Annehmen/Ablehnen und kurzem Anklopfton; gehaltene Leitungen senden kein
  Mikrofon; ein dritter Anruf wird mit 480 abgewiesen und zählt als verpasst (bisher 486)
- Übergeben direkt (blind), mit Rückfrage (attended, REFER mit Replaces) oder „bei Annahme“ (siehe unten); bestätigt die Anlage nicht binnen
  15 s, bleibt der Kunde gehalten und ein Hinweis erscheint (Verbinden erneut oder Zurück)
- Übergabe „bei Annahme“ (je Benutzer unter „Meine Präferenzen“ › Telefonie, Wartezeit 5 bis 120 s, Standard 20 s): Der
  Anrufer wird erst verbunden, wenn der Dritte angenommen hat; nimmt er nicht an (Zeit, besetzt, abgelehnt), bleibt der
  Anrufer beim Übergebenden. Eine Mailbox zählt als angenommen; ein dritter eingehender Anruf während des Wartens wird
  besetzt abgewiesen. „Direkt“ lässt der Anlage die Wahl: Was geschieht, wenn niemand annimmt, hängt vom Wählplan der
  Anlage ab (im Test mit einer Asterisk-Anlage wurde der Anrufer nach dem Zeitablauf getrennt, ohne Rückruf). Wer den
  Anrufer zurückhaben will, nimmt „bei Annahme“
- Konferenz im Browser mit höchstens drei Teilnehmern; braucht eine stabile Verbindung und ausreichend Bandbreite
  am Gastgeber, Stumm gilt in beide Richtungen
- Je Kundengespräch ein Protokoll-Popup, bei mehreren nacheinander

**Anpassung an die Telefonanlage**
- Je Anlage einstellbar: Wählformat (`+` als `00`, E.164 mit `+` oder national mit Amtsholung; interne Nebenstellen
  bleiben ohne Amtsholung), Abweisen-Code 603 oder 486, Erkennung „anderswo angenommen“ über den Reason-Header
  (RFC 3326), Übergabe mit Rückfrage an/aus, DTMF über RTP (RFC 4733) oder SIP INFO mit Rückfall. Die Werte gelten,
  sobald das Telefon neu verbindet. Geprüfte Anlagen: [Kompatibilität](docs/de/hilfe/02-compatibility.md)
- TURN-Server (z. B. coturn mit `use-auth-secret`): Odoo gibt je Benutzer Zugangsdaten mit 12 Stunden Gültigkeit aus,
  das Geheimnis verlässt den Server nie, der TURN-Server sieht nur eine pseudonyme Kennung
- Selbsttest „Anlage prüfen“: Registrierung, Prüfanruf, Ton und DTMF in etwa 15 Sekunden; das Ergebnis wird an der
  Anlage gespeichert

**Anrufprotokoll**
- Nach jedem Anruf genau ein Protokolleintrag (erreicht, nicht erreicht, Mailbox, besetzt, falsche Nummer) mit Dauer und Notiz
- Breites Popup direkt nach dem Auflegen mit Kontakt, den letzten Anrufen und „Folgeaktivität planen“
- Hinweis im Chatter des verknüpften Datensatzes bzw. des Kontakts
- Kontakterkennung über die Rufnummer, unabhängig von der Schreibweise (`030 23125 100` = `+49 30 23125100`)

**Verpasste Anrufe**
- Zustände „verpasst“ (Anrufer legt vor der Annahme auf) und „anderswo angenommen“ (ein Kollege war schneller)
- Reiter „Verpasst“ im Softphone: offene Einträge je Rufnummer, „Jetzt anrufen“, ✓ mit „Wie erledigt?“, Zähler am
  Telefonsymbol (nur ungesehene verpasste, nie „anderswo“)
- Rückruf-Aktivität „Rückruf: verpasster Anruf“ am Kontakt (nur bei Leserecht)
- Ein angenommener Anruf oder ein erreichter Rückruf derselben Nummer schließt die Einträge; ändert man das
  Ergebnis des Rückruf-Protokolls, öffnen sich genau diese Einträge wieder. Die Rückruf-Aktivität im Chatter zu
  erledigen schließt den Eintrag ebenfalls.
- Hinweis „angenommen von <Name>“ mit Dauer und Notiz des Kollegen, nur bei gleichzeitigem Anruf (Beginn ± 10 s,
  gleiche E.164-Nummer) und gemeinsamer Firma
- Datenschutz: Kollegen sehen nur Name, Dauer und Notiz des Annehmenden (Hinweis am Notizfeld eingehender Anrufe).
  Die Annahme meldet der Browser, der Server kann sie nicht prüfen; eine falsche Meldung kann offene Einträge von
  Kollegen derselben Nummer im 10-Sekunden-Fenster schließen. Ein „anderswo angenommen“ kann der Browser nur in
  den ersten 120 Sekunden nach dem Beginn noch als selbst angenommen melden, später bleibt es unverändert.
  Ausgehende Anrufe, die der Aufräum-Lauf beendet, schließen keine Einträge.
- Wird der Tab geschlossen, während ein Anruf klingelt, beendet ihn der Aufräum-Lauf nach 4 Stunden als
  „fehlgeschlagen“, nicht als „verpasst“: ohne Rückruf-Aktivität und ohne Eintrag in der Liste. Ist gar kein
  Odoo-Tab mit dem Telefon offen, erfährt Odoo vom Anruf nichts.

**Anrufer-Fenster**
- Seitenpanel bei jedem Anruf, nur im Tab, der telefoniert: Kontakt mit Bild, letzte Gespräche, offene Aufgaben,
  Notiz zum laufenden Gespräch
- Gesprächsknöpfe im Kopf: Annehmen/Ablehnen beim Klingeln, Stumm/Auflegen im Gespräch
- Schließt sich zehn Sekunden nach dem Auflegen, solange nicht Maus oder Tastaturfokus im Panel sind;
  nimmt keinen Fokus aus einem Eingabefeld
- Unbekannte Nummer: „Zuordnen“ und „Neuer Kontakt“

**Layout-Designer**
- Aufbau von Anrufer-Fenster, Protokoll-Popup und Kontaktkarte aus Blöcken (Kontaktkopf, Kontaktfelder, letzte Protokolle,
  offene Aufgaben, Notiz, Buttons, Text), grafisch mit Vorschau; Breite, ein oder zwei Spalten
- Layouts je Benutzergruppe mit Reihenfolge; Standard-Layout je Fenster mit „Auf Standard zurücksetzen“
- Felder erscheinen nur, wenn der Benutzer sie auch sonst lesen darf; Zugangsdaten sind ausgeschlossen

**Eigene Anruf-Buttons**
- Selbst konfigurierbar unter Einstellungen › Technisch › WB VoIP › Anruf-Buttons: Fenster öffnen,
  Serveraktion, Webadresse (nur `https://`) oder neuer Kontakt
- Anzeige im Anrufer-Fenster, im Protokoll-Popup und im Softphone, einstellbar nach Richtung, Anrufzustand,
  Benutzergruppen und einer Bedingung am Kontakt
- Läuft mit den Rechten des Benutzers; als Serveraktion nur Python-Code und „Feld schreiben“ am Datensatz selbst

**Button-Assistent**
- Button und Serveraktion in einem Schritt anlegen: Feld setzen, Vorlage (Kategorie hinzufügen, Sprache setzen)
  oder Python-Code (nur Systemadministratoren)
- Erzeugte Serveraktionen laufen nur aus WB VoIP heraus; Bearbeiten über „Mit Assistent bearbeiten“

**CRM-Anbindung (Modul `wb_voip_crm`, installiert sich mit CRM selbst)**
- Anrufe werden dem offenen Vorgang des Kontakts oder seiner Firma zugeordnet (aktiv, Wahrscheinlichkeit unter
  100 %); bei mehreren zählt der zuletzt geänderte eigene, sonst keiner. Manuell zuordnen und lösen im Block „Vorgänge“
- Smart-Button „Anrufe“ und Reiter „Anrufprotokolle“ am Vorgang, nur mit den Rechten des Benutzers
- Rückruf-Aktivität bei verpassten Anrufen am offenen Vorgang, sonst am Kontakt
- Anruf-Button „Vorgang anlegen“ mit Titel-Vorlage (`{kontakt}`, `{nummer}`, `{datum}`, `{team}`) und Verkaufsteam;
  angelegt mit den Rechten des Benutzers
- Vorgangsnamen nur bei Leserecht am Vorgang; das technische Feld Anruf → Vorgang nur für Systemadministratoren

**Anlagen-Anbindung (Modul `wb_voip_anlagen`, optional, kostenlos)**
- Schnelltasten für Weiterleitung („→ Handy“, feste Nummer oder interne Nebenstelle/Rufgruppe der Anlage), „Nicht stören“ und
  Anrufbeantworter, im Softphone und/oder als schmale Leiste am rechten Rand; unabhängig vom Anlagentyp
- Der Anlagentyp bestimmt der **Adapter** (Vertrag `wb.voip.adapter`), gewählt an der Anlage unter „PBX-Schnittstelle“:
  „Kennziffern“ (eingebaut, ohne Schnittstelle) oder ein Adaptermodul wie `wb_voip_ansitel`
- Weiterleitungsziele werden gegen Mehrwert-, Notruf- und Auslandsnummern geprüft (Schutz vor Gebührenbetrug); Ziele im
  Ausland nur nach Freischaltung durch die Systemverwaltung (`wb_voip_anlagen.ausland_erlaubt`); Zugangsdaten nur als
  Fernet-Chiffrat, nur für die Systemverwaltung
- Einrichtung, Rechte und Datenschutz in [`wb_voip_anlagen/README.rst`](wb_voip_anlagen/README.rst)

**Adapter „Kennziffern“ (in `wb_voip_anlagen`, für Anlagen ohne Schnittstelle)**
- Das Softphone wählt die Kennziffern der Anlage (z. B. `*72{ziel}`, `*73`) als kurzen Anruf ohne Anrufprotokoll; Vorlagen
  für Asterisk / FreePBX, Auerswald COMpact und AVM FRITZ!Box (nur Weiterleitung), jeweils mit Herstellerquelle
- **Grenze:** Der Zustand ist an der Anlage nicht lesbar. Die Tasten zeigen den zuletzt über Odoo geschalteten Zustand,
  gekennzeichnet mit „Nicht von der Anlage bestätigt“. Keine interne Weiterleitung, keine Anrufliste, keine Klingelzeit

**Ansitel-Adapter (Modul `wb_voip_ansitel`, optional)**
- Spricht die REST-Schnittstelle einer Ansitel-Anlage: echter Zustand der Tasten, Zugangsdaten (Token) nur als
  Fernet-Chiffrat und nur für die Systemverwaltung
- Abgleich mit der Anrufliste der Anlage alle 5 Minuten: Anrufe, die Odoo nicht gesehen hat, und Anrufe, die am Tischtelefon
  oder über eine Weiterleitung angenommen wurden, erscheinen als „anderswo angenommen“ mit Gerät und Dauer
- Einrichtung, Rechte und Datenschutz in [`wb_voip_ansitel/README.rst`](wb_voip_ansitel/README.rst)
- Nicht enthalten: Team-Status von der Anlage (Tischtelefone im Team bleiben unsichtbar)

**Asterisk/FreePBX-Adapter (Modul `wb_voip_asterisk`, optional, kostenlos)**
- Schaltet Weiterleitung (sofort) und Nicht stören über das Asterisk Manager Interface in der AstDB, unter denselben
  Schlüsseln wie die FreePBX-Kennziffern (`CF/<Nebenstelle>`, `DND/<Nebenstelle>`); echter Zustand der Tasten. Keine
  AB-Taste (FreePBX hat dafür keinen Schlüssel)
- Geräte aus den PJSIP-Endpunkten; Abgleich mit der Anrufliste aus der CDR-Datenbank (MySQL/MariaDB über PyMySQL oder
  PostgreSQL) mit Nur-Lese-Benutzer
- AMI-Secret und Datenbank-Passwort nur als Fernet-Chiffrat und nur für die Systemverwaltung; Odoo sendet nur eine feste
  Liste von AMI-Aktionen und liest die Datenbank nur
- TLS für AMI und CDR-Datenbank ist Standard; ohne TLS warnt das Formular
- Im Labor geprüft gegen reines Asterisk 22.10.1 und FreePBX 17 (Asterisk 22.12.0); nicht geprüft: PostgreSQL mit TLS
  (siehe [Kompatibilität](docs/de/hilfe/02-compatibility.md)). Einrichtung, Rechte des AMI-Benutzers, Restrisiko und
  Grenzen in [Adapter Asterisk/FreePBX](docs/de/module/wb_voip_asterisk/01-overview.md)

**Rufnummer zuordnen**
- Unbekannte Nummer einem Kontakt zuordnen und auf Wunsch in dessen Telefonfeld speichern; danach erkennt
  WB VoIP die Nummer selbst

**Sicherheit und Datenschutz**
- SIP-Passwort nur verschlüsselt gespeichert (Fernet); Benutzer und Administratoren können es setzen, nie lesen
- Jeder Benutzer sieht nur seine eigenen Anrufe und Protokolle; Administratoren sehen alle
- Keine Daten an Dritte: standardmäßig kein fremder STUN- oder TURN-Server, optional eigene STUN- und TURN-Server je
  Anlage (TURN-Geheimnis nur verschlüsselt, nie im Browser)
- Einstellbare Löschfrist für Anrufdaten (Standard 12 Monate); Protokolle bleiben erhalten
- Alle Serverfunktionen prüfen Gruppe, Eigentümer und Eingaben; geprüft gegen OWASP ASVS und die
  Odoo-Sicherheitsrichtlinien

**Datenschutz am Benutzer (ab 19.0.9.0.0).** Die VoIP-Felder am Benutzer sind nach Zweck getrennt. Nebenstelle und
Telefonanlage sehen nur VoIP-Benutzer und Systemadministratoren (nicht jeder, der nur Benutzerrechte hat). Die
persönlichen Einstellungen (Fenster, Favoriten, Tastenkürzel, Wartezeit) liest und ändert der Benutzer selbst; andere Benutzer
nur, wenn sie Systemadministratoren sind (Gruppe „Administration: Einstellungen“, sie sehen und ändern sie bei allen). Nebenstelle
und Anlage setzen weiterhin nur VoIP-Administratoren. Wer nur das Recht „Zugriffsrechte“ hat, bekommt beim Lesen oder
Schreiben dieser Felder per RPC einen Zugriffsfehler.

**Grenzen bei gemeldeten Anrufen (ab 19.0.9.0.0).** Der Browser meldet Anrufe (Beginn, Annahme, Ende) an den Server; der
Server kann sie nicht gegen die Telefonanlage prüfen, solange kein Abgleich mit deren Anrufliste läuft.
- Je Benutzer werden höchstens 30 vom Browser gemeldete Anrufe pro Minute angenommen (Konstante `ANRUFE_JE_MINUTE` in
  `wb_voip/models/wb_voip_anruf.py`; der Abgleich mit der Anlage zählt nicht mit). Jeder eingehende Anruf, der im Browser
  klingelt, zählt mit: Eine Rufgruppe „alle gleichzeitig“ mit mehr als 30 Anrufen pro Minute je Mitarbeiter kann die
  Grenze erreichen; darüber hinaus gemeldete Anrufe werden nicht protokolliert.
- Rufnummern dürfen nur Wählzeichen enthalten (`0-9 + * # ( ) / -`, Leerzeichen), dazu Buchstaben und `. _ ~` für
  SIP-Benutzer wie `TelB` (nicht reservierte Zeichen nach RFC 3261), oder `anonymous`; das Softphone bereinigt Nummern für
  das Protokoll. Werte mit Buchstaben werden keinem Kontakt über die Nummer zugeordnet.
- Schließt ein Anruf offene „Verpasst“-Einträge von Kollegen, wird das festgehalten (Feld und Chatter-Notiz mit dem Namen
  des Benutzers). Dauerte der Anruf serverseitig gemessen weniger als 5 Sekunden, öffnen sich diese Einträge wieder, mit neuer
  Rückruf-Aktivität und Notiz. Ausnahmen (ab 19.0.9.1.0): Endete das Gespräch mit einer gelungenen Übergabe (blind, mit
  Rückfrage oder bei Annahme), meldet das Softphone das beim Beenden, und nichts öffnet sich wieder; ebenso nicht, wenn
  dieselbe Nummer danach in derselben Firma erneut angenommen wurde (z. B. vom Kollegen, der den Kunden übernommen hat;
  dann entscheidet das Ende dieses Anrufs). Beendet der Aufräumlauf einen verwaisten Anruf (Browser abgestürzt),
  öffnet er nichts wieder, weil das Ende nur aus dem letzten Lebenszeichen geschätzt ist. Wurde die Annahme erst beim
  Beenden gemeldet (Annahmemeldung verloren), schließt der Anruf keine Einträge von Kollegen; sie bleiben offen, der
  Abgleich mit der Anlage kann sie in Rufgruppen später schließen. Ein von Hand gesetztes Ergebnis „erreicht“ ohne ein
  solches Gespräch schließt nur eigene Einträge; wird „erreicht“ später zurückgenommen, öffnen sich die Einträge wieder,
  bei Kollegen mit Notiz.
- Die 5 Sekunden und das Übergabe-Kennzeichen sind Hürden, kein Beweis: Ein Insider kann Meldungen fälschen. Nachvollziehbar bleibt es über
  die Notiz mit seinem Namen; sicher bestätigt nur der Abgleich mit der Anrufliste der Anlage (Adapter mit Anrufliste, z. B. `wb_voip_ansitel`).

**Gesprächsaufnahme mit Transkription (`wb_voip_transkript`, Lizenz `VTRS`)**
- Aufnahme im Softphone nur mit dokumentierter Einwilligung: Ansage (Text oder Audiodatei), Zustimmung oder Ablehnung als
  Einwilligungsnachweis, Widerruf im Gespräch und danach bis zur Übernahme des Ergebnisses löscht die Aufnahme (auch ohne
  gültige Sitzung); Ablehnung fragt nach dem Löschen vorhandener Aufnahmen; Aufnahme erst nach Freigabe des Benutzers durch einen
  Transkript-Manager und mit den Pflichtangaben der Firma (AVV, DSFA, Betriebsrat, Datenschutzhinweise)
- Transkription und Zusammenfassung über einstellbare Anbieter (Mistral Voxtral, eigener Whisper-Server, Sally.io;
  Zusammenfassung mit Claude, standardmäßig über AWS Bedrock Frankfurt, oder Mistral); Ergebnis als Block im
  Anrufprotokoll, Transkript als Anhang, Aufgabenvorschläge, Hinweis bei Teilaufnahmen
- KI-Diktat am Anrufprotokoll (nur die eigene Stimme), Übernahme erst nach Prüfung, „Diktat verwerfen“
- Ton nach dem Ergebnis gelöscht (spätestens nach 1 bis 72 Stunden, Standard 24), Transkripte nach einstellbarer Frist; Auskunft
  (ZIP-Export) und Löschung am Kontakt
- Mit `wb_voip_crm`: Gesprächstranskripte und Aufgaben am Vorgang (`wb_voip_transkript_crm`, installiert sich selbst)
- Einrichtung, Anbieter, Zeitlimits und Grenzen: [Anleitung Gesprächsaufnahme](docs/de/module/wb_voip_transkript/01-overview.md). Kein
  Ersatz für die rechtliche Prüfung durch den Betreiber.

## Voraussetzungen

| | |
|---|---|
| Odoo | 19.0 (Community oder Enterprise ohne das Enterprise-Modul `voip`) |
| Odoo-Module | `mail`, `phone_validation`, `bus`, `web` (Standard) und `wb_license_client` (Lizenz-Client von WISSEN BERATUNG); für die CRM-Anbindung zusätzlich `crm` |
| Python | `cryptography` (im offiziellen Odoo-Image enthalten); `phonenumbers` (Pflicht: Rufnummernprüfung und Gebührensperre, ohne das Paket werden alle Zielnummern abgelehnt) |
| Telefonanlage | SIP über WebSocket mit TLS (`wss://`, RFC 7118), eine Nebenstelle je Benutzer |
| Browser | aktueller Chrome, Edge oder Firefox; Odoo über HTTPS (Headset-Tasten nur Chrome und Edge) |
| Oberfläche | Englisch und Deutsch (Quellsprache Englisch, Deutsch über `i18n/de.po`) |
| Lizenz | gültiger Lizenzschlüssel für den Produktcode `VOIP`; lizenziert werden alle aktiven internen Odoo-Benutzer (ohne Portal-, öffentliche und archivierte Benutzer). Mehr Benutzer als im Paket: WB VoIP gesperrt wie ohne Lizenz. Braucht `wb_license_client` ab 19.0.2.7.0 (`_wb_license_max_users`) |

## Installation

1. `wb_voip` und `wb_license_client` in den Addons-Pfad legen; für die CRM-Anbindung auch `wb_voip_crm`
   (installiert sich selbst, sobald `crm` und `wb_voip` installiert sind).
2. Schlüssel für die Passwort-Verschlüsselung erzeugen und als Umgebungsvariable des Odoo-Prozesses setzen:

   ```bash
   python3 -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"
   # Ergebnis als WB_VOIP_FERNET_KEY setzen, Odoo neu starten
   ```

   Der Schlüssel gehört nie in die Datenbank oder in ein Repository. Geht er verloren, müssen alle SIP-Passwörter
   neu eingegeben werden.
3. Modul „WB VoIP“ installieren und den Lizenzschlüssel unter Einstellungen aktivieren.

## Einrichtung

1. **Telefonanlage** (Einstellungen › Technisch › WB VoIP › Telefonanlagen): WebSocket-URL (`wss://…`), SIP-Domain,
   Land. Modus „test“ simuliert Anrufe ohne Anlage, „prod“ meldet sich an der Anlage an. Optional TURN, Wählformat,
   Verhalten der Anlage und Prüfnummer; danach mit „Anlage prüfen“ testen ([Anlage anlegen](docs/de/module/wb_voip/02-create-pbx.md)).
2. **Nebenstellen** (Benutzerformular, Reiter „Telefonie“): Anlage und SIP-Benutzer je Benutzer; jede Nebenstelle
   gehört genau einem Benutzer. Das SIP-Passwort setzt der Benutzer unter „Meine Präferenzen“ oder der Administrator.
3. **Rechte**: „WB VoIP / Benutzer“ für alle, die telefonieren; „WB VoIP / Administrator“ für die Pflege von Anlagen
   und Nebenstellen. Systemadministratoren (Gruppe „Administration: Einstellungen“) bekommen die VoIP-Gruppen nicht
   automatisch: Für die VoIP-Menüs brauchen auch sie „WB VoIP / Administrator“. Anlagen anlegen, löschen und ihre Verbindungsdaten ändern (WebSocket-URL, SIP-Domain,
   ICE-Server und Land) darf nur die Systemverwaltung: Der Browser meldet sich an der URL an, und das Land der
   Anlage gilt bei der Zielprüfung als Inland. Name, Modus und Heranholen-Präfix pflegt auch der Administrator.
4. **Löschfrist** (Einstellungen › WB VoIP): Monate bis zur Löschung beendeter Anrufe, `0` = nie.
5. **Anruf-Buttons** (Einstellungen › Technisch › WB VoIP › Anruf-Buttons, optional): eigene Schaltflächen für
   Anrufer-Fenster, Protokoll-Popup und Softphone anlegen. Buttons vom Typ „Webadresse“ geben Rufnummer und
   Kontakt-ID an den Betreiber der Adresse weiter: Bei externen Diensten einen Vertrag zur Auftragsverarbeitung
   (Art. 28 DSGVO) schließen und bei Anbietern außerhalb der EU/des EWR die Drittlandübermittlung prüfen.

Das Menü Einstellungen › Technisch erscheint nur im Entwicklermodus (Einstellungen › „Entwicklermodus
aktivieren“).

Details stehen in [`wb_voip/README.rst`](wb_voip/README.rst) und [`wb_voip_crm/README.rst`](wb_voip_crm/README.rst).

## Dokumentation

- [Inhaltsverzeichnis der Anleitungen](docs/README.md) (Deutsch und Englisch), online unter https://docs.wissen-beratung.de/wb-voip/19/
- [Erste Schritte](docs/de/erste-schritte/01-overview.md) (Deutsch): Installation, Lizenz, Server-Schlüssel; je Modul ein
  eigener Abschnitt unter `docs/de/module/` (Anlage, Benutzer, Rechte, Datenschutz, Tastenkürzel, Headset, Anlagen-Anbindung
  mit Kennziffern, Ansitel, Asterisk/FreePBX); Fehlersuche, Kompatibilität und Update-Hinweise unter `docs/de/hilfe/`
- [Getting started](docs/en/erste-schritte/01-overview.md) (English): same content, modules under `docs/en/module/`
- Gesprächsskripte und Einwände (`wb_voip_skript`): [Anleitung](docs/de/module/wb_voip_skript/01-overview.md) (Deutsch), [Script guide](docs/en/module/wb_voip_skript/01-overview.md) (English); der Knopf **?** im Skript-Formular und im Ablauf-Editor öffnet sie online unter https://docs.wissen-beratung.de/wb-voip/19/scripts/ (ab `wb_voip_skript` 19.0.1.2.0)
- Gesprächsaufnahme und Transkription (`wb_voip_transkript`): [Anleitung](docs/de/module/wb_voip_transkript/01-overview.md) (Deutsch), [Guide](docs/en/module/wb_voip_transkript/01-overview.md) (English)
- [Kompatibilität](docs/de/hilfe/02-compatibility.md): geprüfte Telefonanlagen mit Version, Selbsttest, Einstellungen und Hinweisen

## Module

| Modul | Inhalt |
|---|---|
| `wb_voip` | Softphone, Anrufprotokoll, Anrufer-Fenster, Kontaktkarte, Favoriten, Layout-Designer, Anruf-Buttons, Lizenzanbindung |
| `wb_voip_anlagen` | Anlagen-Anbindung ohne festen Anlagentyp: Schnelltasten, Geräte, Abgleich mit der Anrufliste, Adapter-Vertrag, eingebauter Adapter „Kennziffern“ (kostenlos) |
| `wb_voip_ansitel` | Adapter für Ansitel-Anlagen (REST-Schnittstelle), hängt an `wb_voip_anlagen` (kostenlos) |
| `wb_voip_asterisk` | Adapter für Asterisk und FreePBX: Weiterleitung und Nicht stören über AMI (AstDB), Geräte aus den PJSIP-Endpunkten, Abgleich aus der CDR-Datenbank (MySQL/MariaDB oder PostgreSQL); hängt an `wb_voip_anlagen` (kostenlos) |
| `wb_voip_crm` | CRM-Anbindung: Anrufe und Protokolle am Vorgang, Rückruf-Aufgabe, Button „Vorgang anlegen“, Block „Vorgänge“ (Anrufer-Fenster und Kontaktkarte) |
| `wb_voip_hr` | Dynamische Favoriten-Gruppen nach Abteilung (installiert sich mit Mitarbeiter selbst) |
| `wb_voip_project` | Dynamische Favoriten-Gruppen mit den Kunden von Projekten und Aufgaben (installiert sich mit Projekt selbst) |
| `wb_voip_headset` | Headset-Tasten und LEDs über WebHID (Chrome, Edge); kostenlos, hängt nur an `wb_voip`, installiert sich nicht selbst |
| `wb_voip_transkript` | Gesprächsaufnahme mit Einwilligung, Transkription, Zusammenfassung und KI-Diktat am Anrufprotokoll (Lizenz `VTRS`) |
| `wb_voip_transkript_crm` | Gesprächstranskripte und Aufgaben am Vorgang (installiert sich mit `wb_voip_crm` selbst) |

## Geplant

- Handtest der Headset-Tasten mit echten Geräten (bisher nur mit simulierten Geräten getestet)
- Live-Test gegen weitere Telefonanlagen sowie von Heranholen, Konferenz und TURN (Übergeben ist gegen Asterisk 22
  geprüft)
- Live-Test der Ansitel-Anbindung gegen eine echte Anlage (bisher nur mit simulierter Anlage getestet) und der Kennziffern-
  Vorlagen für Auerswald und FRITZ!Box an echten Anlagen; Team-Status von der Anlage; Adapter für weitere Telefonanlagen

## Lizenz

Odoo Proprietary License v1.0 (OPL-1), siehe [LICENSE](LICENSE). Der Quelltext ist zur Einsicht veröffentlicht; die
Nutzung setzt eine Lizenz von WISSEN BERATUNG voraus. Jede Lizenz (`VOIP`, `VSKR`, `VKMP`, `VTRS`) gilt für die ganze Datenbank:
lizenziert werden alle aktiven internen Odoo-Benutzer; bei mehr Benutzern als im Paket ist das jeweilige Modul gesperrt.
Enthalten ist [SIP.js](https://sipjs.com) 0.21.2 unter der
MIT-Lizenz (`wb_voip/static/lib/SIP.js-LICENSE`).

## Kontakt

WISSEN BERATUNG · Inh. Tobias Wissen · Lerchenstr. 16 · 49451 Holdorf
Telefon +49 5494 2419770 · info@wissen-beratung.de · [www.wissen-beratung.de](https://www.wissen-beratung.de)
