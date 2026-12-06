---
id: "rights"
slug: "/wb-voip/rights"
title: "Rights"
sidebar_label: "Rights"
sidebar_position: 8
---

# Rights

Checked against the access rights (`ir.model.access.csv`), record rules and the checks in code. "VoIP administrator" is
the group "WB VoIP / Administrator". **System administrators (group "Administration: Settings") do not include the VoIP
groups.** Whoever needs both belongs to both groups; only `admin` and the system user are added to the VoIP group on
installation.

| Action | User | VoIP administrator | System administrators |
|---|---|---|---|
| Use the softphone, place and take calls | yes (with license) | yes | only with a VoIP group |
| See, create, edit own calls and call logs | yes | yes | only with a VoIP group |
| See other users' calls and call logs | no | yes, all | only with a VoIP group |
| Delete calls and call logs | no | yes | only with a VoIP group |
| Set own SIP password | yes | yes | only with a VoIP group |
| Set another user's SIP password | no | yes | only with a VoIP group |
| Read a SIP password | never | never | never (only ciphertext in the database) |
| Read PBX and extension on a user | yes (VoIP users) | yes | yes |
| Set PBX and extension on a user | no | yes | only with a VoIP group |
| Read and change personal settings (window, favourites, shortcuts, wait time) | own only | own only | for every user |
| Read a PBX | yes | yes | yes |
| PBX: change name, mode, pick-up prefix | no | yes | yes |
| PBX: create, delete; change WebSocket URL, SIP domain, ICE servers, country | no | no (without system right) | yes |
| View call buttons and wizard buttons | yes (read only) | yes, create, edit, delete | only with a VoIP group |
| Create or change buttons with Python code (wizard) | no | no (without system right) | yes (with VoIP administrator) |
| Window layouts and layout designer | no | yes (menu needs access to Settings) | only with a VoIP group |
| Set retention period, team overview, call duration | no | yes (the settings page needs access to Settings) | only with a VoIP group |
| Activate license, request migration | no | no | yes |
| PBX integration: interface (type, active, feature codes), Ansitel URL, central token, time zone | no | no (without system right) | yes |
| PBX integration: read the extension on a user (block on the user form) | no | yes | yes (with VoIP administrator) |
| PBX integration: set extension, personal token, voicemail release | no | no (without system right) | yes (with VoIP administrator) |
| PBX integration: read devices (menu) | no | yes | yes (menu only with VoIP administrator) |
| PBX integration: change devices, "Load devices from PBX", additional internal targets | no | no (without system right) | yes |
| PBX integration: view keys | yes (read only) | yes, maintain label, kind, order | only with a VoIP group |
| PBX integration: set fixed and internal key targets | no | no (without system right) | yes (with VoIP administrator) |
| Ansitel: "Test connection" (not available for "Feature codes") | no | yes | yes (with VoIP administrator) |
| PBX integration: switch keys | yes, for themselves only | yes | only with a VoIP group |
| PBX integration: set "My mobile phone" | yes, for themselves only | yes | yes |
| CRM: see calls and call logs on the opportunity | own | all | only with a VoIP group |
| CRM: read the technical field call → opportunity | no | no | yes (with a VoIP group, otherwise no access to calls) |

Note on menus: the "WB VoIP" menu under Settings › Technical is visible to VoIP administrators, but only in developer mode.

![Calls list in the back end](img/wb_voip-anrufe-verwaltung.png)
