---
id: "overview"
slug: "/wb-voip-crm/overview"
title: "CRM-Anbindung (wb_voip_crm)"
sidebar_label: "Überblick"
sidebar_position: 1
---

# CRM-Anbindung (`wb_voip_crm`)

Ohne eigene Einrichtung; Rechte und Anlage richten sich nach `wb_voip`.

- Anrufe werden beim Beginn dem **offenen Vorgang** zugeordnet: aktiv, Wahrscheinlichkeit unter 100 %, zur aktuellen
  Firma oder ohne Firma, am Kontakt oder an dessen Firma. Gesucht wird mit den Rechten des Benutzers.
- **Zuordnungsregel:** Ein Vorgang, von dem aus angerufen wurde, hat Vorrang. Sonst gilt bei mehreren der zuletzt
  geänderte unter den dem Anrufer zugewiesenen Vorgängen; gibt es keinen eigenen, wird keiner zugeordnet (lieber keine
  als eine falsche). Manuell zuordnen und lösen geht im Block „Vorgänge“ des Anrufer-Fensters.
- Am Vorgang: Smart-Button „Anrufe“ und Reiter „Anrufprotokolle“, jeweils nur mit den Rechten des Benutzers.
- **Rückruf-Aktivität** bei verpassten Anrufen am offenen Vorgang (sonst am Kontakt).
- **Anruf-Button „Vorgang anlegen“** (Einstellungen › Technisch › WB VoIP › Anruf-Buttons) mit Titel-Vorlage
  (`{kontakt}`, `{nummer}`, `{datum}`) und optional Verkaufsteam; angelegt mit den Rechten des Benutzers.
- Bekannte Grenze: Vorgänge an Mitarbeitern eines Firmenkontakts findet das Modul nicht, wenn die Firma selbst anruft.

![Vorgang mit Anrufen und Anrufprotokollen](img/wb_voip_crm-vorgang.png)
