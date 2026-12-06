---
id: "during-call"
slug: "/wb-voip-skript/during-call"
title: "Script during a call"
sidebar_label: "Script during a call"
sidebar_position: 6
---

# Script during a call

## Set up the button (WB VoIP administrator)

A script is opened through a call button of the type **Call script**.

1. Open **Settings › Technical › WB VoIP › Call buttons**.
2. The module ships the button **Script**. It is inactive. You can also create your own button of the type **Call
   script**.
3. Choose the script in the field **Call script**.
4. Set the button to **Active**. Check the places **In the caller window** and **In the softphone**.

The button only appears if the licence `VSKR` is valid, the agent may read the script and it has a published version.

## The flow from the agent's view

1. During the call the agent clicks the button. The script opens in a window.
2. The agent reads out the text and answers the questions. Required questions are marked with `*`. Questions appear and
   disappear depending on the answers.
3. The agent clicks **Next** or a button. Only answers to visible questions are sent.
4. **Back** goes one step back. Answers of the step that is left are discarded after confirmation ("Go back?").
5. In the end step the button reads **Finish**. Afterwards "The script has ended." is shown.
6. If the agent opens the button again during the same call, the script resumes the run. There is one run per call and
   version.

In the softphone the script may appear folded. **Show text and objections** unfolds text and objections.

The run is attached to the opportunity if the agent may change it, and to the contact if the contact belongs to that
opportunity (directly or through the same company). Without an opportunity, the contact is attached if the agent may
change it. Otherwise the run starts without them.

A run ends with the call, at its end step, or at the latest four hours after its start.

![Call script during a call](img/wb_voip_skript-gespraech.png)
