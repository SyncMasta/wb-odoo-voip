---
id: "tips-messages"
slug: "/wb-voip-skript/tips-messages"
title: "Tips, messages and limits"
sidebar_label: "Tips, messages, limits"
sidebar_position: 9
---

# Tips, messages and limits

## Tips

- Keep steps short: one thought, few questions. Long texts are not read out in full during a call.
- Write the text the way the agent should say it. Use placeholders for names.
- Use meaningful keys (for example `interest`, `appointment_date`) instead of `frage_1`. Do not rename keys later:
  conditions are not updated (see [Messages when saving and publishing](#messages-when-saving-and-publishing)).
- Give buttons such as "Not interested" the tick **Usable without answering required questions**.
- Test every path through the script before publishing.
- Check field mappings with a test contact, because the test does not write fields.

## Messages when saving and publishing

| Message | Cause and remedy |
|---|---|
| Please fill in all names and texts. | A step, question or objection has no name or text. |
| Each question key may be used only once per version. | Two questions have the same key. |
| Invalid question key "…": use 1 to 40 characters a-z, 0-9 and _, starting with a letter. | The key contains capitals, umlauts, spaces or starts with a digit. |
| A choice question needs 1 to 50 different options, each a text of at most 200 characters. | Options missing, duplicated or too long. |
| A step cannot be its own default next step. | Set the default next step to another step. |
| Answers of special categories (Art. 9 GDPR) must not be written to a field. | Remove the field mapping or the tick "Special category". |
| The field "…" cannot be used for this question. | The field does not fit the question type or is blocked. |
| Texts must not contain control characters. | Invisible control characters, often from copied text. Type the text again. |
| The condition refers to an unknown question: … | The key does not exist, often after renaming a key. Adjust the condition. |
| This is not valid JSON. | Typing error in the advanced condition. |
| The draft has been changed in the meantime. Please reload it. | See [Save](03-flow-editor.md#save). |
| A published version of a call script cannot be changed. Create a new draft instead. | Click **Edit flow** on the script. |

Findings in the list **Check before publishing**:

| Finding | Remedy |
|---|---|
| The version has no steps. | Add steps. |
| No start step is set. | **Make start step** on the first step. |
| Step "…" has no successor and is not an end step. | Set a default next step or a transition, or tick **End step**. |
| Step "…" cannot be reached from the start step. | Add a transition or objection jump to it, or delete the step. |
| Loop without a way to an end step: … | Add a way out of the loop to an end step. |
| Step "…": the condition uses question "…", which is not asked before. | Ask the question earlier or change the condition. |
| Question "…": field "…" cannot be used. | Choose another field mapping. |

## Limits

- Per version at most 200 steps and 100 objections, per step at most 50 questions and 30 transitions.
- Text lengths: names 200 characters, question text 500, button text and suggested outcome 100, step text and objection
  answer 50,000.
- Renaming a key does not update the conditions.
- The editor does not warn before leaving the page with unsaved changes.
