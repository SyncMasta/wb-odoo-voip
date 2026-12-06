---
id: "objection-report"
slug: "/wb-voip-skript/objection-report"
title: "Objection report"
sidebar_label: "Objection report"
sidebar_position: 8
---

# Objection report

1. Open **Call scripts › Reporting › Objections**.
2. The pivot table shows the **Count** per objection and month. Switch to the graph with the view switcher.
3. Group by **Script**, **Version**, **Objection** or **Day**. Filter by **Date**.

![Objection statistics as pivot table](img/wb_voip_skript-einwaende-auswertung.png)

Notes:

- Every objection an agent opens during a script run is counted. Test runs do not count.
- The report contains neither answers nor agents.
- The day is the calendar day in UTC. An objection shortly after midnight local time may count for the previous day.
- Finished runs are deleted after the retention period (system parameter `wb_voip_skript.aufbewahrung_tage`, default
  90 days). Their objections then no longer appear in the report.
