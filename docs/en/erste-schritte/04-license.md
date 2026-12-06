---
id: "license"
slug: "/license"
title: "Activate the license"
sidebar_label: "Activate the license"
sidebar_position: 4
---

# Activate the license

`wb_voip` checks the license for product code `VOIP` through `wb_license_client`. To activate (system administrators only):

1. Settings › **WB Lizenzen** (license) › **Activate license**.
2. Enter product code `VOIP`, the license key (format `WB-XXXX-…`) and the activation code (25 characters in groups of
   five, from the portal download). The API secret (`WBS-…`) is optional and comes with the key if one was issued.
   Tick the required confirmations (EULA, terms, privacy notice) and confirm.
3. Check under **License status** that the license is "active". A daily job syncs it with the license server; if the
   server is briefly unreachable, the license keeps working at first.

Test systems (a database that is not the licensed production instance) run on a time-limited trial; after that the
database needs a DEV license, and a copied database should be neutralized. After moving to another domain or database,
request the switch under **Request migration**. License questions: support@wissen-beratung.de.

Without a valid license the softphone shows "License missing or expired". Calling and registering with the PBX are then
blocked; lists, forms and existing call logs stay readable and editable.

## User limit

Every active internal Odoo user needs a licence, also users without a phone. Portal and public users,
archived users and the system user (`__system__`/OdooBot) do not count. With more active internal users than the package
allows, everything new is blocked as without a licence: starting or answering calls, switching quick keys, starting
scripts, fetching leads. Work already begun can be finished: continue and end running calls, save the log and note,
assign the caller and set the opportunity (up to 24 hours after the call ended), go forward and back in a running
script, book a campaign result or release a held lead. After the last call the softphone logs out and shows "License
package too small". Administrators (group Settings) see the figures ("Your package “WB VoIP” allows 5 users, this
database has 6 active users. Please upgrade your licence."), all other users "Your WB VoIP licence package is too small.
Please inform your administrator." This exception does not apply to a missing or expired licence. The same applies to
the add-on licences `VSKR` (call scripts), `VKMP` (call lists) and `VTRS` (call recording and transcription). Creating users is never blocked; if a new,
reactivated or portal-to-internal user (also through the group form) exceeds an installed WB VoIP licence, a
notification appears. It uses the last stored licence status and does not contact the licence server. Settings › WB VoIP
› **Licensed users** shows the figures. Remedy: upgrade the licence or archive users that are no longer needed.
