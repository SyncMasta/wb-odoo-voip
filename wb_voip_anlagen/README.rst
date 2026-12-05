====================
WB VoIP PBX adapters
====================

PBX-neutral layer of WB VoIP: quick keys and call list reconciliation behind the adapter contract
``wb.voip.adapter``. The PBX specific part lives in adapter modules.

Built-in adapter "Feature codes"
================================

For PBXs without an interface that offer feature codes (star codes) for call forwarding, do not
disturb and voicemail. Set *PBX interface* to *Feature codes (no interface)* and enter the codes,
or pick a template (Asterisk / FreePBX, Auerswald COMpact, AVM FRITZ!Box; each with the
manufacturer source it was taken from). ``{ziel}`` stands for the forwarding target; codes contain
only digits, ``*`` and ``#`` and start with ``*`` or ``#``. A key exists only if both its on and
off code are set.

The server checks every switching like with an interface (rights, target check, toll
protection) and hands the dial codes to the user's own softphone, which dials them as short calls
without call record or call log and hangs up after the announcement or after 10 seconds. A code
counts when the PBX answers the call; otherwise the key reports that the call did not connect.

Requires WB VoIP (``wb_voip``) 19.0.9.2.0 or later: from that version the softphone sends a ``#`` in
the dialled code as ``%23`` (a SIP address cannot carry a plain ``#``). Odoo does not check module
versions; update ``wb_voip`` together with this module.

Limits:

- The state is not readable from the PBX. The keys show the last state switched through Odoo,
  marked "Not confirmed by the PBX". A change on a desk phone, by another system or by the PBX
  itself is not seen.
- The codes carry no ring time: a voicemail key "after ring time" dials the same code as
  "immediately".
- Internal forwarding targets (extensions) and the call list are not available without an
  interface.
- While a code call runs (at most 10 s per code), the softphone is busy: incoming calls get 480.

Setup
=====

1. Install ``wb_voip_anlagen`` (needs ``wb_voip`` 19.0.9.2.0 or later; does not install itself).
2. System administration: on the PBX (Settings > Technical > WB VoIP > PBXs, group *PBX interface*) pick the type
   (*Feature codes (no interface)* or the type of an adapter module such as Ansitel) and tick *Interface active*.
3. Enter the extension of each user (tab *Telephony*; unique per PBX) and let every user enter *My mobile phone*
   under *My Preferences* > *Telephony*.
4. Check the keys under Settings > Technical > WB VoIP > Softphone keys. Delivered: *-> Mobile*, *Do not disturb*, *VM*.
   Display per user (setting *Quick keys*): softphone, slim edge bar or both; the change takes effect after reloading.

Templates for the adapter "Feature codes" (taken from the manufacturer documentation, linked in the template; test on your
own PBX before relying on them):

.. list-table::
   :header-rows: 1

   * - Template
     - Forwarding on / off
     - Do not disturb on / off
     - Voicemail
   * - Asterisk / FreePBX
     - ``*72{ziel}`` / ``*73``
     - ``*78`` / ``*79``
     - no codes
   * - Auerswald COMpact
     - ``*21*{ziel}#`` / ``#21#``
     - ``##8*211#`` / ``##8*210#``
     - no codes
   * - AVM FRITZ!Box
     - ``*21*{ziel}*#`` / ``*21**#``
     - no codes
     - no codes

Adapter modules
===============

Further PBXs plug in as modules that implement the contract ``wb.voip.adapter`` (capabilities per key kind, internal
targets, call list, devices) and register their type through ``adapter_typ``. Included: ``wb_voip_ansitel`` (Ansitel REST
interface: state readable, call list, devices).

Rights
======

System administrators do not get the WB VoIP groups automatically; for the VoIP menus they also need *WB VoIP /
Administrator*. Setting the PBX interface, the codes and the fixed and internal key targets is reserved to system
administrators (every extension dials these codes; targets are the toll-fraud surface). VoIP administrators maintain label,
kind and order of the keys. Every user switches only their own keys and sets only their own *My mobile phone*.

Toll fraud protection
=====================

Every forwarding target is checked when saved and on every switching: valid number of at least 6 digits, no emergency,
short-code or directory numbers, no special-rate or premium numbers, no satellite services; targets abroad only if the system
parameter ``wb_voip_anlagen.ausland_erlaubt`` is ``1``. Feature codes may contain only digits, ``*`` and ``#`` and must start
with ``*`` or ``#``, so a code can never be an ordinary phone number.

**Limit:** Odoo secures switching *through its keys*, not the PBX. A user can still dial a feature code by hand
(for example ``*72`` plus a premium number) from the softphone dial field or a desk phone, and Odoo cannot prevent
that. System administrators must therefore also restrict forwarding targets and feature codes per extension at the
PBX itself (block premium and foreign destinations, allow forwarding only where needed).

Data protection
===============

With an adapter that reads the PBX call list, the reconciliation imports time, duration, device and the other number (also
for unknown numbers, unassigned). Every user sees only their own calls; a colleague who took a call sees only name, device
and duration. Employees must be informed (Art. 13 GDPR) and, where a works council exists, its co-determination must be
respected (Section 87 (1) no. 6 BetrVG). The retention period of WB VoIP applies. The adapter "Feature codes" only makes the
user's own softphone dial the PBX; nothing is imported. Credentials of adapters are stored only as Fernet ciphertext.

Update from ``wb_voip_ansitel`` 19.0.2.x
=========================================

On first install this module takes over the data of ``wb_voip_ansitel`` 19.0.2.x (keys, devices, extensions, key bar, "My
mobile phone", reconciliation state, calls, the parameter for forwarding abroad) in ``pre_init_hook``, sets the PBX type to
Ansitel and restores keys and cron. Renamed fields: ``ansitel_aktiv`` -> ``adapter_aktiv``, ``ansitel_cdr_stand`` /
``ansitel_cdr_ab`` -> ``abgleich_stand`` / ``abgleich_ab``, ``ansitel_geraet_ids`` -> ``geraet_ids``,
``ansitel_interne_ziele`` -> ``interne_ziele``, ``wb_voip_ansitel_nebenstelle`` -> ``wb_voip_nebenstelle``,
``wb_voip_ansitel_tastenleiste`` -> ``wb_voip_tastenleiste``, ``wb_voip_cdr_linkedid`` -> ``wb_voip_abgleich_gruppe``. The old
names were forwarded by ``wb_voip_ansitel`` until 19.0.4.0.0 and are removed there. Stop the Odoo server and its crons during the update and restart
it immediately afterwards; back up first. The only way back is restoring the backup together with the old code.
