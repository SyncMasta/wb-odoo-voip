---
id: "webhook"
slug: "/wb-voip-kampagne/webhook"
title: "Webhook (Beispiel Meta Lead Ads über Zapier oder Make)"
sidebar_label: "Webhook"
sidebar_position: 4
---

# Webhook (Beispiel Meta Lead Ads über Zapier oder Make)

Im Reiter **Webhook** der Liste „Webhook-URL erzeugen“, die URL sofort kopieren (sie wird nur einmal angezeigt, Odoo
speichert nur einen Hash) und „Webhook aktiv“ setzen. Die URL hat die Form `https://<ihr-odoo>/wb_voip/kampagne/eingang/<Geheimnis>`.

- **Die URL enthält das Geheimnis: behandeln Sie sie wie ein Passwort.** Das Zugriffsprotokoll von Odoo zeigt den Pfad
  maskiert (`/wb_voip/kampagne/eingang/***`), Protokolle des Absenders oder eines Proxys vor Odoo nicht. Taucht sie
  irgendwo auf, erzeugen Sie mit „Neue Webhook-URL erzeugen“ eine neue; die alte gilt dann nicht mehr.
- Angenommen werden nur `POST` mit JSON (`application/json`) oder Formular (`application/x-www-form-urlencoded`);
  `multipart/form-data` wird mit 400 abgelehnt. Antwort immer nur `{"ok": true}` oder `{"ok": false}` mit Status 200, 400,
  404, 413, 429 oder 500, nie mit Details. Grenzen: 64 KiB je Anfrage, 200 Felder, 60 Anfragen je Minute und Liste, 20 je
  Minute und IP. Steuerzeichen (außer Tabulator und Zeilenumbruch) und einzelne UTF-16-Surrogates werden aus Feldnamen
  und Werten entfernt.
- Es braucht mindestens Rufnummer oder E-Mail-Adresse, sonst 400.

Einrichtung in Zapier („Webhooks by Zapier › POST“) oder Make („HTTP › Make a request“), Auslöser „Neuer Lead“ von
Facebook Lead Ads, Nutzdaten als **JSON**:

| Feld im Webhook | Inhalt aus dem Lead |
|---|---|
| `id` | Lead-ID von Meta (Idempotenzschlüssel) |
| `name` | vollständiger Name |
| `telefon` | Rufnummer |
| `email` | E-Mail-Adresse |
| `firma` | Firmenname (falls das Formular ihn abfragt) |
| `einwilligung_text` | Einwilligungstext des Formulars, **Wort für Wort** |
| `einwilligung_art` | `ausdruecklich`, wenn das Formular die Einwilligung ausdrücklich abfragt |
| `einwilligung_zeit` | Zeitpunkt der Einreichung (ISO 8601 oder Unix-Sekunden) |
| `utm_source`, `utm_campaign` | z. B. `meta` und der Kampagnenname |

## Feldzuordnung

Ohne Zuordnung gilt ein Eingangsfeld, das den Namen des Ziels trägt (`vorname`, `nachname`, `name`,
`telefon`, `email`, `firma`, `einwilligung_art`, `einwilligung_text`, `einwilligung_zeit`, `utm_source`, `utm_campaign`,
`notiz`). Heißen die Felder bei Ihnen anders (z. B. `full_name`, `phone_number`), tragen Sie unter „Feldzuordnung des
Webhooks“ je Zeile Eingangsfeld und Ziel ein. Die Notiz und Felder ohne Ziel landen unter „Angaben aus dem Webhook“ am
Vorgang: lesbar nur für Verwalter, auf der Karte für den Agenten, der den Lead gerade hält; übergibt ein Abschlusscode den
Lead an einen Verkäufer, werden sie an die Beschreibung angehängt (sie können besondere Kategorien enthalten, und Vorgänge
ohne Verkäufer sehen alle Agenten). Hat der Vorgang schon einen Verkäufer, gehen sie direkt in die Beschreibung.

## Antworten im Gesprächsskript vorbelegen

Hat die Liste ein Gesprächsskript, belegt ein Eingangsfeld mit dem Ziel **Skript-Frage** und dem **Frage-Schlüssel** einer
Frage dieses Skripts deren Antwort vor (z. B. `budget_eur` → `budget`). Das geht nur mit einer solchen Zeile, nie automatisch über gleiche
Namen. Der Wert steht außerdem wie bisher unter „Angaben aus dem Webhook“.

- Startet der Agent, der den Lead gerade hält, das Skript der Liste, steht der Wert als Vorschlag in der Frage, gekennzeichnet mit
  **Aus der Anfrage**. Gespeichert wird erst, wenn er **Weiter** drückt; er kann den Vorschlag vorher ändern oder leeren.
- Der Wert wird je Fragetyp umgewandelt: Ja/Nein (`ja`, `j`, `x`, `wahr`, `yes`, `y`, `true`, `1` bzw. `nein`, `n`, `falsch`, `no`, `false`, `0`), Zahl (`12`, `1,5`; `5.000` ist
  mehrdeutig und wird nicht übernommen), Datum (`2027-07-04` oder `4.7.2027`), Auswahl über den Text der Option,
  Mehrfachauswahl getrennt mit `,`, `;`, `|` oder Zeilenumbruch. Ein falsch geschriebener Frage-Schlüssel
  belegt nichts vor, prüfen Sie ihn gegen das Skript. Was nicht passt, entfällt.
- Fragen zu besonderen Kategorien (Art. 9 DSGVO) werden nie vorbelegt.
- Die Vorschläge gehen beim ersten Skript-Start in den Lauf über und sind dann am Eintrag gelöscht; ebenso beim Entfernen
  aus der Liste, bei Übergabe an den Verkäufer und wenn der Vorgang gewonnen oder verloren ist. Eine neue Anfrage
  derselben Person ersetzt sie je Frage. Im laufenden Skript bleiben noch nicht beantwortete Vorschläge bis zum Ende des
  Laufs (höchstens 4 Stunden).

## Einwilligung mitschicken

Schicken Sie den **Einwilligungstext des Formulars** mit jedem Lead mit: Er ist Ihr Nachweis.
`einwilligung_art` nimmt nur `ausdruecklich`, `bestandskunde` oder `b2b_mutmasslich`; fehlt sie oder ist sie ungültig,
gilt „Einwilligung ohne Angabe“ der Liste (Standard „Keine“, dann wird der Lead nicht angerufen).

## Idempotenz und Dubletten

- Senden Sie den Kopf `Idempotency-Key` oder das Feld `id` (höchstens 128 Zeichen): Ein wiederholter Schlüssel legt nichts
  Neues an. Schlüssel werden **30 Tage** gemerkt, so lange wie das Eingangsprotokoll (Anruflisten › Konfiguration ›
  Webhook-Eingang) aufbewahrt wird.
- **Kontakte werden nie geändert.** Ein Kontakt wird über Rufnummer oder E-Mail-Adresse gefunden und nur verknüpft. Passt die
  E-Mail-Adresse, die Rufnummer aber nicht, entsteht der Vorgang ohne Kontakt mit dem Hinweis „Möglicherweise doppelter
  Kontakt.“; ein Verwalter verknüpft ihn von Hand.
- Reicht jemand erneut ein, dessen Vorgang noch auf der Liste steht, wird nur eine Notiz angehängt (und eine neue gültige
  Einwilligung übernommen). Ist sein Eintrag **ausgeschöpft** und bringt die Einreichung eine gültige Einwilligung außer
  „Keine“, wird er wieder geöffnet (offen, Versuche auf null, ohne Sperrfrist der Nummer). Ein Vorgang, dessen Eintrag aus
  der Liste **entfernt** wurde, wird **nicht** wieder geöffnet: Es kommt nur eine Notiz hinzu, der Verwalter entscheidet.
- Gleichzeitige Einreichungen derselben Person ohne Idempotenzschlüssel: Solange eine verarbeitet wird (je Liste und
  Rufnummer oder E-Mail), wiederholt Odoo die andere automatisch (ganze Anfrage, bis zu fünf Versuche mit wachsenden
  Pausen); der Wiederholungslauf findet den ersten Vorgang. Eine kleine Lücke bleibt: Eine Einreichung, die kurz vor dem
  Ende der ersten begonnen hat, kann noch einen zweiten Vorgang anlegen. Wo das Werkzeug Einreichungen wiederholt, einen
  Idempotenzschlüssel mitsenden (Kopfzeile `Idempotency-Key` oder Feld `id`).
