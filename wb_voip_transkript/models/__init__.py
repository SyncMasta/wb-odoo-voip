# Lizenzprodukt dieses Moduls; zusätzlich zu 'VOIP' bei jeder öffentlichen Methode geprüft
PRODUKT_CODE = 'VTRS'

# Fristen und Grenzen (Global Constraints, exakt so verwenden)
STUECK_S = 10  # Länge eines Tonstücks im Browser (Sekunden)
MAX_STUECK_BYTES = 2 * 1024 * 1024  # größtes angenommenes Tonstück
MAX_DAUER_MIN_STANDARD = 90  # längste Aufnahme (Minuten), danach Stopp
TON_FRIST_H_STANDARD = 24  # Ton spätestens so viele Stunden nach Aufnahme löschen
TON_FRIST_H_MAX = 72  # höchste einstellbare Tonfrist (Stunden)
ABBRUCH_OHNE_STUECK_MIN = 5  # Aufnahme ohne neues Stück so lange → abgebrochen
BACKOFF_MIN = (1, 5, 15, 60, 120, 240)  # Wartezeiten zwischen Versuchen (Minuten)
MAX_FEHLERZEIT_H = 24  # nach so vielen Stunden Fehlern endgültig „fehler“
# Anbieteraufrufe, die der Cron-Lauf nicht überlebt hat (Zeitlimit, Neustart): danach endgültig „fehler“,
# damit ein abgebrochener Lauf einen bezahlten Aufruf nie jede Minute wiederholt (Global Constraints)
MAX_ABBRUECHE = 3
UPLOAD_TOKEN_MIN = 120  # Gültigkeit des Upload-Tokens (Minuten)
NACHWEIS_JAHRE = 3  # Aufbewahrung des Einwilligungsnachweises (Jahre)
WEBHOOK_MAX_BYTES = 64 * 1024  # größter angenommener Webhook-Body
WEBHOOK_GRENZE_IP = 20  # Webhook-Aufrufe je IP …
FENSTER_S = 60  # … in diesem Zeitfenster (Sekunden)

from . import adapter  # noqa: E402
from . import anbieter  # noqa: E402
from . import zusammenfasser  # noqa: E402
from . import adapter_voxtral  # noqa: E402
from . import adapter_whisper  # noqa: E402
from . import adapter_sally  # noqa: E402
from . import zusammenfasser_claude  # noqa: E402
from . import zusammenfasser_mistral  # noqa: E402
from . import einwilligung  # noqa: E402
from . import auftrag  # noqa: E402
from . import auftrag_ablauf  # noqa: E402
from . import auftrag_anwenden  # noqa: E402
from . import res_partner  # noqa: E402
from . import res_users  # noqa: E402
from . import res_company  # noqa: E402
from . import res_config_settings  # noqa: E402
from . import aufnahme  # noqa: E402
from . import ir_http  # noqa: E402
from . import diktat  # noqa: E402
from . import aufbewahrung  # noqa: E402
from . import res_partner_rechte  # noqa: E402
