WB VoIP Asterisk / FreePBX
==========================

Adapter für Asterisk- und FreePBX-Anlagen in WB VoIP (Version 19.0.1.0.0), hängt an ``wb_voip_anlagen``. Kostenlos,
es gilt die WB-VoIP-Lizenz.

* Schnelltasten Weiterleitung (sofort) und Nicht stören über das Asterisk Manager Interface (AMI): Odoo schreibt die
  AstDB-Schlüssel der FreePBX-Kennziffern (``CF/<Nebenstelle>`` = Ziel, ``DND/<Nebenstelle>`` = ``YES``, aus =
  Schlüssel löschen) und liest sie für den echten Zustand. Keine AB-Taste (dafür hat FreePBX weder Schlüssel noch
  Kennziffer; die Taste wird nicht angezeigt).
* Profil „FreePBX“ (Standard) oder „Asterisk“ (reines Asterisk; der eigene Wählplan muss dieselben Schlüssel
  auswerten). Nur im Profil FreePBX optional die Lampen am Tischtelefon (``Custom:DND<Nst>``/``Custom:CF<Nst>``,
  Standard aus, braucht ``write = call``).
* Geräte aus ``PJSIPShowEndpoints``; Knopf „Geräte aus der Anlage laden“ (nur Systemverwaltung).
* Abgleich mit der Anrufliste aus der CDR-Datenbank (MySQL/MariaDB über PyMySQL, PostgreSQL über ``psycopg2``) mit
  einem Nur-Lese-Benutzer. Voraussetzung: Amtsleitungen (Endpunktnamen der Trunks) an der Anlage eingetragen.
* Knopf „Verbindung testen“ (VoIP-Administratoren): AMI-Anmeldung, ``Ping``, Zahl der Endpunkte, danach die CDR-Tabelle
  (auch wenn das AMI nicht eingerichtet ist oder scheitert; die Meldung nennt beide Teile).

Sicherheit
----------

* Alle Felder der Schnittstelle nur für die Systemverwaltung. AMI-Secret und Datenbank-Passwort nur als
  Fernet-Chiffrat (Schlüssel ``WB_VOIP_FERNET_KEY``), nur schreibbar, nie in Log, Bus, Cache oder Fehlermeldung.
* Einzige Netzstellen: ``tools/ami.py`` (AMI, kurze Sitzung je Anfrage, Zeitlimits, Größenlimits) und
  ``tools/cdr_db.py`` (eine Verbindung je Abgleich, Sitzung nur lesend, Abfrage höchstens 15 s, nur ``SELECT`` mit
  Parametern).
* AMI-Positivliste: gesendet werden nur ``Challenge``, ``Login``, ``Logoff``, ``Ping``, ``DBGet``, ``DBPut``,
  ``DBDel``, ``PJSIPShowEndpoints``, mit eingeschalteten Lampen zusätzlich ``Setvar`` (nur Gerätestatus).
* Restrisiko: Der AMI-Benutzer braucht ``write = system``; damit erlaubt Asterisk auch ``GetConfig`` und
  ``ModuleLoad``. Deshalb ``permit`` nur für die IP des Odoo-Servers, TLS und Firewall (Einrichtung).
* Netzziele: private Netze erlaubt; Loopback, Link-Local, Multicast und reservierte Adressen gesperrt. Loopback gibt
  nur der Systemparameter ``wb_voip_asterisk.loopback_erlaubt`` = ``1`` frei.
* Ändert jemand ohne Systemrecht (über Code mit Superuser-Rechten) ein Verbindungsfeld, wird das zugehörige
  gespeicherte Secret bzw. Passwort verworfen.

Einrichtung
-----------

Ausführlich mit Beispielen für ``manager.conf``/``manager_custom.conf``, die Rechte des CDR-Benutzers und allen
Grenzen: ``docs/einrichtung.md`` (Deutsch) bzw. ``docs/setup.md`` (Englisch), Abschnitt 10 „Adapter Asterisk/FreePBX“.

1. Modul ``wb_voip_asterisk`` installieren (installiert sich nicht von selbst). Für MySQL/MariaDB das Python-Paket
   PyMySQL auf dem Odoo-Server installieren (``pip install PyMySQL`` bzw. ``python3-pymysql``).
2. An der Anlage: AMI-Benutzer (``read`` leer, ``write = system``, ``permit`` nur Odoo-IP, TLS), Nur-Lese-Benutzer der
   CDR-Datenbank, Firewall nur für die Odoo-IP.
3. In Odoo (Einstellungen › Technisch › WB VoIP › Telefonanlagen): „PBX-Schnittstelle“ = „Asterisk / FreePBX“,
   „Schnittstelle aktiv“, Profil, AMI, Amtsleitungen, CDR-Datenbank, Zeitzone der CDR-Daten. Dann „Verbindung testen“
   und „Geräte aus der Anlage laden“.
4. Am Benutzer die Nebenstelle = Name des PJSIP-Endpunkts.

Bekannte Grenzen
----------------

* Nur Sofort-Umleitung (``CF``); ``CFB``/``CFU`` bleiben unberührt. Keine AB-Taste.
* Kennung = Endpunktname = Nebenstelle; benannte Endpunkte ohne passende Nebenstelle ergeben graue Tasten.
* Die Zeitzone der CDR-Daten muss zu ``/etc/localtime`` der Anlage passen (Asterisk ignoriert ``TZ``); nach einer
  Änderung Asterisk neu starten; bei ``usegmtime = yes`` bzw. ``timezone = UTC`` die Zone UTC wählen.
* TLS für AMI und CDR-Datenbank ist Standard; ohne TLS warnt das Formular.
* MySQL/MariaDB mit TLS: PyMySQL verbindet über den Namen, es bleibt ein kleines DNS-Rebinding-Fenster. PostgreSQL:
  ein Zertifikatsfehler erscheint als „nicht erreichbar“; PostgreSQL mit TLS ist nicht im Labor geprüft.
* Hostnamen nur ASCII (IDN als ``xn--…``), keine IPv6-Zonen-IDs; NAT64-/6to4-Adressen werden nicht entpackt.
* Eine Handy-Mailbox hinter einer Weiterleitung zählt als Weiterleitung.
