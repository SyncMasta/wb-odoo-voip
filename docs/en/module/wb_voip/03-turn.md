---
id: "turn"
slug: "/wb-voip/turn"
title: "TURN (coturn with use-auth-secret)"
sidebar_label: "TURN"
sidebar_position: 3
---

# TURN (coturn with `use-auth-secret`)

You only need TURN if browser and PBX find no direct media path (e.g. symmetric NAT, blocked UDP ports) and the PBX does
not relay media itself. WB VoIP uses the TURN REST API scheme: Odoo issues per-user credentials valid for 12 hours. The
user name is `<expiry>:<id>`, the password `base64(HMAC-SHA1(secret, user name))`. The secret never leaves the server;
an open tab fetches new credentials before they expire (without the SIP password). Credentials are issued only to
users with a PBX and SIP user at a PBX in mode "prod"; otherwise the browser gets the STUN servers only.

Example for coturn (`/etc/turnserver.conf`, adjust the values):

```ini
listening-port=3478
tls-listening-port=5349
realm=turn.example.com
use-auth-secret
static-auth-secret=<secret, e.g. from: openssl rand -hex 32>
cert=/etc/ssl/turn.example.com.crt
pkey=/etc/ssl/turn.example.com.key
fingerprint
no-cli
# no relaying into internal networks; allow the PBX address with allowed-peer-ip if needed
denied-peer-ip=10.0.0.0-10.255.255.255
denied-peer-ip=172.16.0.0-172.31.255.255
denied-peer-ip=192.168.0.0-192.168.255.255
```

On the PBX in Odoo: TURN servers `turn:turn.example.com:3478?transport=udp` (and if needed
`turns:turn.example.com:5349?transport=tcp`), TURN shared secret = `static-auth-secret`. Then reload Odoo.

- **Privacy:** the TURN server sees the browsers' IP addresses and a pseudonymous ID per user (16 hex digits, derived
  from the secret, the database UUID and the user id), never names or the Odoo id. The ID appears in its logs. If a third
  party runs the TURN server, you need a data processing agreement (Art. 28 GDPR).
- **Revoking:** issued credentials stay valid for up to 12 hours. Deactivating a user or removing the extension therefore
  blocks TURN for that user only after at most 12 hours. In an emergency, change the secret on the TURN server and in
  Odoo at the same time: all issued credentials become invalid at once, the other users get new ones when they reload
  Odoo.
- **Audit log:** modules that record writes (e.g. OCA `auditlog`) may store the secret in plain text from the written
  values. Exclude the fields `turn_geheimnis` (PBX) and `wb_voip_sip_passwort` (user) from logging there.
