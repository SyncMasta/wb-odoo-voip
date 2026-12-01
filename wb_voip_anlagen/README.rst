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

(Full documentation follows.)
