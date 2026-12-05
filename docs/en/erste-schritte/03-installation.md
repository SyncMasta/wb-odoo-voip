---
id: "installation"
slug: "/installation"
title: "Installation"
sidebar_label: "Installation"
sidebar_position: 3
---

# Installation

1. Put `wb_voip` and `wb_license_client` into the addons path. Add `wb_voip_crm` for the CRM integration,
   `wb_voip_anlagen` for quick keys and call-list sync and, for an Ansitel PBX, also `wb_voip_ansitel` (it pulls in
   `wb_voip_anlagen`).
2. Update the app list (developer mode) and install **WB VoIP**. `wb_license_client` is installed as a dependency.
3. `wb_voip_crm` installs itself as soon as `crm` and `wb_voip` are installed (`auto_install`). It needs no setup of its own.
4. `wb_voip_anlagen` and `wb_voip_ansitel` do not install themselves. `wb_voip_anlagen` (free) brings quick keys and the
   "Feature codes" adapter for PBXs without an interface; `wb_voip_ansitel` (free) is only needed if your PBX is from
   Ansitel ([PBX integration](../module/wb_voip_anlagen/01-overview.md)). Both require `wb_voip` 19.0.9.2.0 or later; Odoo does not check module versions, so update
   `wb_voip` together with them.

The menus under Settings › Technical only show in developer mode (Settings › "Activate the developer mode").

When `wb_voip` is installed, the users `base.user_root` and `base.user_admin` are added once to the group "WB VoIP /
Administrator". You assign everyone else yourself ([Set up users](../module/wb_voip/05-users.md)).
