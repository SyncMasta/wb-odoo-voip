---
id: "check-pbx"
slug: "/wb-voip/check-pbx"
title: "Anlage prüfen (Selbsttest)"
sidebar_label: "Anlage prüfen (Selbsttest)"
sidebar_position: 4
---

# Anlage prüfen (Selbsttest)

Der Knopf **Anlage prüfen** im Formular der Anlage prüft die Verbindung aus dem Browser heraus. Er erscheint nur für
VoIP-Administratoren, die selbst eine Nebenstelle an dieser Anlage haben, und muss im Tab laufen, der das Telefon hält.
Auf der Seite „Prüfung starten“ drücken; die Prüfung dauert etwa 15 Sekunden und zeigt vier Punkte:

1. an der Anlage registriert;
2. Prüfanruf auf die Prüfnummer binnen 10 s angenommen;
3. Ton binnen 5 s empfangen;
4. DTMF „1“ gesendet.

![Selbsttest der Telefonanlage mit vier grünen Prüfpunkten](img/wb_voip-selbsttest.png)

- **Prüfnummer:** Empfohlen ist eine Ansage der Anlage (Playback): Sie sendet Ton, ohne dass jemand spricht. Bei einem
  Echo-Test bitte etwas sagen, sobald der Anruf angenommen ist.
- Punkt 3 ist eine Schätzung: Er misst nur, ob der Pegel der Empfangsspur eine Schwelle (etwa −46 dBFS) überschreitet,
  nicht die Sprachqualität.
- Punkt 4 bestätigt nur den Versand auf SIP-Ebene (RTP-Ton vom Browser angenommen bzw. SIP INFO mit 2xx beantwortet),
  nicht, dass die Anlage die Ziffer erkannt hat.
- Während der Prüfung werden eingehende Anrufe abgewiesen (480) und erscheinen als verpasst.
- Das Ergebnis steht an der Anlage im Reiter „Prüfungen“: Benutzer, Zeitpunkt, die vier Punkte, Meldung und die
  Browser-Kennung (User-Agent, höchstens 200 Zeichen). Lesen dürfen VoIP-Administratoren, löschen nur die
  Systemverwaltung.

![Gespeicherte Selbsttest-Ergebnisse an der Anlage](img/wb_voip-anlage-pruefungen.png)
