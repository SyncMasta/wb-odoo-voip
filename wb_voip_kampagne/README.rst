=======================
WB VoIP Call Lists
=======================

Call lists with a power and a preview dialer for the WB VoIP softphone: leads from CRM filters or from a
webhook are handed out one by one to agents, with consent checks, a call script, callbacks and seller
assignment. Requires ``wb_voip_skript``; licence products ``VOIP`` and ``VKMP``. There is no predictive
dialer: an agent never has more than one call at a time.

Creating a call list
--------------------

Main menu "Call lists" › Configuration › "Call lists" (managers only). A list has

* a name, a company, an optional call script and its managers;
* a **mode**: *Preview* shows the lead and waits for "Call"; *Power* starts a countdown (wrap-up time, default
  15 s) after each result and then fetches and dials the next lead itself;
* a **source**: a filter on opportunities (``crm.lead``, saved with the domain editor and synchronised
  regularly) and/or the webhook below; leads can also be added or removed by hand;
* **agents** (users and/or sales teams);
* **calling rules**: weekdays and hours in the time zone of the company (default Mon-Fri 09:00-20:00), maximum
  attempts (default 5), the waiting time before the same number may be called again (default 3 days, per
  result overridable, e.g. busy 30 min) and the consent types that allow dialling (default: explicit
  consent only);
* **closing codes** with a base result (reached, not reached, voicemail, busy, wrong number) and a follow-up
  (back to the pool, callback, next stage, mark as lost, do not call again, remove from list);
* when a lead is **exhausted** (all attempts used): optionally a stage and tags to set.

The workplace comes in three variants (full screen, tab "Lists" in the softphone, bar on the opportunity); every
user chooses in "My Preferences › Telephony", the company default is set in Settings › WB VoIP (see below).

Consent and do-not-call list
----------------------------

Consent is a hard check in power **and** preview mode: a lead without a consent type that the list accepts is
never fetched and cannot be dialled. The consent type "None" cannot be selected for a list, and "said yes on
the phone" is not a consent type.

* Cold calls to consumers need prior, express consent (§ 7 (2) no. 1 UWG). "Existing customer" and "presumed
  B2B interest" are only valid for companies (or contacts of a company); for consumers they are refused.
  Keep the consent wording and its source: the module stores type, date, wording and source on the opportunity
  (tracked in the chatter). Before a consent is overwritten (by hand or by a new webhook submission) and when the
  opportunity is deleted, it keeps a minimal evidence (number only as a keyed hash, type, time, wording, source)
  for five years after the consent or its last use, whichever is later (§ 7a UWG); every booking and every call
  of the number extends it. A cron deletes it afterwards. A new consent type without a date gets the time of the
  change; "None" has no date.
* **Never suppress the caller number.** Advertising calls with a suppressed number are prohibited and can be
  fined. Make sure that the PBX trunk sends the number; the module does not check it.
* The do-not-call list (Configuration › "Do-not-call list") holds normalised numbers per company. "Do not call
  again" adds to it; listed numbers are never fetched, not even in preview mode.
* This documentation is no legal advice; the operator is responsible for lawful calling.

Webhook
-------

Leads (e.g. from social-media ads) arrive by ``POST`` to a secret URL per list:
``/wb_voip/kampagne/eingang/<secret>`` on the Odoo server, with JSON (``application/json``) or a form
(``application/x-www-form-urlencoded``). Open the tab "Webhook" of the list, press "Generate webhook URL" and
copy the URL; it is shown only once and only a hash is stored.

* The URL contains the secret: treat it like a password. Odoo's own access log shows the path masked
  (``/wb_voip/kampagne/eingang/***``); logs of the sender or of a proxy in front of Odoo are not masked. If the URL
  leaks, press "Generate new webhook URL"; the old URL stops working.
* The reply is always ``{"ok": true}`` or ``{"ok": false}`` with status 200, 400, 404, 413, 429 or 500, never
  details. Limits: 64 KiB per request, 200 fields, 60 requests per minute per list and 20 per IP.
  ``multipart/form-data`` is not accepted (400). Control characters (except tab and line breaks) and lone UTF-16
  surrogates are removed from field names and values.
* Without a mapping an incoming field is used if it carries the name of the target: ``vorname``, ``nachname``,
  ``name``, ``telefon``, ``email``, ``firma``, ``einwilligung_art``, ``einwilligung_text``, ``einwilligung_zeit``,
  ``utm_source``, ``utm_campaign``, ``notiz``. The tab "Webhook" maps other names (e.g. ``full_name`` to
  ``name``). The note and fields without a target go to "Webhook details" on the opportunity, readable by managers
  only and shown to the agent who holds the lead on the card; as soon as the opportunity gets a seller (closing
  code, by hand, import or on creation) they are appended to the description (they may contain special-category
  data, and opportunities without a seller are visible to all agents). A submission for an opportunity that
  already has a seller goes to the description directly. The request needs a phone number or an email address, otherwise it is refused (400).
* The target "Script question" with a question key suggests the answer of that question in the list's call script
  (only with such a row, never by equal names; lists without a script store nothing). The values are kept at the
  list entry while it is still called (server only); the first script
  start of the agent holding the entry moves them into the run, where they are converted per question type and
  marked "From the request" until the agent clicks Next. Special-category questions are never suggested. Handover to the
  seller, removing the entry and winning or losing the opportunity delete them; a new submission replaces them per question.
* ``einwilligung_art`` takes ``ausdruecklich``, ``bestandskunde`` or ``b2b_mutmasslich``; anything else, or
  nothing, falls back to the list's "Consent without information" (default none, so such leads are not dialled).
  ``einwilligung_text`` (the wording of the consent the person agreed to) and ``einwilligung_zeit`` (ISO 8601 or
  Unix seconds) are stored as evidence.
* Idempotency: send a header ``Idempotency-Key`` or a field ``id`` (at most 128 characters); a repeated key
  creates nothing new. The keys are remembered for 30 days, the retention of the intake log
  (Configuration › "Webhook intake", managers; it holds the result, the lead and a keyed IP hash, no names, numbers or raw IP addresses).
* Contacts are never modified. A contact is found by phone number or email; if an email matches but the number
  differs, the lead is created without a contact and gets the hint "Possible duplicate contact."; a manager
  links it by hand. A second submission for a lead that is still on the list adds only a note (and a new valid
  consent, see above). If its entry is **exhausted** and the submission brings a valid consent other than "None",
  the entry is reopened: open, attempts reset, without the waiting time of the number. A lead whose entry was
  **removed** from the list is **not** reopened; only a note is added, and the manager decides.
* Parallel submissions of the same person without an idempotency key: while one is being processed (per list and
  number/email), the other does not wait but is answered by Odoo's automatic retry of the whole request (up to five
  attempts with growing pauses) and then finds the first opportunity. A small gap remains: a submission that started
  just before the first one finished can still create a second opportunity. Send an idempotency key (header
  ``Idempotency-Key`` or field ``id``) where the tool repeats submissions.

Example for Meta Lead Ads (Zapier or Make)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Trigger "New Lead" of Facebook Lead Ads, action "Webhooks › POST" (Zapier: "Webhooks by Zapier", Make: "HTTP ›
Make a request") to the URL of the list, payload type JSON (not form-data):

====================== ======================================================
Field sent             Content
====================== ======================================================
``id``                 the lead id of Meta (idempotency)
``name``               full name of the form
``telefon``            phone number
``email``              email address
``firma``              company name (if the form has the field)
``einwilligung_text``  the consent text of the form, **word for word**
``einwilligung_art``   ``ausdruecklich`` (if the form asks for it)
``einwilligung_zeit``  time of the submission (ISO 8601)
``utm_source``         e.g. ``meta``
``utm_campaign``       campaign or form name
====================== ======================================================

Send the consent wording of the form with every lead: it is the evidence in case of a dispute. Test with one
lead and look at the opportunity and at the intake log. If the sender repeats a request, the ``id`` makes the
repeat harmless.

Seller assignment
-----------------

When a closing code moves the lead on, the lead is handed to a seller (the agent is not automatically the
seller). A list has any number of **assignment groups** (agents to sellers). The types are: "Agent himself" (the
agent becomes the seller), "Dynamic" (one group without agents hands out at random), "1:1" (one group per
agent) and "n:m" (groups of agents and sellers). The distribution of a group is *Random*, *Round robin* or
*Workload* (open opportunities of the seller, optionally with a weight); sellers can be switched to "Takes
leads: no". An agent is in at most one group per list; agents without a group use the standard group (a group
without agents). If no seller is available, the agent becomes the seller and the managers get a hint. The seller
receives an activity "New lead from <agent>" with a fixed text; the note of the agent stays in the call log.

Rights
------

* Group "WB VoIP Campaigns / Agent" fetches and calls leads and implies the WB VoIP user group and the sales
  group "Sales › User: Own Documents Only". Agents can read all entries of their lists, including the numbers, but
  not the do-not-call list or the waiting times of numbers. They see an
  opportunity only while they hold the edit lock or are responsible for its callback (plus what the CRM
  record rules allow anyway, e.g. opportunities without a salesperson).
* Group "WB VoIP Campaigns / Manager" maintains lists, groups, closing codes and the do-not-call list, reads the
  statistics and implies "Sales › User: All Documents" (all leads). With ``sale`` installed this means managers see all quotations
  and orders as well.
* Lists are separated per company; a lead without a company that appears in the lists of several companies is
  protected only by the per-number lock.
* The filter of a list is validated with the rights of the editor when saved, but the periodic synchronisation
  runs privileged. A filter can therefore match more leads later than it did at save time; edit filters
  carefully and check who may change lists.

Power mode and skipping
-----------------------

* Power mode fetches the next lead at the start of the countdown so that the card and "Skip" are available.
  Pause, a hidden tab, an incoming call or leaving the workplace release the lead at once.
* "Skip" in preview mode takes no reason (free text would end up in the opportunity). A released or skipped entry
  is deferred for 10 minutes so that it is not offered again immediately.
* The edit lock lasts 10 minutes without action and is renewed every 4 minutes while the card is open.
* Right before dialling (preview "Call", end of the power countdown, "Now") the workplace asks the server whether
  the agent still holds the lead and may call it; otherwise, and while another call is running, it does not dial.
* A callback creates an activity for the agent. Booking the callback marks it done; if the callback returns to the
  pool unanswered or the entry is removed, the activity is deleted.
* The phone of the agent runs in one Odoo tab (the softphone tab); other tabs ask to work there.

Workplace variants
------------------

A: full screen (menu "Call lists"), B: tab "Lists" in the softphone, C: bar on the opportunity form. The
choice per user is in "My Preferences › Telephony", the company default in Settings › WB VoIP › "Call lists"
(administrators only). A change applies after a page reload. In variant B the preview is shown collapsed; the bar
in variant C may navigate to the next lead on its own.

Statistics
----------

Configuration › "Statistics" (pivot and graph, managers): open entries, reached, closings, attempts, average
call duration (reached calls only). The duration comes from the call log; with ``wb_voip_ansitel`` it comes from
the PBX call list, but that source is chosen only when the module is updated (``-u wb_voip_kampagne``).

* The objection frequency is counted per script of the list, not per list; lists with the same script share it.
* One row per booked result is kept in ``wb.voip.kampagne.buchung`` and deleted after ``wb_voip_kampagne.buchung_tage``
  days (system parameter, default 365; invalid values count as 365).
* **Per-agent analysis** needs the company switch "Statistics per agent" in Settings › WB VoIP › "Call lists"
  (administrators only, off by default). Without it the statistics contain no agent; once switched on, the
  per-agent data of the whole retention period of the bookings becomes visible, not only new data. A list with a single agent is identifiable even without the switch (its
  numbers are that agent's numbers). In Germany a performance evaluation of individuals is a technical means of
  monitoring and needs the works council's consent (§ 87 (1) no. 6 BetrVG); the same holds under the GDPR for
  the legal basis. Agree on the use before switching it on and before building lists for single agents.

Known limits
------------

* If the licence expires during a running call, the result cannot be booked ("License expired."; a package that
  became too small does not block booking); the edit lock
  then ends with the cron after at most 10 minutes and the entry returns to the pool without a counted attempt.
* Callbacks use working days (Mon-Fri): a callback that is one working day overdue returns to the pool.
* Answers to special-category questions of the script (Art. 9 GDPR) follow the rules of ``wb_voip_skript``.

Licence
-------

OPL-1. Every public method that fetches, dials or books (and the workplace) requires a WB VoIP user and valid
licences for the products ``VOIP`` and ``VKMP`` (``wb_license_client``). **Without a valid licence no lead is
lost**: the webhook and the filter synchronisation keep running, leads and entries are created as usual; only
fetching, dialling, booking and the workplace are blocked ("License expired."). Every active internal Odoo
user needs a licence: with more active internal users than the ``VKMP`` (or ``VOIP``) package allows, fetching
and the workplace are blocked; administrators see "Your package “WB VoIP Campaigns” allows 5 users, this database
has 6 active users. Please upgrade your licence.", other users "Your WB VoIP licence package is too small. Please
inform your administrator.". Work already begun can be finished then: booking a result, holding and releasing the
current lead. The webhook and the filter synchronisation keep running as well.
