---
id: "flow-editor"
slug: "/wb-voip-skript/flow-editor"
title: "The flow editor"
sidebar_label: "Flow editor"
sidebar_position: 3
---

# The flow editor

The editor has four areas:

- **Toolbar at the top:** name of the version, buttons **New step**, **Save**, **Objections**, **Test** and
  **Publish**. Next to them appear "Unsaved changes", "Saved." or "Read only". On the far right, **?** (Help)
  opens this guide.
- **Canvas:** each step is a box showing its name and hints such as "Start", "2 question(s)" or "End". Dashed arrows
  show the default next step, solid arrows the transitions with button text and condition.
- **Check before publishing** below the canvas: lists everything that prevents publishing. A click on an entry selects
  the step concerned. Without findings it reads "No problems found." The list is updated when saving.
- **Side panel on the right:** edits the selected step. Without a selected step it shows the objections.

Only drafts can be edited. The editor shows a published or old version as "Read only".

![Flow editor for call scripts](img/wb_voip_skript-editor.png)

## Add and edit steps

1. Click **New step**. The first step of a version automatically becomes the start step.
2. Drag the box to a suitable place. Its position has no meaning for the flow.
3. Fill in the side panel:
   - **Step name** (required, at most 200 characters).
   - **Text to read out.** HTML is allowed. Placeholders: `{name}`, `{vorname}` (first name), `{nachname}` (last name),
     `{firma}` (company), `{vorgang}` (opportunity), `{agent}`. Name, first and last name come from the contact, company
     and opportunity from the opportunity, `{agent}` is the agent's name. Unknown placeholders and values the agent may
     not read stay empty. Placeholders work only in the text, not in HTML attributes such as a link target.
   - **Show the text if:** optionally a condition ([Transitions and branches](#transitions-and-branches)). Without a condition it reads "always".
4. Choose the **Default next step** if the step should continue without a particular condition.
5. For the last step of a path, tick **End step**. Optionally enter a **Suggested outcome** (outcome code suggested
   when the call ends here).
6. Use **Make start step** to set where the script begins.
7. Use **Delete step** to remove the step. Transitions, default next steps and objection jumps to this step are removed
   with it.
8. Click **Save**.

## Questions and answer options

1. Select the step and click **Add question**.
2. Enter the question text (field "Question", at most 500 characters).
3. Check the key in the field next to it (tooltip "Key (a-z, 0-9, _)"). The editor suggests `frage_1`, `frage_2` and so
   on. Allowed are 1 to 40 characters a-z, 0-9 and _, starting with a letter. Each key may be used only once per
   version. Conditions refer to this key. If you change it, the editor updates the conditions of this version.
4. Choose the type: **Text**, **Number**, **Date**, **Yes/No**, **Choice** or **Multiple choice**.
5. For **Choice** and **Multiple choice**, enter the answer options, **one option per line**: 1 to 50 different
   options of at most 200 characters each.
6. Tick **Required** if the agent must answer the question before going on.
7. Tick **Special category (Art. 9 GDPR)** for health, religion, political opinion and other special categories of
   personal data. Such answers are never written to fields, chatter or reports. Ticking it removes a chosen field
   mapping.
8. Under **Ask if**, optionally set when the question appears ([Transitions and branches](#transitions-and-branches)).
9. Use the bin icon (**Remove question**) to delete a question.

## Where answers are stored

Every answer is stored and shown in the **Call data** tab of the opportunity and the contact ([Call data](07-call-data.md)). In addition,
a question can write its answer to a field:

1. In the question, choose **Opportunity** or **Contact** instead of **Do not write to a field**.
2. Choose the field under **Choose a field**. Only fields that fit the question type are offered:

| Question type | Fitting field types |
|---|---|
| Text | text (single and multi line) |
| Number | integer, decimal, monetary |
| Date | date |
| Yes/No | boolean |
| Choice | text, selection, link to a country or state |
| Multiple choice | text (the choice is written as text) |

- Technical and structural fields are not offered, for example company, salesperson, stage, team, probability,
  company/person and parent contact, nor fields restricted to particular groups.
- The field is written with the agent's rights. If that fails, the answer is kept and the reason appears in the column
  **Field note** ([Call data](07-call-data.md)).
- For a selection field, the option must match exactly one value of the field (technical value or displayed text). For
  country and state, the option must match exactly one entry by code or name.
- If you change the question type, a field that no longer fits is removed.

## Transitions and branches

A step continues as follows:

- **Button:** a transition with button text appears as a button during the call. The agent chooses it.
- **Automatic:** transitions without button text apply automatically if their condition holds, in the order shown. The
  first match wins.
- **Default next step:** applies if no automatic transition matches.

To add a transition:

1. Select the step and click **Add transition**.
2. Choose the target under **Choose the next step**.
3. Optionally enter a **Button text (optional)**, for example "Not interested" (at most 100 characters).
4. Optionally for buttons: tick **Usable without answering required questions**. The button then works even if
   required questions are open.
5. Optionally set under **Condition** when the transition applies. During the call, a button whose condition does not
   hold is greyed out.
6. Use **Remove transition** (bin) to delete it.

**Conditions** exist on step texts, questions and transitions.

- **Simple:** choose a question (key), a comparison and a value. Comparisons: `=`, `≠`, `>`, `<`, **contains**,
  **is empty**, **is not empty**. For yes/no questions choose **yes** or **no**, for choice questions an option.
  Choosing **always** removes the condition.
- **Advanced (JSON):** for combinations with "und" (and) or "oder" (or). Example:
  `{"oder": [{"frage": "interesse", "op": "gleich", "wert": "ja"}, {"frage": "rueckruf", "op": "nicht_leer"}]}`.
  Comparisons in JSON: `gleich` (equals), `ungleich` (not equal), `groesser` (greater), `kleiner` (less), `enthaelt`
  (contains), `leer` (empty), `nicht_leer` (not empty). At most 5 levels and 50 parts. Use **Simple** to switch back
  if the condition consists of one comparison only.
- A condition may only use questions asked before: in an earlier step or higher up in the same step. Transitions may
  use all questions of their own step.

## Save

1. Click **Save**. The editor sends the whole draft. The server checks every value and saves all or nothing.
2. If someone changed the draft in another window in the meantime, "The draft has been changed in the meantime.
   Please reload it." appears. Click **Reload (discards unsaved changes)** and apply your changes again.

If you leave the editor with unsaved changes, it asks "Unsaved changes". **Discard** leaves the editor, **Cancel**
stays. When you close or reload the browser tab, the browser warns you.
