===================
WB VoIP Transcripts
===================

Call recording in the WB VoIP softphone **only with documented consent**, transcription and summary by a
configurable provider, result at the call log (AI block in the note, transcript as attachment, task suggestions),
and AI dictation at the call log. Licence products ``VOIP`` and ``VTRS``. The bridge ``wb_voip_transkript_crm``
installs itself with ``wb_voip_crm`` (transcribed calls and tasks on the opportunity).

Setup, provider notes, server limits and data protection: ``docs/en/module/wb_voip_transkript/`` (English) and
``docs/de/module/wb_voip_transkript/`` (German). This module gives no legal advice; the operator decides with the
data protection officer whether and how calls may be recorded.

Rights
------

Privilege "WB VoIP Transcripts" (category Productivity):

* **User** (``group_wb_voip_transkript_user``, implies the WB VoIP user): own jobs only. Recording needs a release
  by a transcript manager (Transcripts › User releases: "Call recording allowed", "Briefed on").
* **Manager** (``group_wb_voip_transkript_manager``): menu Transcripts (providers, all jobs, consent records, user
  releases, settings of the allowed companies), recording consent at the contact, export and erasure.
* Provider API keys: system administrators only; stored as Fernet ciphertext (``WB_VOIP_FERNET_KEY``), never shown
  again.

Record rules: jobs per user (managers all), jobs, providers and consent records per allowed company.

Flow
----

1. The company settings must hold the mandatory declarations (processor agreement, impact assessment, works
   council, privacy notice URL) and an announcement; otherwise no recording starts.
2. The consent dialog records consent or refusal as ``wb.voip.transkript.einwilligung`` (time, user, announcement
   version with hash of the shown text, phone number as hash). "Announcement played" is reported by the browser.
3. The browser uploads 10-second pieces (WebM/Opus, own and remote track). Crons send, fetch, summarise and apply;
   errors are retried with backoff and become final after 24 hours.
4. Audio is deleted after the result, at the latest after the audio period (1 to 72 hours, also without licence).

Revoking during the call deletes that recording but does not mark the contact as refused. After the stop "Revoke"
stays available (call view and call log) until the result is applied; it deletes audio and result, also at the
provider. Without a valid session the phone tab revokes with the recording's secret token
(``/wb_voip_transkript/widerruf``), so revoked audio is never sent.

Refusal for good (dialog or contact field): if recordings of the contact exist, Odoo asks whether to delete them;
transcript managers delete at once, other users ask the managers by to-do. Consent records stay.

Partial recordings (maximum length, upload failure, tab closed, conference, transfer, second line, missing pieces)
are marked in the transcript header and the result block; the end reason is stored at the job.

Dictation: own microphone only, no consent of another party; applied to the call log only after the user confirms
it; "Discard dictation" deletes it. The company of a dictation is the user's active company when it starts.

Providers
---------

* Mistral Voxtral (transcription, region ``EU`` → EU endpoint, at most 60 minutes), synchronous per track.
* Whisper (own server, OpenAI-compatible ``/v1/audio/transcriptions`` with ``verbose_json``), synchronous; https
  only, no loopback/link-local/reserved targets, no redirects, no proxy or internal CA.
* Sally.io (transcription with summary and tasks), upload to ``*.blob.core.windows.net``, webhook with secret path
  token plus polling. No deletion API (managers get a to-do); the webhook is never removed automatically.
* Summary: Claude (AWS Bedrock Frankfurt by default, Anthropic API only on purpose; API version ``2026-10-21``,
  ``effort`` low; needs a current model, no default model is set) or Mistral chat.

Synchronous calls run in the cron (Voxtral up to 605 s per track, Whisper 305 s, summary 2 × 125 s): set
``limit_time_real_cron`` accordingly when Odoo runs with workers. Every provider call is committed as an attempt
before it starts; after 3 interrupted calls the job ends (summary: transcript only), so a too short limit cannot
cause endless billed retries. An unexpected error in such a step (not a ``TranskriptFehler``) counts the same way,
with backoff.

Changing the target of a provider with a key (adapter, base URL, region, Claude route) without system rights removes
the stored key and webhook token.

Data protection
---------------

* Contact (managers): "Call transcripts", "Export transcripts" (ZIP built in memory: ``transkripte.csv``,
  ``einwilligungen.csv``, transcript files) and "Delete call recordings" (Art. 17 GDPR, also at the provider or by
  to-do, without licence).
* Consent records stay as proof and are deleted three years after their last use.
* Transcripts are deleted after the company's retention period (default: WB VoIP call data retention); done
  activities from suggestions go with them, open ones stay until the consent record is deleted.
* Deleted attachments leave the filestore only at Odoo's next filestore garbage collection.

Licence
-------

OPL-1. Without a valid ``VOIP`` and ``VTRS`` licence no new recording or dictation starts; started jobs finish
(also "Apply dictation", "Create selected tasks" and "Send again" with an expired ``VTRS`` licence), results stay
readable, deletion and retention keep running.
