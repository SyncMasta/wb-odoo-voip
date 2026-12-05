---
id: "update-notes"
slug: "/update-notes"
title: "Update-Hinweise"
sidebar_label: "Update-Hinweise"
sidebar_position: 3
---

# Update-Hinweise

## Update von `wb_voip_ansitel` 19.0.2.x auf 19.0.3.0.0

Mit 19.0.3.0.0 zieht der neutrale Teil nach `wb_voip_anlagen` um. Beim Aktualisieren von `wb_voip_ansitel` wird
`wb_voip_anlagen` als neue Abhängigkeit zuerst installiert; dessen `pre_init_hook` übernimmt den Bestand (Tasten, Geräte,
Nebenstellen, Tastenleiste, „Mein Handy“, Stand des Abgleichs, Anrufe, Parameter), setzt den Typ der Anlage auf „Ansitel“ und
stellt Tasten und Cron wieder her. Daten gehen dabei nicht verloren.

| bisher (bis 19.0.2.x) | jetzt |
|---|---|
| `ansitel_aktiv` (Anlage) | `adapter_aktiv` |
| `ansitel_cdr_stand`, `ansitel_cdr_ab` | `abgleich_stand`, `abgleich_ab` |
| `ansitel_geraet_ids` | `geraet_ids` |
| `ansitel_interne_ziele` | `interne_ziele` |
| `wb_voip_ansitel_nebenstelle` (Benutzer) | `wb_voip_nebenstelle` |
| `wb_voip_ansitel_tastenleiste` (Benutzer) | `wb_voip_tastenleiste` |
| `wb_voip_cdr_linkedid` (Anruf) | `wb_voip_abgleich_gruppe` |
| Systemparameter `wb_voip_ansitel.ausland_erlaubt` | `wb_voip_anlagen.ausland_erlaubt` |
| Cron „WB VoIP Ansitel: Abgleich mit der Anrufliste“ | „WB VoIP: Abgleich mit der Anrufliste“ |

Die **alten Feldnamen** (`ansitel_aktiv`, `ansitel_cdr_stand`, `ansitel_cdr_ab`, `ansitel_geraet_ids`,
`ansitel_interne_ziele`, `wb_voip_ansitel_nebenstelle`, `wb_voip_ansitel_tastenleiste`, `wb_voip_cdr_linkedid` am Anruf) **entfielen mit
`wb_voip_ansitel` 19.0.4.0.0** (vorher leiteten sie auf die neuen weiter). Das Update stellt gespeicherte Filter,
Exportvorlagen, Fensteraktionen und Datensatzregeln auf die neuen Namen um; Kundenansichten (ohne XML-ID) werden mitumgestellt, ebenso Standardwerte (`ir.default`), Aktionen „Datensatz
aktualisieren“ (Feld und Pfad), Auslösefelder und Filterdomänen von Automationen sowie `related`/`depends` manueller Felder;
Python-Code (Serveraktionen, `compute`) wird **nicht** umgeschrieben und nur mit seinen IDs im Log genannt; was sich nicht
zuordnen lässt, steht im Log, nichts fällt still weg. Serveraktionen mit Python-Code werden nur im
Log genannt (`wb_voip_ansitel 19.0.4.0.0 ... server actions with code`), sie und eigene Skripte sind von Hand
anzupassen. Zum Einschalten der Schnittstelle den Typ „Ansitel“ und `adapter_aktiv` setzen.

**Vorgehen beim Update:** Odoo-Server und Crons vor dem `-u` anhalten und das Update ohne Pause ausführen, den Server danach
sofort neu starten (sonst läuft alter Code gegen umbenannte Spalten; ein laufender Cron kann die Installation mit einem
Serialisierungsfehler abbrechen, dann ist nichts geschrieben, und der Lauf wird wiederholt). Zuvor sichern (Datenbank, Code,
Dateispeicher); `wb_voip` und `wb_voip_ansitel` gemeinsam aktualisieren, weitere installierte `wb_voip_*`-Module in die
Liste der `-u`-Module. Der Rückweg ist nur die Wiederherstellung der Sicherung mit altem Code; ein `-u` mit altem Code
macht die Umbenennungen nicht rückgängig.
