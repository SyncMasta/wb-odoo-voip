# WB VoIP – Dokumentation / Documentation

Anleitungen für WB VoIP (Odoo 19), je Sprache ein Ordner mit denselben Dateinamen. Online, mit Suche:
<https://docs.wissen-beratung.de/wb-voip/19/>.

Guides for WB VoIP (Odoo 19), one folder per language with identical file names. Online, with search:
<https://docs.wissen-beratung.de/en/wb-voip/19/>.

Jede Seite beginnt mit Front Matter (`id`, `slug`, `title`, `sidebar_label`, `sidebar_position`); `_category_.json`
legt Beschriftung und Reihenfolge eines Ordners fest. / Each page starts with front matter; `_category_.json` sets the
label and order of a folder.

| Deutsch | English |
|---|---|
| [WB VoIP – Telefonie direkt in Odoo 19](de/index.md) | [WB VoIP – telephony inside Odoo 19](en/index.md) |
| **Erste Schritte** | **Getting started** |
| [WB VoIP einrichten](de/erste-schritte/01-overview.md) | [Setting up WB VoIP](en/erste-schritte/01-overview.md) |
| [Voraussetzungen](de/erste-schritte/02-requirements.md) | [Requirements](en/erste-schritte/02-requirements.md) |
| [Installation](de/erste-schritte/03-installation.md) | [Installation](en/erste-schritte/03-installation.md) |
| [Lizenz aktivieren](de/erste-schritte/04-license.md) | [Activate the license](en/erste-schritte/04-license.md) |
| [Server-Schlüssel `WB_VOIP_FERNET_KEY`](de/erste-schritte/05-server-key.md) | [Server key `WB_VOIP_FERNET_KEY`](en/erste-schritte/05-server-key.md) |
| **Module** | **Modules** |
| **WB VoIP (wb_voip)** | **WB VoIP (wb_voip)** |
| [WB VoIP (`wb_voip`)](de/module/wb_voip/01-overview.md) | [WB VoIP (`wb_voip`)](en/module/wb_voip/01-overview.md) |
| [Anlage anlegen](de/module/wb_voip/02-create-pbx.md) | [Create the PBX](en/module/wb_voip/02-create-pbx.md) |
| [TURN (coturn mit `use-auth-secret`)](de/module/wb_voip/03-turn.md) | [TURN (coturn with `use-auth-secret`)](en/module/wb_voip/03-turn.md) |
| [Anlage prüfen (Selbsttest)](de/module/wb_voip/04-check-pbx.md) | [Check PBX (self-test)](en/module/wb_voip/04-check-pbx.md) |
| [Benutzer einrichten](de/module/wb_voip/05-users.md) | [Set up users](en/module/wb_voip/05-users.md) |
| [Favoriten, Fenster und Kontaktkarte](de/module/wb_voip/06-favourites.md) | [Favourites, window and contact card](en/module/wb_voip/06-favourites.md) |
| [Tastenkürzel, Übergabe bei Annahme und Headset](de/module/wb_voip/07-shortcuts-transfer.md) | [Keyboard shortcuts, transfer on answer and headset](en/module/wb_voip/07-shortcuts-transfer.md) |
| [Rechte](de/module/wb_voip/08-rights.md) | [Rights](en/module/wb_voip/08-rights.md) |
| [Team-Übersicht, Datenschutz und Betriebsrat](de/module/wb_voip/09-team-privacy.md) | [Team overview, privacy and works council](en/module/wb_voip/09-team-privacy.md) |
| **Anlagen-Anbindung (wb_voip_anlagen)** | **PBX integration (wb_voip_anlagen)** |
| [Anlagen-Anbindung (`wb_voip_anlagen`)](de/module/wb_voip_anlagen/01-overview.md) | [PBX integration (`wb_voip_anlagen`)](en/module/wb_voip_anlagen/01-overview.md) |
| [Adapter „Kennziffern“ (Anlage ohne Schnittstelle)](de/module/wb_voip_anlagen/02-feature-codes.md) | ["Feature codes" adapter (PBX without an interface)](en/module/wb_voip_anlagen/02-feature-codes.md) |
| [Weiterleitungsziele (Schutz vor Gebührenbetrug)](de/module/wb_voip_anlagen/03-forwarding-targets.md) | [Forwarding targets (toll fraud protection)](en/module/wb_voip_anlagen/03-forwarding-targets.md) |
| [Abgleich mit der Anrufliste](de/module/wb_voip_anlagen/04-call-list-sync.md) | [Call list sync](en/module/wb_voip_anlagen/04-call-list-sync.md) |
| **Ansitel (wb_voip_ansitel)** | **Ansitel (wb_voip_ansitel)** |
| [Adapter Ansitel (`wb_voip_ansitel`)](de/module/wb_voip_ansitel/01-overview.md) | [Ansitel adapter (`wb_voip_ansitel`)](en/module/wb_voip_ansitel/01-overview.md) |
| [Ansitel einrichten](de/module/wb_voip_ansitel/02-setup.md) | [Set up Ansitel](en/module/wb_voip_ansitel/02-setup.md) |
| **Asterisk/FreePBX (wb_voip_asterisk)** | **Asterisk/FreePBX (wb_voip_asterisk)** |
| [Adapter Asterisk/FreePBX (`wb_voip_asterisk`)](de/module/wb_voip_asterisk/01-overview.md) | [Asterisk/FreePBX adapter (`wb_voip_asterisk`)](en/module/wb_voip_asterisk/01-overview.md) |
| [Anlage vorbereiten](de/module/wb_voip_asterisk/02-prepare-pbx.md) | [Prepare the PBX](en/module/wb_voip_asterisk/02-prepare-pbx.md) |
| [Einrichtung in Odoo](de/module/wb_voip_asterisk/03-setup-odoo.md) | [Setup in Odoo](en/module/wb_voip_asterisk/03-setup-odoo.md) |
| [Grenzen und Hinweise](de/module/wb_voip_asterisk/04-limits.md) | [Limits and notes](en/module/wb_voip_asterisk/04-limits.md) |
| **CRM-Anbindung (wb_voip_crm)** | **CRM integration (wb_voip_crm)** |
| [CRM-Anbindung (`wb_voip_crm`)](de/module/wb_voip_crm/01-overview.md) | [CRM integration (`wb_voip_crm`)](en/module/wb_voip_crm/01-overview.md) |
| **Gesprächsskripte (wb_voip_skript)** | **Call scripts (wb_voip_skript)** |
| [Gesprächsskripte und Einwände bearbeiten](de/module/wb_voip_skript/01-overview.md) | [Editing call scripts and objections](en/module/wb_voip_skript/01-overview.md) |
| [Skript anlegen](de/module/wb_voip_skript/02-create-script.md) | [Create a script](en/module/wb_voip_skript/02-create-script.md) |
| [Der Ablauf-Editor](de/module/wb_voip_skript/03-flow-editor.md) | [The flow editor](en/module/wb_voip_skript/03-flow-editor.md) |
| [Einwände](de/module/wb_voip_skript/04-objections.md) | [Objections](en/module/wb_voip_skript/04-objections.md) |
| [Testen und veröffentlichen](de/module/wb_voip_skript/05-test-publish.md) | [Test and publish](en/module/wb_voip_skript/05-test-publish.md) |
| [Skript im Gespräch](de/module/wb_voip_skript/06-during-call.md) | [Script during a call](en/module/wb_voip_skript/06-during-call.md) |
| [Gesprächsdaten an Verkaufschance und Kontakt](de/module/wb_voip_skript/07-call-data.md) | [Call data on the opportunity and the contact](en/module/wb_voip_skript/07-call-data.md) |
| [Einwand-Auswertung](de/module/wb_voip_skript/08-objection-report.md) | [Objection report](en/module/wb_voip_skript/08-objection-report.md) |
| [Tipps, Meldungen und Grenzen](de/module/wb_voip_skript/09-tips-messages.md) | [Tips, messages and limits](en/module/wb_voip_skript/09-tips-messages.md) |
| **Anruflisten (wb_voip_kampagne)** | **Call lists (wb_voip_kampagne)** |
| [Anruflisten (`wb_voip_kampagne`)](de/module/wb_voip_kampagne/01-overview.md) | [Call lists (`wb_voip_kampagne`)](en/module/wb_voip_kampagne/01-overview.md) |
| [Liste anlegen](de/module/wb_voip_kampagne/02-create-list.md) | [Create a list](en/module/wb_voip_kampagne/02-create-list.md) |
| [Einwilligung und Sperrliste](de/module/wb_voip_kampagne/03-consent.md) | [Consent and do-not-call list](en/module/wb_voip_kampagne/03-consent.md) |
| [Webhook (Beispiel Meta Lead Ads über Zapier oder Make)](de/module/wb_voip_kampagne/04-webhook.md) | [Webhook (example: Meta Lead Ads via Zapier or Make)](en/module/wb_voip_kampagne/04-webhook.md) |
| [Zuordnungsgruppen (Verkäuferzuordnung)](de/module/wb_voip_kampagne/05-assignment-groups.md) | [Assignment groups (seller assignment)](en/module/wb_voip_kampagne/05-assignment-groups.md) |
| [Auswertung, Betriebsrat und Aufbewahrung](de/module/wb_voip_kampagne/06-statistics.md) | [Statistics, works council and retention](en/module/wb_voip_kampagne/06-statistics.md) |
| **Headset (wb_voip_headset)** | **Headset (wb_voip_headset)** |
| [Headset (`wb_voip_headset`)](de/module/wb_voip_headset/01-overview.md) | [Headset (`wb_voip_headset`)](en/module/wb_voip_headset/01-overview.md) |
| [Headset einrichten](de/module/wb_voip_headset/02-setup.md) | [Set up the headset](en/module/wb_voip_headset/02-setup.md) |
| [Funktionen, Datenschutz und Grenzen](de/module/wb_voip_headset/03-functions.md) | [Functions, privacy and limits](en/module/wb_voip_headset/03-functions.md) |
| **Favoriten nach Abteilung (wb_voip_hr)** | **Favourites by department (wb_voip_hr)** |
| [Favoriten nach Abteilung (`wb_voip_hr`)](de/module/wb_voip_hr/01-overview.md) | [Favourites by department (`wb_voip_hr`)](en/module/wb_voip_hr/01-overview.md) |
| **Favoriten aus Projekten (wb_voip_project)** | **Favourites from projects (wb_voip_project)** |
| [Favoriten aus Projekten (`wb_voip_project`)](de/module/wb_voip_project/01-overview.md) | [Favourites from projects (`wb_voip_project`)](en/module/wb_voip_project/01-overview.md) |
| **Gesprächsaufnahme (wb_voip_transkript)** | **Call recording (wb_voip_transkript)** |
| [Gesprächsaufnahme und Transkription (`wb_voip_transkript`)](de/module/wb_voip_transkript/01-overview.md) | [Call recording and transcription (`wb_voip_transkript`)](en/module/wb_voip_transkript/01-overview.md) |
| [Rechte und Einrichtung](de/module/wb_voip_transkript/02-setup.md) | [Rights and setup](en/module/wb_voip_transkript/02-setup.md) |
| [Aufnahme im Gespräch und KI-Diktat](de/module/wb_voip_transkript/03-during-call.md) | [Recording during the call and AI dictation](en/module/wb_voip_transkript/03-during-call.md) |
| [Anbieter](de/module/wb_voip_transkript/04-providers.md) | [Providers](en/module/wb_voip_transkript/04-providers.md) |
| [Betrieb und Browser](de/module/wb_voip_transkript/05-operation.md) | [Operation and browsers](en/module/wb_voip_transkript/05-operation.md) |
| [Datenschutz: Auskunft, Löschung, Aufbewahrung](de/module/wb_voip_transkript/06-privacy.md) | [Data protection](en/module/wb_voip_transkript/06-privacy.md) |
| **Hilfe** | **Help** |
| [Fehlersuche](de/hilfe/01-troubleshooting.md) | [Troubleshooting](en/hilfe/01-troubleshooting.md) |
| [Kompatibilität mit Telefonanlagen](de/hilfe/02-compatibility.md) | [Compatibility with PBXs](en/hilfe/02-compatibility.md) |
| [Update-Hinweise](de/hilfe/03-update-notes.md) | [Update notes](en/hilfe/03-update-notes.md) |

Die Seite „Kompatibilität“ gibt es nur auf Deutsch; die englische Datei verweist darauf. / The page "Compatibility" exists in German only; the English file points to it.
