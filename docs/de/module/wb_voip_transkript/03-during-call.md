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

![Dialog „Gespräch aufnehmen“ mit Ansagetext und den Knöpfen für Zustimmung und Ablehnung](img/wb_voip_transkript-einwilligung.png)

Bei schriftlicher Einwilligung genügt „Ansage erfolgt – Aufnahme starten“. Jede Zustimmung wird als
**Einwilligungsnachweis** gespeichert (Zeit, Benutzer, Ansage-Fassung mit Prüfsumme des Textes, Rufnummer nur als Hash).
Eine Ablehnung legt keinen Nachweis an, weil nichts aufgenommen wird; mit „dauerhaft merken“ steht der Kontakt danach
auf „Abgelehnt“.

![Liste der Einwilligungsnachweise](img/wb_voip_transkript-nachweise.png)

- Aufgenommen wird nur im Telefon-Tab und nur bei genau einem verbundenen Gespräch; vor Konferenz oder Übergabe stoppt
  die Aufnahme. Halten pausiert sie.
- **Widerruf im Gespräch** („Einwilligung widerrufen: Aufnahme stoppen und löschen“) löscht diese Aufnahme, auch beim
  Anbieter, wenn er Löschen unterstützt. Er setzt den Kontakt **nicht** auf „Abgelehnt“: Ein Widerruf dieser Aufnahme ist
  keine dauerhafte Ablehnung. Dauerhaft wirkt nur der Haken im Dialog oder das Feld am Kontakt.

  ![Softphone während einer Aufnahme mit rotem Punkt, Stopp und Widerrufen](img/wb_voip_transkript-aufnahme.png)

- **Widerruf nach dem Stopp.** Nach „Stopp“ zeigt die Anrufansicht „Aufnahme beendet“ mit „Widerrufen“, und das
  Anrufprotokoll zeigt „Einwilligung widerrufen“, bis das Ergebnis übernommen ist (Zustand „angewendet“). Bis dahin löscht
  der Widerruf Ton und Ergebnis, auch beim Anbieter. Danach löscht nur noch ein Transkript-Manager.
- **Widerruf ohne Sitzung.** Ist die Odoo-Sitzung abgelaufen oder hat sich der Benutzer in einem anderen Tab abgemeldet,
  sendet der Telefon-Tab den Widerruf mit dem geheimen Token der Aufnahme an `/wb_voip_transkript/widerruf`. Der Ton
  wird so auch dann nie gesendet. Das Token gilt nur für diese Aufnahme und nur bis zur Übernahme des Ergebnisses.
- **Abgelehnt im Gespräch.** Lehnt der Gesprächspartner dauerhaft ab und gibt es von ihm schon Aufnahmen, fragt der
  Dialog, ob sie gelöscht werden sollen. Transkript-Manager löschen sofort; andere Benutzer können nicht löschen, Odoo
  legt dann den Transkript-Managern der Firma eine Aufgabe am Kontakt an (ohne Inhalt).
- **Teilaufnahmen.** Endet eine Aufnahme vorzeitig (Höchstdauer, Upload gescheitert, Tab geschlossen, Konferenz,
  Übergabe, zweite Leitung) oder fehlen Stücke, steht ein Hinweis im Kopf des Transkripts und im Ergebnisblock des
  Protokolls („Teilaufnahme (…): der Rest fehlt.“). Den Grund speichert der Server am Auftrag.
- „Ansage abgespielt“ im Nachweis ist eine **Angabe des Browsers**, kein technischer Beweis, dass der Gesprächspartner die
  Ansage gehört hat. Die Prüfsumme der Ansage hängt an der Sprache der Oberfläche des Benutzers (der Text, der ihm
  angezeigt wurde).
- Ton geht in 10-Sekunden-Stücken an Odoo (`audio/webm;codecs=opus`, zwei Spuren: eigene Stimme und Gegenseite). Bricht
  der Tab ab, beendet ein Lauf die Aufnahme nach 5 Minuten ohne neues Stück.
- Danach arbeiten Crons: senden, abholen, zusammenfassen, anwenden. Fehler werden mit Wartezeiten wiederholt (1, 5, 15,
  60, 120, 240 Minuten), nach 24 Stunden gilt der Auftrag als „fehler“; der Ton wird trotzdem nach der Tonfrist
  gelöscht.
- **Lizenz läuft ab.** Begonnenes läuft zu Ende: Verarbeitung, „Diktat übernehmen“, „Aufgaben anlegen“ aus den
  Vorschlägen und „Erneut senden“ gehen auch mit abgelaufener oder ungültiger `VTRS`-Lizenz. Neue Aufnahmen und Diktate
  starten erst wieder mit gültiger Lizenz.

**KI-Diktat.** Knopf „Diktieren“ am Anrufprotokoll (Schreibrecht am Protokoll nötig). Keine Einwilligung der Gegenseite,
nur das eigene Mikrofon. Das Ergebnis erscheint zur Prüfung und wird erst mit „Diktat ins Protokoll übernehmen“
übernommen. „**Diktat verwerfen**“ (Diktierender oder Manager) löscht Ton, Transkript, Zusammenfassung und Vorschläge,
auch ohne Lizenz. Nie bestätigte Diktate löscht der Aufbewahrungslauf nach der Transkript-Frist. Die **Firma eines
Diktats** ist die Firma, in der der Benutzer beim Start arbeitet (aktive Firma); deren Anbieter und Fristen gelten.

![KI-Diktat im Anrufprotokoll mit Vorschau und Knopf zum Übernehmen](img/wb_voip_transkript-diktat.png)
