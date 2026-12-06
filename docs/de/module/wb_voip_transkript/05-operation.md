---
id: "operation"
slug: "/wb-voip-transkript/operation"
title: "Betrieb und Browser"
sidebar_label: "Betrieb und Browser"
sidebar_position: 5
---

# Betrieb und Browser

## Betrieb

- **Zeitlimit der Crons.** Transkription und Zusammenfassung laufen synchron im Cron: Voxtral bis **600 Sekunden je
  Spur** (zwei Spuren nacheinander), Whisper bis 300 Sekunden je Spur, die Zusammenfassung bis 120 Sekunden. Im
  Mehrprozessbetrieb (`workers` > 0) beendet Odoo einen Cron nach `limit_time_real_cron` (Standard `-1` = wie
  `limit_time_real`, oft 120 Sekunden). Setzen Sie in der `odoo.conf` mindestens `limit_time_real_cron = 1500` (Voxtral)
  bzw. `700` (Whisper). Sonst bricht Odoo den Aufruf ab, der Auftrag wird wiederholt und **jeder Versuch kostet beim
  Anbieter**. Die Werte gelten unter der Annahme, dass die Zusammenfassung ein eigener Cron-Schritt ist (so im Modul)
  und ein Lauf einen Auftrag bearbeitet; verarbeitet ein Lauf mehrere Aufträge nacheinander, entsprechend höher
  setzen.
- **Ausgehende Verbindungen** nur per HTTPS zu den Endpunkten der gewählten Anbieter; Weiterleitungen folgt Odoo nicht.
- **Ratenbegrenzung des Webhooks** (20 Aufrufe je IP und Minute) zählt je Odoo-Prozess im Speicher: Bei mehreren Workern
  ist die Grenze entsprechend höher, nach 10 000 gespeicherten Adressen beginnt die Zählung neu. Für eine harte Grenze
  begrenzen Sie die Route `/wb_voip_transkript/hook/` zusätzlich im Reverse Proxy.
- **Verwaiste Kopien beim Anbieter.** Bricht das Senden nach der Übertragung ab (z. B. Zeitüberschreitung vor der
  Antwort), sendet Odoo beim nächsten Versuch erneut. Der Anbieter kann dann eine zweite Kopie haben, die Odoo nicht kennt
  (Sally: im Konto sichtbar). Prüfen Sie bei Sally gelegentlich, ob Aufnahmen ohne Auftrag in Odoo liegen, und löschen Sie
  sie dort.
- **Neuer `WB_VOIP_FERNET_KEY`** macht API-Schlüssel und Webhook-Token unlesbar: Schlüssel neu eintragen; zu Sally siehe
  [Anbieter](04-providers.md).
- **Löschen im Dateispeicher.** Odoo entfernt gelöschte Anhänge (Ton, Transkripte) erst beim nächsten Aufräumen des
  Dateispeichers (Garbage Collection, täglicher Lauf) von der Platte; bis dahin liegen die Dateien noch im Filestore.
  Datensicherungen enthalten gelöschte Daten bis zum Ablauf ihrer eigenen Aufbewahrung.

## Browser

Aufnahme und Diktat brauchen `MediaRecorder` mit `audio/webm;codecs=opus` und Zugriff auf das Mikrofon (HTTPS). Chrome,
Edge und Firefox (aktuelle Fassungen) unterstützen das; Safari ist nicht geprüft. Unterstützt der Browser das Format
nicht, startet die Aufnahme nicht und das Softphone meldet „Dieser Browser kann keinen Ton aufnehmen.“ Stand der
Prüfung siehe [Kompatibilität](../../hilfe/02-compatibility.md).
