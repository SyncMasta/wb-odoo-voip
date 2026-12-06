---
id: "during-call"
slug: "/wb-voip-transkript/during-call"
title: "Recording during the call and AI dictation"
sidebar_label: "During the call and dictation"
sidebar_position: 3
---

# Recording during the call and AI dictation

"Record call (with consent)" opens the consent dialog: read out or play the announcement, then "Other party agrees" or
"Other party refuses" ("On refusal: remember permanently for this contact"). Every consent becomes a **consent record**
(time, user, announcement version with a hash of the text, phone number as hash only). A refusal creates no record,
because nothing is recorded; with "remember permanently" the contact is set to "Refused". Recording runs only in the phone
tab with exactly one connected call; it stops before a conference or transfer and pauses on hold.

![Record call dialog with the announcement and the buttons for consent and refusal](img/wb_voip_transkript-einwilligung.png)

![List of consent records](img/wb_voip_transkript-nachweise.png)

- **Revoking during the call** deletes this recording (also at the provider where possible) but does **not** set the
  contact to "Refused": revoking one recording is no permanent refusal.

  ![Softphone during a recording with red dot, Stop and Revoke](img/wb_voip_transkript-aufnahme.png)

- **Revoking after the stop.** After "Stop" the call view shows "Recording stopped" with "Revoke", and the call log
  shows "Revoke consent", until the result is applied (state "applied"). Until then revoking deletes audio and result,
  also at the provider. Afterwards only a transcript manager deletes.
- **Revoking without a session.** If the Odoo session expired or the user logged out in another tab, the phone tab sends
  the revocation with the secret token of the recording to `/wb_voip_transkript/widerruf`, so the audio is never sent.
  The token is valid for this recording only and only until its result is applied.
- **Refused during the call.** If the other party refuses permanently and recordings of them exist, the dialog asks
  whether to delete them. Transcript managers delete at once; other users cannot delete, so Odoo gives the transcript
  managers of the company a to-do at the contact (without content).
- **Partial recordings.** If a recording ends early (maximum length, upload failed, tab closed, conference, transfer,
  second line) or pieces are missing, the head of the transcript and the result block of the call log say so ("Partial
  recording (…): the rest is not included."). The server stores the reason at the job.
- "Announcement played" in the consent record is **reported by the browser**, not technical proof that the other party
  heard it. The hash of the announcement depends on the user's interface language.
- Audio goes to Odoo in 10-second pieces (`audio/webm;codecs=opus`, two tracks). If the tab drops out, a cron run ends
  the recording after 5 minutes without a new piece.
- Crons send, fetch, summarise and apply;
  errors are retried (1, 5, 15, 60, 120, 240 minutes) and become final after 24 hours.
- **Licence expires.** Work already started finishes: processing, "Apply dictation to call log", "Create selected
  tasks" from the suggestions and "Send again" also work with an expired or invalid `VTRS` licence. New recordings and
  dictations need a valid licence again.

**AI dictation:** "Dictate" at the call log (write access needed). The result is shown for review and applied only with
"Apply dictation to call log". "**Discard dictation**" (owner or manager, no licence needed) deletes audio, transcript,
summary and suggestions; unconfirmed dictations are deleted after the transcript retention period. The **company of a
dictation** is the user's active company when starting it.

![AI dictation in the call log with preview and apply button](img/wb_voip_transkript-diktat.png)
