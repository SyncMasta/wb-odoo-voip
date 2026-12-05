---
id: "overview"
slug: "/scripts"
title: "Gesprächsskripte und Einwände bearbeiten"
sidebar_label: "Überblick"
sidebar_position: 1
---

# Gesprächsskripte und Einwände bearbeiten

Diese Anleitung beschreibt, wie Sie im Modul `wb_voip_skript` Gesprächsskripte und Einwände anlegen, bearbeiten,
testen und veröffentlichen. Sie richtet sich an Personen, die Skripte pflegen. Die Bezeichnungen sind die der deutschen
Oberfläche. Einrichtung und Lizenz des Grundmoduls stehen in der [Einrichtungsanleitung](../../erste-schritte/01-overview.md).

Der Knopf **?** im Skript-Formular und in der Leiste des Ablauf-Editors öffnet diese Anleitung in einem neuen
Browser-Tab. Die Online-Fassung steht unter <https://docs.wissen-beratung.de/wb-voip/19/scripts/>.

## Begriffe

- **Gesprächsskript:** führt Agenten durch ein Gespräch. Der Inhalt liegt in Fassungen.
- **Fassung:** ein Stand des Skripts. Zustand **Entwurf**, **Veröffentlicht** oder **Alt**. Je Skript gibt es höchstens
  einen Entwurf und eine veröffentlichte Fassung.
- **Schritt:** ein Abschnitt des Gesprächs mit vorzulesendem Text, Fragen und Übergängen.
- **Frage:** wird im Schritt gestellt. Die Antwort wird gespeichert und kann in ein Feld der Verkaufschance oder des
  Kontakts geschrieben werden.
- **Übergang:** führt zum nächsten Schritt, als Knopf oder automatisch über eine Bedingung.
- **Einwand:** ein Einwand des Gesprächspartners mit einer vorgeschlagenen Antwort. Einwände stehen in jedem Schritt zur
  Verfügung.

## Voraussetzungen und Rechte

- Das Modul braucht `wb_voip_crm` (CRM-Anbindung).
- Gesprächsskripte haben eine eigene Lizenz: Nötig sind gültige Lizenzen für die Produkte `VOIP` und `VSKR`. Ohne
  gültige Lizenz, oder wenn das Paket weniger Benutzer erlaubt, als die Datenbank aktive interne Benutzer hat, lassen
  sich weder Skripte starten noch der Ablauf-Editor und der Test öffnen. Ein bereits begonnener Lauf lässt sich
  beenden (Weiter, Zurück, Einwände). Die Einwand-Auswertung ist an keine Lizenz gebunden.

| Aufgabe | WB VoIP / Benutzer | WB VoIP Skripte / Bearbeiter | WB VoIP / Administrator |
|---|---|---|---|
| Veröffentlichte Skripte im Gespräch ausführen | ja | ja | nur mit Gruppe „WB VoIP / Benutzer“ |
| Entwürfe sehen | nein | ja | nur als Bearbeiter |
| Skripte anlegen, bearbeiten, veröffentlichen | nein | ja | nur als Bearbeiter |
| Einwand-Auswertung lesen | nein | ja | ja |
| Anruf-Button „Gesprächsskript“ einrichten | nein | nein | ja |
| Eigene Skriptläufe sehen | ja | ja | ja |
| Skriptläufe anderer Agenten sehen | nein | nein | nein |

- Die Gruppe **WB VoIP Skripte / Bearbeiter** schließt „WB VoIP / Benutzer“ ein.
- Bei mehreren Unternehmen sieht jeder nur Skripte der Unternehmen, für die er freigeschaltet ist.
- Antworten tragen Agent und Datum. Eine Auswertung je Agent wäre damit möglich. In Deutschland ist das eine technische
  Leistungskontrolle und braucht die Zustimmung des Betriebsrats (§ 87 Abs. 1 Nr. 6 BetrVG). Klären Sie das vor dem
  Einsatz.

## Wo Sie Skripte und Einwände finden

- **Gesprächsskripte › Gesprächsskripte:** Liste aller Skripte (nur Bearbeiter).
- **Einstellungen › Technisch › WB VoIP › Gesprächsskripte:** dieselbe Liste für Bearbeiter, die Zugang zu den
  Einstellungen haben.
- **Gesprächsskripte › Auswertung › Einwände:** Einwand-Auswertung (Bearbeiter und WB-VoIP-Administratoren).
- Einwände haben kein eigenes Menü. Sie gehören zu einer Fassung und werden im Ablauf-Editor gepflegt ([Einwände](04-objections.md)).

## Seiten

- [Skript anlegen](02-create-script.md)
- [Der Ablauf-Editor](03-flow-editor.md)
- [Einwände](04-objections.md)
- [Testen und veröffentlichen](05-test-publish.md)
- [Skript im Gespräch](06-during-call.md)
- [Gesprächsdaten an Verkaufschance und Kontakt](07-call-data.md)
- [Einwand-Auswertung](08-objection-report.md)
- [Tipps, Meldungen und Grenzen](09-tips-messages.md)
