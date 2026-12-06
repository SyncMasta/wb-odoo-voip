---
id: "license"
slug: "/license"
title: "Lizenz aktivieren"
sidebar_label: "Lizenz aktivieren"
sidebar_position: 4
---

# Lizenz aktivieren

`wb_voip` prüft über `wb_license_client` die Lizenz für den Produktcode `VOIP`. Aktivieren (nur Systemverwaltung):

1. Einstellungen › **WB Lizenzen** › **Lizenz aktivieren**.
2. Produktcode `VOIP`, Lizenzschlüssel (Format `WB-XXXX-…`) und Aktivierungs-Code (25 Zeichen in 5er-Gruppen, aus dem
   Portal-Download) eintragen. Das API-Secret (`WBS-…`) ist optional und kommt mit dem Schlüssel, falls eines
   ausgegeben wurde. Die Pflichtbestätigungen (EULA, AGB, Datenschutzhinweis) setzen und bestätigen.
3. Unter **Lizenz-Status** prüfen, dass die Lizenz „aktiv“ ist. Ein täglicher Lauf gleicht sie mit dem Lizenzserver
   ab; ist der Server kurz nicht erreichbar, gilt die Lizenz zunächst weiter.

Testsysteme (eine Datenbank, die nicht die lizenzierte Produktivinstanz ist) laufen zeitlich begrenzt zur Probe; danach
braucht die Datenbank eine DEV-Lizenz, und eine kopierte Datenbank sollte neutralisiert werden. Nach einem Umzug auf eine
andere Domain oder Datenbank beantragt man unter **Migration beantragen** die Umstellung. Fragen zur Lizenz:
support@wissen-beratung.de.

Ohne gültige Lizenz zeigt das Softphone „Lizenz fehlt oder abgelaufen“. Anrufen und Anmelden an der Anlage sind dann
gesperrt; Listen, Formulare und bereits erfasste Protokolle bleiben les- und bearbeitbar.

## Benutzergrenze

Lizenziert werden alle aktiven internen Odoo-Benutzer, auch solche ohne Telefon. Nicht mit zählen
Portal- und öffentliche Benutzer, archivierte Benutzer und der Systembenutzer (`__system__`/OdooBot). Hat die Datenbank
mehr aktive interne Benutzer, als das Paket erlaubt, ist alles Neue gesperrt wie ohne Lizenz: Anrufe beginnen oder
annehmen, Schnelltasten schalten, Skripte starten, Leads holen. Begonnenes lässt sich beenden: laufende Gespräche
weiterführen und auflegen, Protokoll und Notiz speichern, Anrufer zuordnen und Vorgang setzen (bis 24 Stunden nach dem
Ende des Anrufs), im laufenden Skript weiter- und zurückblättern, ein Kampagnen-Ergebnis buchen oder einen gehaltenen
Lead freigeben. Nach dem letzten Gespräch meldet sich das Softphone ab und zeigt „Lizenzpaket zu klein“. Administratoren
(Gruppe Einstellungen) sehen die Zahlen („Ihr Paket „WB VoIP“ erlaubt 5 Benutzer, diese Datenbank hat 6 aktive Benutzer.
Bitte Lizenz erweitern.“), alle anderen „Ihr WB-VoIP-Lizenzpaket ist zu klein. Bitte informieren Sie Ihren
Administrator.“ Fehlt die Lizenz oder ist sie abgelaufen, gilt diese Ausnahme nicht. Dasselbe gilt für die
Zusatzlizenzen `VSKR` (Gesprächsskripte), `VKMP` (Anruflisten) und `VTRS` (Gesprächsaufnahme und Transkription). Das Anlegen von Benutzern bleibt immer möglich;
überschreitet ein neuer, reaktivierter oder vom Portal- zum internen Benutzer gewechselter Benutzer (auch über das
Gruppenformular) eine installierte WB-VoIP-Lizenz, erscheint ein Hinweis. Er nutzt den zuletzt gespeicherten Lizenzstand
und fragt den Lizenzserver nicht ab. Den Stand zeigt Einstellungen › WB VoIP › **Lizenzierte Benutzer**. Abhilfe: Lizenz
erweitern oder nicht mehr benötigte Benutzer archivieren.
