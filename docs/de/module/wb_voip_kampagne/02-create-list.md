---
id: "create-list"
slug: "/wb-voip-kampagne/create-list"
title: "Liste anlegen"
sidebar_label: "Liste anlegen"
sidebar_position: 2
---

# Liste anlegen

1. Menü **Anruflisten › Konfiguration › Anruflisten › Neu**. Name, Firma, optional Gesprächsskript und Verwalter.
2. **Modus:** *Preview* zeigt den Lead und wartet auf „Anrufen“. *Power* startet nach jedem Ergebnis einen Countdown
   (Nachbearbeitungszeit, Standard 15 s) und wählt dann den nächsten Lead selbst.
3. Reiter **Quelle:** Filter auf Vorgänge (Domain-Editor). Passende Vorgänge werden regelmäßig als Einträge übernommen,
   „Filter jetzt abgleichen“ stößt es an. Einträge lassen sich auch von Hand hinzufügen und entfernen.
4. Reiter **Agenten:** Benutzer und/oder Verkaufsteams.
5. Reiter **Anrufregeln:** Anruftage und -zeiten in der Zeitzone der Firma (Standard Mo bis Fr, 09:00 bis 20:00),
   höchste Zahl der Versuche (Standard 5), Sperrfrist der Liste (Standard 3 Tage, je Ergebnis überschreibbar, z. B.
   besetzt 30 Minuten) und die Einwilligungsarten, die zum Wählen reichen (Standard: nur „Ausdrückliche Einwilligung“).
   Unter „Bei Ausschöpfung“ lassen sich eine Phase und Tags setzen, wenn alle Versuche verbraucht sind.
6. Reiter **Abschlusscodes:** je Code ein Grundergebnis (erreicht, nicht erreicht, Mailbox, besetzt, falsche Nummer) und
   eine Folge: zurück in den Topf, Rückruf, nächste Phase (löst die Verkäuferzuordnung aus), als verloren markieren,
   nicht mehr anrufen oder aus der Liste entfernen. Rückrufe bleiben beim Agenten (mit einer Aktivität, die mit der
   Buchung des Rückrufs erledigt ist); ist einer einen Werktag (Mo bis Fr) überfällig, geht er zurück in den Topf, und
   seine Aktivität wird gelöscht.
7. Ein Lead wird immer nur an **einen** Agenten gegeben und beim Holen kurz gesperrt (10 Minuten ohne Aktion, solange
   die Karte offen ist, erneuert der Arbeitsplatz die Sperre alle 4 Minuten). Unmittelbar vor dem Wählen fragt der
   Arbeitsplatz beim Server, ob der Agent den Lead noch hält und anrufen darf; sonst und bei laufendem Anruf wählt er
   nicht. Läuft die Lizenz während eines Gesprächs ab, lässt sich das Ergebnis nicht buchen; die Sperre endet dann mit
   dem Cron nach höchstens 10 Minuten.

![Formular einer Anrufliste](img/wb_voip_kampagne-liste.png)

## Power und Überspringen

Power holt den nächsten Lead schon zu Beginn des Countdowns, damit Karte und „Überspringen“
bereitstehen. Pause, ein verdeckter Tab, ein eingehender Anruf oder das Verlassen des Arbeitsplatzes geben den Lead
sofort frei. „Überspringen“ in der Preview fragt keinen Grund ab (Freitext würde sonst am Vorgang landen). Ein
freigegebener oder übersprungener Eintrag ruht 10 Minuten, damit er nicht sofort wieder kommt. Das Telefon läuft nur im
Telefon-Tab; in anderen Tabs weist der Arbeitsplatz darauf hin.

## Arbeitsplatz-Varianten

A: Vollbild (Menü „Anruflisten“), B: Reiter „Listen“ im Softphone (die Vorschau ist
eingeklappt), C: Leiste am Vorgangsformular (die Leiste kann von selbst zum nächsten Lead wechseln). Jeder Benutzer wählt
unter „Meine Präferenzen › Telefonie“, den Firmenstandard stellen **nur Administratoren** unter Einstellungen › **WB
VoIP** › „Anruflisten“ ein (Standard: Vollbild). Eine Änderung wirkt erst nach dem Neuladen der Seite.

![Arbeitsplatz für Anruflisten](img/wb_voip_kampagne-arbeitsplatz.png)
