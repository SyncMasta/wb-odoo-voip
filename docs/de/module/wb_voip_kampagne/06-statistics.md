---
id: "statistics"
slug: "/wb-voip-kampagne/statistics"
title: "Auswertung, Betriebsrat und Aufbewahrung"
sidebar_label: "Auswertung und Aufbewahrung"
sidebar_position: 6
---

# Auswertung, Betriebsrat und Aufbewahrung

Anruflisten › Konfiguration › **Auswertung** (Pivot und Grafik, nur Verwalter): offene Einträge, erreicht, Abschlüsse,
Versuche und durchschnittliche Gesprächsdauer der erreichten Anrufe. Die Dauer kommt aus dem Anrufprotokoll; mit
`wb_voip_ansitel` stammt sie aus der Anrufliste der Anlage, diese Quelle gilt aber erst nach einem Update
(`-u wb_voip_kampagne`). Die **Einwand-Häufigkeit** zählt je Skript der Liste, nicht je Liste: Listen mit demselben Skript
teilen sie.

![Statistik der Anrufliste](img/wb_voip_kampagne-statistik.png)

- **Auswertung je Agent** gibt es nur mit dem Firmenschalter „Auswertung je Agent“ unter Einstellungen › **WB VoIP** ›
  „Anruflisten“ (nur Administratoren, Standard aus). Ohne ihn enthält die Auswertung keinen Agenten; eingeschaltet werden
  die Daten je Agent für die ganze Aufbewahrungsfrist der Buchungen sichtbar, nicht nur neue. **Eine Liste mit nur einem Agenten ist auch ohne den Schalter einer Person zuzuordnen.**
- Eine Leistungsauswertung einzelner Beschäftigter ist eine technische Einrichtung zur Verhaltens- und Leistungskontrolle
  und bei vorhandenem Betriebsrat mitbestimmungspflichtig (§ 87 Abs. 1 Nr. 6 BetrVG); datenschutzrechtlich brauchen
  Sie dafür eine Rechtsgrundlage und die Information der Beschäftigten (Art. 6, 13 DSGVO). Binden Sie den Betriebsrat ein,
  bevor Sie den Schalter setzen oder Listen für einzelne Agenten anlegen.
- **Aufbewahrung.** Die Buchungszeilen der Auswertung (eine je gebuchtem Ergebnis) löscht ein täglicher Lauf nach
  `wb_voip_kampagne.buchung_tage` Tagen (Systemparameter, Standard **365**; ungültige Werte zählen als 365). Das
  Eingangsprotokoll des Webhooks wird nach 30 Tagen gelöscht, Einwilligungsnachweise nach fünf Jahren.
