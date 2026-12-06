---
id: "favourites"
slug: "/wb-voip/favourites"
title: "Favourites, window and contact card"
sidebar_label: "Favourites, window, contact card"
sidebar_position: 6
---

# Favourites, window and contact card

- **Window:** The user drags the softphone window by its header to a corner (it snaps at 48 px distance) or to any free
  position, and resizes it with the handles or the arrow keys. The "Window position" menu in the header offers the four corners
  and "Reset position". It is stored per user and needs no setup. Below 576 px width the full-screen sheet stays.
- **Own favourites:** Every user maintains them under My Preferences › Telephony › "My favourites" and "My favourite
  groups" (contact, colleague or phone number; at most 100 favourites and 20 groups). The "Transfer" setting (blind or
  with consultation, default with consultation; the update to 19.0.9.2.1 switches "direct" to "with consultation" for all users) that a click on a favourite triggers during a call is there as well.
- **Global favourites and groups** (Settings › Technical › WB VoIP › Favourites or Favourite groups, VoIP administrators
  only): global favourites are visible to every VoIP user unless they sit in a global group; such a favourite follows the
  group. A global group is visible only to the user groups chosen under "Visible for" (empty: everyone), and a favourite
  that sits only in groups hidden from a user is hidden from that user too.
- **Dynamic global groups** are filled when loaded, always with the reader's rights and at most the configured number
  (1 to 200, default 50): VoIP colleagues, contacts with chosen tags, a filter on contacts or users (administrators only,
  literals only). `wb_voip_hr` adds departments, `wb_voip_project` the customers of projects and tasks; both install
  themselves once Employees or Project and `wb_voip` are present. "Take over" turns an entry into an own favourite.
- **Favourites window:** The star in the softphone header opens it, docked (right, left, top, bottom) or floating. In the
  default corner it opens on the left of the softphone. While the caller window is open the softphone moves aside, the
  docked favourites window follows it and stays above the caller window. During a call the star in the call view
  offers the favourites at every width, so a transfer by favourite never depends on the window.
  Below 576 px it is a tab in the softphone.
- **Privacy for colleagues:** A status dot (free, on a call, ringing) appears only if the company's team overview is
  switched on, so the requirements in [Team overview, privacy and works council](09-team-privacy.md) apply to favourites too. Without it a colleague favourite shows only name
  and extension; it can still be called and used for transfer, but not picked up.
- **Contact card:** The card icon in the lists Calls, Missed and Contacts, and on contacts in the favourites, opens the
  contact with contact header, contact fields, last logs and open tasks (no note, since no call is running). Its layout
  is the "Contact card" window in the layout designer (Settings › Technical › WB VoIP › Layout designer); with
  `wb_voip_crm` there is also the "Opportunities" block. Whoever may not read the contact sees "No access". The contact
  card has no maintainable server buttons: they belong to a call.

![Caller window with contact, actions, open opportunities and history](img/wb_voip-anrufer-fenster.png)

![Call list in the softphone](img/wb_voip-anrufliste.png)

![Missed calls list in the softphone](img/wb_voip-verpasst.png)
