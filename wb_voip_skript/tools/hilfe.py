"""Online user guide of the call scripts (help button in the editor and the script form)."""

# Einzige Stelle für die Adressen der Anleitung; öffentlich, ohne Benutzerdaten
ANLEITUNG_DE = 'https://docs.wissen-beratung.de/wb-voip/19/skripte/'
ANLEITUNG_EN = 'https://docs.wissen-beratung.de/en/wb-voip/19/scripts/'


def anleitung_url(lang):
    """Return the guide URL for a language code: German for ``de*``, English otherwise."""
    return ANLEITUNG_DE if (lang or '').lower().startswith('de') else ANLEITUNG_EN
