---
id: "prepare-pbx"
slug: "/wb-voip-asterisk/prepare-pbx"
title: "Anlage vorbereiten"
sidebar_label: "Anlage vorbereiten"
sidebar_position: 2
---

# Anlage vorbereiten

## 1. AMI-Benutzer an der Anlage

Bei reinem Asterisk in `manager.conf`, bei FreePBX in `manager_custom.conf` (nicht in
der von FreePBX erzeugten `manager.conf`, die FreePBX beim Übernehmen der Konfiguration neu schreibt):

```ini
[wbvoip]
secret = <lang, zufällig>
deny = 0.0.0.0/0.0.0.0
permit = <IP des Odoo-Servers>/255.255.255.255
read =
write = system        ; nur mit eingeschalteten Lampen: write = system,call
```

- **Restrisiko:** Mit `write = system` erlaubt Asterisk auch Aktionen wie `GetConfig` (liest Konfigurationsdateien,
  also auch SIP-Passwörter) und `ModuleLoad`; einzelne Aktionen lassen sich in Asterisk nicht sperren. Odoo sendet nur
  `DBGet`, `DBPut`, `DBDel`, `PJSIPShowEndpoints` und `Ping` (dazu `Challenge`, `Login`, `Logoff`), mit eingeschalteten
  Lampen zusätzlich `Setvar`, und nie eine andere Aktion (Positivliste im Code).
- Den Zugang deshalb wie ein Administratorkennwort behandeln: `permit` nur für die IP des Odoo-Servers (läuft Odoo in
  Docker hinter NAT, sieht die Anlage die Adresse des Hosts), TLS einschalten (`[general]`: `tlsenable = yes`,
  üblich Port 5039, Zertifikat der Anlage). In Odoo ist TLS deshalb Standard (Port 5039); ohne TLS warnt das Formular.
  In Odoo liegt das Secret verschlüsselt und nur für die Systemverwaltung.
- Die **Lampen am Tischtelefon** (Schalter „Lampen am Telefon (Gerätestatus)“ an der Anlage, nur Profil FreePBX,
  Standard aus) setzen `Custom:DND<Nebenstelle>` und `Custom:CF<Nebenstelle>` und brauchen zusätzlich `write = call`.
  Sie gehen nur für rein numerische Nebenstellen mit höchstens 20 Ziffern. Scheitert das Setzen, schreibt das Log eine
  Warnung; maßgeblich bleibt die AstDB.

## 2. Nur-Lese-Benutzer für die CDR-Datenbank

Nur `SELECT` auf die eine Tabelle:

- MySQL/MariaDB (FreePBX: Datenbank `asteriskcdrdb`, Tabelle `cdr`):

  ```sql
  CREATE USER 'wbvoip_cdr'@'<Odoo-IP>' IDENTIFIED BY '<lang, zufällig>';
  GRANT SELECT ON asteriskcdrdb.cdr TO 'wbvoip_cdr'@'<Odoo-IP>';
  ```

  Mit TLS zusätzlich `ALTER USER 'wbvoip_cdr'@'<Odoo-IP>' REQUIRE SSL;`.
- PostgreSQL (`cdr_pgsql`):

  ```sql
  CREATE ROLE wbvoip_cdr LOGIN PASSWORD '<lang, zufällig>';
  GRANT CONNECT ON DATABASE <cdr-datenbank> TO wbvoip_cdr;
  GRANT USAGE ON SCHEMA public TO wbvoip_cdr;
  GRANT SELECT ON public.cdr TO wbvoip_cdr;
  ```

  In `pg_hba.conf` nur eine Zeile `hostssl <cdr-datenbank> wbvoip_cdr <Odoo-IP>/32 scram-sha-256`.

Odoo setzt die Sitzung selbst auf nur lesend und begrenzt jede Abfrage: PostgreSQL 15 Sekunden (`statement_timeout`),
MariaDB/MySQL 12 Sekunden (`max_statement_time` bzw. `max_execution_time`), also vor dem Lese-Zeitlimit von 15 Sekunden
auf der Odoo-Seite. Bricht der Server ab, verkleinert der Abgleich das Zeitfenster. Bei einer selbst angelegten
CDR-Tabelle einen **Index auf `calldate`** anlegen (die Abfrage filtert und sortiert danach), z. B.
`CREATE INDEX cdr_calldate ON cdr (calldate);`, falls er fehlt. Ohne Index liest der Server bei jedem Lauf die ganze
Tabelle und erreicht bei großen Tabellen das Zeitlimit.

## 3. Firewall

AMI (5038/5039) und Datenbank (3306/5432) nur von der IP des Odoo-Servers erreichbar machen, nie aus
dem Internet.
