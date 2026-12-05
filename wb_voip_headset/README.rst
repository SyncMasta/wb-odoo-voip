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

Meine Präferenzen › Telefonie › Headset › „Headset verbinden“. Der Browser zeigt die angeschlossenen
Telefonie-Geräte, nach der Auswahl ist das Headset erlaubt. Danach verbindet sich der Odoo-Tab, in dem das
Telefon läuft, selbst mit dem Headset, auch nach dem Abziehen und Wiedereinstecken oder beim Wechsel des
Telefon-Tabs. „Trennen“ widerruft die Erlaubnis.

Funktion
--------

* Hörer-Taste (Hook Switch): Abheben beim Klingeln nimmt an, Auflegen bei belegter Leitung legt auf. Belegt
  ist die Leitung im Gespräch, bei einem ausgehenden Anruf (auch Klick auf eine Nummer, solange es noch
  klingelt), während einer Rückfrage und während eine Übergabe bei Annahme wartet. Auflegen bricht dann den
  ausgehenden Anruf ab bzw. beendet die Rückfrage oder die wartende Übergabe, das gehaltene Gespräch kommt
  zurück. Der Hook ist ein Zustand: Headset und Odoo-Knöpfe ergeben immer denselben Zustand, Meldungen ohne
  Änderung bewirken nichts. Headsets, die die Taste nur als Impuls melden, nehmen beim Klingeln an und legen
  bei belegter Leitung auf.
* Auflegen nach Off-Hook-LED: Hat Odoo die Off-Hook-LED eingeschaltet, gilt das Headset als abgehoben, auch
  wenn es das nie mit „abgehoben“ bestätigt. Ein danach gemeldetes „aufgelegt“ legt auf, wenn sich das
  Hook-Bit gegenüber dem letzten Report geändert hat oder wenn es als erster Report seit der LED-Ausgabe ohne
  andere Taste kommt. Kommt das Hook-Bit nur zusammen mit einer anderen Taste (z. B. Stumm an einem
  aufgelegten Headset mit Hook-Schalter), legt das nicht auf.
* Stumm-Taste (Phone Mute) schaltet Stumm um, Flash hält bzw. holt zurück.
* LEDs: Ring beim Klingeln, Off-Hook bei belegter Leitung (siehe oben; ein Klick auf eine Nummer schaltet sie
  sofort an, damit Funk-Headsets die Audioverbindung schon für das Freizeichen öffnen), Mute bei Stumm. Meldet das Headset innerhalb von 300 ms nach
  einer eigenen Ausgabe den Hook- oder Stumm-Zustand zurück, gilt das als Echo und bewirkt nichts.
* Ist eine Taste im aktuellen Zustand ohne Wirkung, erscheint der Hinweis als Benachrichtigung.
* Selbsttest: zeigt im Telefon-Tab jedes erkannte Ereignis und bei jeder Änderung, welche LEDs Odoo setzt;
  Reports ohne Telefonie-Funktion (z. B. Lautstärke) und unbekannte Reports nur mit Report-ID und Länge. Hat
  das Headset keine Off-Hook-LED, sagt der Selbsttest das beim Verbinden.
* Lage der Tasten und LEDs aus den Report-Deskriptoren des Geräts; Yealink-Profil über die Hersteller-ID,
  sonst das allgemeine HID-Telephony-Profil.

Geprüfte Geräte
---------------

* Yealink BH74 mit Dongle BT51 (Chrome, Dezember 2026): eingehend annehmen und auflegen mit der Hörer-Taste,
  ausgehend Freizeichen im Headset und auflegen mit der Hörer-Taste. Stumm nur im Gerät (siehe Grenzen).

Datenschutz
-----------

Gerätename, Hersteller- und Produkt-ID werden nur im Browser angezeigt; nichts davon geht an den Server oder
in Logs. Damit alle Tabs und ein Neuladen dasselbe Headset nehmen, merkt sich der Browser die Kennung des
gewählten Headsets (Hersteller-ID, Produkt-ID, Produktname) im lokalen Speicher
(``wb_voip_headset.bevorzugt``); sie verlässt den Browser nie, „Trennen“ löscht sie. Zwischen den Tabs geht
nur ein Anstoß ohne Gerätedaten. Am Benutzer in Odoo wird nichts gespeichert.

Grenzen
-------

* Nur Chrome und Edge (WebHID); Firefox und Safari zeigen einen Hinweis, Telefonieren bleibt unverändert.
* Die Tasten wirken nur im Telefon-Tab; der Selbsttest läuft deshalb auch nur dort.
* Ein Headset ohne Off-Hook-LED legt über die Hörer-Taste erst nach einem erkannten Abheben auf.
* Ein Headset, das die Off-Hook-LED nicht mit „abgehoben“ bestätigt und nach der LED-Ausgabe schon zusammen
  mit einer anderen Taste „aufgelegt“ gemeldet hat, legt mit einem weiteren gleichen „aufgelegt“ nicht auf:
  Das ist von einer Wiederholung nicht zu unterscheiden. Dann in Odoo auflegen.
* Manche Headsets schalten Stumm nur im Gerät und melden es nicht an Odoo (z. B. Yealink BH74). Odoo zeigt
  dann nicht stumm, die Mute-LED bleibt aus.
* Chrome teilt ein Headset oft in mehrere HID-Objekte (z. B. Tasten und LEDs); sie werden über Hersteller-,
  Produkt-ID und Namen zusammengefasst. Zwei Headsets desselben Modells lassen sich daran nicht unterscheiden:
  Genutzt wird je Sammlungsart nur ein Objekt, das zweite Headset bleibt ungenutzt (bei geteilten Geräten
  können Tasten und LEDs dann von verschiedenen Exemplaren stammen). Nur ein Headset je Modell anschließen.
  Objekte ohne Angaben zu ihren Sammlungen (``collections``) haben dieselbe leere Signatur und gelten als ein
  Objekt.
* Die Art der Stumm-Taste (Taster oder Schalter) wird beim Benutzen erkannt. Bis dahin bewirkt das Loslassen
  nichts; hält man einen Taster beim allerersten Druck länger als 2 Sekunden, schaltet das Loslassen einmal
  zurück.
