---
id: "forwarding-targets"
slug: "/wb-voip-anlagen/forwarding-targets"
title: "Forwarding targets (toll fraud protection)"
sidebar_label: "Forwarding targets"
sidebar_position: 3
---

# Forwarding targets (toll fraud protection)

Forwarding makes the PBX dial out at the line owner's expense. WB VoIP therefore checks every target when saving and each
time a key is switched:

- digits 0–9 only, at least 6 digits, a valid phone number; the normalized form (`+49…`) is stored;
- no emergency, short-code or directory numbers (110, 112, 115, 116xxx, 118xx);
- no special-rate and premium numbers (Germany among others 0137, 0138, 0180–0194, 0700, 0900; Austria 0900, 0901, 0930,
  0939; Switzerland 0900, 0901, 0906); satellite services (+881, +882, +883) are always blocked;
- targets with a country code other than the PBX's country only if the system parameter
  **`wb_voip_anlagen.ausland_erlaubt` is `1`** (default: blocked). The premium and emergency blocks still apply, but foreign
  premium numbers are not excluded by that.

**Limit:** Odoo secures switching through its keys, not the PBX. Feature codes dialled by hand (dial field, desk phone)
and forwardings configured at the PBX itself are not checked by Odoo. Also restrict forwarding targets and feature codes
per extension at the PBX (block premium and foreign destinations).

**Internal extension or ring group** (target kind "Internal extension"): 2 to 6 digits, no leading 0, no emergency/short
numbers. Valid only if the target is listed under "Additional internal targets" on the PBX (ring groups, queues; one
number per line) or the PBX knows a peer with exactly that internal number. The device list is cached for up to
10 minutes. The user's own extension is blocked as a target. A ring group the user is a member of is not detected as a
loop.

Only system administrators set fixed and internal key targets; VoIP administrators maintain label, kind and order. Dialing
uses digits only; a leading "+" becomes "00".
