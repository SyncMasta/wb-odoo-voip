==========
WB VoIP HR
==========

Brücke zwischen WB VoIP und Mitarbeiter (``hr``): dynamische Favoriten-Gruppen mit den Kollegen einer oder
mehrerer Abteilungen.

Installation
------------

Hängt an ``wb_voip`` und ``hr`` und installiert sich selbst, sobald beide vorhanden sind (``auto_install``).
``wb_voip`` bleibt ohne ``hr`` nutzbar; die Quelle „Abteilung“ fehlt dann.

Funktion
--------

* Neue Quelle „Abteilung“ für globale dynamische Favoriten-Gruppen (Einstellungen › Technisch › WB VoIP ›
  Favoriten-Gruppen) mit dem Feld „Abteilungen“.
* Mitglieder sind die Benutzer der Mitarbeitenden dieser Abteilungen, soweit sie telefonieren können: aktive
  interne VoIP-Benutzer mit Nebenstelle an derselben Anlage und in derselben Firma, nicht man selbst.
* Gesucht wird mit den Rechten des lesenden Benutzers (``hr.employee.public``, Datensatzregeln gelten).
* Wird das Modul deinstalliert, werden Gruppen mit der Quelle „Abteilung“ archiviert.
