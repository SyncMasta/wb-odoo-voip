---
id: "during-call"
slug: "/wb-voip-skript/during-call"
title: "Skript im Gespräch"
sidebar_label: "Skript im Gespräch"
sidebar_position: 6
---

# Skript im Gespräch

## Button einrichten (WB-VoIP-Administrator)

Ein Skript wird über einen Anruf-Button der Art **Gesprächsskript** geöffnet.

1. Öffnen Sie **Einstellungen › Technisch › WB VoIP › Anruf-Buttons**.
2. Das Modul bringt den Button **Skript** mit. Er ist inaktiv. Sie können auch einen eigenen Button der Art
   **Gesprächsskript** anlegen.
3. Wählen Sie im Feld **Gesprächsskript** das Skript.
4. Setzen Sie den Button auf **Aktiv**. Prüfen Sie die Orte **Im Anrufer-Fenster** und **Im Softphone**.

Der Button erscheint nur, wenn die Lizenz `VSKR` gültig ist, der Agent das Skript lesen darf und es eine
veröffentlichte Fassung hat.

## Ablauf aus Sicht des Agenten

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

![Gesprächsskript während eines Anrufs](img/wb_voip_skript-gespraech.png)
