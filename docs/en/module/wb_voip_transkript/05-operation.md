---
id: "operation"
slug: "/wb-voip-transkript/operation"
title: "Operation and browsers"
sidebar_label: "Operation and browsers"
sidebar_position: 5
---

# Operation and browsers

## Operation

- **Cron time limit.** Transcription and summary run synchronously in the cron: Voxtral up to **600 s per track** (two
  tracks in a row), Whisper up to 300 s per track, summary up to 120 s. With `workers` > 0 Odoo kills a cron after
  `limit_time_real_cron` (default `-1` = `limit_time_real`, often 120 s). Set at least `limit_time_real_cron = 1500`
  (Voxtral) or `700` (Whisper); otherwise the call is aborted, retried, and **every attempt is billed by the provider**.
  These values assume that the summary runs as its own cron step (as in this module) and that one run handles one
  job; if a run processes several jobs in a row, set it higher accordingly.
- **Webhook rate limit** (20 calls per IP and minute) is counted per Odoo process in memory: with several workers the
  effective limit is higher; after 10,000 stored addresses counting restarts. Add a limit in the reverse proxy for a hard
  cap.
- **Orphaned copies at the provider**: if sending fails after the upload (e.g. timeout before the answer), the retry sends
  again and the provider may keep a second copy Odoo does not know (Sally: visible in the account; delete it there).
- **New `WB_VOIP_FERNET_KEY`** makes API keys and webhook tokens unreadable: enter the keys again (Sally: see [Providers](04-providers.md)).
- **Filestore:** Odoo removes deleted attachments (audio, transcripts) from disk only at the next filestore garbage
  collection (daily autovacuum). Backups keep deleted data until their own retention ends.

## Browsers

Recording and dictation need `MediaRecorder` with `audio/webm;codecs=opus` and microphone access (HTTPS). Current Chrome,
Edge and Firefox support it; Safari is not tested. Otherwise recording does not start ("This browser cannot record
audio."). See [compatibility](../../hilfe/02-compatibility.md).
