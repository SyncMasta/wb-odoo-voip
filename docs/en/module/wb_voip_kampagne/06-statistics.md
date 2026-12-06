---
id: "statistics"
slug: "/wb-voip-kampagne/statistics"
title: "Statistics, works council and retention"
sidebar_label: "Statistics and retention"
sidebar_position: 6
---

# Statistics, works council and retention

Call lists › Configuration › **Statistics** (pivot and graph, managers only): open entries, reached, closings, attempts and
the average duration of reached calls. The duration comes from the call log; with `wb_voip_ansitel` it comes from the PBX
call list, but that source applies only after an update (`-u wb_voip_kampagne`). The **objection frequency** is counted per
script of the list, not per list: lists with the same script share it.

![Call list statistics](img/wb_voip_kampagne-statistik.png)

- **Per-agent analysis** exists only with the company switch "Statistics per agent" in Settings › **WB VoIP** › "Call lists"
  (administrators only, off by default). Without it the statistics contain no agent; once switched on, the per-agent data
  of the whole retention period of the bookings becomes visible, not only new data.
  **A list with a single agent is attributable to one person even without the switch.**
- A performance evaluation of individual employees is a technical means of monitoring behaviour and performance and
  requires co-determination where a works council exists (§ 87 (1) no. 6 BetrVG, Germany); under the GDPR you also need a
  legal basis and must inform the employees (Art. 6, 13 GDPR). Involve the works council before you set the switch or
  build lists for single agents.
- **Retention.** A daily job deletes the booking rows of the statistics (one per booked result) after
  `wb_voip_kampagne.buchung_tage` days (system parameter, default **365**; invalid values count as 365). The webhook intake
  log is deleted after 30 days, consent evidence after five years.
