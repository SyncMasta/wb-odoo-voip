---
id: "webhook"
slug: "/wb-voip-kampagne/webhook"
title: "Webhook (example: Meta Lead Ads via Zapier or Make)"
sidebar_label: "Webhook"
sidebar_position: 4
---

# Webhook (example: Meta Lead Ads via Zapier or Make)

In the tab **Webhook** press "Generate webhook URL", copy the URL at once (it is shown only once, Odoo stores a hash only)
and tick "Webhook active". The URL looks like `https://<your-odoo>/wb_voip/kampagne/eingang/<secret>`.

- **The URL contains the secret: treat it like a password.** Odoo's own access log masks it
  (`/wb_voip/kampagne/eingang/***`); logs of the sender or of a proxy in front of Odoo do not. If it shows up anywhere,
  generate a new one with "Generate new webhook URL"; the old one stops working.
- Only `POST` with JSON (`application/json`) or a form (`application/x-www-form-urlencoded`) is accepted;
  `multipart/form-data` is refused with 400. The reply is always `{"ok": true}` or `{"ok": false}` with status 200, 400,
  404, 413, 429 or 500, never with details. Limits: 64 KiB per request, 200 fields, 60 requests per minute per list and 20
  per minute per IP. Control characters (except tab and line breaks) and lone UTF-16 surrogates are removed from field names and values.
- A phone number or an email address is required, otherwise 400.

Set up in Zapier ("Webhooks by Zapier › POST") or Make ("HTTP › Make a request"), trigger "New Lead" of Facebook Lead Ads,
payload type **JSON**:

| Webhook field | Content from the lead |
|---|---|
| `id` | Meta lead id (idempotency key) |
| `name` | full name |
| `telefon` | phone number |
| `email` | email address |
| `firma` | company name (if the form asks for it) |
| `einwilligung_text` | the form's consent text, **word for word** |
| `einwilligung_art` | `ausdruecklich` if the form asks for explicit consent |
| `einwilligung_zeit` | time of the submission (ISO 8601 or Unix seconds) |
| `utm_source`, `utm_campaign` | e.g. `meta` and the campaign name |

## Field mapping

Without a mapping an incoming field is used if it carries the name of the target (`vorname`,
`nachname`, `name`, `telefon`, `email`, `firma`, `einwilligung_art`, `einwilligung_text`, `einwilligung_zeit`,
`utm_source`, `utm_campaign`, `notiz`). If your fields have other names (e.g. `full_name`, `phone_number`), enter one row
per field under "Webhook field mapping": incoming field and target. The note and fields without a target go to "Webhook
details" on the opportunity: readable by managers only and shown on the card to the agent who holds the lead; when a
closing code hands the lead to a seller they are appended to the description (they may contain special-category data, and
opportunities without a seller are visible to all agents). For an opportunity that already has a seller they go to the
description directly.

## Suggest answers in the call script

If the list has a call script, an incoming field with the target **Script question** and the **Question key** of a
question in that script suggests that question's answer (e.g. `budget_eur` → `budget`). This only works with such a row, never automatically by
equal names. The value also stays under "Webhook details" as before.

- When the agent who holds the lead starts the list's script, the value is shown as a suggestion in the question, marked
  **From the request**. It is stored only when the agent clicks **Next**; before that the agent can change or clear it.
- The value is converted per question type: yes/no (`ja`, `j`, `x`, `wahr`, `yes`, `y`, `true`, `1` or `nein`, `n`, `falsch`, `no`, `false`, `0`), number (`12`, `1,5`; `5.000`
  is ambiguous and not taken over), date (`2027-07-04` or `4.7.2027`), choice by the option's text, multiple choice
  separated by `,`, `;`, `|` or a line break. A misspelt question key suggests nothing; check it against the script. Anything that does not fit is dropped.
- Questions about special categories (Art. 9 GDPR) are never suggested.
- The suggestions move into the run at the first script start and are then deleted from the entry; likewise on handover to the
  seller, when the entry is removed from the list and when the opportunity is won or lost. Suggestions not yet answered
  stay in the running script until the run ends (at most 4 hours). A new submission of the same person replaces them
  per question.

## Send the consent

Send the **consent text of the form** with every lead: it is your evidence. `einwilligung_art` takes
only `ausdruecklich`, `bestandskunde` or `b2b_mutmasslich`; if it is missing or invalid, the list's "Consent without
information" applies (default "None", and the lead is then not called).

## Idempotency and duplicates

- Send the header `Idempotency-Key` or the field `id` (at most 128 characters): a repeated key creates nothing new. Keys
  are remembered for **30 days**, the retention of the intake log (Call lists › Configuration › Webhook intake).
- **Contacts are never modified.** A contact is found by phone number or email address and only linked. If the email
  address matches but the number does not, the opportunity is created without a contact and carries the hint "Possible
  duplicate contact."; a manager links it by hand.
- If someone submits again whose opportunity is still on the list, only a note is added (plus a new valid consent). If the
  entry is **exhausted** and the submission brings a valid consent other than "None", the entry is reopened (open,
  attempts reset, without the waiting time of the number). An opportunity whose entry was **removed** from the list is
  **not** reopened: only a note is added, and the manager decides.
- Parallel submissions of the same person without an idempotency key: while one is being processed (per list and number
  or email), Odoo retries the other one automatically (whole request, up to five attempts with growing pauses); the retry
  finds the first opportunity. A small gap remains: a submission that started just before the first one finished can
  still create a second opportunity. Send an idempotency key (header `Idempotency-Key` or field `id`) where the tool
  repeats submissions.
