---
id: "setup"
slug: "/wb-voip-transkript/setup"
title: "Rechte und Einrichtung"
sidebar_label: "Rechte und Einrichtung"
sidebar_position: 2
---

# Rechte und Einrichtung

## Rechte

Recht „WB VoIP Transkripte“ im Benutzerformular (Kategorie Produktivität):

- **Benutzer** (`group_wb_voip_transkript_user`, schließt den VoIP-Benutzer ein): sieht und verwaltet nur eigene
  Aufträge. **Aufnehmen darf er erst mit Freigabe**: Ein Transkript-Manager setzt unter Transkripte › **Freigaben**
  „Gesprächsaufnahme freigegeben“ und das Datum der Einweisung („Eingewiesen am“). Ohne Freigabe ist keine Aufnahme möglich („Die
  Gesprächsaufnahme ist für Sie nicht eingerichtet.“).
- **Manager** (`group_wb_voip_transkript_manager`): Hauptmenü **Transkripte** mit Anbietern, allen Aufträgen,
  Einwilligungsnachweisen, Freigaben und Einstellungen der erlaubten Firmen; Auskunft und Löschung am Kontakt. `admin`
  und der Systembenutzer werden bei der Installation Manager.
- **API-Schlüssel der Anbieter** setzt nur die **Systemverwaltung** (Gruppe „Administration: Einstellungen“). Gespeichert
  wird er nur als Fernet-Chiffrat mit `WB_VOIP_FERNET_KEY` ([Server-Schlüssel](../../erste-schritte/05-server-key.md)); angezeigt wird er nie wieder. Ändert ein
  Transkript-Manager ohne Systemrecht bei einem Anbieter mit Schlüssel das Ziel (Adapter, Basis-URL, Region oder
  Claude-Weg), **entfernt Odoo den gespeicherten Schlüssel und das Webhook-Token**; die Systemverwaltung trägt den Schlüssel
  danach neu ein. So kann niemand den Schlüssel per „Verbindung testen“ an eine eigene Adresse schicken.

## Einrichtung in fünf Schritten

1. **Anbieter anlegen** (Transkripte › Anbieter): je Firma mindestens einen für die *Transkription* und einen für die
   *Zusammenfassung*, je Art einen als „Standard“. Die Systemverwaltung trägt den API-Schlüssel ein, danach
   „Verbindung testen“.

   ![Liste der Transkript-Anbieter](img/wb_voip_transkript-anbieter.png)

2. **Einstellungen** (Transkripte › Einstellungen, je Firma):
   - Pflichtangaben: „AVV abgeschlossen“ (Art. 28 DSGVO), „DSFA durchgeführt“ (Art. 35 DSGVO), „Betriebsrat“
     (Betriebsvereinbarung geschlossen oder kein Betriebsrat), „Adresse der Datenschutzhinweise“ (`https://`). Odoo
     speichert zu jedem Häkchen Datum und Benutzer. **Fehlt eine Angabe, ist keine Aufnahme möglich.**
   - Ansagetext (Platzhalter `{company}`, `{privacy_url}`; vorbelegt in Deutsch und Englisch), optional als Audiodatei,
     die ins Gespräch gespielt wird. Jede Änderung erhöht die Fassung, die jeder Nachweis speichert.
   - „Gespräche können besondere Kategorien enthalten“ (Art. 9 DSGVO, z. B. Gesundheitsdaten): Die Ansage fragt dann
     ausdrücklich nach.
   - Fristen: „Ton löschen nach (Stunden)“ (Standard 24, höchstens 72), „Transkripte aufbewahren (Monate)“ (Standard =
     Löschfrist der Anrufdaten, `0` = nie), „Längste Aufnahme (Minuten)“ (Standard 90; der Anbieter kann weniger
     erlauben, Voxtral 60).
   - „Aufgaben automatisch anlegen“ (Standard aus: Aufgaben werden nur vorgeschlagen), Fachwörterbuch (ein Begriff je
     Zeile, nur an Anbieter, die es unterstützen), Standard-Anbieter.

   ![Transkript-Einstellungen der Firma mit Pflichtangaben, Ansage und Fristen](img/wb_voip_transkript-einstellungen.png)

3. **Benutzer freigeben** (Transkripte › Freigaben) nach der Einweisung.

   ![Freigaben der Gesprächsaufnahme je Benutzer](img/wb_voip_transkript-freigaben.png)

4. **Einwilligung am Kontakt** (Reiter „Gesprächsaufnahme“, nur Transkript-Manager ändern sie): „Nachfragen“ (Standard),
   „Schriftlich“ (mit Datum und optional Dokument) oder „Abgelehnt“. „Abgelehnt“ stoppt laufende Aufnahmen des Kontakts.
   Gibt es noch Aufnahmen oder Zusammenfassungen, fragt Odoo, ob sie ebenfalls gelöscht werden sollen (Hinweis im Reiter,
   Knopf „Gesprächsaufzeichnungen löschen“; gelöscht wird wie bei der Löschung am Kontakt, auch beim Anbieter, die
   Einwilligungsnachweise bleiben).

   ![Kontakt mit Reiter Gesprächsaufnahme und den Knöpfen für Export und Löschung](img/wb_voip_transkript-kontakt.png)

5. **Server prüfen**: Zeitlimit für Crons ([Betrieb](05-operation.md)), Firewall für ausgehende Verbindungen zum Anbieter.
