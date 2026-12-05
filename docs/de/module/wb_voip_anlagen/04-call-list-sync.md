---
id: "call-list-sync"
slug: "/wb-voip-anlagen/call-list-sync"
title: "Abgleich mit der Anrufliste"
sidebar_label: "Abgleich mit der Anrufliste"
sidebar_position: 4
---

# Abgleich mit der Anrufliste

Der Cron „WB VoIP: Abgleich mit der Anrufliste“ läuft alle 5 Minuten je aktiver Anlage mit Adapter, der die Anrufliste liefert (Ansitel: mit Token; Asterisk/FreePBX: siehe [Einrichtung in Odoo](../wb_voip_asterisk/03-setup-odoo.md)), und liest die
Anrufliste (`getcdr`, höchstens 1000 Zeilen je Abruf). So erscheinen auch Anrufe, die Odoo nicht gesehen hat (Odoo war
geschlossen), und Anrufe, die an einem Tischtelefon oder per Weiterleitung angenommen wurden („anderswo angenommen“ mit
Gerät und Dauer).

Die Anrufliste ist maßgeblich: Ein Anruf, den nur der Browser als „anderswo angenommen“ gemeldet hat (CANCEL mit
Reason-Header, ohne Gerät und ohne Kollegen), den laut Anrufliste aber niemand angenommen hat, wird „verpasst“ (Protokoll
„nicht erreicht“, Rückruf-Aktivität, Eintrag in „Verpasst“). Nennt die Anrufliste ein Gerät oder einen Kollegen, bleibt
er „anderswo angenommen“.

Warteschlangen (ab `wb_voip_ansitel` 19.0.2.0.4, Ansitel): Nimmt ein Mitglied an, steht der Anruf bei den anderen Mitgliedern als
„anderswo angenommen“ mit Gerät (kein „verpasst“, keine Rückruf-Aktivität). Hat kein Mitglied angenommen (Anrufer legt
auf, Anrufbeantworter), bleibt er „verpasst“.

- Fenster: von = Stand − 4 Stunden, bis = jetzt − 60 Sekunden, höchstens 6 Stunden je Lauf; der erste Lauf liest die
  letzten 30 Minuten.
- Der Abgleich läuft auch ohne gültige Lizenz (er liest nur und schaltet nichts an der Anlage).
- Grenzen: Liefert die Anlage mehr als 50 Seiten je Abruf, wird das Fenster halbiert; reicht das nicht, wird dieses
  Stück übersprungen (Fehler im Log, Anrufe fehlen dann). Die doppelte Stunde im Herbst berücksichtigt nur die Zuordnung zu
  Softphone-Anrufen. Eine Handy-Mailbox hinter einer Weiterleitung zählt als Weiterleitung. Der Team-Status der Tischtelefone
  kommt nicht von der Anlage und fehlt daher.
- Datenschutz: importiert werden Zeitpunkt, Dauer, Gerät und Gegennummer (auch unbekannter Nummern, ohne Zuordnung). Es
  gilt die Löschfrist aus [Team-Übersicht, Datenschutz und Betriebsrat](../wb_voip/09-team-privacy.md). Beschäftigte sind zu informieren (Art. 13 DSGVO), die Mitbestimmung ist zu beachten
  (§ 87 Abs. 1 Nr. 6 BetrVG).
- Neue Anlagen: Nach dem Einrichten die ersten Läufe beobachten; Fehler stehen im Odoo-Log (nur Kennungen und
  Fehlertypen, nie Token oder URL).
