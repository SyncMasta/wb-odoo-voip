---
id: "feature-codes"
slug: "/wb-voip-anlagen/feature-codes"
title: "Adapter „Kennziffern“ (Anlage ohne Schnittstelle)"
sidebar_label: "Adapter „Kennziffern“"
sidebar_position: 2
---

# Adapter „Kennziffern“ (Anlage ohne Schnittstelle)

Für Anlagen, die Weiterleitung, Nicht stören oder Anrufbeantworter über Kennziffern (Sterncodes) schalten, aber keine
Schnittstelle anbieten. Odoo ruft die Anlage nicht auf; **das Softphone des Benutzers wählt die Kennziffer** als kurzen Anruf
ohne Anrufprotokoll und ohne Eintrag in der Anrufliste und legt nach der Ansage oder nach 10 Sekunden auf.

1. **Typ:** An der Anlage „PBX-Schnittstelle“ auf „Kennziffern (ohne Schnittstelle)“ stellen und „Schnittstelle aktiv“ setzen.
2. **Codes:** Entweder eine **Kennziffern-Vorlage** wählen (füllt die Felder; im Formular noch ändern und dann speichern)
   oder die Codes eintragen. Je Taste gibt es „Code: … an“ und „Code: … aus“. `{ziel}` steht für das Weiterleitungsziel
   (genau einmal im Code). Erlaubt sind nur Ziffern, `*` und `#`, der Code beginnt mit `*` oder `#`. **Eine Taste gibt es nur,
   wenn Ein- und Ausschaltcode gesetzt sind.**

   ![Anlagen-Formular mit Kennziffern](img/wb_voip_anlagen-anlage-kennziffern.png)

3. **Vorlagen** (jede mit Herstellerquelle; gegen die Doku geprüft, nicht an einer echten Anlage ausprobiert, bitte vor dem
   Einsatz an der eigenen Anlage testen):

   | Vorlage | Weiterleitung an / aus | Nicht stören an / aus | Anrufbeantworter |
   |---|---|---|---|
   | Asterisk / FreePBX | `*72{ziel}` / `*73` | `*78` / `*79` | keine Codes |
   | Auerswald COMpact | `*21*{ziel}#` / `#21#` | `##8*211#` / `##8*210#` | keine Codes |
   | AVM FRITZ!Box | `*21*{ziel}*#` / `*21**#` | keine Codes | keine Codes |

   Ohne bestätigten Code bleibt das Feld leer, die Taste gibt es dann an dieser Anlage nicht. Die Anlage verlangt für externe
   Ziele oft eine Berechtigung des Teilnehmers (Auerswald) bzw. lässt mit IP-Telefonen nur wenige Tastencodes zu (FRITZ!Box,
   Handbuch beachten).
4. **Nebenstellen, „Mein Handy“, Tasten:** wie bei Ansitel ([Ansitel einrichten](../wb_voip_ansitel/02-setup.md), Schritte 2 und 5); eine Ansitel-Nebenstelle oder Token
   braucht es nicht. Zum Schalten prüft der Server wie bei einer Schnittstelle Rechte, Ziel und Gebührenschutz und übergibt
   den Code dem eigenen Softphone des Benutzers. **Der Schutz gilt nur für das Schalten über die Tasten:** Wer
   `*72…` von Hand im Wählfeld oder am Tischtelefon wählt, wird von Odoo nicht geprüft. Weiterleitungsziele und Kennziffern
   müssen Administratoren deshalb zusätzlich je Nebenstelle an der Anlage selbst einschränken (Mehrwert- und Auslandsziele sperren).

## Grenzen

- **Der Zustand ist an der Anlage nicht lesbar.** Die Tasten zeigen den zuletzt über Odoo geschalteten Zustand, gekennzeichnet
  mit „Nicht von der Anlage bestätigt“. Eine Änderung am Tischtelefon, durch ein anderes System oder die Anlage selbst
  sieht Odoo nicht. Ein Code zählt als geschaltet, wenn die Anlage den Anruf annimmt; sonst meldet die Taste, dass der
  Anruf nicht zustande kam.
- Die Codes kennen keine Klingelzeit: Eine AB-Taste „nach Klingelzeit“ wählt denselben Code wie „sofort“.
- Interne Weiterleitungsziele (Nebenstellen, Rufgruppen) und die Anrufliste (Abgleich, „anderswo angenommen“ mit Gerät)
  gibt es ohne Schnittstelle nicht.
- Während ein Code gewählt wird (höchstens 10 s je Code), ist das Softphone belegt: Eingehende Anrufe werden mit 480
  abgewiesen.
