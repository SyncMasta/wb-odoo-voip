---
id: "overview"
slug: "/wb-voip-project/overview"
title: "Favourites from projects (wb_voip_project)"
sidebar_label: "Overview"
sidebar_position: 1
---

# Favourites from projects (`wb_voip_project`)

Bridge between WB VoIP and Project (`project`): dynamic favourite groups with the customers of projects and
of their tasks.

## Installation

Depends on `wb_voip` and `project` and installs itself as soon as both are present (`auto_install`).
`wb_voip` stays usable without `project`; the source "Project" is then missing.

## Function

- New source "Project" for global dynamic favourite groups (Settings › Technical › WB VoIP ›
  Favourite groups) with the field "Projects".
- Members are the customer of each project and the customers of its tasks, without duplicates, only contacts
  with a phone number, sorted by name.
- Projects, tasks and contacts only count if the reading user may read them (access rights and record
  rules apply).
- If the module is uninstalled, groups with the source "Project" are archived.

Favourites in general: [Favourites, window and contact card](../wb_voip/06-favourites.md).
