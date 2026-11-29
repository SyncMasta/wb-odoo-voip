===============
WB VoIP Headset
===============

Tasten eines USB-Headsets (HID-Klasse „Telephony“) steuern das WB-VoIP-Softphone, die LEDs am Headset zeigen
den Zustand. Läuft über WebHID in Chrome und Edge.

Installation
------------

Hängt nur an ``wb_voip`` und wird bewusst installiert (kein ``auto_install``). Ohne das Modul oder ohne
verbundenes Headset ändert sich nichts, der Browser fragt nie von selbst nach einem Gerät.

Einrichtung
-----------

Mein Profil › Telefonie › Headset › „Headset verbinden“. Der Browser zeigt die angeschlossenen
Telefonie-Geräte, nach der Auswahl ist das Headset erlaubt. Danach verbindet sich der Odoo-Tab, in dem das
Telefon läuft, selbst mit dem Headset, auch nach dem Abziehen und Wiedereinstecken oder beim Wechsel des
Telefon-Tabs. „Trennen“ widerruft die Erlaubnis.

Funktion
--------

* Hörer-Taste (Hook Switch): Abheben beim Klingeln nimmt an, Auflegen im Gespräch legt auf. Der Hook ist ein
  Zustand: Headset und Odoo-Knöpfe ergeben immer denselben Zustand, Meldungen ohne Änderung bewirken nichts.
  Headsets, die die Taste nur als Impuls melden, nehmen beim Klingeln an und legen im Gespräch auf.
* Stumm-Taste (Phone Mute) schaltet Stumm um, Flash hält bzw. holt zurück.
* LEDs: Ring beim Klingeln, Off-Hook im Gespräch, Mute bei Stumm. Meldet das Headset innerhalb von 300 ms nach
  einer eigenen Ausgabe den Hook- oder Stumm-Zustand zurück, gilt das als Echo und bewirkt nichts.
* Ist eine Taste im aktuellen Zustand ohne Wirkung, erscheint der Hinweis als Benachrichtigung.
* Selbsttest: zeigt im Telefon-Tab jedes erkannte Ereignis; unbekannte Reports nur mit Report-ID und Länge.
* Lage der Tasten und LEDs aus den Report-Deskriptoren des Geräts; Yealink-Profil über die Hersteller-ID,
  sonst das allgemeine HID-Telephony-Profil.

Datenschutz
-----------

Gerätename, Hersteller- und Produkt-ID werden nur im Browser angezeigt; nichts davon geht an den Server oder
in Logs. Es werden keine Einstellungen gespeichert.

Grenzen
-------

* Nur Chrome und Edge (WebHID); Firefox und Safari zeigen einen Hinweis, Telefonieren bleibt unverändert.
* Die Tasten wirken nur im Telefon-Tab; der Selbsttest läuft deshalb auch nur dort.
* Ein Headset ohne Off-Hook-LED legt über die Hörer-Taste erst nach einem erkannten Abheben auf.
