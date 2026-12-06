---
id: "setup"
slug: "/wb-voip-transkript/setup"
title: "Rights and setup"
sidebar_label: "Rights and setup"
sidebar_position: 2
---

# Rights and setup

## Rights

Privilege "WB VoIP Transcripts" in the user form (category Productivity):

- **User**: sees own jobs only. **Recording needs a release**: a transcript manager sets "Call recording allowed" and
  "Briefed on" under Transcripts › **User releases**. Without it: "Call recording is not enabled for you."
- **Manager**: main menu **Transcripts** (providers, all jobs, consent records, user releases, settings of the allowed
  companies); export and erasure at the contact. `admin` and the superuser become managers on installation.
- **Provider API keys** are set by **system administrators** only, stored encrypted with `WB_VOIP_FERNET_KEY` ([server key](../../erste-schritte/05-server-key.md))
  and never shown again. If a transcript manager without system rights changes the target of a provider with a key
  (adapter, base URL, region or Claude route), **Odoo removes the stored key and webhook token**; a system administrator
  enters the key again. Nobody can send the key to an address of their own with "Test connection".

## Setup

1. **Providers** (Transcripts › Providers): per company at least one for *transcription* and one for *summary*, one
   default per type. A system administrator enters the API key, then "Test connection".

   ![List of transcript providers](img/wb_voip_transkript-anbieter.png)

2. **Settings** (Transcripts › Settings, per company): data processing agreement, impact assessment, works council (works
   agreement or none) and privacy notice URL (`https://`) are **mandatory**; date and user are stored for each. Announcement
   text (placeholders `{company}`, `{privacy_url}`; every change raises its version) and optional announcement audio;
   "Calls may contain special categories of data" (Art. 9 GDPR) adds an explicit consent question. Retention: audio
   (default 24 h, max. 72 h), transcripts (default = WB VoIP call data retention, `0` = never), maximum recording length
   (default 90 min; Voxtral allows 60). "Create tasks automatically" (default off: suggestions only), vocabulary.

   ![Transcript settings of the company with mandatory declarations, announcement and periods](img/wb_voip_transkript-einstellungen.png)

3. **Release users** after briefing them.

   ![User releases for call recording](img/wb_voip_transkript-freigaben.png)

4. **Consent at the contact** (tab "Call recording", managers only): Ask (default), Written, Refused. "Refused" stops
   running recordings of the contact. If recordings or summaries still exist, Odoo asks whether to delete them too
   (notice in the tab, button "Delete call recordings"; deleted as with the erasure at the contact, also at the
   provider; consent records are kept).

   ![Contact with the call recording tab and the export and delete buttons](img/wb_voip_transkript-kontakt.png)

5. **Server**: cron time limit and outgoing firewall rules ([Operation](05-operation.md)).
