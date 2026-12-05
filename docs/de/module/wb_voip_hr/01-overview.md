---
id: "overview"
slug: "/wb-voip-hr/overview"
title: "Favoriten nach Abteilung (wb_voip_hr)"
sidebar_label: "Überblick"
sidebar_position: 1
---

# Favoriten nach Abteilung (`wb_voip_hr`)

Brücke zwischen WB VoIP und Mitarbeiter (`hr`): dynamische Favoriten-Gruppen mit den Kollegen einer oder
mehrerer Abteilungen.

## Installation

Hängt an `wb_voip` und `hr` und installiert sich selbst, sobald beide vorhanden sind (`auto_install`).
`wb_voip` bleibt ohne `hr` nutzbar; die Quelle „Abteilung“ fehlt dann.

## Funktion

- Neue Quelle „Abteilung“ für globale dynamische Favoriten-Gruppen (Einstellungen › Technisch › WB VoIP ›
  Favoriten-Gruppen) mit dem Feld „Abteilungen“.
- Mitglieder sind die Benutzer der Mitarbeitenden dieser Abteilungen, soweit sie telefonieren können: aktive
  interne VoIP-Benutzer mit Nebenstelle an derselben Anlage und in derselben Firma, nicht man selbst.
- Gesucht wird mit den Rechten des lesenden Benutzers (`hr.employee.public`, Datensatzregeln gelten).
- Wird das Modul deinstalliert, werden Gruppen mit der Quelle „Abteilung“ archiviert.

Favoriten allgemein: [Favoriten, Fenster und Kontaktkarte](../wb_voip/06-favourites.md).
