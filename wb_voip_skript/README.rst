=====================
WB VoIP Call Scripts
=====================

Call scripts for the WB VoIP softphone: editable steps with answer options and branching that guide a
conversation and write the result back to the opportunity. Requires ``wb_voip_crm``; licence products
``VOIP`` and ``VSKR``.

Rights
------

Group "WB VoIP Scripts / Editor" (``wb_voip_skript.group_editor``) may maintain scripts and implies the
WB VoIP user group.

Script runs are visible only to the agent who made them, editors included: nobody gets a list of other
agents' runs. Answers on the opportunity or contact do carry the agent and the date, though, so an
evaluation of answers per agent is possible from there. In Germany such an evaluation is a technical means
of monitoring performance and needs the works council's consent (§ 87 (1) no. 6 BetrVG); agree on its
use before rolling the module out.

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
  ends with its call, at its end step, or at the latest four hours after its start (hourly cron); after
  that the agent no longer sees the value, even in a long call. Extensions add readers by overriding
  ``_wb_voip_leser_domain()``. Such answers never go to fields, chatter, tracking, the bus, logs or the
  objection report.
* This protection is implemented in the model (``_search`` and ``_check_access`` of
  ``wb.voip.skript.antwort``), not as a record rule as the specification first suggested: record rule
  domains are evaluated as superuser and cannot express "readable opportunity". Searches, groupings,
  name searches and exports of answers go through the same check.
* The script window learns *that* a hidden special-category answer exists, never its value: the state
  of a run lists open required questions (``pflicht_offen``), the confirmation before going back names
  the questions whose answers would be discarded (``rueckfrage``), and ``antworten_unlesbar`` lists
  answered but unreadable questions so that dependent questions stay visible.
* A question can map its answer to a field of the opportunity or contact. The field is written with the
  agent's rights; if that fails, the answer is kept and the reason is noted on it. Fields with change
  tracking log the new value in the chatter as with any other change.

Buttons with "Skip required questions" lead on even if required questions of the step are unanswered
(e.g. "Not interested").

Script during a call
--------------------

The call button type "Call script" (WB VoIP › Call buttons) opens the published version of the chosen
script in a window for the caller's own call. The module adds an inactive button "Script": choose a
script, then activate it. The button is only offered if the licence ``VSKR`` is valid (and the package large
enough), the user may read the script and it has a published version. The window starts (or resumes) the run of the call; questions are shown or hidden as
they are answered, "Next" sends only the visible answers, going back asks before discarding answers,
and objections are buttons above the questions.

A run is attached to an opportunity only if the agent may change it, and to a contact only if the contact
belongs to that opportunity (directly or through the same company) or, without an opportunity, if the agent
may change the contact. The call button passes only such records; otherwise the run starts without them.

Placeholders such as ``{name}`` are replaced in the text of a step only, never inside HTML attributes (for
example a link target): ``<a href="{name}">`` keeps the placeholder as it is.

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

Reporting
---------

"Call scripts › Reporting › Objections" (script editors and WB VoIP managers) counts the objections opened
during script runs per script, version, objection and day (pivot and graph). The report is built from the
runs (``wb.voip.skript.einwand.statistik``, a database view) and contains neither answers nor agents, so it
cannot be used to evaluate individual agents. Objections are shown with their version number, so objections
of the same name in several versions stay apart.

The day is the calendar day in UTC, not in the user's time zone: an objection opened shortly after midnight
local time (before 01:00 in winter, 02:00 in summer for Germany) counts for the previous day. Log entries
whose time cannot be read (changed by hand) are left out instead of breaking the report.

Retention
---------

A daily cron ("WB VoIP Scripts: delete old script runs") deletes

* finished script runs last changed before the retention period (a run has no separate end time; only
  the server writes runs and a finished run never changes again, so its last change is its end), and
* answers that belong neither to an opportunity nor to a contact (only the recording agent can see them)
  and were recorded before the retention period.

The period is the system parameter ``wb_voip_skript.aufbewahrung_tage`` in days, from 1 to 36500 (default
``90``). ``0`` does **not** mean "keep forever": ``0``, values that are not a whole number and values above
36500 fall back to 90 days and are logged as a warning. Answers on an opportunity or contact are kept and
deleted together with it. Because the objection report is built from the runs, objections of deleted runs no
longer appear in it. Open runs are never deleted; the hourly cron ends them four hours after their start.

The cron deletes in batches of 1000 and commits after each batch; if its time runs out, the next run
continues.

The period of a run counts from its last change (``write_date``). Merging opportunities moves the runs to
the remaining opportunity and so restarts their period.

Suggested answers
-----------------

Extensions can suggest answers for a new run (hook ``wb.voip.skript.lauf._wb_voip_vorbelegung``, e.g. the web form
of a call list in ``wb_voip_kampagne``). The run converts the free texts per question type and drops what does not
fit; special-category questions are never suggested. A suggestion is shown only for a question without a stored
answer, marked "From the request", and stored only when the agent clicks Next. The suggestions of a step are deleted
after Next, all of them when the run ends; only the server reads them (field ``vorbelegung``).

Known limits
------------

* Stored answers keep the key and question text of the version they were given in. Renaming a key in the
  flow editor updates the conditions of the draft, not answers of earlier versions.
* A run started without a call (e.g. from a form) is resumed while it is open: starting the same version
  again for the same opportunity and contact returns it. Once it has ended (end step, or the hourly cron four
  hours after its start), the next start creates a new run. With a call, the call has one run per version.

Licence
-------

OPL-1. Every public method of the script run, the flow editor and the preview (start, next, back,
objection, load, save, test, publish, edit flow) requires a WB VoIP user and valid licences for the products
``VOIP`` and ``VSKR`` (``wb_license_client``). Every active internal Odoo user needs a licence: with more
active internal users than the ``VSKR`` (or ``VOIP``) package allows, starting a script, the flow editor and the
preview are blocked as without a licence (administrators see "Your package “WB VoIP Call Scripts” allows 5 users, …",
other users "Your WB VoIP licence package is too small. Please inform your administrator."). A run already started
can be finished: next, back and objections stay possible. Reading the objection report is not bound to a
licence: it only shows data recorded while the licence was valid.
