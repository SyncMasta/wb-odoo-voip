---
id: "requirements"
slug: "/requirements"
title: "Voraussetzungen"
sidebar_label: "Voraussetzungen"
sidebar_position: 2
---

# Voraussetzungen

| | |
|---|---|
| Odoo | 19.0, Community oder Enterprise. In Enterprise darf das Odoo-Modul `voip` nicht installiert sein (`wb_voip` schließt es aus). |
| Odoo-Module | `mail`, `phone_validation`, `bus`, `web` (Standard), `wb_license_client` (Lizenz-Client); für `wb_voip_crm` zusätzlich `crm` |
| Python | `cryptography` (im offiziellen Odoo-Image enthalten); `phonenumbers` (**Pflicht**: Rufnummernprüfung und Gebührensperre; ohne das Paket werden alle Zielnummern abgelehnt, die Manifeste fordern es) |
| Odoo-Adresse | **HTTPS mit gültigem Zertifikat.** Der Browser gibt Mikrofon und WebRTC nur in einem sicheren Kontext frei. |
| Telefonanlage | SIP über WebSocket mit TLS (`wss://`, RFC 7118) und WebRTC-fähigen Nebenstellen, eine Nebenstelle je Benutzer |
| Netzwerk | Der Browser jedes Benutzers erreicht die `wss://`-Adresse der Anlage und deren Medienports. |
| ICE | Optional: eigene STUN-Server (`stun:`) und ein eigener TURN-Server mit zeitlich begrenzten Zugangsdaten ([TURN](../module/wb_voip/03-turn.md)). Ohne Eintrag fragt der Browser keinen fremden STUN- oder TURN-Server. |
| Browser | aktueller Chrome, Edge oder Firefox |
| Lizenz | gültiger Lizenzschlüssel für den Produktcode `VOIP`, Paket für alle aktiven internen Odoo-Benutzer |
