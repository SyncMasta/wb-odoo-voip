---
id: "consent"
slug: "/wb-voip-kampagne/consent"
title: "Consent and do-not-call list"
sidebar_label: "Consent and do-not-call list"
sidebar_position: 3
---

# Consent and do-not-call list

Consent is a **hard check** in power and preview mode: a lead without a consent type the list accepts is never fetched and
"Call" is blocked. The type "None" cannot be selected for a list; "verbally on the call" does not exist.

- **UWG.** Advertising calls to consumers need prior express consent (§ 7 (2) no. 1 UWG, Germany); the evidence must be
  kept (§ 7a UWG). "Existing customer" and "Presumed B2B interest" apply to companies (or contacts of a company) only and
  cannot be chosen otherwise. Type, time, wording and source are on the opportunity (tracked). Before a consent is
  overwritten (by hand or by a new webhook submission) and when the opportunity is deleted, a minimal evidence (number
  only as a keyed hash, type, time, wording, source) is kept for five years after the consent or its last use, whichever
  is later; every booking and call of the number extends it. A daily job deletes it afterwards. A new consent type
  without a date gets the time of the change; "None" has no date.
- **Never suppress the caller number.** Advertising calls with a suppressed number are prohibited and can be fined. Make
  sure the trunk sends the number; the module does not check it.
- **Do-not-call list** (Call lists › Configuration › Do-not-call list): normalised numbers per company. "Do not call again"
  adds to it; listed numbers are never fetched, not even in preview mode.
- This section is not legal advice; the operator is responsible for lawful calling.
