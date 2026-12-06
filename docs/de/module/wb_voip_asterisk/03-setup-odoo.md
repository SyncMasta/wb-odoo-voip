---
id: "setup-odoo"
slug: "/wb-voip-asterisk/setup-odoo"
title: "Einrichtung in Odoo"
sidebar_label: "Einrichtung in Odoo"
sidebar_position: 3
---

# Einrichtung in Odoo

**In Odoo** (Systemverwaltung, Anlage › „PBX-Schnittstelle“ = „Asterisk / FreePBX“, „Schnittstelle aktiv“):

1. **Asterisk-Profil:** „FreePBX“ oder „Asterisk“ (reines Asterisk mit eigenem Wählplan).
2. **AMI:** Host (Name oder IP, ohne Schema und Port), Port, „AMI mit TLS“ (Standard an, Port 5039; Zertifikat und
   Hostname werden geprüft, für eine eigene CA das CA-Zertifikat im PEM-Format eintragen), AMI-Benutzer und AMI-Secret.
   Wer TLS ausschaltet, bekommt im Formular den Port 5038 vorgeschlagen (nur, solange noch 5039 eingetragen ist) und eine
   Warnung: Ohne TLS gehen die AMI-Anmeldung und alle Weiterleitungsziele ungeschützt über das Netz.
3. **Amtsleitungen:** die Namen der PJSIP-Endpunkte der Trunks, einer je Zeile (FreePBX: Connectivity › Trunks).
   Kanäle der Techniken `DAHDI` und `IAX2` zählen immer als Amt. **Ohne Eintrag gibt es keinen Abgleich mit der
   Anrufliste**, denn die CDR-Zeilen von Asterisk nennen keine Richtung.
4. **CDR-Datenbank:** Art (MySQL/MariaDB oder PostgreSQL), Host, Port, Datenbank, Tabelle (wahlweise mit Schema, z. B.
   `public.cdr`), Benutzer, Passwort, TLS (Standard an) mit optionalem CA-Zertifikat und die **Zeitzone der CDR-Daten**
   ([Grenzen und Hinweise](04-limits.md)).

   ![Anlagen-Formular mit Asterisk-Anbindung](img/wb_voip_asterisk-anlage.png)

5. **„Verbindung testen“** (auch VoIP-Administratoren): meldet sich am AMI an, zählt die Endpunkte und liest danach die
   CDR-Tabelle. Den CDR-Teil prüft Odoo auch, wenn das AMI nicht eingerichtet ist oder scheitert; die Meldung nennt dann
   beide Teile, z. B. „AMI: Asterisk lehnt die AMI-Anmeldung ab. Anrufliste lesbar.“ Ist nur die CDR-Datenbank
   eingerichtet (kein AMI), gilt „AMI: Asterisk ist nicht eingerichtet. Anrufliste lesbar.“ als Erfolg; sind die AMI-Felder nur teilweise
   ausgefüllt (z. B. Host ohne Secret), erscheint dieselbe Meldung als Warnung.
6. **„Geräte aus der Anlage laden“** (nur Systemverwaltung): legt für jeden PJSIP-Endpunkt außer den Amtsleitungen ein
   Gerät an und ordnet es über SIP-Benutzer oder Nebenstelle einem Benutzer zu.
7. **Nebenstellen und Tasten** wie bei Ansitel ([Ansitel einrichten](../wb_voip_ansitel/02-setup.md), Schritte 2 und 5). Die Nebenstelle am Benutzer muss der
   **Name des PJSIP-Endpunkts** sein.
8. **PyMySQL** (nur für MySQL/MariaDB): Das Python-Paket muss auf dem Odoo-Server installiert sein (`pip install
   PyMySQL`, Debian/Ubuntu `python3-pymysql`, im eigenen Docker-Image per Dockerfile). Ohne das Paket lässt sich das
   Modul installieren und die Tasten gehen; nur der Abgleich fehlt, und „Verbindung testen“ meldet „Python-Paket
   PyMySQL fehlt auf dem Server.“. PostgreSQL nutzt das in Odoo enthaltene `psycopg2`.
