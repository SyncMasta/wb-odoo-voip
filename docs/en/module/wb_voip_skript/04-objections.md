---
id: "objections"
slug: "/wb-voip-skript/objections"
title: "Objections"
sidebar_label: "Objections"
sidebar_position: 4
---

# Objections

Objections belong to a version and are available in every step during the call.

## Add or edit an objection

1. Open the script and click **Edit flow**.
2. Click **Objections** in the toolbar. The side panel shows the list of objections.
3. Click **Add objection**. "New objection" appears.
4. Enter a short name in the field **Objection**, for example "No time" (at most 200 characters). This name appears as
   a button during the call.
5. Enter the suggested answer under **Answer (HTML allowed)**.
6. Choose what happens after the objection:
   - **Stay in the step:** the agent stays in the current step.
   - a step: the script jumps to this step. A jump target counts as reachable even if no transition leads there.
7. Use **Remove objection** (bin) to delete an objection.
8. Click **Save**.

The order of the objections in the editor is also the order of the buttons during the call. Objections cannot be
assigned to individual steps.

## What the agent sees

- The objections are buttons above the questions of the step.
- A click shows the answer below them and counts the objection for the report.
- If the objection has a jump target, the script moves there. **Back** returns to the previous step.
- After the script has ended, no objections are shown.

![Opened objection with answer in the call script](img/wb_voip_skript-einwand.png)
