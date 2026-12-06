---
id: "overview"
slug: "/wb-voip-anlagen/overview"
title: "PBX integration (wb_voip_anlagen)"
sidebar_label: "Overview"
sidebar_position: 1
---

# PBX integration (`wb_voip_anlagen`)

`wb_voip_anlagen` provides quick keys (call forwarding, Do not disturb, voicemail), devices and the call-list sync
independent of the PBX type. An **adapter** (contract `wb.voip.adapter`) decides how the PBX is addressed. On the PBX
(Settings › Technical › WB VoIP › PBXs, group "PBX interface") a system administrator picks the type:

| Type | Module | Quick keys | Read state | Call list (sync) |
|---|---|---|---|---|
| empty (no interface) | | no | | no |
| Feature codes (no interface) | `wb_voip_anlagen` | yes, the softphone dials codes | no, only what was last switched through Odoo | no |
| Ansitel | `wb_voip_ansitel` | yes, via the REST interface | yes | yes |
| Asterisk / FreePBX | `wb_voip_asterisk` | forwarding and Do not disturb via AMI (AstDB), no voicemail | yes | yes, from the CDR database |

System administrators do all steps except the test. The target checks (toll fraud protection) in [Forwarding targets](03-forwarding-targets.md) apply to every type.

The quick keys appear in the softphone; the PBX confirms their state.

![Softphone with quick keys for forwarding and do not disturb](img/wb_voip_anlagen-schnelltasten.png)

![Do not disturb quick key switched on](img/wb_voip_anlagen-schnelltasten-aktiv.png)

![List of softphone keys](img/wb_voip_anlagen-tasten-liste.png)

## Module

- **Dependency:** `wb_voip` 19.0.9.2.0 or later; does not install itself ([Installation](../../erste-schritte/03-installation.md))
- **License:** free

## Pages

- ["Feature codes" adapter (PBX without an interface)](02-feature-codes.md)
- [Forwarding targets (toll fraud protection)](03-forwarding-targets.md)
- [Call list sync](04-call-list-sync.md)
- [Ansitel adapter](../wb_voip_ansitel/01-overview.md)
- [Asterisk/FreePBX adapter](../wb_voip_asterisk/01-overview.md)
