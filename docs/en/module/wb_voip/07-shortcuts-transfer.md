---
id: "shortcuts-transfer"
slug: "/wb-voip/shortcuts-transfer"
title: "Keyboard shortcuts, transfer on answer and headset"
sidebar_label: "Shortcuts and transfer"
sidebar_position: 7
---

# Keyboard shortcuts, transfer on answer and headset

- **Keyboard shortcuts:** My Preferences › Telephony › "Keyboard shortcuts". Defaults: answer `Alt+Shift+Y`, hang up
  `Alt+Shift+E`, hold `Alt+Shift+H`, mute `Alt+Shift+S`, transfer `Alt+Shift+R`, open softphone `Alt+Shift+P`, favourites
  1 to 9 `Ctrl+Shift+1` to `9`. "Assign" records the next key combination (Escape cancels), "Reset" restores one row,
  "Reset all" restores all. Reserved shortcuts (browser and Odoo), duplicates and `Ctrl+Alt` (AltGr) are rejected. In
  input fields only answer and hang up work, and in the phone tab only while a call is ringing or the line is busy;
  otherwise the key goes to the field. A secondary tab does not know the call state, so there the two shortcuts catch the
  key even without a call (on a Mac `Option+Shift+Y`/`E` are lost while typing there; choose other shortcuts if needed).
  A shortcut works in every Odoo tab; a secondary tab forwards it to the phone tab, except "transfer": the input for the
  target number appears in the phone tab, so a secondary tab only says that the transfer is available there. Limits: Windows may use `Alt+Shift` or `Ctrl+Shift` to switch the keyboard layout (turn that off in the system
  settings or choose another shortcut); on a Mac with a German keyboard `Alt+Shift+Y` may hit Z; shortcuts of Odoo
  Enterprise or third-party modules are not known to WB VoIP.
- **Transfer:** The same page chooses what a click on a favourite does during a call: "direct", "with consultation" or
  "on answer". For "on answer" the wait time applies (5 to 120 s, default 20 s): the caller stays on hold with the
  transferring user until the third party answers; if they do not answer (timeout, busy, rejected), the caller is back
  with the transferring user. The third party's voicemail counts as answered. "Talk first" lets the transferring user speak
  to the third party beforehand, "Cancel transfer" brings the caller back. It needs "Transfer with consultation" on the
  PBX ([Create the PBX](02-create-pbx.md)). **Note on "direct":** what happens if nobody answers is decided by the PBX dial plan, not by WB VoIP (on
  an Asterisk test installation the caller was disconnected after the timeout, with no call back to the transferring
  user). Use "on answer" to get the caller back.
- **Headset:** see [Headset (wb_voip_headset)](../wb_voip_headset/02-setup.md).
