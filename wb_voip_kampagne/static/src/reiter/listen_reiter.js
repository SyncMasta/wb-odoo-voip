import { Component, onWillStart, onWillUnmount, reactive, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { useBus, useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";
import { session } from "@web/session";

import { Softphone, reiterRegistry } from "@wb_voip/softphone/softphone";
import { ListenSteuerung } from "../steuerung/listen_steuerung";
import { verlassenErlaubt } from "../steuerung/verlassen";

const MODELL = "wb.voip.kampagne.eintrag";
export const GRUPPE_AGENT = "wb_voip_kampagne.group_agent";
export const REITER = "listen";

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
 * Softphone-Reiter „Lists“ (Variante B): Listenwahl, eingeklappte Vorschau und die Listen-Steuerung
 * im Kompaktmodus. Gewählt wird nur im Telefon-Tab (die Steuerung zeigt sonst einen Hinweis, K40).
 */
export class ListenReiter extends Component {
    static template = "wb_voip_kampagne.ListenReiter";
    static components = { ListenSteuerung };
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.arbeit = useState(useService("wb_voip_kampagne_arbeit").state);
        this.state = useState({
            geladen: false,
            hinweis: "",
            listen: [],
            vorschau: null,
            vorschauOffen: false,
        });
        onWillStart(() => this.laden());
        // Ausgehängt gibt die Steuerung eine offene Karte frei: der Reiter hält dann nichts mehr
        onWillUnmount(() => Object.assign(this.arbeit, { zustand: false, karte: false }));
    }

    get liste() {
        return this.state.listen.find((l) => l.id === this.arbeit.listeId) || null;
    }

    get beschaeftigt() {
        return Boolean(this.arbeit.karte);
    }

    get vorschau() {
        return (Array.isArray(this.state.vorschau) ? this.state.vorschau : [])
            .filter((v) => v && typeof v.name === "string")
            .map((v, index) => ({ index, name: v.name, grund: GRUND[v.grund] || "" }));
    }

    async laden() {
        try {
            this.state.listen = (await this.orm.call(MODELL, "wb_voip_kampagne_listen", [])) || [];
        } catch (fehler) {
            this.state.hinweis = fehlertext(fehler);
        }
        // Zuletzt gewählte Liste bleibt (der Reiter wird beim Wechsel neu eingehängt)
        if (!this.liste) {
            this.arbeit.listeId = this.state.listen[0]?.id || false;
        }
        this.state.geladen = true;
    }

    listeWaehlen(ev) {
        const id = Number(ev.target.value);
        if (this.beschaeftigt || !this.state.listen.some((l) => l.id === id)) {
            return;
        }
        this.arbeit.listeId = id;
        this.state.vorschau = null;
        if (this.state.vorschauOffen) {
            this.vorschauLaden();
        }
    }

    /** Vorschau ist eingeklappt; geladen wird erst beim Aufklappen. */
    vorschauUmschalten(ev) {
        this.state.vorschauOffen = ev.target.open;
        if (this.state.vorschauOffen) {
            this.vorschauLaden();
        }
    }

    async vorschauLaden() {
        const listeId = this.arbeit.listeId;
        if (!listeId) {
            return;
        }
        try {
            const vorschau = await this.orm.call(MODELL, "wb_voip_kampagne_vorschau", [listeId]);
            if (listeId === this.arbeit.listeId) {
                this.state.vorschau = vorschau;
            }
        } catch {
            this.state.vorschau = [];
        }
    }

    aenderung({ zustand, karte }) {
        this.arbeit.zustand = zustand;
        this.arbeit.karte = Boolean(karte);
        if (this.state.vorschauOffen) {
            this.vorschauLaden();
        }
    }
}

/**
 * Gemeinsamer Zustand der Listenarbeit im Softphone (je Browser-Tab): gewählte Liste, Zustand der
 * Steuerung und ob eine Karte offen ist. Das Softphone hält den Reiter damit während des Anrufs
 * eingehängt und fragt vor dem Verlassen nach.
 *
 * Den Reiter gibt es nur für Agenten mit Variante „reiter“ (Server prüft die Rechte ohnehin).
 */
export const listenArbeitDienst = {
    start() {
        const state = reactive({ listeId: false, zustand: false, karte: false });
        if (session.wb_voip_kampagne_variante === "reiter" && session.wb_voip_aktiv) {
            user.hasGroup(GRUPPE_AGENT)
                .then((agent) => {
                    if (agent && !reiterRegistry.contains(REITER)) {
                        reiterRegistry.add(REITER, {
                            titel: _t("Lists"),
                            Component: ListenReiter,
                            sequence: 28,
                        });
                    }
                })
                .catch(() => {
                    // ohne Gruppenprüfung kein Reiter; das Menü führt dann zum Vollbild
                });
        }
        return { state };
    },
};
registry.category("services").add("wb_voip_kampagne_arbeit", listenArbeitDienst);

patch(Softphone.prototype, {
    setup() {
        super.setup(...arguments);
        this.kampagneArbeit = useState(useService("wb_voip_kampagne_arbeit").state);
        this.kampagneDialog = useService("dialog");
        // Der Reiter kommt nach der Gruppenprüfung dazu: neu zeichnen, wenn sich die Registry ändert
        useBus(reiterRegistry, "UPDATE", () => this.render());
    },

    /** Reiter „Lists“ bleibt während des Anrufs eingehängt, solange er eine Karte hat. */
    get kampagneListeBleibt() {
        return this.ui.reiter === REITER && Boolean(this.kampagneArbeit.karte);
    },

    /** Reiter wechseln oder Softphone schließen nur nach Rückfrage, wenn ein Ergebnis offen ist. */
    kampagneVerlassen(weiter) {
        if (this.ui.reiter !== REITER) {
            return weiter();
        }
        const erlaubt = verlassenErlaubt(this.kampagneDialog, this.kampagneArbeit.zustand);
        if (erlaubt === true) {
            return weiter();
        }
        return erlaubt.then((ja) => (ja ? weiter() : undefined));
    },

    waehleReiter(schluessel) {
        if (schluessel === this.ui.reiter) {
            return super.waehleReiter(schluessel);
        }
        return this.kampagneVerlassen(() => super.waehleReiter(schluessel));
    },

    schliessen() {
        return this.kampagneVerlassen(() => super.schliessen());
    },
});
