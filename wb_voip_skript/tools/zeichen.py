"""Characters that are not accepted in texts entered for call scripts."""
import re

# Steuerzeichen außer Tab und Zeilenumbruch (NUL scheitert in PostgreSQL, andere stören die Anzeige)
# sowie C1-Steuerzeichen, Zeilen-/Absatztrenner und Bidi-Steuerung (Text, der anders aussieht als er ist)
STEUERZEICHEN = re.compile(
    '[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]')
