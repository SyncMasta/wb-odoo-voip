---
id: "overview"
slug: "/wb-voip-anlagen/overview"
title: "Anlagen-Anbindung (wb_voip_anlagen)"
sidebar_label: "Überblick"
sidebar_position: 1
---

# Anlagen-Anbindung (`wb_voip_anlagen`)

`wb_voip_anlagen` liefert Schnelltasten (Weiterleitung, Nicht stören, Anrufbeantworter), Geräte und den Abgleich mit der
Anrufliste unabhängig vom Anlagentyp. Wie die Anlage angesprochen wird, bestimmt ein **Adapter** (Vertrag
`wb.voip.adapter`). An der Anlage (Einstellungen › Technisch › WB VoIP › Telefonanlagen, Gruppe „PBX-Schnittstelle“) wählt
die Systemverwaltung den Typ:

| Typ | Modul | Schnelltasten | Zustand lesen | Anrufliste (Abgleich) |
|---|---|---|---|---|
| leer (keine Schnittstelle) | | nein | | nein |
| Kennziffern (ohne Schnittstelle) | `wb_voip_anlagen` | ja, das Softphone wählt Codes | nein, nur zuletzt über Odoo Geschaltetes | nein |
| Ansitel | `wb_voip_ansitel` | ja, über die REST-Schnittstelle | ja | ja |
| Asterisk / FreePBX | `wb_voip_asterisk` | Weiterleitung und Nicht stören über AMI (AstDB), kein Anrufbeantworter | ja | ja, aus der CDR-Datenbank |

Alle Schritte außer dem Test macht die Systemverwaltung. Für „Interne Nebenstelle“ als Ziel und die Prüfung der
Weiterleitungsziele (Gebührenschutz) gilt bei jedem Typ dieselbe Seite [Weiterleitungsziele](03-forwarding-targets.md).

Die Schnelltasten erscheinen im Softphone; die Anlage bestätigt den Zustand.

![Softphone mit Schnelltasten für Weiterleitung und Nicht stören](img/wb_voip_anlagen-schnelltasten.png)

![Schnelltaste Nicht stören eingeschaltet](img/wb_voip_anlagen-schnelltasten-aktiv.png)

![Liste der Softphone-Tasten](img/wb_voip_anlagen-tasten-liste.png)

## Modul

- **Abhängigkeit:** `wb_voip` ab 19.0.9.2.0; installiert sich nicht selbst ([Installation](../../erste-schritte/03-installation.md))
- **Lizenz:** kostenlos

## Seiten

- [Adapter „Kennziffern“ (Anlage ohne Schnittstelle)](02-feature-codes.md)
- [Weiterleitungsziele (Schutz vor Gebührenbetrug)](03-forwarding-targets.md)
- [Abgleich mit der Anrufliste](04-call-list-sync.md)
- [Adapter Ansitel](../wb_voip_ansitel/01-overview.md)
- [Adapter Asterisk/FreePBX](../wb_voip_asterisk/01-overview.md)
