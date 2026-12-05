---
id: "test-publish"
slug: "/wb-voip-skript/test-publish"
title: "Testen und veröffentlichen"
sidebar_label: "Testen und veröffentlichen"
sidebar_position: 5
---

# Testen und veröffentlichen

## Testen

1. Klicken Sie im Editor auf **Testen**.
2. Gibt es ungespeicherte Änderungen, fragt der Editor „Speichern und testen?“. Der Test nutzt immer den gespeicherten
   Entwurf. Bestätigen Sie mit **Speichern und testen**.
3. Im Seitenfeld läuft der **Testlauf (nichts wird gespeichert)**. Er verhält sich wie ein echter Lauf: Fragen werden
   ein- und ausgeblendet, Pflichtfragen geprüft, Knöpfe, Zurück und Einwände funktionieren.
4. Es entstehen kein Lauf, keine Antworten und keine Feldänderungen. Platzhalter bleiben leer, außer `{agent}`, weil
   kein Vorgang und kein Kontakt dazugehören.
5. Beenden Sie den Test mit **Schließen**.

Ein erneuter Klick auf **Testen** beginnt den Test von vorn.

## Veröffentlichen und Fassungen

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
