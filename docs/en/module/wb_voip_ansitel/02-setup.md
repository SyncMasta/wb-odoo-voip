---
id: "setup"
slug: "/wb-voip-ansitel/setup"
title: "Set up Ansitel"
sidebar_label: "Setup"
sidebar_position: 2
---

# Set up Ansitel

1. **Interface:** on the PBX set "PBX interface" to "Ansitel", tick "Interface active", enter the REST URL (`https` only,
   e.g. `https://pbx.example.com/awi/api/rest`) and the **central token** (stored only as ciphertext, never shown). Check
   the call-list time zone (default Europe/Berlin). Then "Test connection" (reads the device list).
2. **Extensions:** on the user (tab "Telephony") set the **extension**; unique per PBX. Anyone who is to switch
   voicemail through their own access gets a **personal token**. Changing a user's PBX deletes their extension and
   personal token; if someone without system rights changes a PBX's URL, its tokens are deleted.
3. **Voicemail token:** order: personal token; otherwise the central token if system administrators ticked "Switch
   voicemail through the central token" on the user and the extension belongs to the central token; otherwise the central
   token if it has exactly one extension and it is the user's. Otherwise the voicemail key stays grey with a hint.
4. **Devices:** on the PBX "Load devices from PBX" (creates missing devices from the device list) and check the assignment
   to users (Settings › Technical › WB VoIP › Devices). **Never enter the trunk line as a device.**
5. **Keys:** Settings › Technical › WB VoIP › Softphone keys. Delivered are "→ Mobile", "Do not disturb" and "VM" (German: "AB").
   Each user enters "My mobile phone" under My Preferences › Telephony. Display per user (setting "Quick keys"): in the
   softphone, as a slim bar at the edge, or both; the change takes effect after reloading. Voicemail, forwarding and Do not
   disturb exclude each other.
