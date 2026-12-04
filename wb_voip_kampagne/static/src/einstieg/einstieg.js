import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";

import { REITER } from "../reiter/listen_reiter";

const VOLLBILD = "wb_voip_kampagne.arbeitsplatz_action";

/**
 * Menü „Call lists“: öffnet den Arbeitsplatz der Variante des Benutzers (Server entscheidet,
 * ``res.users.wb_voip_kampagne_einstieg``).
 *
 * - ``voll``: Vollbild-Arbeitsplatz.
 * - ``reiter``: Softphone mit dem Reiter „Lists“; gibt es den Reiter nicht (Telefon aus, keine
 *   Agentenrolle), Vollbild mit Hinweis.
 * - ``leiste``: den nächsten Vorgang (eigene Sperre zuerst) im Formular mit der Leiste; ohne Lead
 *   ein Hinweis.
 *
 * Fehler (z. B. Lizenz) führen mit Hinweis zum Vollbild, das den Grund selbst anzeigt.
 */
export async function einstieg(env) {
    const hinweis = (text) => env.services.notification.add(text, { type: "warning" });
    let daten;
    try {
        daten = await env.services.orm.call("res.users", "wb_voip_kampagne_einstieg", []);
    } catch {
        hinweis(_t("The call lists could not be opened as set up. The full-screen workplace opens instead."));
        return VOLLBILD;
    }
    if (daten?.variante === "reiter") {
        if (registry.category("wb_voip_reiter").contains(REITER)) {
            env.services.wb_voip_softphone.oeffnen(REITER);
            return;
        }
        hinweis(_t("The softphone tab is not available. The full-screen workplace opens instead."));
        return VOLLBILD;
    }
    if (daten?.variante === "leiste") {
        if (Number.isInteger(daten.lead_id)) {
            return {
                type: "ir.actions.act_window",
                res_model: "crm.lead",
                res_id: daten.lead_id,
                views: [[false, "form"]],
                target: "current",
            };
        }
        hinweis(_t("No lead available right now."));
        return;
    }
    return VOLLBILD;
}

registry.category("actions").add("wb_voip_kampagne.einstieg", einstieg);
