---
id: "assignment-groups"
slug: "/wb-voip-kampagne/assignment-groups"
title: "Zuordnungsgruppen (Verkäuferzuordnung)"
sidebar_label: "Zuordnungsgruppen"
sidebar_position: 5
---

# Zuordnungsgruppen (Verkäuferzuordnung)

Rutscht die Phase durch einen Abschlusscode weiter, geht der Lead an einen Verkäufer; der Agent ist nicht automatisch
Verkäufer. Reiter **Zuordnung** der Liste: *Agent selbst* (der Agent wird Verkäufer), *Dynamisch* (eine Gruppe ohne
Agenten verteilt nach Zufall), *1:1* (je Agent eine Gruppe mit einem Verkäufer) oder *n:m* (Gruppen aus Agenten und
Verkäufern). Je Gruppe gilt die Verteilung *Zufall*, *Reihum* oder *Auslastung* (offene Vorgänge des Verkäufers, optional
mit Gewicht); mit „Nimmt Leads an“ nehmen Sie einen Verkäufer vorübergehend heraus. Ein Agent steht je Liste in höchstens
einer Gruppe; Agenten ohne Gruppe nutzen die **Standardgruppe** (Gruppe ohne Agenten). Ist kein Verkäufer verfügbar, wird
der Agent selbst Verkäufer und die Verwalter erhalten einen Hinweis. Der Verkäufer bekommt eine Aktivität „Neuer Lead
von …“ mit festem Text; die Notiz des Agenten steht nur im Anrufprotokoll.

Der Filter einer Liste wird beim Speichern mit den Rechten des Bearbeiters geprüft, der regelmäßige Abgleich läuft aber
mit erhöhten Rechten: Ein Filter kann später mehr Vorgänge treffen als beim Speichern. Prüfen Sie Filter sorgfältig und
halten Sie den Kreis der Verwalter klein.
