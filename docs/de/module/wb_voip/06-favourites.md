---
id: "favourites"
slug: "/wb-voip/favourites"
title: "Favoriten, Fenster und Kontaktkarte"
sidebar_label: "Favoriten, Fenster, Kontaktkarte"
sidebar_position: 6
---

# Favoriten, Fenster und Kontaktkarte

- **Fenster:** Das Softphone-Fenster zieht der Benutzer am Kopf an eine Ecke (rastet im Abstand von 48 px ein) oder an
  eine freie Stelle; Breite und Höhe ändert er an den Griffen oder mit den Pfeiltasten. Das Menü „Fensterposition“ im Kopf bietet
  die vier Ecken und „Position zurücksetzen“. Gespeichert wird je Benutzer, nichts davon braucht Einrichtung. Unter
  576 px Breite bleibt das Vollbild-Blatt.
- **Eigene Favoriten:** Jeder Benutzer pflegt sie unter Meine Präferenzen › Telefonie › „Meine Favoriten“ und „Meine
  Favoriten-Gruppen“ (Kontakt, Kollege oder Rufnummer; höchstens 100 Favoriten und 20 Gruppen). Dort steht auch die
  „Übergabe“ (blind oder mit Rückfrage, Standard mit Rückfrage; das Update auf 19.0.9.2.1 stellt „direkt“ bei allen Benutzern auf „mit Rückfrage“ um), die ein Klick auf einen Favoriten im Gespräch auslöst.
- **Globale Favoriten und Gruppen** (Einstellungen › Technisch › WB VoIP › Favoriten bzw. Favoriten-Gruppen, nur VoIP-
  Administratoren): Globale Favoriten sieht jeder VoIP-Benutzer, es sei denn, sie stehen in einer globalen Gruppe; dann gilt die
  Sichtbarkeit der Gruppe. Eine globale Gruppe sehen nur die unter „Sichtbar für“ gewählten Benutzergruppen (leer: alle);
  ein Favorit, der nur in für den Benutzer verborgenen Gruppen steht, bleibt ebenfalls verborgen.
- **Dynamische globale Gruppen** füllen sich beim Laden, immer mit den Rechten des Lesenden und höchstens mit der
  eingestellten Zahl (1 bis 200, Standard 50): VoIP-Kollegen, Kontakte mit gewählten Schlagwörtern, ein Filter auf Kontakten
  oder Benutzern (nur Administratoren, nur Literale). Mit `wb_voip_hr` kommen Abteilungen dazu, mit `wb_voip_project` die
  Kunden von Projekten und Aufgaben; beide Module installieren sich selbst, sobald Mitarbeiter bzw. Projekt und `wb_voip`
  vorhanden sind. Eintrag „übernehmen“ macht daraus einen eigenen Favoriten.
- **Favoriten-Fenster:** Der Stern im Kopf des Softphones öffnet es, angedockt (rechts, links, oben, unten) oder schwebend.
  In der Standardecke öffnet es links vom Softphone. Bei offenem Anrufer-Fenster rückt das Softphone zur Seite, das
  angedockte Favoriten-Fenster folgt und liegt über dem Anrufer-Fenster. Im Gespräch bietet der Stern in der
  Anrufansicht die Favoriten bei jeder Breite an; die Übergabe per Favorit hängt also nie vom Fenster ab. Unter 576 px ist es ein Reiter im Softphone.
- **Datenschutz bei Kollegen:** Ein Statuspunkt (frei, telefoniert, klingelt) erscheint nur bei eingeschalteter
  Team-Übersicht der Firma, deren Vorgaben ([Team-Übersicht, Datenschutz und Betriebsrat](09-team-privacy.md)) deshalb auch für Favoriten gelten. Ohne sie zeigt ein Kollegen-
  Favorit nur Name und Nebenstelle und lässt sich weiter anrufen und für Übergaben nutzen, aber nicht heranholen.
- **Kontaktkarte:** Das Karten-Symbol in den Listen Anrufe, Verpasst, Kontakte und bei Kontakten in den Favoriten öffnet
  den Kontakt mit Kontaktkopf, Kontaktfeldern, letzten Protokollen und offenen Aufgaben (ohne Notiz, es läuft kein
  Gespräch). Der Aufbau ist das Fenster „Kontaktkarte“ im Layout-Designer (Einstellungen › Technisch › WB VoIP ›
  Layout-Designer); mit `wb_voip_crm` gibt es zusätzlich den Block „Vorgänge“. Wer den Kontakt nicht lesen darf, sieht
  „Kein Zugriff“. Pflegbare Serverbuttons gibt es auf der Kontaktkarte nicht, sie gehören zu einem Anruf.

![Anrufer-Fenster mit Kontakt, Aktionen, offenen Vorgängen und Verlauf](img/wb_voip-anrufer-fenster.png)

![Anrufliste im Softphone](img/wb_voip-anrufliste.png)

![Liste verpasster Anrufe im Softphone](img/wb_voip-verpasst.png)
