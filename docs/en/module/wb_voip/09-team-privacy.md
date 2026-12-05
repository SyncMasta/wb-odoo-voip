---
id: "team-privacy"
slug: "/wb-voip/team-privacy"
title: "Team overview, privacy and works council"
sidebar_label: "Team, privacy, works council"
sidebar_position: 9
---

# Team overview, privacy and works council

The "Team" tab in the softphone shows colleagues as free, on a call, ringing or logged out. This is processing of employees'
personal data (presence and phone status).

- **Default: on.** Since version 19.0.4.5.0 the overview is on for all companies; the update switches it on for existing
  companies. Call duration is **off** by default.
- **The operator is responsible.** Privacy-friendly defaults (Art. 25 GDPR) are the operator's duty: switch the overview
  **off until employees have been informed** (information duty, Art. 13 GDPR), and check whether a data protection impact
  assessment (Art. 35 GDPR) is needed.
- **Works council.** Where a works council exists, introducing a technical system that can monitor behavior or performance
  requires its co-determination (§ 87 (1) no. 6 BetrVG, German Works Constitution Act). Use the overview only after its
  consent (usually a works agreement); switch it off until then. The same applies to the call-list sync of the PBX ([Call list sync](../wb_voip_anlagen/04-call-list-sync.md)).
- **Switches per company:** Settings › **WB VoIP** › "Show team overview" and "Show call duration in the team". The company
  the person is currently working in (active company) decides. Switching off deletes the stored heartbeats of all users of
  that company.
- **What colleagues see:** only name, extension, status and, for "on a call" (if enabled), the duration; never the other
  number, contact or note. As presence, Odoo stores only the time of the phone tab's last heartbeat; after 150 seconds
  without one the colleague counts as "logged out", and it is deleted on logout.
- **Missed calls:** colleagues in the same company see name, duration and note of the person who took a call. The note
  field of incoming calls says so.

**Retention period.** Settings › **WB VoIP** › "Retention period for call data" (system parameter
`wb_voip.aufbewahrung_monate`): default **12 months**, `0` = never delete. A daily job removes finished calls older than
that; call logs are kept. Set the period to match your deletion policy and record it in your record of processing
activities (Art. 30 GDPR).

Buttons of type "Web address" pass the phone number and contact ID to the operator of that address: for external services
conclude a data processing agreement (Art. 28 GDPR) and, for providers outside the EU/EEA, check the transfer to third
countries.

## Privacy on the user (since 19.0.9.0.0)

Only VoIP users and system administrators can see the extension and PBX on a user; someone who only has the "Access
Rights" permission gets an access error when reading or writing them by RPC. Personal settings (window, favourites,
shortcuts, wait time) are read and changed by the user; besides them only system administrators (group "Administration:
Settings"), for every user. Setting extension and PBX remains limited to VoIP administrators.

## Limits of reported calls (since 19.0.9.0.0)

The server cannot check calls reported by the browser against the PBX (without a call-list sync, [Call list sync](../wb_voip_anlagen/04-call-list-sync.md)). Therefore:

- at most 30 reported calls per user and minute (constant `ANRUFE_JE_MINUTE` in `wb_voip/models/wb_voip_anruf.py`;
  reconciliation with the PBX is not counted). Every incoming call that rings in the browser counts: a ring-all group with
  more than 30 calls per minute per agent can reach the limit, and calls reported beyond it are not logged;
- numbers may only contain dial characters (`0-9 + * # ( ) / -`, space), letters and `. _ ~` for SIP users such as `TelB`
  (unreserved characters of RFC 3261), or `anonymous`; values with letters are never matched to a contact;
- If a call closes colleagues' "missed" entries, this is recorded on the entry and as a note naming the user. If the call
  lasted under 5 seconds (measured by the server), the entries reopen with a new callback activity and a note. Exceptions
  (since 19.0.9.1.0): the call ended with a successful transfer (blind, attended or on answer; the softphone reports it
  when the call ends), or the same number was answered again afterwards in the same company (then the end of that call
  decides). The cleanup job for orphaned calls reopens nothing, because there the end is only estimated from the last
  heartbeat. If the answer was only reported at the end, colleagues' entries stay open; reconciliation with the PBX can
  close them later in ring-group situations. A manually set result "reached" without such a call closes only own entries;
  if "reached" is withdrawn, the entries reopen, with a note for colleagues;
- 5 seconds and the transfer marker are hurdles, not proof. Only reconciliation with the PBX call list ([Call list sync](../wb_voip_anlagen/04-call-list-sync.md)) confirms reliably.
