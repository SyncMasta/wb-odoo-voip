---
id: "rights"
slug: "/wb-voip/rights"
title: "Rechte"
sidebar_label: "Rechte"
sidebar_position: 8
---

# Rechte

Geprüft gegen Zugriffsrechte (`ir.model.access.csv`), Datensatzregeln und die Prüfungen im Code. „VoIP-Administrator“
ist die Gruppe „WB VoIP / Administrator“. **Die Systemverwaltung (Gruppe „Administration: Einstellungen“) schließt die
VoIP-Gruppen nicht ein.** Wer beides braucht, gehört beiden Gruppen an; nur `admin` und der Systembenutzer werden bei der
Installation in die VoIP-Gruppe aufgenommen.

| Aktion | Benutzer | VoIP-Administrator | Systemverwaltung |
|---|---|---|---|
| Softphone nutzen, anrufen, Anrufe annehmen | ja (mit Lizenz) | ja | nur mit VoIP-Gruppe |
| Eigene Anrufe und Protokolle sehen, anlegen, ändern | ja | ja | nur mit VoIP-Gruppe |
| Fremde Anrufe und Protokolle sehen | nein | ja, alle | nur mit VoIP-Gruppe |
| Anrufe und Protokolle löschen | nein | ja | nur mit VoIP-Gruppe |
| Eigenes SIP-Passwort setzen | ja | ja | nur mit VoIP-Gruppe |
| SIP-Passwort anderer Benutzer setzen | nein | ja | nur mit VoIP-Gruppe |
| SIP-Passwort lesen | nie | nie | nie (nur Chiffrat in der Datenbank) |
| Telefonanlage und Nebenstelle am Benutzer lesen | ja (VoIP-Benutzer) | ja | ja |
| Telefonanlage und Nebenstelle am Benutzer setzen | nein | ja | nur mit VoIP-Gruppe |
| Persönliche Einstellungen (Fenster, Favoriten, Kürzel, Wartezeit) lesen und ändern | nur die eigenen | nur die eigenen | bei allen Benutzern |
| Anlage lesen | ja | ja | ja |
| Anlage: Name, Modus, Heranholen-Präfix ändern | nein | ja | ja |
| Anlage anlegen, löschen; WebSocket-URL, SIP-Domain, ICE-Server, Land ändern | nein | nein (ohne Systemrecht) | ja |
| Anruf-Buttons und Assistent-Buttons ansehen | ja (nur Lesen) | ja, anlegen, ändern, löschen | nur mit VoIP-Gruppe |
| Buttons mit Python-Code anlegen oder ändern (Assistent) | nein | nein (ohne Systemrecht) | ja (mit VoIP-Administrator) |
| Fenster-Layouts und Layout-Designer | nein | ja (Menü nur mit Zugang zu den Einstellungen) | nur mit VoIP-Gruppe |
| Löschfrist, Team-Übersicht, Gesprächsdauer einstellen | nein | ja (Einstellungsseite braucht Zugang zu den Einstellungen) | nur mit VoIP-Gruppe |
| Lizenz aktivieren, Migration beantragen | nein | nein | ja |
| Anlagen-Anbindung: Schnittstelle (Typ, aktiv, Kennziffern), Ansitel-URL, zentraler Token, Zeitzone | nein | nein (ohne Systemrecht) | ja |
| Anlagen-Anbindung: Nebenstelle am Benutzer lesen (Block im Benutzerformular) | nein | ja | ja (mit VoIP-Administrator) |
| Anlagen-Anbindung: Nebenstelle, persönlicher Token, AB-Freigabe setzen | nein | nein (ohne Systemrecht) | ja (mit VoIP-Administrator) |
| Anlagen-Anbindung: Geräte lesen (Menü) | nein | ja | ja (Menü nur mit VoIP-Administrator) |
| Anlagen-Anbindung: Geräte ändern, „Geräte aus Anlage laden“, weitere interne Ziele | nein | nein (ohne Systemrecht) | ja |
| Anlagen-Anbindung: Tasten ansehen | ja (nur Lesen) | ja, Beschriftung, Art, Reihenfolge pflegen | nur mit VoIP-Gruppe |
| Anlagen-Anbindung: feste und interne Tastenziele setzen | nein | nein (ohne Systemrecht) | ja (mit VoIP-Administrator) |
| Ansitel: „Verbindung testen“ (bei „Kennziffern“ gibt es sie nicht) | nein | ja | ja (mit VoIP-Administrator) |
| Anlagen-Anbindung: Tasten schalten | ja, nur für sich | ja | nur mit VoIP-Gruppe |
| Anlagen-Anbindung: „Mein Handy“ setzen | ja, nur für sich | ja | ja |
| CRM: Anrufe und Protokolle am Vorgang sehen | eigene | alle | nur mit VoIP-Gruppe |
| CRM: technisches Feld Anruf → Vorgang lesen | nein | nein | ja (mit VoIP-Gruppe, sonst kein Zugriff auf Anrufe) |

Hinweis zu den Menüs: Das Menü „WB VoIP“ unter Einstellungen › Technisch ist für VoIP-Administratoren sichtbar, aber nur
im Entwicklermodus.

![Liste der Anrufe in der Verwaltung](img/wb_voip-anrufe-verwaltung.png)
