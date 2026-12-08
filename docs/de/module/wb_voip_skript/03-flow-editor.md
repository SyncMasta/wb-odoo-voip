---
id: "flow-editor"
slug: "/wb-voip-skript/flow-editor"
title: "Der Ablauf-Editor"
sidebar_label: "Ablauf-Editor"
sidebar_position: 3
---

# Der Ablauf-Editor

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

![Ablauf-Editor für Gesprächsskripte](img/wb_voip_skript-editor.png)

## Schritte anlegen und bearbeiten

1. Klicken Sie auf **Neuer Schritt**. Der erste Schritt einer Fassung wird automatisch Startschritt.
2. Ziehen Sie den Kasten mit der Maus an eine passende Stelle. Die Lage hat für den Ablauf keine Bedeutung.
3. Füllen Sie im Seitenfeld aus:
   - **Name des Schritts** (Pflicht, höchstens 200 Zeichen).
   - **Vorzulesender Text.** HTML ist erlaubt. Platzhalter: `{name}`, `{vorname}`, `{nachname}`, `{firma}`, `{vorgang}`,
     `{agent}`. Name, Vor- und Nachname kommen vom Kontakt, Firma und Vorgang von der Verkaufschance, `{agent}` ist der
     Name des Agenten. Unbekannte Platzhalter und Werte, die der Agent nicht lesen darf, bleiben leer. Platzhalter
     wirken nur im Text, nicht in HTML-Attributen wie einem Linkziel.
   - **Text zeigen, wenn:** optional eine Bedingung ([Übergänge und Verzweigungen](#übergänge-und-verzweigungen)). Ohne Bedingung steht dort „immer“.
4. Wählen Sie den **Standard-Nachfolger**, wenn der Schritt ohne besondere Bedingung weitergehen soll.
5. Für den letzten Schritt eines Gesprächswegs setzen Sie den Haken **Endschritt**. Optional tragen Sie einen
   **Vorgeschlagenen Abschluss** ein (Abschlusscode, der vorgeschlagen wird, wenn das Gespräch hier endet).
6. Mit **Zum Startschritt machen** legen Sie fest, wo das Skript beginnt.
7. Mit **Schritt löschen** entfernen Sie den Schritt. Übergänge, Standard-Nachfolger und Einwand-Sprünge auf diesen
   Schritt werden dabei mit entfernt.
8. Klicken Sie auf **Speichern**.

## Fragen und Antwortmöglichkeiten

1. Wählen Sie den Schritt und klicken Sie auf **Frage hinzufügen**.
2. Geben Sie den Fragetext ein (Feld „Frage“, höchstens 500 Zeichen).
3. Prüfen Sie den Schlüssel im Feld daneben (Tooltip „Schlüssel (a-z, 0-9, _)“). Der Editor schlägt `frage_1`,
   `frage_2` usw. vor. Erlaubt sind 1 bis 40 Zeichen aus a-z, 0-9 und _, beginnend mit einem Buchstaben. Jeder
   Schlüssel darf je Fassung nur einmal vorkommen. Bedingungen verweisen auf diesen Schlüssel. Ändern Sie ihn, ändert der
   Editor die Bedingungen dieser Fassung mit.
4. Wählen Sie den Typ: **Text**, **Zahl**, **Datum**, **Ja/Nein**, **Auswahl** oder **Mehrfachauswahl**.
5. Bei **Auswahl** und **Mehrfachauswahl** tragen Sie die Antwortmöglichkeiten ein, **eine Option je Zeile**: 1 bis 50
   verschiedene Optionen mit je höchstens 200 Zeichen.
6. Setzen Sie **Pflicht**, wenn der Agent die Frage beantworten muss, bevor es weitergeht.
7. Setzen Sie **Besondere Kategorie (Art. 9 DSGVO)** bei Gesundheit, Religion, politischer Meinung und anderen
   besonderen Kategorien personenbezogener Daten. Solche Antworten werden nie in Felder, Chatter oder die Auswertung
   geschrieben. Der Haken entfernt eine gewählte Feldzuordnung.
8. Unter **Fragen, wenn** legen Sie optional fest, wann die Frage erscheint ([Übergänge und Verzweigungen](#übergänge-und-verzweigungen)).
9. Mit dem Papierkorb-Symbol (**Frage entfernen**) löschen Sie eine Frage.

## Wohin die Antworten geschrieben werden

Jede Antwort wird gespeichert und erscheint im Reiter **Gesprächsdaten** der Verkaufschance und des Kontakts
([Gesprächsdaten](07-call-data.md)). Zusätzlich kann eine Frage ihre Antwort in ein Feld schreiben:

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
  steht in der Spalte **Hinweis zum Feld** ([Gesprächsdaten](07-call-data.md)).
- Bei einem Auswahlfeld muss die Option genau einem Wert des Felds entsprechen (technischer Wert oder angezeigter
  Text). Bei Land und Bundesland muss die Option genau einen Eintrag über Code oder Namen treffen.
- Wechseln Sie den Fragetyp, wird ein nicht mehr passendes Feld entfernt.

## Übergänge und Verzweigungen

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

## Speichern

1. Klicken Sie auf **Speichern**. Der Editor schickt den ganzen Entwurf. Der Server prüft alle Werte und speichert alles
   oder nichts.
2. Hat jemand den Entwurf inzwischen in einem anderen Fenster geändert, erscheint „Der Entwurf wurde inzwischen
   geändert, bitte neu laden.“ Klicken Sie auf **Neu laden (verwirft ungespeicherte Änderungen)** und übernehmen Sie Ihre
   Änderungen danach erneut.

Verlassen Sie den Editor mit ungespeicherten Änderungen, fragt er „Ungespeicherte Änderungen“. **Verwerfen** verlässt
den Editor, **Abbrechen** bleibt. Beim Schließen oder Neuladen des Browser-Tabs warnt der Browser.
