---
id: "during-call"
slug: "/wb-voip-transkript/during-call"
title: "Recording during the call and AI dictation"
sidebar_label: "During the call and dictation"
sidebar_position: 3
---

# Recording during the call and AI dictation

"Record call (with consent)" opens the consent dialog: read out or play the announcement, then "Other party agrees" or
"Other party refuses" ("On refusal: remember permanently for this contact"). Every answer becomes a **consent record**
(time, user, announcement version with a hash of the text, phone number as hash only). Recording runs only in the phone
tab with exactly one connected call; it stops before a conference or transfer and pauses on hold.

- **Revoking during the call** deletes this recording (also at the provider where possible) but does **not** set the
  contact to "Refused": revoking one recording is no permanent refusal.
- "Announcement played" in the consent record is **reported by the browser**, not technical proof that the other party
  heard it. The hash of the announcement depends on the user's interface language.
- Audio goes to Odoo in 10-second pieces (`audio/webm;codecs=opus`, two tracks). If the tab drops out, a cron run ends
  the recording after 5 minutes without a new piece.
- Crons send, fetch, summarise and apply;
  errors are retried (1, 5, 15, 60, 120, 240 minutes) and become final after 24 hours.

**AI dictation:** "Dictate" at the call log (write access needed). The result is shown for review and applied only with
"Apply dictation to call log". "**Discard dictation**" (owner or manager, no licence needed) deletes audio, transcript,
summary and suggestions; unconfirmed dictations are deleted after the transcript retention period. The **company of a
dictation** is the user's active company when starting it.
