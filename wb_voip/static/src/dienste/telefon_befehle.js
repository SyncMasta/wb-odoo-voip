import { EventBus, reactive } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";

/** Alle Befehle der Schnittstelle (Tastenkürzel, Headset-Tasten). */
export const BEFEHLE = Object.freeze([
    "annehmen",
    "auflegen",
    "halten",
    "stumm",
    "uebergabe",
    "softphone",
    "favorit",
]);

/** Favoriten-Plätze, die ein Befehl ansprechen kann (Zifferntasten 1 bis 9). */
export const FAVORIT_PLAETZE = 9;

function absage(hinweis) {
    return { ok: false, hinweis };
}

/**
 * Befehls-Schnittstelle des Telefons. Tastenkürzel und Headset-Tasten rufen ``ausfuehren``;
 * der Befehl läuft im Telefon-Tab, aus einem anderen Tab wird er über den Tab-Kanal des
 * Telefon-Dienstes weitergereicht (genau einmal, ohne Telefon-Tab mit Hinweis; die Übergabe nie).
 * Dazu meldet ``bus`` bei jeder Änderung das Ereignis ``zustand`` für Anzeigen am Headset.
 */
export class TelefonBefehle {
    /**
     * @param {object} deps
     * @param {object} deps.telefon     Telefon-Dienst
     * @param {object} deps.softphone   Oberflächenzustand des Softphones
     * @param {object} deps.favoriten   Favoriten-Dienst
     */
    constructor({ telefon, softphone, favoriten }) {
        this.telefon = telefon;
        this.softphone = softphone;
        this.favoriten = favoriten;
        this.bus = new EventBus();
        this._zustand = { klingelt: false, imGespraech: false, belegt: false, stumm: false, gehalten: false };
        // Änderungen am Telefon-Zustand lesen; nach jeder Meldung wird neu gelesen und beobachtet
        this._beobachtet = reactive(telefon.state, () => this._zustandPruefen());
        this._zustand = this._zustandBerechnen();
        // Befehle aus Neben-Tabs führt der Telefon-Tab hier aus; die Übergabe öffnet eine Eingabe
        // und gehört deshalb nie in einen anderen (womöglich verdeckten) Tab
        telefon.befehlsAusfuehrer = (befehl, daten) =>
            befehl === "uebergabe"
                ? absage(_t("Transfer is available in the phone tab."))
                : this._lokal(befehl, daten);
    }

    /**
     * Aktueller Zustand für Anzeigen: ``{klingelt, imGespraech, belegt, stumm, gehalten}``.
     * ``imGespraech``: die aktive Leitung läuft. ``belegt``: die Leitung ist in Benutzung (ausgehender
     * Anruf wählt oder klingelt, Gespräch läuft, Rückfrage oder Übergabe wartet, Gespräch gehalten);
     * ein nur klingelnder eingehender Anruf belegt die Leitung nicht.
     */
    get zustand() {
        return { ...this._zustand };
    }

    /**
     * Hätte ``befehl`` jetzt eine Wirkung? Nur für ``annehmen`` und ``auflegen`` im Telefon-Tab
     * bekannt; sonst ``null`` (im Neben-Tab liegt der Zustand im Telefon-Tab).
     *
     * @param {string} befehl
     * @returns {boolean|null}
     */
    wirksam(befehl) {
        if (!this.telefon.state.halter) {
            return null;
        }
        if (befehl === "annehmen") {
            return this._zustandBerechnen().klingelt;
        }
        if (befehl === "auflegen") {
            return Boolean(this.telefon.state.anruf);
        }
        return null;
    }

    _zustandBerechnen() {
        const s = this._beobachtet;
        const anruf = s.anruf;
        const klingeltAktiv = Boolean(anruf && anruf.richtung === "eingehend" && anruf.zustand === "klingelt");
        const imGespraech = Boolean(anruf && anruf.zustand === "laeuft");
        const belegt = Boolean(imGespraech || s.gehaltener || (anruf && anruf.richtung === "ausgehend"));
        return {
            klingelt: Boolean(s.klopfend) || klingeltAktiv,
            imGespraech,
            belegt,
            stumm: imGespraech && Boolean(anruf.stumm),
            gehalten: imGespraech && Boolean(anruf.gehalten),
        };
    }

    _zustandPruefen() {
        const neu = this._zustandBerechnen();
        const alt = this._zustand;
        if (
            neu.klingelt !== alt.klingelt ||
            neu.imGespraech !== alt.imGespraech ||
            neu.belegt !== alt.belegt ||
            neu.stumm !== alt.stumm ||
            neu.gehalten !== alt.gehalten
        ) {
            this._zustand = neu;
            // Ohne Gespräch bleibt keine unerledigte Übergabe-Anfrage für den nächsten Anruf stehen
            if (!neu.imGespraech && this.softphone.state) {
                this.softphone.state.uebergabeAnfrage = false;
            }
            this.bus.trigger("zustand", { ...neu });
        }
    }

    /**
     * Führt einen Befehl aus.
     *
     * @param {string} befehl  einer aus ``BEFEHLE``
     * @param {object} [daten] ``favorit``: ``{nummer: 1..9}``
     * @returns {Promise<{ok: boolean, hinweis?: string}>}
     */
    async ausfuehren(befehl, daten = {}) {
        if (!BEFEHLE.includes(befehl)) {
            return { ok: false };
        }
        if (befehl === "softphone") {
            // reine Oberfläche dieses Tabs
            return this._lokal(befehl, daten);
        }
        if (this.telefon.state.halter) {
            return this._lokal(befehl, daten);
        }
        if (this.telefon.state.status === "anderer_tab") {
            if (befehl === "uebergabe") {
                // die Eingabe der Zielnummer erschiene im Telefon-Tab, nicht hier
                return absage(_t("Transfer is available in the phone tab."));
            }
            return this.telefon.befehlWeiterreichen(befehl, daten || {});
        }
        return absage(_t("The phone is not running in any Odoo tab."));
    }

    /** Führt den Befehl in diesem (Telefon-)Tab aus; ungültig im Zustand: Hinweis ohne Wirkung. */
    async _lokal(befehl, daten) {
        if (!BEFEHLE.includes(befehl)) {
            return { ok: false };
        }
        const t = this.telefon.state;
        const anruf = t.anruf;
        const laeuft = anruf?.zustand === "laeuft";
        switch (befehl) {
            case "annehmen": {
                const klingelt =
                    Boolean(t.klopfend) ||
                    Boolean(anruf && anruf.richtung === "eingehend" && anruf.zustand === "klingelt");
                if (!klingelt) {
                    return absage(_t("There is no incoming call."));
                }
                await this.telefon.annehmen();
                return { ok: true };
            }
            case "auflegen": {
                // Wie am Tischtelefon: Mit laufendem Gespräch und wartendem zweiten Anruf wird das
                // laufende Gespräch beendet; ohne laufendes Gespräch wird der klingelnde Anruf
                // abgelehnt (beides entscheidet ``telefon.auflegen`` über die aktive Leitung).
                if (!anruf) {
                    return absage(_t("There is no call."));
                }
                if (t.verbindet) {
                    return absage(_t("Not possible while connecting or in a conference."));
                }
                await this.telefon.auflegen();
                return { ok: true };
            }
            case "halten": {
                if (!laeuft) {
                    return absage(_t("There is no active call."));
                }
                if (t.verbindet || t.konferenz) {
                    return absage(_t("Not possible while connecting or in a conference."));
                }
                await this.telefon.halten(!anruf.gehalten);
                return { ok: true };
            }
            case "stumm": {
                if (!laeuft) {
                    return absage(_t("There is no active call."));
                }
                this.telefon.stumm(!anruf.stumm);
                return { ok: true };
            }
            case "uebergabe": {
                if (!laeuft) {
                    return absage(_t("There is no active call."));
                }
                if (t.verbindet || t.konferenz) {
                    return absage(_t("Not possible while connecting or in a conference."));
                }
                this.softphone.uebergabeOeffnen();
                return { ok: true };
            }
            case "softphone":
                this.softphone.umschalten();
                return { ok: true };
            case "favorit":
                return this._favorit(daten);
        }
        return { ok: false };
    }

    async _favorit(daten) {
        const nummer = daten?.nummer;
        if (!Number.isInteger(nummer) || nummer < 1 || nummer > FAVORIT_PLAETZE) {
            return { ok: false };
        }
        await this.favoriten.bereitMachen();
        // Reihenfolge des Favoriten-Fensters, gezählt über alle Gruppen; ungültige Einträge zählen mit
        const eintrag = this.favoriten.eintraege[nummer - 1];
        if (!eintrag) {
            return absage(_t("There is no favourite at position %s.", nummer));
        }
        if (this.favoriten.gesperrt(eintrag)) {
            return absage(eintrag.hinweis || _t("This favourite cannot be called."));
        }
        // dieselbe Klick-Logik wie im Favoriten-Fenster (wählen, heranholen, übergeben, Hinweise)
        const ergebnis = await this.favoriten.klicken(eintrag);
        if (ergebnis === "ungueltig" || ergebnis === "gesperrt") {
            return absage(_t("The action could not be executed."));
        }
        return { ok: true };
    }
}

export const telefonBefehleDienst = {
    dependencies: ["wb_voip_telefon", "wb_voip_softphone", "wb_voip_favoriten"],
    start(env, { wb_voip_telefon, wb_voip_softphone, wb_voip_favoriten }) {
        return new TelefonBefehle({
            telefon: wb_voip_telefon,
            softphone: wb_voip_softphone,
            favoriten: wb_voip_favoriten,
        });
    },
};

registry.category("services").add("wb_voip_befehle", telefonBefehleDienst);
