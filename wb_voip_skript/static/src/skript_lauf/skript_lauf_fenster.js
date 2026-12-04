import { Component } from "@odoo/owl";
import { registry } from "@web/core/registry";

import { SkriptLauf } from "./skript_lauf";

/** Id aus den Aktionsparametern: nur positive ganze Zahlen, sonst ``false``. */
function idOderFalse(wert) {
    return Number.isInteger(wert) && wert > 0 ? wert : false;
}

/**
 * Client-Aktion ``wb_voip_skript.lauf_fenster`` (Anruf-Button der Art „Skript“): zeigt den Lauf
 * der Fassung aus ``params``. Die Ids prüft der Server beim Start erneut.
 */
export class SkriptLaufFenster extends Component {
    static template = "wb_voip_skript.SkriptLaufFenster";
    static components = { SkriptLauf };
    static props = ["*"];

    get laufDaten() {
        const params = this.props.action?.params || {};
        return {
            fassungId: idOderFalse(params.fassung_id),
            anrufId: idOderFalse(params.anruf_id),
            leadId: idOderFalse(params.lead_id),
            partnerId: idOderFalse(params.partner_id),
        };
    }
}

registry.category("actions").add("wb_voip_skript.lauf_fenster", SkriptLaufFenster);
