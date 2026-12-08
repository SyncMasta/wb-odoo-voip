import { Component, markup, onWillStart, useState } from "@odoo/owl";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

import { pruefen, verwendeteKeys } from "@wb_voip_skript/bedingung";
import { VorschauServer } from "./vorschau";

const MODELL = "wb.voip.skript.lauf";

/** Echter Lauf: jeder Schritt über ``wb.voip.skript.lauf`` (Pfad und Antworten am Server). */
class LaufServer {
    /** ``props`` liefert die aktuellen Props der Komponente (Owl ersetzt sie beim Neuzeichnen). */
    constructor(orm, props) {
        this.orm = orm;
        this.props = props;
    }

    starten() {
        const props = this.props();
        return this.orm.call(MODELL, "wb_voip_skript_starten", [
            props.fassungId,
            props.anrufId || false,
            props.leadId || false,
            props.partnerId || false,
        ]);
    }

    weiter(lauf, antworten, knopfId) {
        return this.orm.call(MODELL, "wb_voip_skript_weiter", [
            [lauf.lauf_id],
            antworten,
            knopfId || false,
            lauf.schritt.id,
        ]);
    }

    zurueck(lauf, bestaetigt) {
        return this.orm.call(MODELL, "wb_voip_skript_zurueck", [[lauf.lauf_id], bestaetigt]);
    }

    einwand(lauf, einwandId) {
        return this.orm.call(MODELL, "wb_voip_skript_einwand", [[lauf.lauf_id], einwandId]);
    }
}

/** Server-Fehlertext für die Anzeige (nie Antworten ausgeben oder loggen). */
function fehlertext(fehler) {
    return fehler?.data?.message || fehler?.message || _t("Unknown error");
}

/**
 * Ob ``baum`` für ``antworten`` gilt. Der Server hat die Bedingung beim Veröffentlichen geprüft;
 * ist sie hier trotzdem ungültig, bleibt die Frage sichtbar (der Server entscheidet beim Weiter).
 */
function gilt(baum, antworten) {
    try {
        return pruefen(baum ?? null, antworten);
    } catch {
        return true;
    }
}

/**
 * Wie ``gilt``, aber eine Bedingung auf eine Antwort, die der Benutzer nicht lesen darf
 * (``unlesbar``), gilt hier immer: Frage bzw. Knopf bleiben sichtbar, der Server entscheidet.
 */
function giltOderUnbekannt(baum, antworten, unlesbar) {
    if (unlesbar.size) {
        try {
            if ([...verwendeteKeys(baum ?? null)].some((key) => unlesbar.has(key))) {
                return true;
            }
        } catch {
            return true;
        }
    }
    return gilt(baum, antworten);
}

/** Leere Eingaben wie der Server: ``null`` statt "", Leerraum oder leerer Liste. */
function normal(wert) {
    if (wert === undefined || wert === null) {
        return null;
    }
    if (typeof wert === "string" && !wert.trim()) {
        return null;
    }
    if (Array.isArray(wert) && !wert.length) {
        return null;
    }
    return wert;
}

/**
 * Ein Lauf eines veröffentlichten Gesprächsskripts: aktueller Schritt mit Text, Fragen (live
 * ein- und ausgeblendet über ``bedingung.js``), Knöpfen, Zurück und Einwänden. Jeder Schritt geht
 * über den Server (``wb.voip.skript.lauf.wb_voip_skript_*``); er ist maßgeblich.
 *
 * ``kompakt`` klappt Text und Einwände ein (z. B. im Softphone); ``onZustand`` bekommt jeden
 * neuen Zustand (z. B. für den Abschlussvorschlag am Ende). ``vorschau`` testet die Fassung im
 * Editor: der Server rechnet nur (``wb_voip_skript_vorschau``), Pfad und Antworten bleiben im
 * Browser, nichts wird gespeichert.
 */
export class SkriptLauf extends Component {
    static template = "wb_voip_skript.SkriptLauf";
    static props = {
        fassungId: { type: Number },
        anrufId: { type: [Number, Boolean], optional: true },
        leadId: { type: [Number, Boolean], optional: true },
        partnerId: { type: [Number, Boolean], optional: true },
        kompakt: { type: Boolean, optional: true },
        onZustand: { type: Function, optional: true },
        vorschau: { type: Boolean, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.dialog = useService("dialog");
        this.state = useState({
            zustand: null,
            werte: {},
            laedt: false,
            fehler: "",
            einwandId: false,
            aufgeklappt: false,
        });
        this.server = this.props.vorschau
            ? new VorschauServer(this.orm, this.props.fassungId)
            : new LaufServer(this.orm, () => this.props);
        onWillStart(() => this.aufrufen(() => this.server.starten()));
    }

    // --- Anzeige ------------------------------------------------------------------------------

    get schritt() {
        return this.state.zustand?.schritt;
    }

    get eingeklappt() {
        return Boolean(this.props.kompakt) && !this.state.aufgeklappt;
    }

    get gesperrt() {
        return this.state.laedt || Boolean(this.state.zustand?.beendet);
    }

    get text() {
        // Text ist am Server bereinigt (Html-Feld) und die Platzhalter sind maskiert
        return this.schritt?.text ? markup(this.schritt.text) : "";
    }

    /**
     * Antworten für die Bedingungen, in Reihenfolge wie im Server: frühere Antworten und die
     * Eingaben dieses Schritts; ausgeblendete Fragen zählen nicht.
     */
    get auswertung() {
        const antworten = { ...(this.state.zustand?.antworten_frueher || {}) };
        const fragen = this.schritt?.fragen || [];
        for (const f of fragen) {
            const wert = normal(this.state.werte[f.key]);
            if (wert === null) {
                delete antworten[f.key];
            } else {
                antworten[f.key] = wert;
            }
        }
        const unlesbar = new Set(this.state.zustand?.antworten_unlesbar || []);
        const sichtbar = new Set();
        for (const f of fragen) {
            if (giltOderUnbekannt(f.sichtbar_wenn, antworten, unlesbar)) {
                sichtbar.add(f.key);
            } else {
                delete antworten[f.key];
            }
        }
        return { antworten, sichtbar, unlesbar };
    }

    get fragen() {
        const { sichtbar } = this.auswertung;
        return (this.schritt?.fragen || []).filter((f) => sichtbar.has(f.key));
    }

    get knoepfe() {
        const { antworten, unlesbar } = this.auswertung;
        return (this.schritt?.knoepfe || []).map((k) => ({
            id: k.id,
            text: k.text,
            aktiv: giltOderUnbekannt(k.bedingung, antworten, unlesbar),
        }));
    }

    // Name nicht „einwand“: Getter verdecken in Owl gleichnamige Schleifenvariablen
    get gewaehlterEinwand() {
        return (this.state.zustand?.einwaende || []).find((e) => e.id === this.state.einwandId);
    }

    get einwandAntwort() {
        return this.gewaehlterEinwand?.antwort ? markup(this.gewaehlterEinwand.antwort) : "";
    }

    // --- Eingaben -----------------------------------------------------------------------------

    setzen(key, wert) {
        this.state.werte[key] = wert;
    }

    zahlText(key) {
        const wert = this.state.werte[key];
        return typeof wert === "number" ? String(wert) : "";
    }

    zahlSetzen(key, text) {
        const zahl = text === "" ? null : Number(text);
        this.setzen(key, Number.isFinite(zahl) ? zahl : null);
    }

    mehrfachSetzen(key, option, an) {
        const bisher = Array.isArray(this.state.werte[key]) ? this.state.werte[key] : [];
        const ohne = bisher.filter((o) => o !== option);
        this.setzen(key, an ? [...ohne, option] : ohne);
    }

    /** Ob die Eingabe noch dem Vorschlag des Servers entspricht (Hinweis „Aus der Anfrage“). */
    ausVorschlag(frage) {
        const vorschlag = frage.vorschlag;
        const wert = this.state.werte[frage.key];
        if (vorschlag === undefined || vorschlag === null) {
            return false;
        }
        if (Array.isArray(vorschlag)) {
            // Mehrfachauswahl: gleiche Optionen in beliebiger Reihenfolge
            return Array.isArray(wert) && wert.length === vorschlag.length && vorschlag.every((o) => wert.includes(o));
        }
        return wert === vorschlag;
    }

    istGewaehlt(key, option) {
        const wert = this.state.werte[key];
        return Array.isArray(wert) && wert.includes(option);
    }

    // --- Server -------------------------------------------------------------------------------

    /**
     * Ruft den Server, übernimmt einen Zustand; Fehler als Meldung. Liefert das Ergebnis.
     * ``behalten``: kein Fortschritt (Einwand, Neu laden), ungesendete Eingaben bleiben, solange
     * der Schritt gleich bleibt.
     */
    async aufrufen(aufruf, { behalten = false } = {}) {
        if (this.state.laedt) {
            return;
        }
        this.state.laedt = true;
        this.state.fehler = "";
        try {
            const ergebnis = await aufruf();
            if (ergebnis && ergebnis.schritt) {
                this.uebernehmen(ergebnis, behalten);
            }
            return ergebnis;
        } catch (fehler) {
            this.state.fehler = fehlertext(fehler);
        } finally {
            this.state.laedt = false;
        }
    }

    uebernehmen(zustand, behalten = false) {
        const gleicherSchritt = zustand.schritt.id === this.schritt?.id;
        this.state.zustand = zustand;
        if (!gleicherSchritt) {
            // Die Einwand-Antwort gehört zum verlassenen Schritt
            this.state.einwandId = false;
        }
        // Nur ohne Fortschritt (Einwand ohne Sprung, Neu laden) ungesendete Eingaben behalten; nach
        // Weiter auf denselben Schritt (Schleife) gelten die Werte des Servers
        const werte = gleicherSchritt && behalten ? { ...this.state.werte } : {};
        for (const f of zustand.schritt.fragen || []) {
            if (!(f.key in werte)) {
                // Werte, die der Benutzer nicht lesen darf, kommen als null (leer); ohne Antwort gilt
                // ein Vorschlag des Servers (z. B. aus einer Webanfrage), den der Agent bestätigt
                werte[f.key] = f.wert ?? f.vorschlag ?? null;
            }
        }
        this.state.werte = werte;
        this.props.onZustand?.(zustand);
    }

    async weiter(knopfId = false) {
        const lauf = this.state.zustand;
        if (!lauf || lauf.beendet) {
            return;
        }
        // Nur sichtbare Fragen; der Schritt schützt vor einem veralteten Fenster
        const antworten = {};
        for (const f of this.fragen) {
            antworten[f.key] = normal(this.state.werte[f.key]);
        }
        const ergebnis = await this.aufrufen(() => this.server.weiter(lauf, antworten, knopfId));
        // Einwand-Antwort erst nach erfolgreichem Weiter schließen
        if (ergebnis?.schritt) {
            this.state.einwandId = false;
        }
        return ergebnis;
    }

    /** Zeigt den aktuellen Stand des Laufs (z. B. nach Weiter in einem anderen Fenster). */
    neuLaden() {
        // Ohne Anruf legte ein neuer Start einen weiteren Lauf an: nur mit Anruf anbieten
        if (!this.props.anrufId) {
            return;
        }
        return this.aufrufen(() => this.server.starten(), { behalten: true });
    }

    async zurueck() {
        const lauf = this.state.zustand;
        if (!lauf?.kann_zurueck) {
            return;
        }
        const ergebnis = await this.aufrufen(() => this.server.zurueck(lauf, false));
        if (!ergebnis?.rueckfrage) {
            if (ergebnis?.schritt) {
                this.state.einwandId = false;
            }
            return;
        }
        const texte = (lauf.schritt.fragen || [])
            .filter((f) => ergebnis.rueckfrage.includes(f.key))
            .map((f) => f.text);
        this.dialog.add(ConfirmationDialog, {
            title: _t("Go back?"),
            body: _t("The answers to these questions will be discarded: %s", texte.join(", ")),
            confirmLabel: _t("Go back"),
            confirm: async () => {
                const neu = await this.aufrufen(() => this.server.zurueck(lauf, true));
                if (neu?.schritt) {
                    this.state.einwandId = false;
                }
            },
            cancel: () => {},
        });
    }

    async einwandWaehlen(einwandId) {
        const lauf = this.state.zustand;
        if (!lauf || lauf.beendet) {
            return;
        }
        const ergebnis = await this.aufrufen(() => this.server.einwand(lauf, einwandId), {
            behalten: true,
        });
        if (ergebnis?.schritt) {
            this.state.einwandId = einwandId;
        }
    }

    aufklappen() {
        this.state.aufgeklappt = !this.state.aufgeklappt;
    }
}

registry.category("wb_voip_skript").add("lauf", SkriptLauf);
