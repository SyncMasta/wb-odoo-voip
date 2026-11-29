===============
WB VoIP Project
===============

Brücke zwischen WB VoIP und Projekt (``project``): dynamische Favoriten-Gruppen mit den Kunden von Projekten und
ihren Aufgaben.

Installation
------------

Hängt an ``wb_voip`` und ``project`` und installiert sich selbst, sobald beide vorhanden sind (``auto_install``).
``wb_voip`` bleibt ohne ``project`` nutzbar; die Quelle „Projekt“ fehlt dann.

Funktion
--------

* Neue Quelle „Projekt“ für globale dynamische Favoriten-Gruppen (Einstellungen › Technisch › WB VoIP ›
  Favoriten-Gruppen) mit dem Feld „Projekte“.
* Mitglieder sind der Kunde jedes Projekts und die Kunden seiner Aufgaben, ohne Doppelte, nur Kontakte mit
  Rufnummer, nach Name sortiert.
* Projekte, Aufgaben und Kontakte zählen nur, wenn der lesende Benutzer sie lesen darf (Zugriffsrechte und
  Datensatzregeln gelten).
* Wird das Modul deinstalliert, werden Gruppen mit der Quelle „Projekt“ archiviert.
