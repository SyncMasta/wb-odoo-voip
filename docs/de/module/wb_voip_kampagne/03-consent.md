---
id: "consent"
slug: "/wb-voip-kampagne/consent"
title: "Einwilligung und Sperrliste"
sidebar_label: "Einwilligung und Sperrliste"
sidebar_position: 3
---

# Einwilligung und Sperrliste

Die Einwilligung ist eine **harte Prüfung** in Power und Preview: Ein Lead ohne eine von der Liste anerkannte Einwilligung
wird nie geholt, „Anrufen“ ist gesperrt. Die Art „Keine“ lässt sich für eine Liste nicht wählen; „mündlich im Gespräch“
gibt es nicht.

- **UWG.** Werbeanrufe bei Verbrauchern brauchen die vorherige ausdrückliche Einwilligung (§ 7 Abs. 2 Nr. 1 UWG); der
  Nachweis ist aufzubewahren (§ 7a UWG). „Bestandskunde“ und „B2B mutmaßlich“ gelten nur bei Firmen (oder Ansprechpartnern
  einer Firma) und sind sonst nicht wählbar. Art, Zeitpunkt, Wortlaut und Quelle stehen am Vorgang (mit
  Änderungsverfolgung). Bevor eine Einwilligung überschrieben wird (von Hand oder durch eine neue Einreichung per Webhook)
  und wenn der Vorgang gelöscht wird, bleibt ein Mindestnachweis (Rufnummer nur als Hash mit Schlüssel, Art, Zeitpunkt,
  Wortlaut, Quelle) fünf Jahre nach der Einwilligung oder ihrer letzten Verwendung, je nachdem, was später liegt; jede
  Buchung und jeder Anruf der Nummer verlängert ihn. Ein täglicher Lauf löscht ihn danach. Eine neue Art ohne Datum
  bekommt den Zeitpunkt der Änderung, „Keine“ hat kein Datum.
- **Rufnummer nie unterdrücken.** Werbeanrufe mit unterdrückter Rufnummer sind verboten und bußgeldbewehrt. Stellen Sie
  in der Anlage sicher, dass der Anschluss die Nummer sendet; das Modul prüft es nicht.
- **Sperrliste** (Anruflisten › Konfiguration › Sperrliste): normalisierte Rufnummern je Firma. „Nicht mehr anrufen“ trägt
  dort ein; gesperrte Nummern werden nie geholt, auch nicht in der Preview.
- Dieser Abschnitt ersetzt keine Rechtsberatung; für rechtmäßige Anrufe ist der Betreiber verantwortlich.
