---
id: "tips-messages"
slug: "/wb-voip-skript/tips-messages"
title: "Tipps, Meldungen und Grenzen"
sidebar_label: "Tipps, Meldungen, Grenzen"
sidebar_position: 9
---

# Tipps, Meldungen und Grenzen

## Tipps

- Schreiben Sie kurze Schritte: ein Gedanke, wenige Fragen. Lange Texte liest im Gespräch niemand vollständig.
- Formulieren Sie den Text so, wie der Agent ihn sprechen soll. Nutzen Sie Platzhalter für Namen.
- Vergeben Sie sprechende Schlüssel (zum Beispiel `interesse`, `termin_datum`) statt `frage_1`. Ändern Sie Schlüssel
  später nicht mehr: Bedingungen werden nicht mitgeändert (siehe [Meldungen beim Speichern und Veröffentlichen](#meldungen-beim-speichern-und-veröffentlichen)).
- Geben Sie Knöpfen wie „Kein Interesse“ den Haken **Auch ohne Antwort auf Pflichtfragen nutzbar**.
- Testen Sie jeden Weg durch das Skript, bevor Sie veröffentlichen.
- Prüfen Sie Feldzuordnungen mit einem Testkontakt, denn der Test schreibt keine Felder.

## Meldungen beim Speichern und Veröffentlichen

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
| Der Entwurf wurde inzwischen geändert, bitte neu laden. | Siehe [Speichern](03-flow-editor.md#speichern). |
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

## Grenzen

- Je Fassung höchstens 200 Schritte und 100 Einwände, je Schritt höchstens 50 Fragen und 30 Übergänge.
- Textlängen: Namen 200 Zeichen, Fragetext 500, Knopftext und vorgeschlagener Abschluss 100, Schritttext und
  Einwand-Antwort 50 000.
- Das Umbenennen eines Schlüssels ändert die Bedingungen nicht mit.
- Der Editor warnt nicht vor dem Verlassen der Seite mit ungespeicherten Änderungen.
