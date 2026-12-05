import { Component, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";

/** Sekunden als m:ss bzw. h:mm:ss. */
export function laufzeit(sekunden) {
    const s = Math.max(0, Math.floor(sekunden || 0));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const rest = String(s % 60).padStart(2, "0");
    return h ? `${h}:${String(m).padStart(2, "0")}:${rest}` : `${m}:${rest}`;
}

/**
 * Recording indicator: red dot and running time. Visible for the whole recording and cannot be
 * hidden (no close button). The full variant (call view) also offers Stop and Revoke with one
 * click; the compact one (softphone header, systray) only shows the dot, in tabs without the phone
 * from the bus status.
 */
export class AufnahmeAnzeige extends Component {
    static template = "wb_voip_transkript.AufnahmeAnzeige";
    static props = { kompakt: { type: Boolean, optional: true } };

    setup() {
        this.aufnahme = useService("wb_voip_transkript.aufnahme");
        this.notification = useService("notification");
        this.state = useState(this.aufnahme.state);
    }

    get sichtbar() {
        return this.state.laeuft || (this.props.kompakt && this.state.fremd?.zustand === "aufnahme");
    }

    get zeit() {
        return laufzeit(this.state.sekunden);
    }

    get titel() {
        if (!this.state.laeuft) {
            return _t("Call is being recorded (in the phone tab)");
        }
        return this.state.pausiert
            ? _t("Recording paused (call on hold), %s", this.zeit)
            : _t("Call is being recorded, %s", this.zeit);
    }

    async stoppen() {
        await this.aufnahme.stoppen("stopp");
    }

    async widerrufen() {
        try {
            await this.aufnahme.widerrufen();
            this.notification.add(_t("Consent revoked, the recording was deleted."), { type: "info" });
        } catch (fehler) {
            this.notification.add(fehler?.data?.message || fehler?.message || _t("Revocation failed."), {
                type: "danger",
            });
        }
    }
}
