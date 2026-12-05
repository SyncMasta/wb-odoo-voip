# Gesprächsskripte und Einwände bearbeiten

English version: [script-guide.md](script-guide.md)

Diese Anleitung beschreibt, wie Sie im Modul `wb_voip_skript` Gesprächsskripte und Einwände anlegen, bearbeiten,
testen und veröffentlichen. Sie richtet sich an Personen, die Skripte pflegen. Die Bezeichnungen sind die der deutschen
Oberfläche. Einrichtung und Lizenz des Grundmoduls stehen in der [Einrichtungsanleitung](einrichtung.md).

Der Knopf **?** im Skript-Formular und in der Leiste des Ablauf-Editors öffnet diese Anleitung in einem neuen
Browser-Tab. Die Online-Fassung steht unter <https://docs.wissen-beratung.de/wb-voip/19/skripte/>.

## 1. Begriffe

- **Gesprächsskript:** führt Agenten durch ein Gespräch. Der Inhalt liegt in Fassungen.
- **Fassung:** ein Stand des Skripts. Zustand **Entwurf**, **Veröffentlicht** oder **Alt**. Je Skript gibt es höchstens
  einen Entwurf und eine veröffentlichte Fassung.
- **Schritt:** ein Abschnitt des Gesprächs mit vorzulesendem Text, Fragen und Übergängen.
- **Frage:** wird im Schritt gestellt. Die Antwort wird gespeichert und kann in ein Feld der Verkaufschance oder des
  Kontakts geschrieben werden.
- **Übergang:** führt zum nächsten Schritt, als Knopf oder automatisch über eine Bedingung.
- **Einwand:** ein Einwand des Gesprächspartners mit einer vorgeschlagenen Antwort. Einwände stehen in jedem Schritt zur
  Verfügung.

## 2. Voraussetzungen und Rechte

- Das Modul braucht `wb_voip_crm` (CRM-Anbindung).
- Gesprächsskripte haben eine eigene Lizenz: Nötig sind gültige Lizenzen für die Produkte `VOIP` und `VSKR`. Ohne
  gültige Lizenz, oder wenn das Paket weniger Benutzer erlaubt, als die Datenbank aktive interne Benutzer hat, lassen
  sich weder Skripte starten noch der Ablauf-Editor und der Test öffnen. Ein bereits begonnener Lauf lässt sich
  beenden (Weiter, Zurück, Einwände). Die Einwand-Auswertung ist an keine Lizenz gebunden.

| Aufgabe | WB VoIP: Benutzer | WB VoIP Skripte: Bearbeiter | WB VoIP: Administrator |
|---|---|---|---|
| Veröffentlichte Skripte im Gespräch ausführen | ja | ja | nur mit Gruppe „WB VoIP: Benutzer“ |
| Entwürfe sehen | nein | ja | nur als Bearbeiter |
| Skripte anlegen, bearbeiten, veröffentlichen | nein | ja | nur als Bearbeiter |
| Einwand-Auswertung lesen | nein | ja | ja |
| Anruf-Button „Gesprächsskript“ einrichten | nein | nein | ja |
| Eigene Skriptläufe sehen | ja | ja | ja |
| Skriptläufe anderer Agenten sehen | nein | nein | nein |

- Die Gruppe **WB VoIP Skripte: Bearbeiter** schließt „WB VoIP: Benutzer“ ein.
- Bei mehreren Unternehmen sieht jeder nur Skripte der Unternehmen, für die er freigeschaltet ist.
- Antworten tragen Agent und Datum. Eine Auswertung je Agent wäre damit möglich. In Deutschland ist das eine technische
  Leistungskontrolle und braucht die Zustimmung des Betriebsrats (§ 87 Abs. 1 Nr. 6 BetrVG). Klären Sie das vor dem
  Einsatz.

## 3. Wo Sie Skripte und Einwände finden

- **Gesprächsskripte › Gesprächsskripte:** Liste aller Skripte (nur Bearbeiter).
- **Einstellungen › Technisch › WB VoIP › Gesprächsskripte:** dieselbe Liste für Bearbeiter, die Zugang zu den
  Einstellungen haben.
- **Gesprächsskripte › Auswertung › Einwände:** Einwand-Auswertung (Bearbeiter und WB-VoIP-Administratoren).
- Einwände haben kein eigenes Menü. Sie gehören zu einer Fassung und werden im Ablauf-Editor gepflegt (Abschnitt 6).

## 4. Skript anlegen

1. Öffnen Sie **Gesprächsskripte › Gesprächsskripte**.
2. Klicken Sie auf **Neu**.
3. Geben Sie einen **Namen** ein, zum Beispiel „Terminvereinbarung“.
4. Wählen Sie bei mehreren Unternehmen das **Unternehmen**.
5. Speichern Sie. Das Skript erhält einen leeren Entwurf (Fassung 1).
6. Klicken Sie auf **Ablauf bearbeiten**. Der Ablauf-Editor öffnet sich.

Das Formular zeigt **Veröffentlichte Fassung**, **Entwurf** und im Reiter **Fassungen** alle Fassungen mit Nummer,
Zustand, **Veröffentlicht am** und **Veröffentlicht von**.

## 5. Der Ablauf-Editor

Der Editor hat vier Bereiche:

- **Leiste oben:** Name der Fassung, Knöpfe **Neuer Schritt**, **Speichern**, **Einwände**, **Testen** und
  **Veröffentlichen**. Daneben erscheinen „Ungespeicherte Änderungen“, „Gespeichert.“ oder „Nur lesen“. Ganz rechts
  öffnet **?** (Hilfe) diese Anleitung.
- **Fläche:** jeder Schritt ist ein Kasten. Darin stehen der Name und Hinweise wie „Start“, „2 Frage(n)“ oder „Ende“.
  Gestrichelte Pfeile zeigen den Standard-Nachfolger, durchgezogene Pfeile die Übergänge mit Knopftext und Bedingung.
- **Prüfung vor dem Veröffentlichen** unter der Fläche: listet alles, was das Veröffentlichen verhindert. Ein Klick auf
  einen Eintrag wählt den betroffenen Schritt. Ohne Befund steht dort „Keine Probleme gefunden.“ Die Liste wird beim
  Speichern aktualisiert.
- **Seitenfeld rechts:** bearbeitet den gewählten Schritt. Ohne gewählten Schritt zeigt es die Einwände.

Nur Entwürfe lassen sich bearbeiten. Eine veröffentlichte oder alte Fassung zeigt der Editor mit „Nur lesen“.

### 5.1 Schritte anlegen und bearbeiten

1. Klicken Sie auf **Neuer Schritt**. Der erste Schritt einer Fassung wird automatisch Startschritt.
2. Ziehen Sie den Kasten mit der Maus an eine passende Stelle. Die Lage hat für den Ablauf keine Bedeutung.
3. Füllen Sie im Seitenfeld aus:
   - **Name des Schritts** (Pflicht, höchstens 200 Zeichen).
   - **Vorzulesender Text.** HTML ist erlaubt. Platzhalter: `{name}`, `{vorname}`, `{nachname}`, `{firma}`, `{vorgang}`,
     `{agent}`. Name, Vor- und Nachname kommen vom Kontakt, Firma und Vorgang von der Verkaufschance, `{agent}` ist der
     Name des Agenten. Unbekannte Platzhalter und Werte, die der Agent nicht lesen darf, bleiben leer. Platzhalter
     wirken nur im Text, nicht in HTML-Attributen wie einem Linkziel.
   - **Text zeigen, wenn:** optional eine Bedingung (Abschnitt 5.4). Ohne Bedingung steht dort „immer“.
4. Wählen Sie den **Standard-Nachfolger**, wenn der Schritt ohne besondere Bedingung weitergehen soll.
5. Für den letzten Schritt eines Gesprächswegs setzen Sie den Haken **Endschritt**. Optional tragen Sie einen
   **Vorgeschlagenen Abschluss** ein (Abschlusscode, der vorgeschlagen wird, wenn das Gespräch hier endet).
6. Mit **Zum Startschritt machen** legen Sie fest, wo das Skript beginnt.
7. Mit **Schritt löschen** entfernen Sie den Schritt. Übergänge, Standard-Nachfolger und Einwand-Sprünge auf diesen
   Schritt werden dabei mit entfernt.
8. Klicken Sie auf **Speichern**.

### 5.2 Fragen und Antwortmöglichkeiten

1. Wählen Sie den Schritt und klicken Sie auf **Frage hinzufügen**.
2. Geben Sie den Fragetext ein (Feld „Frage“, höchstens 500 Zeichen).
3. Prüfen Sie den Schlüssel im Feld daneben (Tooltip „Schlüssel (a-z, 0-9, _)“). Der Editor schlägt `frage_1`,
   `frage_2` usw. vor. Erlaubt sind 1 bis 40 Zeichen aus a-z, 0-9 und _, beginnend mit einem Buchstaben. Jeder
   Schlüssel darf je Fassung nur einmal vorkommen. Bedingungen verweisen auf diesen Schlüssel.
4. Wählen Sie den Typ: **Text**, **Zahl**, **Datum**, **Ja/Nein**, **Auswahl** oder **Mehrfachauswahl**.
5. Bei **Auswahl** und **Mehrfachauswahl** tragen Sie die Antwortmöglichkeiten ein, **eine Option je Zeile**: 1 bis 50
   verschiedene Optionen mit je höchstens 200 Zeichen.
6. Setzen Sie **Pflicht**, wenn der Agent die Frage beantworten muss, bevor es weitergeht.
7. Setzen Sie **Besondere Kategorie (Art. 9 DSGVO)** bei Gesundheit, Religion, politischer Meinung und anderen
   besonderen Kategorien personenbezogener Daten. Solche Antworten werden nie in Felder, Chatter oder die Auswertung
   geschrieben. Der Haken entfernt eine gewählte Feldzuordnung.
8. Unter **Fragen, wenn** legen Sie optional fest, wann die Frage erscheint (Abschnitt 5.4).
9. Mit dem Papierkorb-Symbol (**Frage entfernen**) löschen Sie eine Frage.

### 5.3 Wohin die Antworten geschrieben werden

Jede Antwort wird gespeichert und erscheint im Reiter **Gesprächsdaten** der Verkaufschance und des Kontakts
(Abschnitt 10). Zusätzlich kann eine Frage ihre Antwort in ein Feld schreiben:

1. Wählen Sie in der Frage statt **In kein Feld schreiben** das Ziel **Verkaufschance** oder **Kontakt**.
2. Wählen Sie unter **Feld wählen** das Feld. Angeboten werden nur Felder, die zum Fragetyp passen:

| Fragetyp | Passende Feldarten |
|---|---|
| Text | Text (einzeilig und mehrzeilig) |
| Nummer | ganze Zahl, Dezimalzahl, Betrag |
| Datum | Datum |
| Ja/Nein | Ja/Nein-Feld |
| Auswahl | Text, Auswahlfeld, Verknüpfung zu Land oder Bundesland |
| Mehrfachauswahl | Text (die Auswahl wird als Text geschrieben) |

- Nicht angeboten werden technische und strukturelle Felder, etwa Unternehmen, Verkäufer, Stufe, Team,
  Wahrscheinlichkeit, Firma/Person und übergeordneter Kontakt, sowie Felder, die nur bestimmten Gruppen zugänglich sind.
- Das Feld wird mit den Rechten des Agenten geschrieben. Klappt das nicht, bleibt die Antwort gespeichert und der Grund
  steht in der Spalte **Hinweis zum Feld** (Abschnitt 10).
- Bei einem Auswahlfeld muss die Option genau einem Wert des Felds entsprechen (technischer Wert oder angezeigter
  Text). Bei Land und Bundesland muss die Option genau einen Eintrag über Code oder Namen treffen.
- Wechseln Sie den Fragetyp, wird ein nicht mehr passendes Feld entfernt.

### 5.4 Übergänge und Verzweigungen

Ein Schritt geht so weiter:

- **Knopf:** Ein Übergang mit Knopftext erscheint im Gespräch als Knopf. Der Agent wählt ihn selbst.
- **Automatisch:** Übergänge ohne Knopftext gelten automatisch, wenn ihre Bedingung erfüllt ist, und zwar in der
  angezeigten Reihenfolge. Der erste passende gewinnt.
- **Standard-Nachfolger:** gilt, wenn kein automatischer Übergang passt.

So legen Sie einen Übergang an:

1. Wählen Sie den Schritt und klicken Sie auf **Übergang hinzufügen**.
2. Wählen Sie unter **Nächsten Schritt wählen** das Ziel.
3. Optional: Tragen Sie einen **Knopftext (optional)** ein, zum Beispiel „Kein Interesse“ (höchstens 100 Zeichen).
4. Optional bei Knöpfen: Setzen Sie **Auch ohne Antwort auf Pflichtfragen nutzbar**. Der Knopf funktioniert dann, auch
   wenn Pflichtfragen offen sind.
5. Optional: Legen Sie unter **Bedingung** fest, wann der Übergang gilt. Ein Knopf mit nicht erfüllter Bedingung ist im
   Gespräch ausgegraut.
6. Mit **Übergang entfernen** (Papierkorb) löschen Sie ihn.

**Bedingungen** gibt es an Schritttexten, Fragen und Übergängen.

- **Einfach:** Wählen Sie eine Frage (Schlüssel), einen Vergleich und einen Wert. Vergleiche: `=`, `≠`, `>`, `<`,
  **enthält**, **ist leer**, **ist nicht leer**. Bei Ja/Nein-Fragen wählen Sie **ja** oder **nein**, bei
  Auswahlfragen eine Option. Die Auswahl **immer** entfernt die Bedingung.
- **Erweitert (JSON):** für Verknüpfungen mit „und“ oder „oder“. Beispiel:
  `{"oder": [{"frage": "interesse", "op": "gleich", "wert": "ja"}, {"frage": "rueckruf", "op": "nicht_leer"}]}`.
  Vergleiche im JSON: `gleich`, `ungleich`, `groesser`, `kleiner`, `enthaelt`, `leer`, `nicht_leer`. Höchstens 5 Ebenen
  und 50 Teile. Mit **Einfach** wechseln Sie zurück, wenn die Bedingung nur aus einem Vergleich besteht.
- Eine Bedingung darf nur Fragen nutzen, die vorher gestellt werden: in einem früheren Schritt oder im selben Schritt
  weiter oben. Übergänge dürfen alle Fragen ihres eigenen Schritts nutzen.

### 5.5 Speichern

1. Klicken Sie auf **Speichern**. Der Editor schickt den ganzen Entwurf. Der Server prüft alle Werte und speichert alles
   oder nichts.
2. Hat jemand den Entwurf inzwischen in einem anderen Fenster geändert, erscheint „Der Entwurf wurde inzwischen
   geändert, bitte neu laden.“ Klicken Sie auf **Neu laden (verwirft ungespeicherte Änderungen)** und übernehmen Sie Ihre
   Änderungen danach erneut.

Wichtig: Der Editor warnt nicht, wenn Sie die Seite mit ungespeicherten Änderungen verlassen. Speichern Sie
regelmäßig.

## 6. Einwände

Einwände gehören zu einer Fassung und stehen im Gespräch in jedem Schritt zur Verfügung.

### Einwand anlegen oder bearbeiten

1. Öffnen Sie das Skript und klicken Sie auf **Ablauf bearbeiten**.
2. Klicken Sie in der Leiste auf **Einwände**. Das Seitenfeld zeigt die Liste der Einwände.
3. Klicken Sie auf **Einwand hinzufügen**. Es entsteht „Neuer Einwand“.
4. Geben Sie im Feld **Einwand** einen kurzen Namen ein, zum Beispiel „Keine Zeit“ (höchstens 200 Zeichen). Dieser
   Name erscheint im Gespräch als Knopf.
5. Tragen Sie unter **Antwort (HTML erlaubt)** die vorgeschlagene Antwort ein.
6. Wählen Sie, was nach dem Einwand passiert:
   - **Im Schritt bleiben:** Der Agent bleibt im aktuellen Schritt.
   - ein Schritt: Das Skript springt zu diesem Schritt. Ein Sprungziel gilt als erreichbar, auch wenn kein Übergang
     dorthin führt.
7. Mit **Einwand entfernen** (Papierkorb) löschen Sie einen Einwand.
8. Klicken Sie auf **Speichern**.

Die Reihenfolge der Einwände im Editor ist auch die Reihenfolge der Knöpfe im Gespräch. Einwände lassen sich nicht
einzelnen Schritten zuordnen.

### Was der Agent sieht

- Die Einwände stehen als Knöpfe über den Fragen des Schritts.
- Ein Klick zeigt die Antwort darunter an und zählt den Einwand für die Auswertung.
- Hat der Einwand ein Sprungziel, wechselt das Skript dorthin. Mit **Zurück** kommt der Agent wieder zum vorherigen
  Schritt.
- Nach dem Ende des Skripts werden keine Einwände mehr angezeigt.

## 7. Testen

1. Klicken Sie im Editor auf **Testen**.
2. Gibt es ungespeicherte Änderungen, fragt der Editor „Speichern und testen?“. Der Test nutzt immer den gespeicherten
   Entwurf. Bestätigen Sie mit **Speichern und testen**.
3. Im Seitenfeld läuft der **Testlauf (nichts wird gespeichert)**. Er verhält sich wie ein echter Lauf: Fragen werden
   ein- und ausgeblendet, Pflichtfragen geprüft, Knöpfe, Zurück und Einwände funktionieren.
4. Es entstehen kein Lauf, keine Antworten und keine Feldänderungen. Platzhalter bleiben leer, außer `{agent}`, weil
   kein Vorgang und kein Kontakt dazugehören.
5. Beenden Sie den Test mit **Schließen**.

Ein erneuter Klick auf **Testen** beginnt den Test von vorn.

## 8. Veröffentlichen und Fassungen

### Veröffentlichen

1. Prüfen Sie die Liste **Prüfung vor dem Veröffentlichen**. Sie muss „Keine Probleme gefunden.“ zeigen.
2. Klicken Sie auf **Veröffentlichen**. Ungespeicherte Änderungen werden vorher gespeichert.
3. Gibt es Probleme, erscheint „Die Fassung kann nicht veröffentlicht werden:“ mit einer Liste. Beheben Sie die Punkte
   und veröffentlichen Sie erneut.
4. Nach Erfolg erscheint „Die Fassung wurde veröffentlicht.“ Die Fassung ist jetzt **Veröffentlicht** und lässt sich
   nicht mehr ändern. Die bisher veröffentlichte Fassung wird **Alt**.

### Ein veröffentlichtes Skript ändern

1. Öffnen Sie das Skript.
2. Klicken Sie auf **Ablauf bearbeiten**. Gibt es noch keinen Entwurf, legt Odoo einen neuen an, als Kopie der
   veröffentlichten Fassung mit der nächsten Nummer. Gibt es schon einen Entwurf, öffnet sich dieser.
3. Ändern, testen und veröffentlichen Sie den Entwurf wie oben.

### Was mit laufenden Gesprächen und dem Verlauf passiert

- Neue Läufe starten immer mit der aktuell veröffentlichten Fassung.
- Ein Lauf bleibt bei der Fassung, mit der er begonnen hat. Ein laufendes Gespräch ist vom Veröffentlichen also nicht
  betroffen.
- Gespeicherte Antworten behalten Schlüssel und Fragetext der Fassung, in der sie gegeben wurden.
- Alte Fassungen bleiben erhalten. Die Einwand-Auswertung zeigt Einwände mit ihrer Fassungsnummer.

### Archivieren und Löschen

- Ein Skript, das schon einmal veröffentlicht war, lässt sich nicht löschen. Archivieren Sie es stattdessen.
- Das Unternehmen eines solchen Skripts lässt sich nicht mehr ändern.
- Ein archiviertes Skript lässt sich im Gespräch nicht mehr starten.

## 9. Skript im Gespräch

### Button einrichten (WB-VoIP-Administrator)

Ein Skript wird über einen Anruf-Button der Art **Gesprächsskript** geöffnet.

1. Öffnen Sie **Einstellungen › Technisch › WB VoIP › Anruf-Buttons**.
2. Das Modul bringt den Button **Skript** mit. Er ist inaktiv. Sie können auch einen eigenen Button der Art
   **Gesprächsskript** anlegen.
3. Wählen Sie im Feld **Gesprächsskript** das Skript.
4. Setzen Sie den Button auf **Aktiv**. Prüfen Sie die Orte **Im Anrufer-Fenster** und **Im Softphone**.

Der Button erscheint nur, wenn die Lizenz `VSKR` gültig ist, der Agent das Skript lesen darf und es eine
veröffentlichte Fassung hat.

### Ablauf aus Sicht des Agenten

1. Der Agent klickt während des Anrufs auf den Button. Das Skript öffnet sich in einem Fenster.
2. Er liest den Text vor und beantwortet die Fragen. Pflichtfragen sind mit `*` markiert. Fragen erscheinen und
   verschwinden je nach den Antworten.
3. Er klickt auf **Weiter** oder auf einen Knopf. Gesendet werden nur die Antworten auf sichtbare Fragen.
4. Mit **Zurück** geht er einen Schritt zurück. Antworten des verlassenen Schritts werden nach Rückfrage („Zurückgehen?“)
   verworfen.
5. Im Endschritt heißt der Knopf **Abschließen**. Danach steht dort „Das Skript ist beendet.“
6. Öffnet er den Button im selben Anruf erneut, setzt das Skript den Lauf fort. Je Anruf und Fassung gibt es einen Lauf.

Im Softphone kann das Skript eingeklappt erscheinen. Mit **Text und Einwände anzeigen** klappt der Agent Text und
Einwände auf.

Der Lauf wird mit der Verkaufschance verknüpft, wenn der Agent sie ändern darf, und mit dem Kontakt, wenn dieser zur
Verkaufschance gehört (direkt oder über dasselbe Unternehmen). Ohne Verkaufschance wird der Kontakt verknüpft, wenn der
Agent ihn ändern darf. Sonst startet der Lauf ohne diese Verknüpfung.

Ein Lauf endet mit dem Anruf, im Endschritt oder spätestens vier Stunden nach dem Start.

## 10. Gesprächsdaten an Verkaufschance und Kontakt

Jede Antwort erscheint im Reiter **Gesprächsdaten** der Verkaufschance und des Kontakts mit den Spalten **Erfasst am**,
**Fragetext**, **Antwort**, **Besondere Kategorie** und **Agent**, optional **In Feld geschrieben** und **Hinweis zum
Feld**. Antworten lassen sich dort nicht ändern oder löschen.

- Normale Antworten liest jeder, der die Verkaufschance lesen darf (ohne Verkaufschance: den Kontakt).
- Antworten besonderer Kategorien lesen nur der Verkäufer der Verkaufschance, Skript-Bearbeiter und der erfassende
  Agent, solange der Lauf offen ist.

Mögliche Einträge in **Hinweis zum Feld**:

| Hinweis | Bedeutung |
|---|---|
| Keine Verkaufschance, in die das Feld geschrieben werden kann. | Der Lauf hat keine Verkaufschance. |
| Kein Kontakt, in den das Feld geschrieben werden kann. | Der Lauf hat keinen Kontakt. |
| Das Feld kann nicht verwendet werden. | Das Feld ist nicht (mehr) zulässig. |
| Sie dürfen diesen Datensatz nicht ändern. | Dem Agenten fehlt das Schreibrecht. |
| Der Wert passt nicht in das Feld. | Das Feld hat den Wert abgelehnt. |
| In dieses Feld passen nur ganze Zahlen. | Dezimalzahl für ein Ganzzahlfeld. |
| Der Text ist für dieses Feld zu lang. | Text länger als das Feld erlaubt. |
| Der Wert ist keine Auswahl dieses Felds. | Option passt zu keinem Wert des Auswahlfelds. |
| Der Wert passt nicht zu genau einem Eintrag. | Land oder Bundesland nicht eindeutig gefunden. |

## 11. Einwand-Auswertung

1. Öffnen Sie **Gesprächsskripte › Auswertung › Einwände**.
2. Die Pivot-Tabelle zeigt je Einwand und Monat die **Anzahl**. Zur Grafik wechseln Sie über die Ansichtsauswahl.
3. Gruppieren Sie nach **Skript**, **Fassung**, **Einwand** oder **Tag**. Filtern Sie nach **Datum**.

Hinweise:

- Gezählt wird jeder Einwand, den ein Agent während eines Skriptlaufs öffnet. Testläufe zählen nicht.
- Die Auswertung enthält weder Antworten noch Agenten.
- Der Tag ist der Kalendertag in UTC. Ein Einwand kurz nach Mitternacht Ortszeit kann zum Vortag zählen.
- Beendete Läufe werden nach der Aufbewahrungsfrist gelöscht (Systemparameter `wb_voip_skript.aufbewahrung_tage`,
  Standard 90 Tage). Ihre Einwände fehlen danach in der Auswertung.

## 12. Tipps

- Schreiben Sie kurze Schritte: ein Gedanke, wenige Fragen. Lange Texte liest im Gespräch niemand vollständig.
- Formulieren Sie den Text so, wie der Agent ihn sprechen soll. Nutzen Sie Platzhalter für Namen.
- Vergeben Sie sprechende Schlüssel (zum Beispiel `interesse`, `termin_datum`) statt `frage_1`. Ändern Sie Schlüssel
  später nicht mehr: Bedingungen werden nicht mitgeändert (siehe Abschnitt 13).
- Geben Sie Knöpfen wie „Kein Interesse“ den Haken **Auch ohne Antwort auf Pflichtfragen nutzbar**.
- Testen Sie jeden Weg durch das Skript, bevor Sie veröffentlichen.
- Prüfen Sie Feldzuordnungen mit einem Testkontakt, denn der Test schreibt keine Felder.

## 13. Meldungen beim Speichern und Veröffentlichen

| Meldung | Ursache und Abhilfe |
|---|---|
| Bitte füllen Sie alle Namen und Texte aus. | Ein Schritt, eine Frage oder ein Einwand hat keinen Namen bzw. Text. |
| Jeder Fragenschlüssel darf je Fassung nur einmal vorkommen. | Zwei Fragen haben denselben Schlüssel. |
| Ungültiger Frage-Key „…“: 1 bis 40 Zeichen a-z, 0-9 und _, beginnend mit einem Buchstaben. | Schlüssel enthält Großbuchstaben, Umlaute, Leerzeichen oder beginnt mit einer Ziffer. |
| Eine Auswahlfrage braucht 1 bis 50 verschiedene Optionen, jede ein Text mit höchstens 200 Zeichen. | Optionen fehlen, sind doppelt oder zu lang. |
| Ein Schritt kann nicht sein eigener Standard-Nachfolger sein. | Standard-Nachfolger auf einen anderen Schritt setzen. |
| Antworten besonderer Kategorien (Art. 9 DSGVO) dürfen nicht in ein Feld geschrieben werden. | Feldzuordnung entfernen oder Haken „Besondere Kategorie“ entfernen. |
| Das Feld „…“ ist für diese Frage nicht verwendbar. | Feld passt nicht zum Fragetyp oder ist gesperrt. |
| Texte dürfen keine Steuerzeichen enthalten. | Unsichtbare Steuerzeichen, oft aus kopiertem Text. Text neu eintippen. |
| Die Bedingung verweist auf eine unbekannte Frage: … | Der Schlüssel existiert nicht, oft nach dem Umbenennen eines Schlüssels. Bedingung anpassen. |
| Das ist kein gültiges JSON. | Schreibfehler in der erweiterten Bedingung. |
| Der Entwurf wurde inzwischen geändert, bitte neu laden. | Siehe Abschnitt 5.5. |
| Eine veröffentlichte Fassung eines Gesprächsskripts lässt sich nicht ändern. Legen Sie stattdessen einen neuen Entwurf an. | Am Skript **Ablauf bearbeiten** klicken. |

Befunde in der Liste **Prüfung vor dem Veröffentlichen**:

| Befund | Abhilfe |
|---|---|
| Die Fassung hat keine Schritte. | Schritte anlegen. |
| Es ist kein Startschritt gesetzt. | **Zum Startschritt machen** am ersten Schritt. |
| Schritt „…“ hat keinen Nachfolger und ist kein Endschritt. | Standard-Nachfolger oder Übergang setzen, oder **Endschritt** anhaken. |
| Schritt „…“ ist vom Startschritt aus nicht erreichbar. | Übergang oder Einwand-Sprung dorthin anlegen, oder Schritt löschen. |
| Schleife ohne Weg zu einem Endschritt: … | Aus der Schleife einen Weg zu einem Endschritt schaffen. |
| Schritt „…“: Die Bedingung nutzt die Frage „…“, die vorher nicht gestellt wird. | Frage früher stellen oder Bedingung ändern. |
| Frage „…“: Das Feld „…“ ist nicht verwendbar. | Andere Feldzuordnung wählen. |

## 14. Grenzen

- Je Fassung höchstens 200 Schritte und 100 Einwände, je Schritt höchstens 50 Fragen und 30 Übergänge.
- Textlängen: Namen 200 Zeichen, Fragetext 500, Knopftext und vorgeschlagener Abschluss 100, Schritttext und
  Einwand-Antwort 50 000.
- Das Umbenennen eines Schlüssels ändert die Bedingungen nicht mit.
- Der Editor warnt nicht vor dem Verlassen der Seite mit ungespeicherten Änderungen.
