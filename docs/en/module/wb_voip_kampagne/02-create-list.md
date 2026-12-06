---
id: "create-list"
slug: "/wb-voip-kampagne/create-list"
title: "Create a list"
sidebar_label: "Create a list"
sidebar_position: 2
---

# Create a list

1. Menu **Call lists › Configuration › Call lists › New**. Name, company, optionally a call script and managers.
2. **Mode:** *Preview* shows the lead and waits for "Call". *Power* starts a countdown after each result (wrap-up time,
   default 15 s) and then dials the next lead itself.
3. Tab **Source:** a filter on opportunities (domain editor). Matching opportunities are taken over as entries on a
   regular basis; "Sync filter now" triggers it. Entries can also be added and removed by hand.
4. Tab **Agents:** users and/or sales teams.
5. Tab **Calling rules:** call days and hours in the time zone of the company (default Mon-Fri, 09:00-20:00), maximum
   attempts (default 5), the list's waiting time (default 3 days, overridable per result, e.g. busy 30 minutes) and the
   consent types that allow dialling (default: only "Explicit consent"). "When exhausted" sets a stage and tags once all
   attempts are used.
6. Tab **Closing codes:** per code a base result (reached, not reached, voicemail, busy, wrong number) and a follow-up:
   back to the pool, callback, next stage (triggers the seller assignment), mark as lost, do not call again or remove from
   the list. Callbacks stay with the agent (with an activity that is marked done when the callback is booked); one that is
   a working day (Mon-Fri) overdue goes back to the pool and its activity is deleted.
7. A lead is given to **one** agent only and is locked when fetched (10 minutes without action; while the card is open the
   workplace renews the lock every 4 minutes). Right before dialling the workplace asks the server whether the agent
   still holds the lead and may call it; otherwise, and while another call is running, it does not dial. If the licence
   expires during a call, the result cannot be booked; the lock then ends with the cron after at most 10 minutes.

![Call list form](img/wb_voip_kampagne-liste.png)

## Power and skipping

Power fetches the next lead at the start of the countdown so that the card and "Skip" are
available. Pause, a hidden tab, an incoming call or leaving the workplace release the lead at once. "Skip" in preview asks
for no reason (free text would end up on the opportunity). A released or skipped entry rests for 10 minutes so that it does
not come back immediately. The phone runs in the softphone tab only; other tabs point to it.

## Workplace variants

A: full screen (menu "Call lists"), B: tab "Lists" in the softphone (preview collapsed), C: bar on
the opportunity form (the bar may move on to the next lead by itself). Every user chooses in "My Preferences › Telephony";
the company default can be set by **administrators only** in Settings › **WB VoIP** › "Call lists" (default: full
screen). A change takes effect after reloading the page.

![Call list workplace](img/wb_voip_kampagne-arbeitsplatz.png)
