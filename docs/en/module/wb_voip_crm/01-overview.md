---
id: "overview"
slug: "/wb-voip-crm/overview"
title: "CRM integration (wb_voip_crm)"
sidebar_label: "Overview"
sidebar_position: 1
---

# CRM integration (`wb_voip_crm`)

No setup of its own; rights and PBX follow `wb_voip`.

- When a call starts it is assigned to the **open opportunity**: active, probability below 100 %, in the current company or
  without a company, on the contact or on its company. The search runs with the user's rights.
- **Assignment rule:** an opportunity the call was started from takes precedence. Otherwise, with several candidates, the
  most recently changed one among those assigned to the caller wins; if there is none of their own, none is assigned
  (better none than a wrong one). Assign and unlink manually in the "Opportunities" block of the caller window.
- On the opportunity: smart button "Calls" and tab "Call logs", each limited to the user's rights.
- **Callback activity** for missed calls on the open opportunity (otherwise on the contact).
- **Call button "Create opportunity"** (Settings › Technical › WB VoIP › Call buttons) with a title template (`{kontakt}`,
  `{nummer}`, `{datum}`) and optionally a sales team; created with the user's rights.
- Known limit: opportunities on employees of a company contact are not found when the company itself calls.

![Opportunity with calls and call logs](img/wb_voip_crm-vorgang.png)
