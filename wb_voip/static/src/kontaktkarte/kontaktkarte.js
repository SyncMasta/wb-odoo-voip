import { Component, onWillStart, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

import { ORT_KARTE, fehlertext } from "../aktionen/aktions_leiste";
import { waehlbar } from "../dienste/telefon_dienst";
import { LayoutBloecke, breiteVon } from "../layout/bloecke";
import { POPUP_GROESSE } from "../protokoll_popup";
import { waehlenMitHinweis } from "../softphone/waehlen_hilfe";

const FEHLER_KEIN_ZUGRIFF = "odoo.exceptions.AccessError";
const ANRUFEN = "anrufen:";
const FAVORIT = "favorit";

/**
 * Kontaktkarte: die Blöcke des Layouts „Kontaktkarte“ (``res.partner.wb_voip_kontaktkarte``) in
 * einem Dialog, Größe nach der Layout-Breite. Der Server liefert nur, was der Benutzer lesen darf;
 * ohne Leserecht am Kontakt steht dort „No access“ und sonst nichts. Die Knöpfe der Karte
 * (Anrufen je Nummer des Feldblocks, „Als Favorit“) stehen im Buttons-Block; „Kontakt öffnen“
 * steht im Kontaktkopf. Kollegen haben keine Karte (Name, Nebenstelle und Status zeigt das Team).
 */
export class KontaktKarte extends Component {
    static template = "wb_voip.KontaktKarte";
    static components = { Dialog, LayoutBloecke };
    static props = {
        partnerId: { type: Number },
        close: { type: Function },
    };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.favoriten = useService("wb_voip_favoriten");
        this.ort = ORT_KARTE;
        this.lokal = useState({ daten: null, fehler: false });
        onWillStart(() => this.laden());
    }

    async laden() {
        try {
            const daten = await this.orm.call("res.partner", "wb_voip_kontaktkarte", [
                this.props.partnerId,
            ]);
            if (daten && typeof daten === "object" && daten.layout) {
                this.lokal.daten = daten;
            } else {
                this.lokal.fehler = _t("The contact card could not be loaded.");
            }
        } catch (fehler) {
            this.lokal.fehler =
                fehler?.data?.name === FEHLER_KEIN_ZUGRIFF
                    ? _t("No access")
                    : fehler?.data?.message || _t("The contact card could not be loaded.");
        }
    }

    get titel() {
        return _t("Contact card");
    }

    get groesse() {
        return POPUP_GROESSE[breiteVon(this.lokal.daten?.layout)];
    }

    get kontakt() {
        return this.lokal.daten?.kontakt || false;
    }

    /** Knöpfe der Karte in der Form der Anruf-Buttons (nur für diesen Ort). */
    get aktionen() {
        const nummern = (this.lokal.daten?.nummern || []).filter(
            (n) => n && typeof n.nummer === "string" && waehlbar(n.nummer)
        );
        const anrufe = nummern.map((n) => ({
            id: `${ANRUFEN}${n.name}`,
            name:
                nummern.length > 1
                    ? _t("Call %(nummer)s (%(label)s)", { nummer: n.nummer, label: n.label })
                    : _t("Call %s", n.nummer),
            icon: "fa-phone",
            farbe: "success",
            orte: [ORT_KARTE],
        }));
        return [
            ...anrufe,
            {
                id: FAVORIT,
                name: _t("Add to favourites"),
                icon: "fa-star-o",
                farbe: "secondary",
                orte: [ORT_KARTE],
            },
        ];
    }

    aktionAusfuehren(id) {
        if (id === FAVORIT) {
            return this.alsFavorit();
        }
        if (typeof id === "string" && id.startsWith(ANRUFEN)) {
            const nummer = (this.lokal.daten?.nummern || []).find(
                (n) => `${ANRUFEN}${n.name}` === id
            );
            return nummer ? this.anrufen(nummer.nummer) : undefined;
        }
    }

    anrufen(nummer) {
        return waehlenMitHinweis(this.env, nummer, {
            resModel: "res.partner",
            resId: this.props.partnerId,
        });
    }

    alsFavorit() {
        return this.favoriten.anlegen(
            { art: "kontakt", partner_id: this.props.partnerId },
            this.kontakt?.name
        );
    }

    kontaktOeffnen() {
        return this.datensatzOeffnen("res.partner", this.props.partnerId);
    }

    aufgabeOeffnen(aufgabe) {
        return this.datensatzOeffnen(aufgabe?.res_model, aufgabe?.res_id);
    }

    async datensatzOeffnen(resModel, resId) {
        if (typeof resModel !== "string" || !Number.isInteger(resId)) {
            return;
        }
        this.props.close();
        try {
            await this.action.doAction({
                type: "ir.actions.act_window",
                res_model: resModel,
                res_id: resId,
                views: [[false, "form"]],
                target: "current",
            });
        } catch (fehler) {
            this.notification.add(fehlertext(fehler), { type: "danger" });
        }
    }
}

/** Dienst: öffnet die Kontaktkarte eines Kontakts (aus den Listen und den Favoriten). */
export const kontaktkarteDienst = {
    dependencies: ["dialog"],
    start(env, { dialog }) {
        return {
            oeffnen(partnerId) {
                if (!Number.isInteger(partnerId) || partnerId <= 0) {
                    return;
                }
                dialog.add(KontaktKarte, { partnerId });
            },
        };
    },
};

registry.category("services").add("wb_voip_kontaktkarte", kontaktkarteDienst);
