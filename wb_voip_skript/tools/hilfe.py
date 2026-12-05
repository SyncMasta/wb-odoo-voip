"""Online user guide of the call scripts (help button in the editor and the script form)."""

# Einzige Stelle für die Adressen der Anleitung; öffentlich, ohne Benutzerdaten
ANLEITUNG_DE = 'https://www.wissen-beratung.de/odoo/wb-voip/anleitung/skripte/'
ANLEITUNG_EN = 'https://www.wissen-beratung.de/en/odoo/wb-voip/guide/scripts/'


def anleitung_url(lang):
    """Return the guide URL for a language code: German for ``de*``, English otherwise."""
    return ANLEITUNG_DE if (lang or '').lower().startswith('de') else ANLEITUNG_EN
