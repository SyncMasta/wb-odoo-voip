---
id: "shortcuts-transfer"
slug: "/wb-voip/shortcuts-transfer"
title: "Tastenkürzel, Übergabe bei Annahme und Headset"
sidebar_label: "Tastenkürzel und Übergabe"
sidebar_position: 7
---

# Tastenkürzel, Übergabe bei Annahme und Headset

- **Tastenkürzel:** Meine Präferenzen › Telefonie › „Tastenkürzel“. Standard: Annehmen `Alt+Umschalt+Y`, Auflegen
  `Alt+Umschalt+E`, Halten `Alt+Umschalt+H`, Stumm `Alt+Umschalt+S`, Übergabe `Alt+Umschalt+R`, Softphone öffnen
  `Alt+Umschalt+P`, Favoriten 1 bis 9 `Strg+Umschalt+1` bis `9`. „Zuordnen“ nimmt die nächste Tastenkombination auf
  (Escape bricht ab), „Zurücksetzen“ stellt eine Zeile oder alle auf den Standard. Abgelehnt werden reservierte
  Kürzel (Browser und Odoo), Doppelbelegungen und `Strg+Alt` (AltGr). In Eingabefeldern wirken nur Annehmen und
  Auflegen, im Telefon-Tab nur, wenn ein Anruf klingelt bzw. die Leitung belegt ist; sonst geht die Taste an das Feld.
  In einem Neben-Tab ist der Anrufzustand nicht bekannt, dort fangen die beiden Kürzel die Taste auch ohne Anruf ab (am
  Mac sind `Wahl+Umschalt+Y`/`E` dort beim Tippen verloren; bei Bedarf andere Kürzel wählen). Das Kürzel gilt in jedem
  Odoo-Tab; ein Neben-Tab leitet es an den Telefon-Tab weiter, außer „Übergabe“: Die Eingabe der Zielnummer erscheint
  im Telefon-Tab, deshalb meldet ein Neben-Tab nur, dass die Übergabe dort zu finden ist.
  Grenzen: Windows kann `Alt+Umschalt` oder `Strg+Umschalt` zum Umschalten der Tastaturbelegung verwenden (dann in den
  Systemeinstellungen abschalten oder ein anderes Kürzel wählen); am Mac trifft `Alt+Umschalt+Y` bei deutscher
  Tastatur unter Umständen Z; Tastenkürzel von Odoo Enterprise oder Fremdmodulen kennt WB VoIP nicht.
- **Übergabe:** Dieselbe Seite wählt die Art, die ein Klick auf einen Favoriten im Gespräch auslöst: „direkt“, „mit
  Rückfrage“ oder „bei Annahme“. Bei „bei Annahme“ gilt die Wartezeit (5 bis 120 s, Standard 20 s): Der Anrufer bleibt
  in der Warteschleife beim Übergebenden, bis der Dritte annimmt; nimmt er nicht an (Zeit, besetzt, abgelehnt), ist der
  Anrufer wieder beim Übergebenden. Eine Mailbox des Dritten zählt als angenommen. Mit „Erst selbst sprechen“ spricht der
  Übergebende vorher mit dem Dritten, „Übergabe abbrechen“ holt den Anrufer zurück. Voraussetzung ist „Übergabe mit
  Rückfrage“ an der Anlage ([Anlage anlegen](02-create-pbx.md)). **Hinweis zu „direkt“:** Was geschieht, wenn niemand annimmt, bestimmt der
  Wählplan der Telefonanlage, nicht WB VoIP (bei einer Asterisk-Testanlage wurde der Anrufer nach dem Zeitablauf getrennt,
  ohne Rückruf zum Übergebenden). Wer den Anrufer zurückbekommen will, nimmt „bei Annahme“.
- **Headset:** siehe [Headset (wb_voip_headset)](../wb_voip_headset/02-setup.md).
