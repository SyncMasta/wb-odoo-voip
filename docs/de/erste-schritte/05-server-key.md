---
id: "server-key"
slug: "/server-key"
title: "Server-Schlüssel WB_VOIP_FERNET_KEY"
sidebar_label: "Server-Schlüssel"
sidebar_position: 5
---

# Server-Schlüssel `WB_VOIP_FERNET_KEY`

SIP-Passwörter (und bei Ansitel die API-Token) speichert WB VoIP nur als Fernet-Chiffrat. Der Schlüssel liegt **nicht**
in Odoo, sondern nur in der Umgebung des Odoo-Prozesses.

1. Schlüssel erzeugen:

   ```bash
   python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

2. Ergebnis als Umgebungsvariable `WB_VOIP_FERNET_KEY` für den Odoo-Prozess setzen (Systemd-Unit, Container-Umgebung
   oder Ihre Verwaltung der Umgebungsvariablen) und Odoo neu starten. Bei mehreren Odoo-Workern oder -Servern auf derselben
   Datenbank muss überall derselbe Schlüssel stehen.
3. Schlüssel geheim halten: nie in die Datenbank, in Systemparameter, Logs, Tickets oder ein Repository. Eine Kopie
   gehört in den Passwortspeicher des Betreibers.

Fehlt der Schlüssel, lässt sich kein Passwort speichern und das Softphone meldet, dass es auf dem Server nicht konfiguriert ist.

:::warning Schlüsselwechsel und Verlust

Mit einem neuen Schlüssel lassen sich die gespeicherten Chiffrate nicht mehr lesen.
Alle SIP-Passwörter müssen dann neu eingegeben werden (jeder Benutzer unter Meine Präferenzen › Telefonie oder ein
VoIP-Administrator am Benutzer); bei Ansitel auch der zentrale und alle persönlichen Token. Einen Schlüssel also nur
bewusst wechseln.

:::
