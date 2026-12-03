=====================
WB VoIP Call Scripts
=====================

Call scripts for the WB VoIP softphone: editable steps with answer options and branching that guide a
conversation and write the result back to the opportunity. Requires ``wb_voip_crm``; licence products
``VOIP`` and ``VOIPSKRIPT``.

Rights
------

Group "WB VoIP Scripts: Editor" (``wb_voip_skript.group_editor``) may maintain scripts and implies the
WB VoIP user group.

Call data
---------

Every answer of a script run is stored as ``wb.voip.skript.antwort`` and shown in the "Call data" tab of
the opportunity and the contact. Answers are written only by the server; nobody edits or deletes them
directly. They are deleted together with their opportunity or contact; deleting a script run or a user
keeps them, and merging opportunities moves them to the resulting opportunity.

* Normal answers are readable by everybody who may read the opportunity (without one: the contact;
  without both: the agent who recorded them).
* Answers to questions marked as special category (Art. 9 GDPR) are in addition readable only by the
  salesperson of the opportunity, script editors and the recording agent while the run is open. A run
  ends with its call, at its end step, or at the latest four hours after its start (hourly cron). Extensions add readers by overriding
  ``_wb_voip_leser_domain()``. Such answers never go to fields, chatter or tracking.
* A question can map its answer to a field of the opportunity or contact. The field is written with the
  agent's rights; if that fails, the answer is kept and the reason is noted on it. Fields with change
  tracking log the new value in the chatter as with any other change.

Buttons with "Skip required questions" lead on even if required questions of the step are unanswered
(e.g. "Not interested").

Script during a call
--------------------

The call button type "Call script" (WB VoIP › Call buttons) opens the published version of the chosen
script in a window for the caller's own call. The module adds an inactive button "Script": choose a
script, then activate it. The button is only offered if the user may read the script and it has a
published version. The window starts (or resumes) the run of the call; questions are shown or hidden as
they are answered, "Next" sends only the visible answers, going back asks before discarding answers,
and objections are buttons above the questions.

The Owl component ``SkriptLauf`` (registry ``wb_voip_skript``, key ``lauf``) can be embedded elsewhere
with the props ``fassungId``, ``anrufId``, ``leadId``, ``partnerId``, ``kompakt`` (folds text and
objections), ``onZustand`` (receives every new state) and ``vorschau`` (test run without saving, see
below).

Editing scripts
---------------

Main menu "Call scripts" (editors only; also under Settings › WB VoIP for those who can reach it).
"Edit flow" opens the draft of the script in the flow editor, creating it from the
published version if needed. Steps are boxes that can be dragged; default next steps are dashed arrows,
transitions solid arrows labelled with their button text and condition. The side panel edits the selected
step (text, questions, field mapping, transitions) or, without a selection, the objections. Simple
conditions (one question, one comparison) have a form, combinations with "und"/"oder" are entered as JSON.

"Save" sends the whole draft together with the revision it was loaded with; if the draft has been
changed in the meantime (another window or user), saving is refused and the editor offers to reload. The
server validates every value (lengths, types, ids of this version, conditions, field mapping) and writes
everything in one transaction. The problems that prevent publishing are listed below the flow; a click
selects the step. "Test" (after asking to save unsaved changes) runs the saved draft in the side panel
without storing a run, answers or fields (``wb.voip.skript.fassung.wb_voip_skript_vorschau``); "Publish"
checks and publishes it. Published and old versions open read-only.
