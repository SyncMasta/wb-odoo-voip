---
id: "team-privacy"
slug: "/wb-voip/team-privacy"
title: "Team-Übersicht, Datenschutz und Betriebsrat"
sidebar_label: "Team, Datenschutz, Betriebsrat"
sidebar_position: 9
---

# Team-Übersicht, Datenschutz und Betriebsrat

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
  der Anrufliste der Anlage ([Abgleich mit der Anrufliste](../wb_voip_anlagen/04-call-list-sync.md)).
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

## Datenschutz am Benutzer (ab 19.0.9.0.0)

Nebenstelle und Telefonanlage am Benutzer sehen nur VoIP-Benutzer und Systemadministratoren; wer nur das Recht
„Zugriffsrechte“ hat, bekommt beim Lesen oder Schreiben per RPC einen Zugriffsfehler. Persönliche Einstellungen (Fenster,
Favoriten, Tastenkürzel, Wartezeit) liest und ändert der Benutzer selbst; daneben nur Systemadministratoren (Gruppe
„Administration: Einstellungen“), und zwar bei allen Benutzern. Setzen können Nebenstelle und Anlage weiter nur
VoIP-Administratoren.

## Grenzen bei gemeldeten Anrufen (ab 19.0.9.0.0)

Anrufe, die der Browser meldet, kann der Server nicht gegen die Anlage prüfen (ohne Abgleich mit der Anrufliste der Anlage, [Abgleich mit der Anrufliste](../wb_voip_anlagen/04-call-list-sync.md)). Deshalb gilt:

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
- 5 Sekunden und das Übergabe-Kennzeichen sind Hürden, kein Beweis. Sicher bestätigt nur der Abgleich mit der Anrufliste ([Abgleich mit der Anrufliste](../wb_voip_anlagen/04-call-list-sync.md)).
