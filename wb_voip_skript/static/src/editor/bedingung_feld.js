import { Component, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";

const OPS_LEER = ["leer", "nicht_leer"];
// Beispiel im leeren JSON-Feld (Schlüsselwörter der Bedingung, nicht übersetzen)
const JSON_BEISPIEL = '{"oder": [{"frage": "key", "op": "gleich", "wert": "x"}, …]}';

/** Lesbare Vergleiche (gleiche Namen wie ``tools/bedingung.py``). */
export function opTexte() {
    return {
        gleich: "=",
        ungleich: "≠",
        groesser: ">",
        kleiner: "<",
        enthaelt: _t("contains"),
        leer: _t("is empty"),
        nicht_leer: _t("is not empty"),
    };
}

function wertText(wert) {
    if (wert === true) {
        return _t("yes");
    }
    if (wert === false) {
        return _t("no");
    }
    return JSON.stringify(wert);
}

/** Bedingung als kurzer Text für Pfeile und Listen (nur Anzeige). */
export function bedingungText(baum) {
    if (!baum) {
        return "";
    }
    const ops = opTexte();
    const teil = (knoten) => {
        if (knoten?.und || knoten?.oder) {
            const verbinder = knoten.und ? ` ${_t("and")} ` : ` ${_t("or")} `;
            return `(${(knoten.und || knoten.oder).map(teil).join(verbinder)})`;
        }
        if (!knoten || typeof knoten.frage !== "string") {
            return "?";
        }
        const op = ops[knoten.op] || knoten.op;
        return "wert" in knoten ? `${knoten.frage} ${op} ${wertText(knoten.wert)}` : `${knoten.frage} ${op}`;
    };
    const text = teil(baum);
    return text.startsWith("(") && text.endsWith(")") ? text.slice(1, -1) : text;
}

function einfachMoeglich(baum) {
    return !baum || (typeof baum.frage === "string" && !baum.und && !baum.oder);
}

/**
 * Eingabe einer Bedingung: einfach (eine Frage, ein Vergleich, ein Wert) oder als JSON für
 * Verknüpfungen mit „und“/„oder“. Gültig ist, was der Server beim Speichern annimmt.
 */
export class BedingungFeld extends Component {
    static template = "wb_voip_skript.BedingungFeld";
    static props = {
        wert: { optional: true },
        fragen: { type: Array },
        disabled: { type: Boolean, optional: true },
        onChange: { type: Function },
    };

    setup() {
        this.state = useState({
            json: !einfachMoeglich(this.props.wert),
            jsonFehler: false,
        });
    }

    get jsonBeispiel() {
        return JSON_BEISPIEL;
    }

    get ops() {
        return Object.entries(opTexte()).map(([op, text]) => ({ op, text }));
    }

    get frage() {
        return this.props.fragen.find((f) => f.key === this.props.wert?.frage);
    }

    get jsonText() {
        return this.props.wert ? JSON.stringify(this.props.wert) : "";
    }

    get brauchtWert() {
        return this.props.wert && !OPS_LEER.includes(this.props.wert.op);
    }

    standardWert(frage) {
        switch (frage?.typ) {
            case "janein":
                return true;
            case "zahl":
                return 0;
            case "auswahl":
            case "mehrfach":
                return frage.optionen?.[0] ?? "";
            default:
                return "";
        }
    }

    frageSetzen(key) {
        if (!key) {
            this.props.onChange(null);
            return;
        }
        const frage = this.props.fragen.find((f) => f.key === key);
        this.props.onChange({ frage: key, op: "gleich", wert: this.standardWert(frage) });
    }

    opSetzen(op) {
        const { frage, wert } = this.props.wert;
        if (OPS_LEER.includes(op)) {
            this.props.onChange({ frage, op });
        } else {
            this.props.onChange({ frage, op, wert: wert ?? this.standardWert(this.frage) });
        }
    }

    wertSetzen(text) {
        const typ = this.frage?.typ;
        let wert = text;
        if (typ === "janein") {
            wert = text === "true";
        } else if (typ === "zahl") {
            wert = Number(text);
            if (!Number.isFinite(wert)) {
                return;
            }
        }
        this.props.onChange({ ...this.props.wert, wert });
    }

    jsonSetzen(text) {
        if (!text.trim()) {
            this.state.jsonFehler = false;
            this.props.onChange(null);
            return;
        }
        try {
            this.props.onChange(JSON.parse(text));
            this.state.jsonFehler = false;
        } catch {
            this.state.jsonFehler = true;
        }
    }

    umschalten() {
        if (this.state.json && !einfachMoeglich(this.props.wert)) {
            return;
        }
        this.state.json = !this.state.json;
    }
}
