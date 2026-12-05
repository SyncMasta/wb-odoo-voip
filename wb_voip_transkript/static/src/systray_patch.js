import { patch } from "@web/core/utils/patch";

import { Softphone } from "@wb_voip/softphone/softphone";
import { WbVoipSystray } from "@wb_voip/softphone/systray";

import { AufnahmeAnzeige } from "./aufnahme_anzeige";

// Roter Punkt mit Laufzeit im Softphone-Kopf und an der Systray (Vorlagen in systray_patch.xml)
patch(Softphone, {
    components: { ...Softphone.components, AufnahmeAnzeige },
});

patch(WbVoipSystray, {
    components: { ...(WbVoipSystray.components || {}), AufnahmeAnzeige },
});
