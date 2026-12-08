import { Component, onWillStart, useExternalListener, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { useSetupAction } from "@web/search/action_hook";

import { SkriptLauf } from "@wb_voip_skript/skript_lauf/skript_lauf";
import { BedingungFeld, bedingungText } from "./bedingung_feld";

const FASSUNG = "wb.voip.skript.fassung";
// Größe eines Schritt-Kastens und Raster beim Verschieben (Pixel)
export const BREITE = 180;
export const HOEHE = 60;
const RASTER = 10;
const ABSTAND = 28;
const MAX_POSITION = 100000;
const MAX_BESCHRIFTUNG = 40;

const TYPEN = () => [
    ["text", _t("Text")],
    ["zahl", _t("Number")],
    ["datum", _t("Date")],
    ["janein", _t("Yes/No")],
    ["auswahl", _t("Choice")],
    ["mehrfach", _t("Multiple choice")],
];

function fehlertext(fehler) {
    return fehler?.data?.message || fehler?.message || _t("Unknown error");
}

/** Veralteter Entwurf (inzwischen geändert oder veröffentlicht): nur dann hilft „Neu laden“. */
export function istKonflikt(fehler) {
    return Boolean(fehler?.data?.name?.endsWith(".EditorKonflikt"));
}

function kuerzen(text, laenge = MAX_BESCHRIFTUNG) {
    return text.length > laenge ? `${text.slice(0, laenge - 1)}…` : text;
}

/** Wert eines ``<select>`` als Referenz: Zahl, vorläufige Id („neu_3“) oder ``false``. */
export function refAus(wert) {
    if (!wert) {
        return false;
    }
    return wert.startsWith("neu_") ? wert : Number(wert);
}

/**
 * Ersetzt in einer Bedingung den Frage-Key ``alt`` durch ``neu`` (ändert das Objekt). Läuft auch
 * über von Hand eingegebenes JSON, das noch ungültig sein kann; der Server prüft beim Speichern.
 */
export function keyUmbenennen(baum, alt, neu) {
    if (Array.isArray(baum)) {
        baum.forEach((kind) => keyUmbenennen(kind, alt, neu));
        return;
    }
    if (!baum || typeof baum !== "object") {
        return;
    }
    if (baum.frage === alt) {
        baum.frage = neu;
    }
    keyUmbenennen(baum.und, alt, neu);
    keyUmbenennen(baum.oder, alt, neu);
}

/** Punkt auf dem Rand des Kastens um (cx, cy) in Richtung (tx, ty). */
function randpunkt(cx, cy, tx, ty) {
    const dx = tx - cx;
    const dy = ty - cy;
    if (!dx && !dy) {
        return [cx, cy];
    }
    const t = Math.min(dx ? BREITE / 2 / Math.abs(dx) : Infinity, dy ? HOEHE / 2 / Math.abs(dy) : Infinity);
    return [cx + dx * t, cy + dy * t];
}

/**
 * Editor einer Skript-Fassung (Client-Aktion ``wb_voip_skript.editor``): Schritte als Kästen im
 * SVG-Fluss, Übergänge als Pfeile mit Bedingung, Bearbeiten im Seitenfeld, Befunde der Prüfung mit
 * Sprung zum Schritt, „Testen“ als Vorschau ohne Speichern. Speichern schickt den ganzen Inhalt;
 * der Server prüft alles und ist maßgeblich.
 */
export class SkriptEditor extends Component {
    static template = "wb_voip_skript.SkriptEditor";
    static components = { BedingungFeld, SkriptLauf };
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.dialog = useService("dialog");
        this.zaehler = 0;
        this.ziehen = null;
        this.typen = TYPEN();
        this.refAus = refAus;
        this.state = useState({
            laedt: false,
            fehler: "",
            konflikt: false,
            meldung: "",
            daten: null,
            auswahl: false,
            geaendert: false,
            test: false,
            testNr: 0,
        });
        useExternalListener(window, "pointermove", (ev) => this.ziehenBewegen(ev));
        useExternalListener(window, "pointerup", () => this.ziehenEnde());
        onWillStart(() => this.fassungId && this.laden());
        // Ungespeicherte Änderungen: beim Wechsel in Odoo nachfragen, beim Schließen/Neuladen warnen
        useSetupAction({
            beforeLeave: () => (this.ungespeichert ? this.verwerfenBestaetigen() : true),
            beforeUnload: (ev) => {
                if (this.ungespeichert) {
                    ev.preventDefault();
                    ev.returnValue = "";
                }
            },
        });
    }

    get ungespeichert() {
        return this.state.geaendert && this.bearbeitbar;
    }

    /** Fragt, ob ungespeicherte Änderungen verworfen werden dürfen (Promise auf true/false). */
    verwerfenBestaetigen() {
        return new Promise((resolve) => {
            this.dialog.add(
                ConfirmationDialog,
                {
                    title: _t("Unsaved changes"),
                    body: _t("The changes to this draft are not saved. Discard them?"),
                    confirmLabel: _t("Discard"),
                    confirm: () => resolve(true),
                    cancel: () => resolve(false),
                },
                { onClose: () => resolve(false) }
            );
        });
    }

    get fassungId() {
        const id = this.props.action?.params?.fassung_id;
        return Number.isInteger(id) && id > 0 ? id : false;
    }

    // --- Anzeige ------------------------------------------------------------------------------

    get bearbeitbar() {
        return Boolean(this.state.daten?.fassung.bearbeitbar);
    }

    get schritte() {
        return this.state.daten?.schritte || [];
    }

    get ausgewaehlt() {
        return this.schritte.find((s) => s.id === this.state.auswahl);
    }

    get startId() {
        return this.state.daten?.fassung.start_schritt_id;
    }

    /** Alle Fragen der Fassung (für Bedingungen). */
    get alleFragen() {
        return this.schritte.flatMap((s) => s.fragen);
    }

    get befundSchritte() {
        return new Set((this.state.daten?.befunde || []).map((b) => b.schritt_id).filter(Boolean));
    }

    get flaeche() {
        let breite = 800;
        let hoehe = 500;
        for (const s of this.schritte) {
            breite = Math.max(breite, s.pos_x + BREITE + 200);
            hoehe = Math.max(hoehe, s.pos_y + HOEHE + 150);
        }
        return { breite, hoehe };
    }

    kastenKlasse(schritt) {
        return {
            o_ausgewaehlt: schritt.id === this.state.auswahl,
            o_befund: this.befundSchritte.has(schritt.id),
            o_start: schritt.id === this.startId,
            o_ende: schritt.ist_ende,
        };
    }

    kastenName(schritt) {
        return kuerzen(schritt.name || _t("(no name)"), 22);
    }

    kastenInfo(schritt) {
        const teile = [];
        if (schritt.id === this.startId) {
            teile.push(_t("Start"));
        }
        if (schritt.fragen.length) {
            teile.push(_t("%s question(s)", schritt.fragen.length));
        }
        if (schritt.ist_ende) {
            teile.push(_t("End"));
        }
        return teile.join(" · ");
    }

    /** Pfeile: Standard-Nachfolger (gestrichelt) und Übergänge mit Knopf bzw. Bedingung. */
    get pfeile() {
        const nachId = new Map(this.schritte.map((s) => [s.id, s]));
        const kanten = [];
        for (const s of this.schritte) {
            if (s.standard_nachfolger_id && nachId.has(s.standard_nachfolger_id)) {
                kanten.push({ von: s, nach: nachId.get(s.standard_nachfolger_id), art: "standard", text: "" });
            }
            for (const u of s.uebergaenge) {
                if (!nachId.has(u.ziel_id)) {
                    continue;
                }
                const bedingung = bedingungText(u.bedingung);
                let text = bedingung || (u.knopf_text ? "" : _t("always"));
                if (u.knopf_text) {
                    text = bedingung ? `▶ ${u.knopf_text} (${bedingung})` : `▶ ${u.knopf_text}`;
                }
                kanten.push({ von: s, nach: nachId.get(u.ziel_id), art: u.knopf_text ? "knopf" : "bedingung", text, id: u.id });
            }
        }
        // Mehrere Pfeile zwischen denselben Kästen nebeneinander legen
        const gruppen = new Map();
        for (const k of kanten) {
            const ids = [String(k.von.id), String(k.nach.id)].sort();
            const schluessel = ids.join("|");
            gruppen.set(schluessel, [...(gruppen.get(schluessel) || []), k]);
            k.richtung = String(k.von.id) === ids[0] ? 1 : -1;
        }
        let nummer = 0;
        for (const gruppe of gruppen.values()) {
            gruppe.forEach((k, i) => {
                k.versatz = (i - (gruppe.length - 1) / 2) * ABSTAND;
                k.nr = nummer++;
                Object.assign(k, this.geometrie(k));
            });
        }
        return kanten;
    }

    geometrie(kante) {
        const { von, nach } = kante;
        const ax = von.pos_x + BREITE / 2;
        const ay = von.pos_y + HOEHE / 2;
        if (von === nach) {
            // Schleife auf denselben Schritt: Bogen über der rechten oberen Ecke
            const x = von.pos_x + BREITE - 30;
            const y = von.pos_y;
            return {
                pfad: `M ${x} ${y} C ${x} ${y - 50} ${x + 60} ${y - 50} ${x + 30} ${y}`,
                tx: x + 40,
                ty: y - 40,
            };
        }
        const bx = nach.pos_x + BREITE / 2;
        const by = nach.pos_y + HOEHE / 2;
        // Normale zur kanonischen Richtung: Hin- und Rückweg liegen auf verschiedenen Seiten
        const laenge = Math.hypot(bx - ax, by - ay) || 1;
        const nx = (-(by - ay) / laenge) * kante.richtung;
        const ny = ((bx - ax) / laenge) * kante.richtung;
        const mx = (ax + bx) / 2 + nx * kante.versatz;
        const my = (ay + by) / 2 + ny * kante.versatz;
        // Kontrollpunkt so, dass die Kurve durch (mx, my) läuft
        const qx = 2 * mx - (ax + bx) / 2;
        const qy = 2 * my - (ay + by) / 2;
        const [sx, sy] = randpunkt(ax, ay, qx, qy);
        const [ex, ey] = randpunkt(bx, by, qx, qy);
        return { pfad: `M ${sx} ${sy} Q ${qx} ${qy} ${ex} ${ey}`, tx: mx, ty: my - 4 };
    }

    pfeilText(kante) {
        return kuerzen(kante.text);
    }

    fragenVor(frage) {
        // Für Bedingungen alle Fragen außer der eigenen; ob sie vorher gestellt sind, prüft der Server
        return this.alleFragen.filter((f) => f !== frage);
    }

    felderFuer(frage) {
        const felder = this.state.daten?.felder?.[frage.ziel_modell] || [];
        return felder.filter((f) => f.typen.includes(frage.typ));
    }

    optionenText(frage) {
        return (frage.optionen || []).join("\n");
    }

    // --- Laden und Speichern ------------------------------------------------------------------

    async rufen(aufruf) {
        this.state.laedt = true;
        this.state.fehler = "";
        this.state.konflikt = false;
        try {
            return await aufruf();
        } catch (fehler) {
            this.state.fehler = fehlertext(fehler);
            this.state.konflikt = istKonflikt(fehler);
            return null;
        } finally {
            this.state.laedt = false;
        }
    }

    async laden() {
        const daten = await this.rufen(() => this.orm.call(FASSUNG, "wb_voip_skript_editor_laden", [[this.fassungId]]));
        if (daten) {
            this.state.daten = daten;
            this.state.geaendert = false;
        }
    }

    nutzlast() {
        const daten = this.state.daten;
        return {
            // Stand beim Laden: der Server lehnt ab, wenn der Entwurf inzwischen geändert wurde
            stand: daten.fassung.stand,
            start_schritt_id: daten.fassung.start_schritt_id || false,
            schritte: daten.schritte.map((s) => ({
                id: s.id,
                name: s.name,
                text: s.text || "",
                ist_ende: s.ist_ende,
                abschluss_vorschlag: s.abschluss_vorschlag || false,
                standard_nachfolger_id: s.standard_nachfolger_id || false,
                sichtbar_wenn: s.sichtbar_wenn || null,
                pos_x: s.pos_x,
                pos_y: s.pos_y,
                fragen: s.fragen.map((f) => ({
                    id: f.id,
                    key: f.key,
                    text: f.text,
                    typ: f.typ,
                    optionen: f.optionen?.length ? f.optionen : null,
                    pflicht: f.pflicht,
                    sichtbar_wenn: f.sichtbar_wenn || null,
                    besondere_kategorie: f.besondere_kategorie,
                    ziel_modell: f.ziel_feld ? f.ziel_modell : false,
                    ziel_feld: f.ziel_feld || false,
                })),
                uebergaenge: s.uebergaenge.map((u) => ({
                    id: u.id,
                    ziel_id: u.ziel_id || false,
                    bedingung: u.bedingung || null,
                    knopf_text: u.knopf_text || false,
                    pflicht_ignorieren: Boolean(u.knopf_text) && u.pflicht_ignorieren,
                })),
            })),
            einwaende: daten.einwaende.map((e) => ({
                id: e.id,
                name: e.name,
                antwort: e.antwort || "",
                sprung_id: e.sprung_id || false,
            })),
        };
    }

    async speichern() {
        if (!this.bearbeitbar) {
            return false;
        }
        const ergebnis = await this.rufen(() =>
            this.orm.call(FASSUNG, "wb_voip_skript_editor_speichern", [[this.fassungId], this.nutzlast()])
        );
        if (!ergebnis) {
            return false;
        }
        const auswahl = this.state.auswahl;
        this.state.daten = ergebnis;
        this.state.auswahl = ergebnis.ids?.[auswahl] ?? auswahl;
        this.state.geaendert = false;
        this.state.meldung = _t("Saved.");
        return true;
    }

    /** Testet den gespeicherten Stand; ungespeicherte Änderungen erst nach Rückfrage speichern. */
    testen() {
        if (!this.state.geaendert || !this.bearbeitbar) {
            this.testStarten();
            return;
        }
        this.dialog.add(ConfirmationDialog, {
            title: _t("Save and test?"),
            body: _t("The test runs the saved draft. Your changes will be saved first."),
            confirmLabel: _t("Save and test"),
            confirm: async () => {
                if (await this.speichern()) {
                    this.testStarten();
                }
            },
            cancel: () => {},
        });
    }

    /** Öffnet die Online-Anleitung (Adresse und Sprache vom Server) in einem neuen Tab. */
    hilfeOeffnen() {
        browser.open(this.state.daten.hilfe_url, "_blank", "noopener,noreferrer");
    }

    testStarten() {
        this.state.test = true;
        this.state.testNr++;
    }

    testSchliessen() {
        this.state.test = false;
    }

    async veroeffentlichen() {
        if (this.state.geaendert && !(await this.speichern())) {
            return;
        }
        const ok = await this.rufen(() => this.orm.call(FASSUNG, "action_veroeffentlichen", [[this.fassungId]]));
        const { fehler, konflikt } = this.state;
        await this.laden();
        if (ok) {
            this.state.meldung = _t("The version has been published.");
        } else {
            this.state.fehler = fehler;
            this.state.konflikt = konflikt;
        }
    }

    // --- Bearbeiten ---------------------------------------------------------------------------

    neueId() {
        this.zaehler++;
        return `neu_${this.zaehler}`;
    }

    geaendert() {
        this.state.geaendert = true;
        this.state.meldung = "";
    }

    waehlen(id) {
        this.state.auswahl = id;
    }

    befundWaehlen(befund) {
        if (befund.schritt_id) {
            this.waehlen(befund.schritt_id);
            document
                .querySelector(`.o_wb_voip_skript_editor_kasten[data-id='${befund.schritt_id}']`)
                ?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
        }
    }

    setzen(objekt, feld, wert) {
        objekt[feld] = wert;
        this.geaendert();
    }

    schrittNeu() {
        const anzahl = this.schritte.length;
        const schritt = {
            id: this.neueId(),
            name: _t("New step"),
            text: "",
            ist_ende: false,
            abschluss_vorschlag: false,
            standard_nachfolger_id: false,
            sichtbar_wenn: null,
            pos_x: 40 + (anzahl % 4) * (BREITE + 80),
            pos_y: 40 + Math.floor(anzahl / 4) * (HOEHE + 80),
            fragen: [],
            uebergaenge: [],
        };
        this.state.daten.schritte.push(schritt);
        if (!this.startId) {
            this.state.daten.fassung.start_schritt_id = schritt.id;
        }
        this.waehlen(schritt.id);
        this.geaendert();
    }

    schrittLoeschen(schritt) {
        const daten = this.state.daten;
        daten.schritte = daten.schritte.filter((s) => s !== schritt);
        for (const s of daten.schritte) {
            if (s.standard_nachfolger_id === schritt.id) {
                s.standard_nachfolger_id = false;
            }
            s.uebergaenge = s.uebergaenge.filter((u) => u.ziel_id !== schritt.id);
        }
        for (const e of daten.einwaende) {
            if (e.sprung_id === schritt.id) {
                e.sprung_id = false;
            }
        }
        if (daten.fassung.start_schritt_id === schritt.id) {
            daten.fassung.start_schritt_id = false;
        }
        this.state.auswahl = false;
        this.geaendert();
    }

    startSetzen(schritt) {
        this.state.daten.fassung.start_schritt_id = schritt.id;
        this.geaendert();
    }

    frageNeu(schritt) {
        const keys = new Set(this.alleFragen.map((f) => f.key));
        let nr = 1;
        while (keys.has(`frage_${nr}`)) {
            nr++;
        }
        schritt.fragen.push({
            id: this.neueId(),
            key: `frage_${nr}`,
            text: "",
            typ: "text",
            optionen: null,
            pflicht: false,
            sichtbar_wenn: null,
            besondere_kategorie: false,
            ziel_modell: false,
            ziel_feld: false,
        });
        this.geaendert();
    }

    /**
     * Ändert den Key einer Frage und zieht die Bedingungen der Fassung mit. ``bedingungKey`` merkt
     * sich, unter welchem Key die Bedingungen die Frage gerade führen: Gehört der eingegebene Key
     * (auch nur beim Tippen) einer anderen Frage, bleiben die Bedingungen beim bisherigen Key, damit
     * sie nicht mit denen der anderen Frage verschmelzen.
     */
    keySetzen(frage, neu) {
        const bisher = frage.bedingungKey ?? frage.key;
        frage.key = neu;
        frage.bedingungKey = bisher;
        const belegt = new Set(
            this.alleFragen.filter((f) => f !== frage).flatMap((f) => [f.key, f.bedingungKey ?? f.key])
        );
        if (neu && neu !== bisher && !belegt.has(neu)) {
            for (const s of this.schritte) {
                keyUmbenennen(s.sichtbar_wenn, bisher, neu);
                for (const f of s.fragen) {
                    keyUmbenennen(f.sichtbar_wenn, bisher, neu);
                }
                for (const u of s.uebergaenge) {
                    keyUmbenennen(u.bedingung, bisher, neu);
                }
            }
            frage.bedingungKey = neu;
        }
        this.geaendert();
    }

    frageLoeschen(schritt, frage) {
        schritt.fragen = schritt.fragen.filter((f) => f !== frage);
        this.geaendert();
    }

    typSetzen(frage, typ) {
        frage.typ = typ;
        if (!["auswahl", "mehrfach"].includes(typ)) {
            frage.optionen = null;
        }
        // Feld passt evtl. nicht mehr zum Typ
        if (frage.ziel_feld && !this.felderFuer(frage).some((f) => f.name === frage.ziel_feld)) {
            frage.ziel_feld = false;
        }
        this.geaendert();
    }

    optionenSetzen(frage, text) {
        const optionen = text
            .split("\n")
            .map((o) => o.trim())
            .filter(Boolean);
        this.setzen(frage, "optionen", optionen.length ? optionen : null);
    }

    zielModellSetzen(frage, modell) {
        frage.ziel_modell = modell || false;
        frage.ziel_feld = false;
        this.geaendert();
    }

    besondereSetzen(frage, an) {
        frage.besondere_kategorie = an;
        if (an) {
            // Besondere Kategorien (Art. 9 DSGVO) nie in Felder schreiben
            frage.ziel_modell = false;
            frage.ziel_feld = false;
        }
        this.geaendert();
    }

    uebergangNeu(schritt) {
        schritt.uebergaenge.push({
            id: this.neueId(),
            ziel_id: false,
            bedingung: null,
            knopf_text: false,
            pflicht_ignorieren: false,
        });
        this.geaendert();
    }

    uebergangLoeschen(schritt, uebergang) {
        schritt.uebergaenge = schritt.uebergaenge.filter((u) => u !== uebergang);
        this.geaendert();
    }

    einwandNeu() {
        this.state.daten.einwaende.push({ id: this.neueId(), name: _t("New objection"), antwort: "", sprung_id: false });
        this.geaendert();
    }

    einwandLoeschen(einwand) {
        this.state.daten.einwaende = this.state.daten.einwaende.filter((e) => e !== einwand);
        this.geaendert();
    }

    // --- Verschieben --------------------------------------------------------------------------

    ziehenStart(ev, schritt) {
        this.waehlen(schritt.id);
        if (!this.bearbeitbar || ev.button) {
            return;
        }
        this.ziehen = { schritt, x: ev.clientX, y: ev.clientY, x0: schritt.pos_x, y0: schritt.pos_y };
    }

    ziehenBewegen(ev) {
        if (!this.ziehen) {
            return;
        }
        const { schritt, x, y, x0, y0 } = this.ziehen;
        const neuX = Math.min(MAX_POSITION, Math.max(0, Math.round((x0 + ev.clientX - x) / RASTER) * RASTER));
        const neuY = Math.min(MAX_POSITION, Math.max(0, Math.round((y0 + ev.clientY - y) / RASTER) * RASTER));
        if (neuX !== schritt.pos_x || neuY !== schritt.pos_y) {
            schritt.pos_x = neuX;
            schritt.pos_y = neuY;
            this.geaendert();
        }
    }

    ziehenEnde() {
        this.ziehen = null;
    }
}

registry.category("actions").add("wb_voip_skript.editor", SkriptEditor);
