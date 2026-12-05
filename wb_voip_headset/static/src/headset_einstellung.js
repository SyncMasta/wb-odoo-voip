import { Component, onWillStart, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

/**
 * Block „Headset“ in „Meine Präferenzen › Telefonie“: Verbinden/Trennen, verbundenes Gerät mit
 * Hersteller- und Produkt-ID (nur hier im Browser angezeigt) und Selbsttest mit den erkannten
 * Ereignissen. Ohne WebHID erscheint nur ein Hinweis.
 */
export class HeadsetEinstellung extends Component {
    static template = "wb_voip_headset.HeadsetEinstellung";
    static props = { ...standardWidgetProps };

    setup() {
        this.headset = useService("wb_voip_headset");
        this.state = useState(this.headset.state);
        this.lokal = useState({ arbeitet: false });
        // Läuft das Telefon in einem anderen Tab oder gar nicht? (nur Anzeige)
        this.telefon = useState(this.headset.telefon?.state || {});
        onWillStart(() => this.headset.anzeigen?.());
    }

    /** Hersteller- und Produkt-ID (hex) mit Profil; nur zur Anzeige, wird nirgends gesendet. */
    get kennung() {
        const g = this.state.geraet;
        return g
            ? _t("Vendor ID %(vendor)s, product ID %(product)s, profile %(profil)s", {
                  vendor: g.vendorId,
                  product: g.productId,
                  profil: g.profil,
              })
            : "";
    }

    get telefonWoanders() {
        return this.telefon.status === "anderer_tab";
    }

    async verbinden() {
        if (this.lokal.arbeitet) {
            return;
        }
        this.lokal.arbeitet = true;
        try {
            await this.headset.verbinden();
        } finally {
            this.lokal.arbeitet = false;
        }
    }

    async trennen() {
        if (this.lokal.arbeitet) {
            return;
        }
        this.lokal.arbeitet = true;
        try {
            await this.headset.trennen();
        } finally {
            this.lokal.arbeitet = false;
        }
    }

    leeren() {
        this.headset.leeren();
    }
}

registry.category("view_widgets").add("wb_voip_headset", {
    component: HeadsetEinstellung,
});
