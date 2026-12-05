---
id: "setup"
slug: "/wb-voip-ansitel/setup"
title: "Ansitel einrichten"
sidebar_label: "Einrichtung"
sidebar_position: 2
---

# Ansitel einrichten

1. **Schnittstelle:** An der Anlage „PBX-Schnittstelle“ auf „Ansitel“ stellen, „Schnittstelle aktiv“ setzen, REST-URL
   eintragen (nur `https`, z. B. `https://pbx.example.com/awi/api/rest`) und den **zentralen Token** (er wird nur als
   Chiffrat gespeichert, nie angezeigt). Zeitzone der Anrufliste prüfen (Standard Europe/Berlin). Dann „Verbindung
   testen“ (liest die Geräteliste).
2. **Nebenstellen:** Am Benutzer (Reiter „Telefonie“) die **Nebenstelle** setzen; je Anlage eindeutig. Wer den
   Anrufbeantworter über einen eigenen Zugang schalten soll, bekommt einen **persönlichen Token**. Die Anlage des
   Benutzers wechseln löscht Nebenstelle und persönlichen Token, ändert jemand ohne Systemrecht die URL einer Anlage, werden
   deren Token gelöscht.
3. **Anrufbeantworter-Token:** Reihenfolge: persönlicher Token; sonst zentraler Token, wenn die Systemverwaltung „AB über
   zentralen Token schalten“ am Benutzer gesetzt hat und die Nebenstelle zum zentralen Token gehört; sonst zentraler
   Token, wenn dieser genau eine Nebenstelle hat und es die des Benutzers ist. Sonst bleibt die AB-Taste grau mit Hinweis.
4. **Geräte:** An der Anlage „Geräte aus Anlage laden“ (legt fehlende Geräte aus der Geräteliste an) und die Zuordnung zu
   den Benutzern prüfen (Einstellungen › Technisch › WB VoIP › Geräte). **Die Amtsleitung nie als Gerät eintragen.**
5. **Tasten:** Einstellungen › Technisch › WB VoIP › Softphone-Tasten. Mitgeliefert sind „→ Handy“, „Nicht stören“ und
   „AB“. Jeder Benutzer trägt unter Meine Präferenzen › Telefonie „Mein Handy“ ein. Anzeige je Benutzer (Einstellung
   „Schnelltasten“): im Softphone, als schmale Leiste am Rand oder beides; die Änderung wirkt nach dem Neuladen. AB,
   Weiterleitung und Nicht stören schließen sich aus.
