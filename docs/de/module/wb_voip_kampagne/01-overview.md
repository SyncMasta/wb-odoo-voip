---
id: "overview"
slug: "/wb-voip-kampagne/overview"
title: "Anruflisten (wb_voip_kampagne)"
sidebar_label: "Überblick"
sidebar_position: 1
---

# Anruflisten (`wb_voip_kampagne`)

Anruflisten mit Power- und Preview-Dialer: Leads aus einem CRM-Filter oder einem Webhook werden Agent für Agent
abtelefoniert. Das Modul braucht `wb_voip_skript` (Gesprächsskripte, das wiederum `wb_voip_crm` braucht), die
Lizenzprodukte `VOIP`, `VSKR` und `VKMP` und ist nicht automatisch installiert. Es gibt **keinen Predictive Dialer**: Ein
Agent hat immer nur einen Anruf. **Ohne gültige Lizenz geht kein Lead verloren:** Webhook und Filterabgleich laufen
weiter, gesperrt sind nur Holen, Wählen, Buchen und der Arbeitsplatz („License expired.“). Das gilt auch, wenn das Paket
zu wenige Benutzer erlaubt ([Benutzergrenze](../../erste-schritte/04-license.md#benutzergrenze)).

Gesprächsskripte und Einwände anlegen und bearbeiten: [Anleitung Gesprächsskripte](../wb_voip_skript/01-overview.md).

## Rechte

Gruppe „WB VoIP Anruflisten / Agent“ holt und wählt Leads (und schließt die VoIP-Benutzergruppe und „Verkauf ›
Benutzer: Nur eigene Dokumente“ ein). Gruppe „WB VoIP Anruflisten / Verwalter“ pflegt Listen, Zuordnungsgruppen, Abschlusscodes und die
Sperrliste, liest die Auswertung und schließt „Verkauf › Benutzer: Alle Dokumente“ ein; ist das Modul `sale` installiert, sehen
Verwalter damit **alle Angebote und Aufträge**. Agenten lesen alle Einträge ihrer Listen **samt Rufnummern**; einen
Vorgang sehen sie nur, solange sie ihn gerade bearbeiten (Bearbeitungssperre) oder für seinen Rückruf zuständig sind,
dazu kommt, was die Regeln des CRM ohnehin erlauben (z. B. Vorgänge ohne Verkäufer). Listen sind je Firma getrennt; ein
Vorgang ohne Firma, der in den Listen mehrerer Firmen steht, ist nur durch die Sperre je Rufnummer geschützt.

## Seiten

- [Liste anlegen](02-create-list.md)
- [Einwilligung und Sperrliste](03-consent.md)
- [Webhook (Beispiel Meta Lead Ads über Zapier oder Make)](04-webhook.md)
- [Zuordnungsgruppen (Verkäuferzuordnung)](05-assignment-groups.md)
- [Auswertung, Betriebsrat und Aufbewahrung](06-statistics.md)
