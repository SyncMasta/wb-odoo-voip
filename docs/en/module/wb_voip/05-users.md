---
id: "users"
slug: "/wb-voip/users"
title: "Set up users"
sidebar_label: "Set up users"
sidebar_position: 5
---

# Set up users

1. **Assign the group:** user form › access rights, section "Productivity", field "WB VoIP": "User" for everyone who phones, "Administrator" for
   managing PBXs, extensions and settings. The administrator group includes the user group. **System administrators do not get the VoIP groups
   automatically:** for the VoIP menus and settings they need the group "WB VoIP / Administrator" as well.

   ![User access rights, Productivity category with the WB VoIP groups](img/wb_voip-rechte.png)

2. **Extension:** user form, tab "Telephony" (only VoIP administrators may change it; everyone else sees the fields
   read-only): choose the PBX and the SIP user (the extension on the PBX). Each extension belongs to exactly one user and
   one PBX.

   ![Telephony tab in the user form](img/wb_voip-benutzer-telefonie.png)

3. **SIP password:** the user sets it under My Preferences › **Telephony** ("SIP password"), or a VoIP administrator on the
   user form. The field is write-only, never readable; "Saved – enter again to change" shows that one exists. It is
   decrypted only when the user logs in to the PBX.

   ![User preferences, Telephony tab](img/wb_voip-einstellungen.png)

4. The user reloads Odoo. The phone icon in the top bar shows the state: green connected, grey off, yellow in another tab,
   red disconnected, without license or not set up. On the first incoming call the browser asks for notification and
   microphone permission.
