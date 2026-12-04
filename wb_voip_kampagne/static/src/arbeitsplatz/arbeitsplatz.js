import { Component, onWillStart, useState } from "@odoo/owl";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { useSetupAction } from "@web/search/action_hook";

import { formatDauer } from "@wb_voip/softphone/waehlen_hilfe";
import { IM_GESPRAECH, ListenSteuerung } from "../steuerung/listen_steuerung";

const MODELL = "wb.voip.kampagne.eintrag";

const GRUND = {
    wiedervorlage: _t("Callback due"),
    neu: _t("New"),
    erneut: _t("Further attempt"),
};

/** Server-Fehlertext für die Anzeige. */
function fehlertext(fehler) {
    return fehler?.data?.message || fehler?.message || _t("Unknown error");
}

/**
 * Client-Aktion ``wb_voip_kampagne.arbeitsplatz`` (Variante A, Vollbild): links Vorschau der
 * nächsten Leads und die eigenen Tageszahlen, daneben die Listen-Steuerung (Karte und Skript,
 * Gespräch und Ergebnis). Die Liste lässt sich nur wechseln, solange keine Karte offen ist. Wer den
 * Arbeitsplatz während eines Anrufs oder vor dem Buchen verlässt, wird gefragt.
 */
export class Arbeitsplatz extends Component {
    static template = "wb_voip_kampagne.Arbeitsplatz";
    static components = { ListenSteuerung };
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.dialog = useService("dialog");
        this.state = useState({
            geladen: false,
            hinweis: "",
            listen: [],
            listeId: false,
            vorschau: [],
            tag: null,
            beschaeftigt: false,
            zustand: false,
        });
        onWillStart(() => this.laden());
        useSetupAction({ beforeLeave: () => this.verlassenErlaubt() });
    }

    get liste() {
        return this.state.listen.find((l) => l.id === this.state.listeId) || null;
    }

    get vorschau() {
        return (Array.isArray(this.state.vorschau) ? this.state.vorschau : [])
            .filter((v) => v && typeof v.name === "string")
            .map((v, index) => ({ index, name: v.name, grund: GRUND[v.grund] || "" }));
    }

    get dauer() {
        const sekunden = this.state.tag?.dauer_s;
        return Number.isInteger(sekunden) && sekunden > 0 ? formatDauer(sekunden) : "–";
    }

    async laden() {
        try {
            this.state.listen = (await this.orm.call(MODELL, "wb_voip_kampagne_listen", [])) || [];
        } catch (fehler) {
            this.state.hinweis = fehlertext(fehler);
            this.state.geladen = true;
            return;
        }
        this.state.listeId = this.state.listen[0]?.id || false;
        this.state.geladen = true;
        await this.seiteLaden();
    }

    /** Vorschau und Tageszahlen; ein Fehler hier hält die Arbeit nicht auf. */
    async seiteLaden() {
        if (!this.state.listeId) {
            return;
        }
        try {
            const [vorschau, tag] = await Promise.all([
                this.orm.call(MODELL, "wb_voip_kampagne_vorschau", [this.state.listeId]),
                this.orm.call(MODELL, "wb_voip_kampagne_tag", []),
            ]);
            this.state.vorschau = vorschau;
            this.state.tag = tag;
        } catch {
            this.state.vorschau = [];
            this.state.tag = null;
        }
    }

    listeWaehlen(ev) {
        const id = Number(ev.target.value);
        if (this.state.beschaeftigt || !this.state.listen.some((l) => l.id === id)) {
            return;
        }
        this.state.listeId = id;
        this.seiteLaden();
    }

    aenderung({ zustand, karte }) {
        this.state.beschaeftigt = Boolean(karte);
        this.state.zustand = zustand;
        this.seiteLaden();
    }

    /** Verlassen in der App: mitten im Anruf oder vor dem Buchen nur nach Rückfrage (Promise auf bool). */
    verlassenErlaubt() {
        if (!IM_GESPRAECH.includes(this.state.zustand)) {
            return true;
        }
        return new Promise((resolve) => {
            this.dialog.add(
                ConfirmationDialog,
                {
                    title: _t("Leave the call list?"),
                    body: _t(
                        "A call is in progress or its result is not booked yet. If you leave, the result is not recorded."
                    ),
                    confirmLabel: _t("Leave"),
                    confirm: () => resolve(true),
                    cancel: () => resolve(false),
                },
                { onClose: () => resolve(false) }
            );
        });
    }
}

registry.category("actions").add("wb_voip_kampagne.arbeitsplatz", Arbeitsplatz);
