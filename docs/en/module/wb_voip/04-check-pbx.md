---
id: "check-pbx"
slug: "/wb-voip/check-pbx"
title: "Check PBX (self-test)"
sidebar_label: "Check PBX (self-test)"
sidebar_position: 4
---

# Check PBX (self-test)

The button **Check PBX** in the PBX form tests the connection from the browser. It only shows for VoIP administrators who
have an extension at this PBX themselves, and it must run in the tab that holds the phone. Press "Start check" on the
page; the check takes about 15 seconds and shows four items:

1. registered on the PBX;
2. test call to the test number answered within 10 s;
3. audio received within 5 s;
4. DTMF "1" sent.

![PBX self-test with four green checks](img/wb_voip-selbsttest.png)

- **Test number:** an announcement (playback) number of the PBX is recommended: it sends audio without anyone speaking.
  With an echo test, please say something once the call is answered.
- Item 3 is a heuristic: it only measures whether the level of the received track exceeds a threshold (about −46 dBFS),
  not the speech quality.
- Item 4 only confirms sending at SIP level (RTP tone accepted by the browser or SIP INFO answered with 2xx), not that the
  PBX recognised the digit.
- Incoming calls during the check are rejected (480) and appear as missed calls.
- The result is stored at the PBX in the tab "Checks": user, time, the four items, message and the browser identifier
  (user agent, at most 200 characters). VoIP administrators can read it; only system administrators can delete it.

![Stored self-test results on the PBX](img/wb_voip-anlage-pruefungen.png)
