---
id: "providers"
slug: "/wb-voip-transkript/providers"
title: "Anbieter"
sidebar_label: "Anbieter"
sidebar_position: 4
---

# Anbieter

| Adapter | Art | Ablauf | Region | Hinweise |
|---|---|---|---|---|
| Mistral Voxtral | Transkription | synchron je Spur | Region `EU` → `api.eu.mistral.ai`, sonst `api.mistral.ai` | Fachwörterbuch; höchstens 60 Minuten je Aufnahme |
| Whisper (eigener Server) | Transkription | synchron je Spur | eigener Server | OpenAI-kompatible Schnittstelle, Vertrag unten |
| Sally.io | Transkription mit Zusammenfassung und Aufgaben | Upload, Webhook und Abruf | laut Anbieter Rechenzentren in Deutschland; Upload über Azure Blob Storage (Speicherort im AVV klären) | kein Löschen per Schnittstelle, Hinweise unten |
| Claude (Anthropic) | Zusammenfassung | synchron | AWS Bedrock Frankfurt (EU, Standard) oder Anthropic-API (global/USA) | Google Vertex in dieser Version nicht verfügbar |
| Mistral (Chat) | Zusammenfassung | synchron | wie Voxtral | |

**Empfehlung Region:** Wählen Sie bei Mistral die Region `EU`; ohne sie geht der Ton an den globalen Endpunkt. Bei Claude
verarbeitet nur der Weg „AWS Bedrock Frankfurt (EU)“ in der EU; er ist der Standard. Die Anthropic-API hat keine
EU-Option; wählen Sie sie nur bewusst.

**Modelle für die Zusammenfassung.** Das Feld „Modell“ ist bei Claude und Mistral Pflicht; das Modul gibt keinen
Standard vor, weil Modelle schneller wechseln als Modulversionen. Nehmen Sie ein **aktuelles** Modell und prüfen Sie die
Modell-ID in der Dokumentation des Anbieters:

- Claude über die Anthropic-API, Stand Dezember 2026: `claude-haiku-5-5` (günstig, für Zusammenfassungen meist
  ausreichend), `claude-sonnet-5-5` (ausgewogen) oder `claude-opus-5-5` (höchste Qualität). Das Modul sendet die
  API-Version `2026-10-21` und `output_config.effort = low`: **Ältere Modelle wie Claude Haiku 4.5 lehnen das ab
  (HTTP 400)**, der Auftrag endet dann mit Fehler.
- Über AWS Bedrock: Tragen Sie die Modell-ID bzw. das Inferenzprofil genau so ein, wie es die Bedrock-Konsole in
  `eu-central-1` anzeigt. Bedrock nimmt die API-Version `2026-10-21` nur für Claude-Modelle ab 4.7 an. Wählen Sie ein
  Inferenzprofil, das nur in der EU verarbeitet; **kein regionsübergreifendes Profil außerhalb der EU** (z. B. global
  oder US), sonst verlassen die Daten die EU. Der Bedrock-Weg braucht einen **langfristigen Bedrock-API-Schlüssel**; legen Sie
  dafür einen eigenen IAM-Benutzer mit dem kleinsten nötigen Recht an und erneuern Sie den Schlüssel regelmäßig.
- Mistral (Chat): ein aktuelles Mistral-Modell; die Antwort wird als JSON-Objekt angefordert und vom Modul gegen das
  Schema geprüft.
- Nach jedem Modellwechsel „Verbindung testen“ und ein Probegespräch.

**Whisper-Server (Vertrag).** Für einen eigenen Server mit OpenAI-kompatibler Schnittstelle:

- Basis-URL nur `https://host[:port][/pfad]`, ohne Benutzer, Query oder Fragment. Nicht erlaubt sind Loopback,
  Link-local und reservierte Adressen (der Odoo-Host selbst); private Netze sind erlaubt. Odoo folgt keinen
  Weiterleitungen.
- `POST {basis_url}/v1/audio/transcriptions` als `multipart/form-data` mit `file` (WebM/Opus, eine Spur je Anfrage),
  `model` (Feld „Modell“, Standard `whisper-1`), `response_format=verbose_json`, optional `language`. Antwort JSON mit
  `text` und `segments` (`start`, `end`, `text`).
- Verbindungstest: `GET {basis_url}/v1/models`. API-Schlüssel optional (`Authorization: Bearer …`).
- Das Zertifikat muss von einer **öffentlich vertrauenswürdigen Stelle** stammen. **Proxy und eigene (interne)
  Zertifizierungsstellen werden nicht unterstützt**; eine Abschaltung der Zertifikatsprüfung gibt es bewusst nicht.
- Zeitlimit je Spur 300 Sekunden.

**Sally.io.** Hinweise und Grenzen:

- Upload über eine von Sally gelieferte Adresse unter `*.blob.core.windows.net`: In einer Firewall mit Ausgangsregeln
  neben `api.sally.io` auch diese Domain freigeben.
- Odoo meldet beim ersten Senden einen Webhook im Sally-Konto an (Adresse
  `<web.base.url>/wb_voip_transkript/hook/sally/<geheimes Token>`; Sally signiert Webhooks nicht, deshalb das Token).
  **Dieser Webhook wird nie automatisch entfernt**, auch nicht beim Ausschalten oder Löschen des Anbieters oder nach
  einem neuen `WB_VOIP_FERNET_KEY` (dann ist das alte Token unlesbar, Odoo meldet einen neuen Webhook an und der alte
  bleibt verwaist). Entfernen Sie alte Webhooks von Hand im Sally-Konto.
- **Kopien der Datenbank** (Test, Schulung) haben dieselbe `web.base.url`: Ein Senden oder „Verbindung testen“ dort
  meldet einen Webhook auf die **Live-Adresse** an. In Kopien vor dem ersten Start den Sally-Schlüssel entfernen oder
  `web.base.url` umstellen und dort nie „Verbindung testen“ drücken.
- Sally bietet kein Löschen per Schnittstelle: Nach Widerruf, Löschung am Kontakt oder Ablauf der Frist bekommen die
  Transkript-Manager der Firma die Aufgabe „Daten beim Anbieter löschen“ und löschen die Aufnahme im Sally-Konto.
- Annahmen ohne Live-Test (Schnittstelle Sally v1.0, vom Anbieter noch nicht festgeschrieben): Aufgaben ohne Fälligkeit
  werden am Tag des Gesprächs fällig; alle Sally-Aufgaben gelten als Aufgaben des aufnehmenden Benutzers; auf die Zusammenfassung
  wartet Odoo höchstens 60 Minuten; „Kontingent erschöpft“ (`quotaExceeded`) beendet den Auftrag mit Fehler.
