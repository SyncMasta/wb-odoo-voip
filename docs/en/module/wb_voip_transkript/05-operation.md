---
id: "operation"
slug: "/wb-voip-transkript/operation"
title: "Operation and browsers"
sidebar_label: "Operation and browsers"
sidebar_position: 5
---

# Operation and browsers

## Operation

- **Cron time limit.** Transcription and summary run synchronously in the cron: Voxtral up to **605 s per track** (two
  tracks in a row, about 1225 s), Whisper up to 305 s per track (about 625 s), summary up to 125 s per attempt (two
  attempts, about 265 s). With `workers` > 0 Odoo kills a cron after `limit_time_real_cron` (default `-1` =
  `limit_time_real`, often 120 s). Set at least `limit_time_real_cron = 1500` (Voxtral) or `700` (Whisper).
  Protection against billing loops: before every provider call Odoo commits the attempt (own transaction). If Odoo kills
  the cron, the next run counts the interruption; after **3 interruptions** the job ends with an error (for the summary:
  transcript only, without summary). An unexpected error in the step (not an error reported by the provider, e.g. an
  unreadable answer) counts the same way, with a wait (5, then 15 minutes). If the time left in a run is too short, the job waits for the next run. If the
  limit is too small in general, the transcript managers get the to-do "Cron time limit too short".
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
