"""Characters and lengths that are accepted in texts entered for call scripts."""
import re

# Steuerzeichen außer Tab, Zeilenumbruch (LF) und Wagenrücklauf (CR) (NUL scheitert in PostgreSQL,
# andere stören die Anzeige) sowie C1-Steuerzeichen, Zeilen-/Absatztrenner und Bidi-Steuerung (Text,
# der anders aussieht als er ist)
STEUERZEICHEN = re.compile(
    '[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]')

# Für HTML-Texte (Schritttext, Einwand-Antwort): erlaubt sind Tab, LF und CR; andere C0-Steuerzeichen
# und DEL, vor allem NUL, lehnen PostgreSQL bzw. der HTML-Parser ab
HTML_STEUERZEICHEN = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')

# Längengrenzen der Texte (Editor und Modell-Constraints)
MAX_NAME = 200
MAX_HTML = 50000
MAX_KURZ = 100
MAX_FRAGE_TEXT = 500
MAX_FELDNAME = 64


def text_fehler(wert, maximum, html=False):
    """Return ``'laenge'`` if ``wert`` is longer than ``maximum``, ``'zeichen'`` if it contains
    forbidden characters (see ``STEUERZEICHEN``/``HTML_STEUERZEICHEN``), else ``None``."""
    if len(wert) > maximum:
        return 'laenge'
    if (HTML_STEUERZEICHEN if html else STEUERZEICHEN).search(wert):
        return 'zeichen'
    return None
