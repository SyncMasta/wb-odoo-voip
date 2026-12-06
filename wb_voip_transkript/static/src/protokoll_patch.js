// Ergebnisansicht im Protokoll-Formular und im Popup nach dem Anruf (Widget
// ``wb_voip_transkript_ergebnis``, eingebunden in views/wb_voip_protokoll_views.xml). Kommt das
// Ergebnis, während das Protokoll offen ist, lädt das Formular neu, sofern nichts ungespeichert ist;
// sonst ein Hinweis, damit der Benutzer den neuen Abschnitt nicht mit altem Stand überschreibt.

import { Component, xml } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

import { DiktatKnopf } from "./diktat/diktat";
import { ErgebnisVorschlaege } from "./ergebnis/ergebnis";

export class ProtokollErgebnis extends Component {
    // Knopf „Diktieren“ über der Ergebnisansicht (Popup und Formular, Spec 9 „Diktat“)
    static template = xml`
        <div t-if="protokollId" class="o_wb_voip_transkript_protokoll">
            <DiktatKnopf protokollId="protokollId"/>
            <ErgebnisVorschlaege protokollId="protokollId" onFertig.bind="neuLaden"/>
        </div>`;
    static components = { DiktatKnopf, ErgebnisVorschlaege };
    static props = ["*"];

    setup() {
        this.notification = useService("notification");
    }

    get protokollId() {
        const id = this.props.record?.resId;
        return Number.isInteger(id) ? id : false;
    }

    async neuLaden() {
        const record = this.props.record;
        if (record?.dirty) {
            this.notification.add(
                _t("The AI summary was added to this call log. It is kept when you save; it shows after saving."),
                { type: "info" }
            );
            return;
        }
        await record?.load?.();
    }
}

registry.category("view_widgets").add("wb_voip_transkript_ergebnis", {
    component: ProtokollErgebnis,
});
