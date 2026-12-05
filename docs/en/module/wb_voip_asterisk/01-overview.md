---
id: "overview"
slug: "/wb-voip-asterisk/overview"
title: "Asterisk/FreePBX adapter (wb_voip_asterisk)"
sidebar_label: "Overview"
sidebar_position: 1
---

# Asterisk/FreePBX adapter (`wb_voip_asterisk`)

For Asterisk and FreePBX PBXs: forwarding and Do not disturb with the real state through the Asterisk Manager Interface
(AMI), devices from the PJSIP endpoints and the sync with the call list from the CDR database (MySQL/MariaDB or
PostgreSQL). Free of charge, the WB VoIP license applies. Does not install itself, depends on `wb_voip_anlagen`.

Odoo writes the states to the AstDB under the keys of the FreePBX feature codes: `DND/<extension>` = `YES` (Do not
disturb) and `CF/<extension>` = target (immediate forwarding); switching off deletes the key. Key, feature code on the
desk phone (`*72`/`*73`, `*78`/`*79`) and dial plan therefore show the same state. FreePBX evaluates these keys itself.
With plain Asterisk (profile "Asterisk") your own dial plan must evaluate the same keys (e.g.
`DB_EXISTS(DND/${EXTEN})`); Odoo only sets the keys.

## Pages

- [Prepare the PBX](02-prepare-pbx.md)
- [Setup in Odoo](03-setup-odoo.md)
- [Limits and notes](04-limits.md)
