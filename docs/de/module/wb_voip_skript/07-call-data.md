---
id: "call-data"
slug: "/wb-voip-skript/call-data"
title: "Gesprächsdaten an Verkaufschance und Kontakt"
sidebar_label: "Gesprächsdaten"
sidebar_position: 7
---

# Gesprächsdaten an Verkaufschance und Kontakt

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
