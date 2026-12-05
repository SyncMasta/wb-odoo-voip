---
id: "forwarding-targets"
slug: "/wb-voip-anlagen/forwarding-targets"
title: "Weiterleitungsziele (Schutz vor Gebührenbetrug)"
sidebar_label: "Weiterleitungsziele"
sidebar_position: 3
---

# Weiterleitungsziele (Schutz vor Gebührenbetrug)

Eine Weiterleitung lässt die Anlage auf Kosten des Anschlusses nach außen wählen. Deshalb prüft WB VoIP jedes Ziel beim
Speichern und bei jedem Schalten:

- nur Ziffern 0–9, mindestens 6 Ziffern, gültige Rufnummer; gespeichert wird die Normalform (`+49…`);
- keine Notruf-, Kurzwahl- und Auskunftsnummern (110, 112, 115, 116xxx, 118xx);
- keine Sonder- und Mehrwertnummern (Deutschland u. a. 0137, 0138, 0180–0194, 0700, 0900; Österreich 0900, 0901, 0930,
  0939; Schweiz 0900, 0901, 0906), Satellitendienste (+881, +882, +883) immer gesperrt;
- Ziele mit anderer Ländervorwahl als das Land der Anlage nur, wenn der Systemparameter
  **`wb_voip_anlagen.ausland_erlaubt` den Wert `1`** hat (Standard: gesperrt). Mehrwert- und Notrufsperre gelten weiter,
  fremde Mehrwertnummern sind damit aber nicht ausgeschlossen.

**Grenze:** Odoo sichert das Schalten über seine Tasten, nicht die Anlage. Direkt gewählte Kennziffern (Wählfeld,
Tischtelefon) und Weiterleitungen, die an der Anlage selbst eingerichtet werden, prüft Odoo nicht. Beschränken Sie
Weiterleitungsziele und Kennziffern deshalb je Nebenstelle an der Anlage (Mehrwert- und Auslandsziele sperren).

**Interne Nebenstelle oder Rufgruppe** (Zielart „Interne Nebenstelle“): 2 bis 6 Ziffern, keine führende 0, keine
Notruf-/Kurzwahlnummern. Gültig nur, wenn das Ziel unter „Weitere interne Ziele“ an der Anlage steht (Rufgruppen,
Warteschlangen; eine Nummer je Zeile) oder die Anlage einen Teilnehmer mit genau dieser internen Nummer kennt. Die
Geräteliste wird bis zu 10 Minuten zwischengespeichert. Die eigene Nebenstelle ist als Ziel gesperrt. Eine Rufgruppe, in
der der Benutzer selbst Mitglied ist, erkennt das Modul nicht als Schleife.

Feste und interne Tastenziele setzt nur die Systemverwaltung; VoIP-Administratoren pflegen Beschriftung, Art und
Reihenfolge. Gewählt wird nur mit Ziffern; ein führendes „+“ wird zu „00“.
