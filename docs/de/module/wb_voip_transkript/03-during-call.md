---
id: "during-call"
slug: "/wb-voip-transkript/during-call"
title: "Aufnahme im Gespräch und KI-Diktat"
sidebar_label: "Im Gespräch und Diktat"
sidebar_position: 3
---

# Aufnahme im Gespräch und KI-Diktat

„Gespräch aufnehmen (mit Einwilligung)“ im Softphone öffnet den Einwilligungsdialog: Ansage vorlesen oder abspielen, dann
„Gesprächspartner stimmt zu“ oder „Gesprächspartner lehnt ab“ (mit „Bei Ablehnung: dauerhaft für diesen Kontakt
merken“).
Bei schriftlicher Einwilligung genügt „Ansage erfolgt – Aufnahme starten“. Jede Zustimmung und Ablehnung wird als
**Einwilligungsnachweis** gespeichert (Zeit, Benutzer, Ansage-Fassung mit Prüfsumme des Textes, Rufnummer nur als Hash).

- Aufgenommen wird nur im Telefon-Tab und nur bei genau einem verbundenen Gespräch; vor Konferenz oder Übergabe stoppt
  die Aufnahme. Halten pausiert sie.
- **Widerruf im Gespräch** („Einwilligung widerrufen: Aufnahme stoppen und löschen“) löscht diese Aufnahme, auch beim
  Anbieter, wenn er Löschen unterstützt. Er setzt den Kontakt **nicht** auf „Abgelehnt“: Ein Widerruf dieser Aufnahme ist
  keine dauerhafte Ablehnung. Dauerhaft wirkt nur der Haken im Dialog oder das Feld am Kontakt.
- „Ansage abgespielt“ im Nachweis ist eine **Angabe des Browsers**, kein technischer Beweis, dass der Gesprächspartner die
  Ansage gehört hat. Die Prüfsumme der Ansage hängt an der Sprache der Oberfläche des Benutzers (der Text, der ihm
  angezeigt wurde).
- Ton geht in 10-Sekunden-Stücken an Odoo (`audio/webm;codecs=opus`, zwei Spuren: eigene Stimme und Gegenseite). Bricht
  der Tab ab, beendet ein Lauf die Aufnahme nach 5 Minuten ohne neues Stück.
- Danach arbeiten Crons: senden, abholen, zusammenfassen, anwenden. Fehler werden mit Wartezeiten wiederholt (1, 5, 15,
  60, 120, 240 Minuten), nach 24 Stunden gilt der Auftrag als „fehler“; der Ton wird trotzdem nach der Tonfrist
  gelöscht.

**KI-Diktat.** Knopf „Diktieren“ am Anrufprotokoll (Schreibrecht am Protokoll nötig). Keine Einwilligung der Gegenseite,
nur das eigene Mikrofon. Das Ergebnis erscheint zur Prüfung und wird erst mit „Diktat ins Protokoll übernehmen“
übernommen. „**Diktat verwerfen**“ (Diktierender oder Manager) löscht Ton, Transkript, Zusammenfassung und Vorschläge,
auch ohne Lizenz. Nie bestätigte Diktate löscht der Aufbewahrungslauf nach der Transkript-Frist. Die **Firma eines
Diktats** ist die Firma, in der der Benutzer beim Start arbeitet (aktive Firma); deren Anbieter und Fristen gelten.
