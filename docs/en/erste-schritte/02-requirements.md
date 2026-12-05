---
id: "requirements"
slug: "/requirements"
title: "Requirements"
sidebar_label: "Requirements"
sidebar_position: 2
---

# Requirements

| | |
|---|---|
| Odoo | 19.0, Community or Enterprise. On Enterprise the Odoo module `voip` must not be installed (`wb_voip` excludes it). |
| Odoo modules | `mail`, `phone_validation`, `bus`, `web` (standard), `wb_license_client` (license client); `wb_voip_crm` also needs `crm` |
| Python | `cryptography` (included in the official Odoo image); `phonenumbers` (**required**: phone number validation and the toll-fraud check; without it every target number is refused, the manifests require it) |
| Odoo address | **HTTPS with a valid certificate.** Browsers only grant microphone and WebRTC access in a secure context. |
| PBX | SIP over WebSocket with TLS (`wss://`, RFC 7118) and WebRTC-capable extensions, one extension per user |
| Network | Every user's browser can reach the PBX `wss://` address and its media ports. |
| ICE | Optional: your own STUN servers (`stun:`) and your own TURN server with time-limited credentials ([TURN](../module/wb_voip/03-turn.md)). With no entry the browser does not query a third-party STUN or TURN server. |
| Browser | current Chrome, Edge or Firefox |
| License | a valid license key for product code `VOIP`, package for all active internal Odoo users |
