import { Component, onWillStart, onWillUpdateProps, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { useSetupAction } from "@web/search/action_hook";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";
import { session } from "@web/session";

import { IM_GESPRAECH, ListenSteuerung } from "../steuerung/listen_steuerung";
import { verlassenErlaubt } from "../steuerung/verlassen";

/** Übergabe an die Leiste des nächsten Vorgangs gilt so lange (Navigation dauert Sekundenbruchteile). */
export const UEBERGABE_MS = 60 * 1000;

/**
 * Übergabe „Next“ → Formular des nächsten Vorgangs: Lead und Countdown. Die alte Leiste zeigt den
 * neuen Lead nie (gibt ihn also nicht frei); die neue holt ihre eigene Sperre erneut (K11) und
 * übernimmt hier nur den Countdown.
 */
let uebergabe = null;

function uebergabeNehmen(leadId) {
    const wert = uebergabe;
    uebergabe = null;
    if (!wert || wert.leadId !== leadId || Date.now() - wert.zeit > UEBERGABE_MS) {
        return null;
    }
    return wert;
}

/**
 * Leiste der Anrufliste oben im Vorgangsformular (Variante C). Sichtbar nur für Benutzer mit
 * Variante „leiste“ und nur, wenn der Server bestätigt, dass der Vorgang beim Benutzer in Arbeit
 * ist (eigene Sperre oder fällige eigene Wiedervorlage, ``wb_voip_kampagne_leiste``). „Next“ öffnet
 * den nächsten Vorgang in diesem Formular.
 */
export class VorgangLeiste extends Component {
    static template = "wb_voip_kampagne.VorgangLeiste";
    static components = { ListenSteuerung };
    static props = { ...standardWidgetProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.dialog = useService("dialog");
        this.state = useState({
            info: null,
            leadId: false,
            startCountdown: null,
            zustand: false,
        });
        onWillStart(() => this.laden(this.props.record.resId));
        onWillUpdateProps((naechste) => {
            // Anderer Datensatz im Formular (Blättern): neu prüfen, außer mitten im Anruf; dann bleibt
            // die Steuerung des laufenden Leads stehen, bis sein Ergebnis gebucht ist
            if (naechste.record.resId !== this.state.leadId && !this.imGespraech) {
                return this.laden(naechste.record.resId);
            }
        });
        useSetupAction({ beforeLeave: () => this.verlassenErlaubt() });
    }

    get aktiv() {
        return session.wb_voip_kampagne_variante === "leiste";
    }

    get imGespraech() {
        return IM_GESPRAECH.includes(this.state.zustand);
    }

    /** Countdown aus der Übergabe (Power-Modus), sonst keiner. */
    get startCountdown() {
        return Number.isInteger(this.state.startCountdown) ? this.state.startCountdown : undefined;
    }

    get steuerungKey() {
        return `${this.state.leadId}-${this.state.info.liste_id}`;
    }

    async laden(resId) {
        const leadId = Number.isInteger(resId) ? resId : false;
        this.state.leadId = leadId;
        this.state.info = null;
        this.state.zustand = false;
        if (!this.aktiv || !leadId) {
            return;
        }
        let info = false;
        try {
            info = await this.orm.call("crm.lead", "wb_voip_kampagne_leiste", [leadId]);
        } catch {
            // ohne Lizenz oder Recht keine Leiste; das Formular bleibt benutzbar
            info = false;
        }
        if (leadId !== this.state.leadId || !info || !Number.isInteger(info.liste_id)) {
            return;
        }
        this.state.startCountdown = uebergabeNehmen(leadId)?.countdown ?? null;
        this.state.info = { liste_id: info.liste_id, gesperrt: info.gesperrt === true };
    }

    aenderung({ zustand }) {
        this.state.zustand = zustand;
        // Während des Anrufs geblättert: nach dem Buchen gilt wieder der Datensatz des Formulars
        const resId = this.props.record.resId;
        if (!this.imGespraech && resId !== this.state.leadId) {
            this.laden(resId);
        }
    }

    /** „Next“: den geholten Lead im selben Formular öffnen (ersetzt die Ansicht, kein neuer Brotkrumen). */
    vorgangOeffnen(leadId, { countdown = null } = {}) {
        uebergabe = { leadId, countdown, zeit: Date.now() };
        return this.action.doAction(
            {
                type: "ir.actions.act_window",
                res_model: "crm.lead",
                res_id: leadId,
                views: [[false, "form"]],
                target: "current",
            },
            { stackPosition: "replaceCurrentAction" }
        );
    }

    /** Formular verlassen: mitten im Anruf oder vor dem Buchen nur nach Rückfrage. */
    verlassenErlaubt() {
        return verlassenErlaubt(this.dialog, this.state.zustand);
    }
}

registry.category("view_widgets").add("wb_voip_kampagne_leiste", {
    component: VorgangLeiste,
});
