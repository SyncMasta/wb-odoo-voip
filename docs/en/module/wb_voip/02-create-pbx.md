---
id: "create-pbx"
slug: "/wb-voip/create-pbx"
title: "Create the PBX"
sidebar_label: "Create the PBX"
sidebar_position: 2
---

# Create the PBX

Settings › Technical › WB VoIP › **PBXs**. Only system administrators may create a PBX or change its connection data: the
browser logs in at the stored address, so a wrong address would hand every user's credentials to a third party.

| Field | Meaning |
|---|---|
| Name | free text |
| WebSocket URL | must start with `wss://`, e.g. `wss://pbx.example.com/ws` |
| SIP domain | e.g. `pbx.example.com` |
| Country | counts as "domestic" when forwarding targets are checked (PBX integration) and for number normalization |
| ICE servers (STUN) | optional, one URL per line, `stun:` only, e.g. `stun:stun.example.org:3478`, at most 10 lines. Empty is enough if the PBX relays media itself. |
| Mode | **Test** simulates the far end without a real PBX (for trying out); **Production** registers with the PBX |
| Pick-up prefix | optional dial prefix of the PBX for picking up a colleague's ringing call (e.g. `**` on Asterisk-based PBXs), at most 8 characters from `0-9`, `*`, `#`; empty = pick-up off |
| TURN servers | optional, one URL per line (at most 5), `turn:` or `turns:`, e.g. `turn:turn.example.com:3478?transport=udp` or `turns:turn.example.com:5349?transport=tcp`; `turns:` over TCP only. Empty = no TURN. |
| TURN shared secret | shared secret of the TURN server (coturn: `static-auth-secret`). Write-only, stored encrypted (Fernet), never shown again; "TURN secret saved" shows that one is stored. An empty value changes nothing; remove it only with the button "Remove TURN secret" (system administrators). |
| Dial format | how the softphone dials international numbers: **+ as 00** (default, `+49 30 …` → `0049 30 …`), **E.164 with +** (the `+` is kept) or **National with trunk prefix** (numbers in the PBX country nationally with `0`, other countries with `00`, both after the trunk prefix). Internal extensions (no leading `0`) and codes with `*` or `#` are always dialled unchanged, without a trunk prefix in front. Limit of "National": the country code is replaced by `0`. Countries that keep the leading `0` in international format (e.g. Italy `+39 06 …`) or use another national prefix (e.g. North America/NANP `+1`) need "+ as 00" or "E.164 with +". |
| Trunk prefix | only with the dial format "National with trunk prefix": digit(s) the PBX expects before an outside number, e.g. `0`, at most 4 digits; empty = none |
| Reject code | SIP status sent when rejecting an incoming call: **603 Decline** (default) or **486 Busy Here** (some PBXs only forward 486 to the caller or to voicemail). Either way the call shows as "Rejected" in the call list (not "Busy"). |
| Answered-elsewhere detection | On by default: a CANCEL with `Reason: SIP;cause=200;text="Call completed elsewhere"` (RFC 3326) counts as "answered elsewhere", e.g. with ring groups. Switch off if the PBX sends this header wrongly; the call then counts as missed. |
| Attended transfer (REFER with Replaces) | On by default. Off hides "With consult call" and "Connect" (for PBXs without REFER with Replaces, RFC 3891); the blind transfer and the conference mixed in the browser stay. |
| DTMF method | **RTP (RFC 4733) first** (default), falls back to SIP INFO; or **SIP INFO first**, falls back to RTP |
| Test number | number the self-test "Check PBX" calls ([Check PBX](04-check-pbx.md)). At most 16 characters from `0-9`, `*`, `#`, not starting with `0` or `+`; the check only rejects external formats. The test call bypasses the server's target check and the call log: choosing an internal test number (e.g. an echo or announcement extension) is the administrator's responsibility; never use emergency or short numbers or `*`/`#` codes that forward outside; empty = no test call |

A VoIP administrator may also change name, mode, pick-up prefix, dial format, trunk prefix, the switches under "PBX
behaviour" and the test number; STUN, TURN servers and TURN shared secret only system administrators. New PBXs start in
"Test"; switch to "Production" only after the users are set up.

:::note The settings take effect when the phone reconnects

reload Odoo or press "Reconnect" in the softphone. Until then an
open tab keeps working with the old values. Which values suit which PBX: [Compatibility](../../hilfe/02-compatibility.md)
(compatibility list).

:::
