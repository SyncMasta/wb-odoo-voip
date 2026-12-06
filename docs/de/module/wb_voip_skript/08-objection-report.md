---
id: "objection-report"
slug: "/wb-voip-skript/objection-report"
title: "Einwand-Auswertung"
sidebar_label: "Einwand-Auswertung"
sidebar_position: 8
---

# Einwand-Auswertung

1. Öffnen Sie **Gesprächsskripte › Auswertung › Einwände**.
2. Die Pivot-Tabelle zeigt je Einwand und Monat die **Anzahl**. Zur Grafik wechseln Sie über die Ansichtsauswahl.
3. Gruppieren Sie nach **Skript**, **Fassung**, **Einwand** oder **Tag**. Filtern Sie nach **Datum**.

![Auswertung der Einwände als Pivot-Tabelle](img/wb_voip_skript-einwaende-auswertung.png)

Hinweise:

- Gezählt wird jeder Einwand, den ein Agent während eines Skriptlaufs öffnet. Testläufe zählen nicht.
- Die Auswertung enthält weder Antworten noch Agenten.
- Der Tag ist der Kalendertag in UTC. Ein Einwand kurz nach Mitternacht Ortszeit kann zum Vortag zählen.
- Beendete Läufe werden nach der Aufbewahrungsfrist gelöscht (Systemparameter `wb_voip_skript.aufbewahrung_tage`,
  Standard 90 Tage). Ihre Einwände fehlen danach in der Auswertung.
