---
id: "providers"
slug: "/wb-voip-transkript/providers"
title: "Providers"
sidebar_label: "Providers"
sidebar_position: 4
---

# Providers

| Adapter | Type | Flow | Region | Notes |
|---|---|---|---|---|
| Mistral Voxtral | transcription | synchronous per track | region `EU` → `api.eu.mistral.ai`, else `api.mistral.ai` | vocabulary; max. 60 minutes |
| Whisper (own server) | transcription | synchronous per track | own server | contract below |
| Sally.io | transcription with summary and tasks | upload, webhook, polling | provider states German data centres; upload through Azure Blob Storage (clarify in the DPA) | no deletion API, see below |
| Claude (Anthropic) | summary | synchronous | AWS Bedrock Frankfurt (EU, default) or Anthropic API (global/US) | Google Vertex not available in this version |
| Mistral (chat) | summary | synchronous | as Voxtral | |

**Region:** choose `EU` for Mistral. For Claude only "AWS Bedrock Frankfurt (EU)" processes in the EU; it is the
default. The Anthropic API has no EU option; choose it only on purpose.

**Summary models.** "Model" is required for Claude and Mistral; the module sets no default because models change faster
than module versions. Use a **current** model and check the ID in the provider's documentation:

- Claude via the Anthropic API, as of December 2026: `claude-haiku-5-5` (low cost, usually enough for summaries),
  `claude-sonnet-5-5` (balanced) or `claude-opus-5-5` (highest quality). The module sends API version `2026-10-21` and
  `output_config.effort = low`; **older models such as Claude Haiku 4.5 reject this (HTTP 400)**.
- AWS Bedrock: enter the model ID or inference profile exactly as the Bedrock console shows it in `eu-central-1`.
  Bedrock accepts API version `2026-10-21` only for Claude models from 4.7 on. Choose an inference profile that
  processes in the EU only; **no cross-region profile outside the EU** (e.g. global or US), or data leaves the EU. The route
  needs a **long-term Bedrock API key**: use a dedicated IAM user with least privilege and rotate the key.
- Mistral (chat): a current Mistral model; the answer is requested as JSON object and checked against the schema.
- After changing the model: "Test connection" and a test call.

**Whisper server contract:** base URL `https://host[:port][/path]` only (no loopback, link-local or reserved
addresses; private networks allowed; redirects are not followed). `POST {base_url}/v1/audio/transcriptions`
(`multipart/form-data`: `file` WebM/Opus one track per request, `model` default `whisper-1`,
`response_format=verbose_json`, optional `language`), answer JSON with `text` and `segments` (`start`, `end`, `text`).
Connection test `GET {base_url}/v1/models`; API key optional (Bearer). The certificate must come from a **publicly trusted
CA**; **proxies and internal CAs are not supported**, certificate checks cannot be switched off. Time limit 300 s per
track.

**Sally.io:** allow `*.blob.core.windows.net` (upload) besides `api.sally.io` in outgoing firewall rules. Odoo registers
a webhook (`<web.base.url>/wb_voip_transkript/hook/sally/<secret token>`; Sally does not sign webhooks) on the first
send. **It is never removed automatically** (switching off or deleting the provider, a new `WB_VOIP_FERNET_KEY`); remove
old webhooks in the Sally account by hand. **Database copies** keep the live `web.base.url`: sending or "Test connection"
there registers a webhook on the **live address**, so remove the Sally key or change `web.base.url` in copies and never
test the connection there. Sally has no deletion API: transcript managers get the to-do "Delete data at the provider".
Assumptions without live test (Sally API v1.0, not frozen yet): tasks without due date are due on the day of the call; all
Sally tasks count as the recording user's; Odoo waits at most 60 minutes for the summary; `quotaExceeded` ends the job
with an error.
