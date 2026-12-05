---
id: "overview"
slug: "/wb-voip-hr/overview"
title: "Favourites by department (wb_voip_hr)"
sidebar_label: "Overview"
sidebar_position: 1
---

# Favourites by department (`wb_voip_hr`)

Bridge between WB VoIP and Employees (`hr`): dynamic favourite groups with the colleagues of one or
more departments.

## Installation

Depends on `wb_voip` and `hr` and installs itself as soon as both are present (`auto_install`).
`wb_voip` stays usable without `hr`; the source "Department" is then missing.

## Function

- New source "Department" for global dynamic favourite groups (Settings › Technical › WB VoIP ›
  Favourite groups) with the field "Departments".
- Members are the users of the employees of these departments, as far as they can make calls: active
  internal VoIP users with an extension on the same PBX and in the same company, not oneself.
- The search runs with the rights of the reading user (`hr.employee.public`, record rules apply).
- If the module is uninstalled, groups with the source "Department" are archived.

Favourites in general: [Favourites, window and contact card](../wb_voip/06-favourites.md).
