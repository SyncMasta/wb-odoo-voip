---
id: "overview"
slug: "/wb-voip-asterisk/overview"
title: "Adapter Asterisk/FreePBX (wb_voip_asterisk)"
sidebar_label: "Überblick"
sidebar_position: 1
---

# Adapter Asterisk/FreePBX (`wb_voip_asterisk`)

Für Asterisk- und FreePBX-Anlagen: Weiterleitung und Nicht stören mit echtem Zustand über das Asterisk Manager Interface
(AMI), Geräte aus den PJSIP-Endpunkten und Abgleich mit der Anrufliste aus der CDR-Datenbank (MySQL/MariaDB oder
PostgreSQL). Kostenlos, es gilt die WB-VoIP-Lizenz. Installiert sich nicht selbst, hängt an `wb_voip_anlagen`.

Odoo schreibt die Zustände in die AstDB unter den Schlüsseln der FreePBX-Kennziffern: `DND/<Nebenstelle>` = `YES`
(Nicht stören) und `CF/<Nebenstelle>` = Ziel (Sofort-Umleitung); ausschalten löscht den Schlüssel. Taste, Kennziffer am
Tischtelefon (`*72`/`*73`, `*78`/`*79`) und Wählplan zeigen so denselben Zustand. FreePBX wertet diese Schlüssel selbst
aus. Bei reinem Asterisk (Profil „Asterisk“) muss der eigene Wählplan dieselben Schlüssel auswerten (z. B.
`DB_EXISTS(DND/${EXTEN})`); Odoo setzt nur die Schlüssel.

## Seiten

- [Anlage vorbereiten](02-prepare-pbx.md)
- [Einrichtung in Odoo](03-setup-odoo.md)
- [Grenzen und Hinweise](04-limits.md)
