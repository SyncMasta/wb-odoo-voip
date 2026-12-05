import { Component } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";

import { blockRegistry, neueId } from "@wb_voip/layout/bloecke";

/**
 * Block „Listeneintrag“ (Anrufer-Fenster): Einträge in Anruflisten zur Nummer des Anrufs aus
 * ``block.daten`` (Server: ``_wb_voip_block_daten_listeneintrag``, nur lesbare Vorgänge): Liste,
 * Zustand und Ansprechpartner (zuständiger Agent, sonst Erstkontakt). Alle Serverwerte nur als Text.
 */
export class ListeneintragBlock extends Component {
    static template = "wb_voip_kampagne.LayoutBlockListeneintrag";
    static props = { block: { type: Object }, daten: { type: Object } };

    setup() {
        this.titelId = neueId();
    }

    get titel() {
        return typeof this.props.block.titel === "string" ? this.props.block.titel : "";
    }

    get eintraege() {
        const daten = this.props.block.daten;
        return (Array.isArray(daten) ? daten : [])
            .filter((e) => e && typeof e.liste === "string")
            .map((e, index) => ({
                index,
                liste: e.liste,
                zustand: typeof e.zustand === "string" ? e.zustand : "",
                ansprechpartner: typeof e.ansprechpartner === "string" ? e.ansprechpartner : "",
            }));
    }

    ansprechpartnerText(eintrag) {
        return _t("Contact person: %s", eintrag.ansprechpartner);
    }
}

blockRegistry.add("listeneintrag", { component: ListeneintragBlock, label: _t("Call list entry") });
