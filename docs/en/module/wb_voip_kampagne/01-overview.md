---
id: "overview"
slug: "/wb-voip-kampagne/overview"
title: "Call lists (wb_voip_kampagne)"
sidebar_label: "Overview"
sidebar_position: 1
---

# Call lists (`wb_voip_kampagne`)

Call lists with a power and a preview dialer: leads from a CRM filter or a webhook are called agent by agent. The module
needs `wb_voip_skript` (call scripts, which in turn needs `wb_voip_crm`), the licence products `VOIP`, `VSKR` and `VKMP`,
and is not installed automatically. There is **no predictive dialer**: an agent only ever has one call. **Without a
valid licence no lead is lost:** the webhook and the filter sync keep running; only fetching, dialling, booking and the
workplace are blocked ("License expired."). The same applies if the package allows too few users ([User limit](../../erste-schritte/04-license.md#user-limit)).

Creating and editing call scripts and objections: [script guide](../wb_voip_skript/01-overview.md).

## Rights

Group "WB VoIP Campaigns / Agent" fetches and dials leads (and implies the VoIP user group and "Sales › User:
Own Documents Only"). Group "WB VoIP Campaigns / Manager" maintains lists, assignment groups, closing codes and the
do-not-call list, reads the statistics and implies "Sales › User: All Documents"; with `sale` installed managers therefore see
**all quotations and orders**. Agents read all entries of their lists **including the phone numbers**; they see an
opportunity only while they are working on it (edit lock) or are responsible for its callback, plus whatever the CRM rules
allow anyway (e.g. opportunities without a salesperson). Lists are separated per company; an opportunity without a company
that appears in the lists of several companies is protected only by the per-number lock.

## Pages

- [Create a list](02-create-list.md)
- [Consent and do-not-call list](03-consent.md)
- [Webhook (example: Meta Lead Ads via Zapier or Make)](04-webhook.md)
- [Assignment groups (seller assignment)](05-assignment-groups.md)
- [Statistics, works council and retention](06-statistics.md)
