---
id: "users"
slug: "/wb-voip/users"
title: "Benutzer einrichten"
sidebar_label: "Benutzer einrichten"
sidebar_position: 5
---

# Benutzer einrichten

1. **Gruppe zuweisen:** Benutzerformular › Zugriffsrechte, Bereich „Produktivität“, Feld „WB VoIP“: „Benutzer“ für alle,
   die telefonieren, „Administrator“ für die Pflege von Anlagen, Nebenstellen und Einstellungen. Der Administrator schließt die
   Benutzergruppe ein. **Systemadministratoren (Gruppe „Administration: Einstellungen“) bekommen die VoIP-Gruppen nicht
   automatisch:** Für die VoIP-Menüs und -Einstellungen brauchen auch sie die Gruppe „WB VoIP / Administrator“.

   ![Zugriffsrechte eines Benutzers, Kategorie Produktivität mit den WB-VoIP-Gruppen](img/wb_voip-rechte.png)

2. **Nebenstelle:** Benutzerformular, Reiter „Telefonie“ (ändern dürfen nur VoIP-Administratoren, alle anderen sehen die Felder nur schreibgeschützt): Telefonanlage und SIP-Benutzer (die Nebenstelle auf
   der Anlage) wählen. Jede Nebenstelle gehört genau einem Benutzer und einer Anlage.

   ![Reiter Telefonie im Benutzerformular](img/wb_voip-benutzer-telefonie.png)

3. **SIP-Passwort:** setzt der Benutzer selbst unter Meine Präferenzen › **Telefonie** (Feld „SIP-Passwort“) oder ein
   VoIP-Administrator im Benutzerformular. Das Feld ist nur schreibbar, nie lesbar; die Anzeige „Gespeichert – zum Ändern
   neu eingeben“ zeigt, dass eines vorliegt. Entschlüsselt wird es nur bei der Anmeldung des Benutzers selbst.

   ![Benutzereinstellungen, Reiter Telefonie](img/wb_voip-einstellungen.png)

4. Der Benutzer lädt Odoo neu. Das Telefonsymbol in der Kopfzeile zeigt den Zustand: grün verbunden, grau aus, gelb in
   einem anderen Tab, rot getrennt, ohne Lizenz oder nicht eingerichtet. Beim ersten eingehenden Anruf fragt der Browser
   nach der Erlaubnis für Benachrichtigungen und Mikrofon.
