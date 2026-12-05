import { Component, onWillUnmount, useExternalListener, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

import {
    BEFEHLE_TASTEN,
    STANDARD,
    befehlName,
    kuerzelAusEreignis,
    kuerzelPruefen,
} from "./tastenkuerzel";

const NUR_MODIFIKATOR = ["Alt", "AltGraph", "Control", "Shift", "Meta", "OS", "CapsLock"];

/**
 * Editor der Tastenkürzel in „Meine Präferenzen › Telefonie“: eine Zeile je Befehl, „Belegen“ nimmt die
 * nächste Tastenkombination auf (Escape bricht ab), „Zurücksetzen“ je Zeile und gesamt.
 * Alles ist mit der Tastatur bedienbar; Aufnahme und Ergebnis meldet ein Live-Bereich.
 */
export class TastenEditor extends Component {
    static template = "wb_voip.TastenEditor";
    static props = {};

    setup() {
        this.tasten = useService("wb_voip_tasten");
        this.dienst = useState(this.tasten.state);
        this.state = useState({ meldung: "", fehler: false, speichert: false });
        // Wird der Editor während der Aufnahme geschlossen, dürfen die Kürzel nicht stumm bleiben
        onWillUnmount(() => this.abbrechen(false));
        // Während der Aufnahme sehen wir jede Taste vor allen anderen Zuhörern
        useExternalListener(browser, "keydown", (ev) => this.onTaste(ev), { capture: true });
    }

    get zeilen() {
        return BEFEHLE_TASTEN.map((befehl) => ({
            befehl,
            name: befehlName(befehl),
            kuerzel: this.dienst.belegung[befehl],
            eigen: this.dienst.belegung[befehl] !== STANDARD[befehl],
            aufnahme: this.dienst.aufnahme === befehl,
            zuruecksetzen: _t("Reset shortcut for %s", befehlName(befehl)),
            beschriftung:
                this.dienst.aufnahme === befehl
                    ? _t("Recording, press the new shortcut")
                    : _t("Assign shortcut for %s", befehlName(befehl)),
        }));
    }

    get hatEigene() {
        return BEFEHLE_TASTEN.some((befehl) => this.dienst.belegung[befehl] !== STANDARD[befehl]);
    }

    meldung(text, fehler = false) {
        this.state.meldung = text;
        this.state.fehler = fehler;
    }

    aufnehmen(befehl) {
        if (this.state.speichert) {
            return;
        }
        this.tasten.state.aufnahme = befehl;
        this.meldung(
            _t("Press the new shortcut for %s, or Escape to cancel.", befehlName(befehl))
        );
    }

    abbrechen(mitMeldung = true) {
        if (!this.tasten.state.aufnahme) {
            return;
        }
        this.tasten.state.aufnahme = null;
        if (mitMeldung) {
            this.meldung(_t("Recording cancelled."));
        }
    }

    /** Die Aufnahme verlässt den Knopf: Fokuswechsel beendet sie. */
    onBlur(befehl) {
        if (this.tasten.state.aufnahme === befehl) {
            this.abbrechen(false);
            this.meldung("");
        }
    }

    onTaste(ev) {
        const befehl = this.tasten.state.aufnahme;
        if (!befehl) {
            return;
        }
        if (ev.repeat || ev.isComposing || NUR_MODIFIKATOR.includes(ev.key)) {
            // Haltende Tasten und Modifikatoren allein: weiter warten
            return;
        }
        if (ev.key === "Tab") {
            // Tab führt weiter wie sonst und beendet die Aufnahme
            this.abbrechen(false);
            this.meldung("");
            return;
        }
        // Die aufgenommene Taste löst weder den Befehl noch einen Odoo-Treffer aus
        ev.preventDefault();
        ev.stopPropagation();
        ev.stopImmediatePropagation();
        if (ev.key === "Escape" && !ev.ctrlKey && !ev.altKey && !ev.shiftKey && !ev.metaKey) {
            this.abbrechen();
            return;
        }
        const kuerzel = kuerzelAusEreignis(ev);
        const eigene = this.tasten.eigene;
        const fehler = kuerzelPruefen(befehl, kuerzel, eigene);
        if (fehler) {
            // Kollision oder unzulässige Taste: Meldung nennen, Aufnahme läuft weiter
            this.meldung(fehler, true);
            return;
        }
        this.tasten.state.aufnahme = null;
        const neu = { ...eigene };
        if (kuerzel === STANDARD[befehl]) {
            delete neu[befehl];
        } else {
            neu[befehl] = kuerzel;
        }
        return this.speichern(neu, _t("%(befehl)s: %(kuerzel)s saved.", {
            befehl: befehlName(befehl),
            kuerzel,
        }));
    }

    zuruecksetzen(befehl) {
        const neu = { ...this.tasten.eigene };
        delete neu[befehl];
        return this.speichern(
            neu,
            _t("%(befehl)s: back to the default %(kuerzel)s.", {
                befehl: befehlName(befehl),
                kuerzel: STANDARD[befehl],
            })
        );
    }

    alleZuruecksetzen() {
        return this.speichern({}, _t("All shortcuts are back to the defaults."));
    }

    async speichern(eigene, erfolg) {
        if (this.state.speichert) {
            return;
        }
        this.state.speichert = true;
        try {
            await this.tasten.speichern(eigene);
            this.meldung(erfolg);
        } catch (fehler) {
            this.meldung(
                fehler?.data?.message || _t("The shortcuts could not be saved."),
                true
            );
        } finally {
            this.state.speichert = false;
        }
    }
}

/** Feld-Widget für ``res.users.wb_voip_tasten``; speichert selbst und ändert den Formularwert nicht. */
export class TastenFeld extends Component {
    static template = "wb_voip.TastenFeld";
    static components = { TastenEditor };
    static props = { ...standardFieldProps };
}

registry.category("fields").add("wb_voip_tasten", {
    component: TastenFeld,
    supportedTypes: ["json"],
});
