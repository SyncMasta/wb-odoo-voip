---
id: "overview"
slug: "/scripts"
title: "Editing call scripts and objections"
sidebar_label: "Overview"
sidebar_position: 1
---

# Editing call scripts and objections

This guide describes how to create, edit, test and publish call scripts and objections in the module `wb_voip_skript`.
It is written for the people who maintain scripts. The labels are those of the English interface. Setup and licensing
of the base module are covered in the [setup guide](../../erste-schritte/01-overview.md).

The **?** button on the script form and in the toolbar of the flow editor opens this guide in a new browser tab. The online version is at <https://docs.wissen-beratung.de/en/wb-voip/19/scripts/>.

## Terms

- **Call script:** guides agents through a conversation. Its content lives in versions.
- **Version:** a state of the script. State **Draft**, **Published** or **Old**. A script has at most one draft and one
  published version.
- **Step:** a section of the conversation with text to read out, questions and transitions.
- **Question:** asked in a step. The answer is stored and can be written to a field of the opportunity or the contact.
- **Transition:** leads to the next step, as a button or automatically through a condition.
- **Objection:** an objection raised by the other person, with a suggested answer. Objections are available in every
  step.

## Requirements and rights

- The module needs `wb_voip_crm` (CRM integration).
- Call scripts have their own licence: valid licences for the products `VOIP` and `VSKR` are required. Without a valid
  licence, or if the package allows fewer users than the database has active internal users, scripts cannot be
  started and the flow editor and the test cannot be opened. A run already started can be finished (next, back,
  objections). The objection report is not bound to a licence.

| Task | WB VoIP / User | WB VoIP Scripts / Editor | WB VoIP / Administrator |
|---|---|---|---|
| Run published scripts during a call | yes | yes | only with group "WB VoIP / User" |
| See drafts | no | yes | only as editor |
| Create, edit, publish scripts | no | yes | only as editor |
| Read the objection report | no | yes | yes |
| Set up the call button "Call script" | no | no | yes |
| See own script runs | yes | yes | yes |
| See other agents' script runs | no | no | no |

- The group **WB VoIP Scripts / Editor** includes "WB VoIP / User".
- With several companies, users only see scripts of the companies they are allowed in.
- Answers carry the agent and the date, so an evaluation per agent would be possible. In Germany that is a technical
  means of monitoring performance and needs the works council's consent (§ 87 (1) no. 6 BetrVG). Settle this before
  rolling the module out.

## Where to find scripts and objections

- **Call scripts › Call scripts:** list of all scripts (editors only).
- **Settings › Technical › WB VoIP › Call scripts:** the same list for editors who can reach the settings.
- **Call scripts › Reporting › Objections:** objection report (editors and WB VoIP administrators).
- Objections have no menu of their own. They belong to a version and are maintained in the flow editor ([Objections](04-objections.md)).

## Pages

- [Create a script](02-create-script.md)
- [The flow editor](03-flow-editor.md)
- [Objections](04-objections.md)
- [Test and publish](05-test-publish.md)
- [Script during a call](06-during-call.md)
- [Call data on the opportunity and the contact](07-call-data.md)
- [Objection report](08-objection-report.md)
- [Tips, messages and limits](09-tips-messages.md)
