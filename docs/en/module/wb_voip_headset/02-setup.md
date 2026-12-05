---
id: "setup"
slug: "/wb-voip-headset/setup"
title: "Set up the headset"
sidebar_label: "Setup"
sidebar_position: 2
---

# Set up the headset

**Headset (module `wb_voip_headset`, optional):** install the module and reload Odoo. Under My Preferences › Telephony ›
Headset click "Connect headset" and choose the headset in the browser dialog (the browser asks only after a click).
Requirements: Chrome or Edge (WebHID; Firefox and Safari do not offer it), Odoo over HTTPS, a headset of the HID class
"Telephony"; Bluetooth headsets only with their USB dongle. The self-test below the button shows every recognised key
press. After that the phone connects by itself; only the browser remembers the permission ("Disconnect" revokes it),
device data never goes to Odoo. It works in the phone tab only; a second tab says so. Without matching keys or LEDs the
phone works as before.
