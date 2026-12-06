---
id: "installation"
slug: "/installation"
title: "Installation"
sidebar_label: "Installation"
sidebar_position: 3
---

# Installation

1. `wb_voip` und `wb_license_client` in den Addons-Pfad legen. Für die CRM-Anbindung auch `wb_voip_crm`, für Schnelltasten und
   Anrufabgleich `wb_voip_anlagen`, für eine Ansitel-Anlage zusätzlich `wb_voip_ansitel` (das `wb_voip_anlagen` mitbringt).
2. Apps-Liste aktualisieren (Entwicklermodus) und **WB VoIP** installieren. `wb_license_client` wird als Abhängigkeit
   mit installiert.
3. `wb_voip_crm` installiert sich selbst, sobald `crm` und `wb_voip` installiert sind (`auto_install`). Es hat keine
   eigene Einrichtung.
4. `wb_voip_anlagen` und `wb_voip_ansitel` installieren sich nicht selbst. `wb_voip_anlagen` (kostenlos) bringt Schnelltasten
   und den Adapter „Kennziffern“ für Anlagen ohne Schnittstelle; `wb_voip_ansitel` (kostenlos) wird nur gebraucht, wenn
   die Anlage von Ansitel stammt ([Anlagen-Anbindung](../module/wb_voip_anlagen/01-overview.md)). Beide setzen `wb_voip` ab 19.0.9.2.0 voraus; Odoo prüft Modulversionen
   nicht, `wb_voip` also gemeinsam aktualisieren.

:::note

Die Menüs unter Einstellungen › Technisch erscheinen nur im Entwicklermodus (Einstellungen › „Entwicklermodus aktivieren“).

:::

Beim Installieren von `wb_voip` werden die Benutzer `base.user_root` und `base.user_admin` einmalig in die Gruppe
„WB VoIP / Administrator“ aufgenommen. Weitere Benutzer ordnet man selbst zu ([Benutzer einrichten](../module/wb_voip/05-users.md)).
