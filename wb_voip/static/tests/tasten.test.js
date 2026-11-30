import { afterEach, beforeEach, describe, expect, test } from "@odoo/hoot";
import { click, queryAll, queryOne } from "@odoo/hoot-dom";
import { animationFrame } from "@odoo/hoot-mock";
import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import { mockService, mountWithCleanup } from "@web/../tests/web_test_helpers";
import { translatedTerms, translationLoaded } from "@web/core/l10n/translation";

import { TastenEditor } from "@wb_voip/tasten/tasten_editor";
import {
    STANDARD,
    TastenDienst,
    kuerzelAusEreignis,
    kuerzelGueltig,
    kuerzelReserviert,
} from "@wb_voip/tasten/tastenkuerzel";

describe.current.tags("desktop");

defineMailModels();

// Die Dienste übersetzen ihre Texte mit _t; ohne Web-Umgebung gelten sie als geladen (Quelltext)
let uebersetzungVorher;
beforeEach(() => {
    uebersetzungVorher = translatedTerms[translationLoaded];
    translatedTerms[translationLoaded] = true;
});
afterEach(() => {
    translatedTerms[translationLoaded] = uebersetzungVorher;
});

/** Schickt ein ``keydown`` an ``ziel`` und gibt das Ereignis zurück (``defaultPrevented`` prüfbar). */
function taste(ziel, { key, code, alt = false, shift = false, ctrl = false, meta = false, repeat = false }) {
    const ev = new KeyboardEvent("keydown", {
        key,
        code,
        altKey: alt,
        shiftKey: shift,
        ctrlKey: ctrl,
        metaKey: meta,
        repeat,
        bubbles: true,
        cancelable: true,
    });
    ziel.dispatchEvent(ev);
    return ev;
}

const ALT_SHIFT = { alt: true, shift: true };
const BUCHSTABE = (b, mods = ALT_SHIFT) => taste.bind(null, document.body, { key: b, code: `Key${b}`, ...mods });

/** Befehls-Attrappe mit Protokoll; ``antwort`` liefert das Ergebnis von ``ausfuehren``. */
function befehle(antwort = () => ({ ok: true })) {
    const aufrufe = [];
    return {
        aufrufe,
        async ausfuehren(name, daten) {
            aufrufe.push([name, daten]);
            return antwort(name, daten);
        },
    };
}

function dienst({ aktiv = true, belegung, antwort } = {}) {
    const meldungen = [];
    const schreibt = [];
    const b = befehle(antwort);
    const d = new TastenDienst({
        befehle: b,
        notification: { add: (text, opt) => meldungen.push([text, opt?.type]) },
        orm: {
            write: async (modell, ids, werte) => {
                schreibt.push([modell, ids, werte]);
                if (d.fehlerBeimSchreiben) {
                    throw { data: { message: d.fehlerBeimSchreiben } };
                }
                return true;
            },
        },
        userId: 7,
        aktiv,
        belegung,
    });
    d.start();
    return Object.assign(d, { b, meldungen, schreibt });
}

test("Kürzel aus dem Ereignis: Reihenfolge, Großschreibung, Ziffern und F-Tasten", () => {
    const ev = (werte) => kuerzelAusEreignis({ key: "", code: "", ...werte });
    expect(ev({ key: "a", code: "KeyA", altKey: true, shiftKey: true })).toBe("Alt+Shift+A");
    expect(ev({ key: "k", code: "KeyK", metaKey: true, shiftKey: true, ctrlKey: true, altKey: true })).toBe(
        "Ctrl+Alt+Shift+Meta+K"
    );
    // Umschalt+Ziffer liefert ein Sonderzeichen: die physische Taste zählt
    expect(ev({ key: "!", code: "Digit1", ctrlKey: true, shiftKey: true })).toBe("Ctrl+Shift+1");
    // Mac: Option+Buchstabe liefert ein anderes Zeichen
    expect(ev({ key: "å", code: "KeyA", altKey: true })).toBe("Alt+A");
    expect(ev({ key: "F8" })).toBe("F8");
    // nur Modifikatoren oder unbekannte Tasten ergeben kein Kürzel
    expect(ev({ key: "Alt", altKey: true })).toBe(null);
    expect(ev({ key: "Shift", shiftKey: true })).toBe(null);
    expect(ev({ key: "Enter", code: "Enter", altKey: true })).toBe(null);
});

test("Gültigkeit und reservierte Kürzel", () => {
    expect(kuerzelGueltig("Alt+Shift+K")).toBe(true);
    expect(kuerzelGueltig("F8")).toBe(true);
    expect(kuerzelGueltig("K")).toBe(false);
    expect(kuerzelGueltig("Shift+K")).toBe(false);
    expect(kuerzelGueltig("alt+shift+k")).toBe(false);
    expect(kuerzelGueltig("Shift+Alt+K")).toBe(false);
    for (const k of [
        "F5", "Ctrl+R", "Ctrl+W", "Ctrl+T", "Ctrl+N", "Ctrl+L", "F11", "F12", "Alt+F4",
        "Ctrl+Shift+B", "Ctrl+Shift+O", "Ctrl+Shift+M", "Ctrl+Shift+Y", "Ctrl+Shift+Delete", "F7",
        "Meta+L", "Meta+D",
    ]) {
        expect(kuerzelReserviert(k)).toBe("browser");
    }
    expect(kuerzelReserviert("Ctrl+K")).toBe("odoo");
    expect(kuerzelReserviert("Alt+J")).toBe("odoo");
    expect(kuerzelReserviert("Alt+Shift+A")).toBe("odoo");
    expect(kuerzelReserviert("Alt+Shift+K")).toBe(null);
    // Die Standardbelegung enthält nichts Reserviertes und nichts doppelt
    for (const k of Object.values(STANDARD)) {
        expect(kuerzelGueltig(k)).toBe(true);
        expect(kuerzelReserviert(k)).toBe(null);
    }
    expect(new Set(Object.values(STANDARD)).size).toBe(Object.keys(STANDARD).length);
});

test("Standard-Kürzel löst den Befehl aus und verhindert die Browser-Aktion", async () => {
    const d = dienst();
    const ev = BUCHSTABE("E")();
    await animationFrame();
    expect(ev.defaultPrevented).toBe(true);
    expect(d.b.aufrufe).toEqual([["auflegen", {}]]);
    BUCHSTABE("Y")();
    BUCHSTABE("H")();
    BUCHSTABE("S")();
    BUCHSTABE("R")();
    BUCHSTABE("P")();
    await animationFrame();
    expect(d.b.aufrufe.map((a) => a[0])).toEqual([
        "auflegen",
        "annehmen",
        "halten",
        "stumm",
        "uebergabe",
        "softphone",
    ]);
    // Favoriten: Umschalt+Ziffer liefert ``!`` bzw. ``§``, gezählt wird die Ziffer
    taste(document.body, { key: "§", code: "Digit3", ctrl: true, shift: true });
    taste(document.body, { key: "(", code: "Digit9", ctrl: true, shift: true });
    await animationFrame();
    expect(d.b.aufrufe.slice(-2)).toEqual([
        ["favorit", { nummer: 3 }],
        ["favorit", { nummer: 9 }],
    ]);
    d.stop();
});

test("Ohne Treffer kein preventDefault und kein Befehl", async () => {
    const d = dienst();
    const treffer = [
        taste(document.body, { key: "k", code: "KeyK", alt: true, shift: true }), // nicht belegt
        taste(document.body, { key: "a", code: "KeyA" }),
        taste(document.body, { key: "r", code: "KeyR", ctrl: true }),
        taste(document.body, { key: "F5", code: "F5" }),
        taste(document.body, { key: "e", code: "KeyE", alt: true }), // nur Alt statt Alt+Umschalt
    ];
    await animationFrame();
    expect(treffer.map((e) => e.defaultPrevented)).toEqual([false, false, false, false, false]);
    expect(d.b.aufrufe).toEqual([]);
    d.stop();
});

test("Ein gehaltenes Kürzel löst den Befehl nur einmal aus", async () => {
    const d = dienst();
    BUCHSTABE("H")();
    const wiederholt = taste(document.body, {
        key: "H",
        code: "KeyH",
        ...ALT_SHIFT,
        repeat: true,
    });
    await animationFrame();
    expect(wiederholt.defaultPrevented).toBe(true);
    expect(d.b.aufrufe.length).toBe(1);
    d.stop();
});

test("In Eingabefeldern gelten nur Annehmen und Auflegen", async () => {
    const d = dienst();
    const felder = [];
    for (const html of [
        '<input type="text"/>',
        "<input/>",
        "<textarea></textarea>",
        '<div contenteditable="true"><span id="innen">x</span></div>',
        "<select><option>a</option></select>",
    ]) {
        const huelle = document.createElement("div");
        huelle.innerHTML = html;
        document.body.appendChild(huelle);
        felder.push(huelle.querySelector("#innen") || huelle.firstElementChild);
    }
    for (const feld of felder) {
        const halten = taste(feld, { key: "H", code: "KeyH", ...ALT_SHIFT });
        const favorit = taste(feld, { key: "!", code: "Digit1", ctrl: true, shift: true });
        const softphone = taste(feld, { key: "P", code: "KeyP", ...ALT_SHIFT });
        expect([halten, favorit, softphone].map((e) => e.defaultPrevented)).toEqual([false, false, false]);
        const annehmen = taste(feld, { key: "Y", code: "KeyY", ...ALT_SHIFT });
        const auflegen = taste(feld, { key: "E", code: "KeyE", ...ALT_SHIFT });
        expect([annehmen, auflegen].map((e) => e.defaultPrevented)).toEqual([true, true]);
    }
    await animationFrame();
    expect(d.b.aufrufe.map((a) => a[0])).toEqual(felder.flatMap(() => ["annehmen", "auflegen"]));
    for (const feld of felder) {
        (feld.closest("div:not([contenteditable])") || feld).remove();
    }
    d.stop();
});

test("Knopf mit Fokus ist kein Eingabefeld", async () => {
    const d = dienst();
    const knopf = document.createElement("button");
    document.body.appendChild(knopf);
    const ev = taste(knopf, { key: "H", code: "KeyH", ...ALT_SHIFT });
    await animationFrame();
    expect(ev.defaultPrevented).toBe(true);
    expect(d.b.aufrufe).toEqual([["halten", {}]]);
    knopf.remove();
    d.stop();
});

test("Absage des Befehls zeigt den Hinweis", async () => {
    const d = dienst({ antwort: () => ({ ok: false, hinweis: "There is no active call." }) });
    BUCHSTABE("H")();
    await animationFrame();
    expect(d.meldungen).toEqual([["There is no active call.", "warning"]]);
    d.stop();
});

test("Erfolg und Absage ohne Hinweis zeigen keine Meldung", async () => {
    const d = dienst({ antwort: (name) => (name === "halten" ? { ok: false } : { ok: true }) });
    BUCHSTABE("H")();
    BUCHSTABE("E")();
    await animationFrame();
    expect(d.meldungen).toEqual([]);
    d.stop();
});

test("Ohne eingerichtetes Telefon hört der Dienst nicht zu", async () => {
    const d = dienst({ aktiv: false });
    const ev = BUCHSTABE("E")();
    await animationFrame();
    expect(ev.defaultPrevented).toBe(false);
    expect(d.b.aufrufe).toEqual([]);
});

test("Eigene Belegung ersetzt das Standardkürzel", async () => {
    const d = dienst({ belegung: { halten: "Alt+Shift+K" } });
    const alt = BUCHSTABE("H")();
    const neu = BUCHSTABE("K")();
    await animationFrame();
    expect(alt.defaultPrevented).toBe(false);
    expect(neu.defaultPrevented).toBe(true);
    expect(d.b.aufrufe).toEqual([["halten", {}]]);
    d.stop();
});

test("Fehler des Befehls zeigt eine Meldung statt zu verstummen", async () => {
    const d = dienst({
        antwort: () => {
            throw new Error("kaputt");
        },
    });
    // der Fehler wird im Dienst gemeldet (und protokolliert); Hoot erlaubt console.error mit Absicht
    const fehler = console.error;
    console.error = () => {};
    try {
        BUCHSTABE("H")();
        await animationFrame();
    } finally {
        console.error = fehler;
    }
    expect(d.meldungen).toEqual([["The action could not be executed.", "danger"]]);
    d.stop();
});

// --- Editor -----------------------------------------------------------------------------------

async function editorOeffnen(optionen = {}) {
    const d = dienst(optionen);
    mockService("wb_voip_tasten", () => d);
    await mountWithCleanup(TastenEditor, { noMainContainer: true });
    return d;
}

const zeile = (befehl) => queryOne(`tr[data-befehl="${befehl}"]`);
const kuerzelText = (befehl) => queryOne(".o_wb_voip_tasten_kuerzel", { root: zeile(befehl) }).textContent;
const status = () => queryOne(".o_wb_voip_tasten_status").textContent.trim();

test("Editor zeigt eine Zeile je Befehl mit dem Standardkürzel", async () => {
    const d = await editorOeffnen();
    expect(queryAll("tbody tr").length).toBe(15);
    expect(kuerzelText("auflegen")).toBe("Alt+Shift+E");
    expect(kuerzelText("favorit_5")).toBe("Ctrl+Shift+5");
    // ohne eigene Belegung gibt es nichts zurückzusetzen
    expect(queryAll(".o_wb_voip_tasten_zuruecksetzen").length).toBe(0);
    expect(queryAll(".o_wb_voip_tasten_alle_zuruecksetzen").length).toBe(0);
    d.stop();
});

test("Editor nimmt Alt+Shift+K auf und speichert; der Befehl läuft dabei nicht", async () => {
    const d = await editorOeffnen();
    await click(queryOne(".o_wb_voip_tasten_belegen", { root: zeile("halten") }));
    await animationFrame();
    expect(d.state.aufnahme).toBe("halten");
    expect(status()).toBe("Press the new shortcut for Hold, or Escape to cancel.");
    const knopf = queryOne(".o_wb_voip_tasten_belegen", { root: zeile("halten") });
    expect(knopf.getAttribute("aria-pressed")).toBe("true");
    const ev = taste(knopf, { key: "K", code: "KeyK", ...ALT_SHIFT });
    await animationFrame();
    expect(ev.defaultPrevented).toBe(true);
    expect(d.schreibt).toEqual([["res.users", [7], { wb_voip_tasten: { halten: "Alt+Shift+K" } }]]);
    expect(kuerzelText("halten")).toBe("Alt+Shift+K");
    expect(status()).toBe("Hold: Alt+Shift+K saved.");
    expect(d.state.aufnahme).toBe(null);
    expect(d.b.aufrufe).toEqual([]);
    // das neue Kürzel gilt sofort
    BUCHSTABE("K")();
    await animationFrame();
    expect(d.b.aufrufe).toEqual([["halten", {}]]);
    // eine eigene Belegung bietet „Zurücksetzen“
    expect(queryAll(".o_wb_voip_tasten_zuruecksetzen").length).toBe(1);
    d.stop();
});

test("Aufnahme löst das Kürzel eines bestehenden Befehls nicht aus", async () => {
    const d = await editorOeffnen();
    await click(queryOne(".o_wb_voip_tasten_belegen", { root: zeile("halten") }));
    await animationFrame();
    // Alt+Shift+E gehört „Auflegen“: Meldung mit Namen, kein Befehl, nichts gespeichert
    const ev = taste(document.body, { key: "E", code: "KeyE", ...ALT_SHIFT });
    await animationFrame();
    expect(ev.defaultPrevented).toBe(true);
    expect(d.b.aufrufe).toEqual([]);
    expect(d.schreibt).toEqual([]);
    expect(status()).toBe("Alt+Shift+E is already used for Hang up.");
    expect(queryOne(".o_wb_voip_tasten_status").classList.contains("text-danger")).toBe(true);
    // die Aufnahme läuft weiter: ein freies Kürzel wird angenommen
    taste(document.body, { key: "K", code: "KeyK", ...ALT_SHIFT });
    await animationFrame();
    expect(d.schreibt.length).toBe(1);
    d.stop();
});

test("Kollision mit einem reservierten Kürzel nennt den Grund", async () => {
    const d = await editorOeffnen();
    await click(queryOne(".o_wb_voip_tasten_belegen", { root: zeile("halten") }));
    taste(document.body, { key: "F5", code: "F5" });
    await animationFrame();
    expect(status()).toBe(
        "F5 is reserved by the browser or by Odoo and cannot be used for Hold."
    );
    taste(document.body, { key: "r", code: "KeyR", ctrl: true });
    await animationFrame();
    expect(status()).toBe(
        "Ctrl+R is reserved by the browser or by Odoo and cannot be used for Hold."
    );
    taste(document.body, { key: "k", code: "KeyK" });
    await animationFrame();
    expect(status()).toBe("K needs Ctrl, Alt or Meta together with a letter or digit.");
    expect(d.schreibt).toEqual([]);
    d.stop();
});

test("Escape bricht die Aufnahme ab", async () => {
    const d = await editorOeffnen();
    await click(queryOne(".o_wb_voip_tasten_belegen", { root: zeile("stumm") }));
    await animationFrame();
    const ev = taste(document.body, { key: "Escape", code: "Escape" });
    await animationFrame();
    expect(ev.defaultPrevented).toBe(true);
    expect(d.state.aufnahme).toBe(null);
    expect(status()).toBe("Recording cancelled.");
    expect(d.schreibt).toEqual([]);
    expect(d.b.aufrufe).toEqual([]);
    expect(kuerzelText("stumm")).toBe("Alt+Shift+S");
    d.stop();
});

test("Nur Modifikatoren, Wiederholungen und Tab beenden die Aufnahme nicht oder normal", async () => {
    const d = await editorOeffnen();
    await click(queryOne(".o_wb_voip_tasten_belegen", { root: zeile("stumm") }));
    taste(document.body, { key: "Alt", code: "AltLeft", alt: true });
    taste(document.body, { key: "Shift", code: "ShiftLeft", alt: true, shift: true });
    taste(document.body, { key: "K", code: "KeyK", ...ALT_SHIFT, repeat: true });
    await animationFrame();
    expect(d.state.aufnahme).toBe("stumm");
    // Tab führt den Fokus weiter (kein preventDefault) und beendet die Aufnahme
    const tab = taste(document.body, { key: "Tab", code: "Tab" });
    await animationFrame();
    expect(tab.defaultPrevented).toBe(false);
    expect(d.state.aufnahme).toBe(null);
    expect(d.schreibt).toEqual([]);
    d.stop();
});

test("Serverfehler beim Speichern wird gemeldet und die Belegung bleibt", async () => {
    const d = await editorOeffnen();
    d.fehlerBeimSchreiben = "Alt+Shift+K is reserved.";
    await click(queryOne(".o_wb_voip_tasten_belegen", { root: zeile("halten") }));
    taste(document.body, { key: "K", code: "KeyK", ...ALT_SHIFT });
    await animationFrame();
    expect(status()).toBe("Alt+Shift+K is reserved.");
    expect(kuerzelText("halten")).toBe("Alt+Shift+H");
    d.stop();
});

test("Zurücksetzen je Zeile und gesamt", async () => {
    const d = await editorOeffnen({ belegung: { halten: "Alt+Shift+K", stumm: "Alt+Shift+L" } });
    expect(kuerzelText("halten")).toBe("Alt+Shift+K");
    expect(queryAll(".o_wb_voip_tasten_zuruecksetzen").length).toBe(2);
    await click(queryOne(".o_wb_voip_tasten_zuruecksetzen", { root: zeile("halten") }));
    await animationFrame();
    expect(d.schreibt.at(-1)[2]).toEqual({ wb_voip_tasten: { stumm: "Alt+Shift+L" } });
    expect(kuerzelText("halten")).toBe("Alt+Shift+H");
    await click(".o_wb_voip_tasten_alle_zuruecksetzen");
    await animationFrame();
    // „leer = Standard“: ohne eigene Einträge wird das Feld geleert
    expect(d.schreibt.at(-1)[2]).toEqual({ wb_voip_tasten: false });
    expect(kuerzelText("stumm")).toBe("Alt+Shift+S");
    expect(queryAll(".o_wb_voip_tasten_zuruecksetzen").length).toBe(0);
    d.stop();
});

test("Das Standardkürzel eines Befehls wieder aufnehmen entfernt den Eintrag", async () => {
    const d = await editorOeffnen({ belegung: { halten: "Alt+Shift+K" } });
    await click(queryOne(".o_wb_voip_tasten_belegen", { root: zeile("halten") }));
    taste(document.body, { key: "H", code: "KeyH", ...ALT_SHIFT });
    await animationFrame();
    expect(d.schreibt.at(-1)[2]).toEqual({ wb_voip_tasten: false });
    d.stop();
});

test("Bedienung nur mit der Tastatur: Knöpfe sind erreichbar und der Status ist ein Live-Bereich", async () => {
    const d = await editorOeffnen();
    const live = queryOne(".o_wb_voip_tasten_status");
    expect(live.getAttribute("role")).toBe("status");
    expect(live.getAttribute("aria-live")).toBe("polite");
    for (const knopf of queryAll("button")) {
        expect(knopf.getAttribute("type")).toBe("button");
        expect(knopf.tabIndex).not.toBe(-1);
        expect(Boolean(knopf.getAttribute("aria-label") || knopf.textContent.trim())).toBe(true);
    }
    expect(queryOne(".o_wb_voip_tasten_belegen", { root: zeile("halten") }).getAttribute("aria-label")).toBe(
        "Assign shortcut for Hold"
    );
    d.stop();
});

test("Wird der Editor während der Aufnahme geschlossen, gelten die Kürzel wieder", async () => {
    const d = dienst();
    mockService("wb_voip_tasten", () => d);
    const editor = await mountWithCleanup(TastenEditor, { noMainContainer: true });
    await click(queryOne(".o_wb_voip_tasten_belegen", { root: zeile("halten") }));
    expect(d.state.aufnahme).toBe("halten");
    editor.__owl__.app.destroy();
    expect(d.state.aufnahme).toBe(null);
    const ev = BUCHSTABE("E")();
    await animationFrame();
    expect(ev.defaultPrevented).toBe(true);
    d.stop();
});

test("Ctrl+Alt (AltGr) und Bearbeiten-Tasten sind reserviert", () => {
    expect(kuerzelReserviert("Ctrl+Alt+F")).toBe("altgr");
    expect(kuerzelReserviert("Ctrl+Alt+Shift+K")).toBe("altgr");
    for (const k of ["Ctrl+C", "Ctrl+V", "Ctrl+0", "Ctrl+9", "Ctrl+Shift+I", "Ctrl+Shift+P", "Meta+Q"]) {
        expect(kuerzelReserviert(k)).toBe("browser");
    }
    expect(kuerzelReserviert("Ctrl+Shift+5")).toBe(null);
    expect(kuerzelGueltig("Ctrl+R\n")).toBe(false);
});

test("Im Textfeld des Telefon-Tabs bleiben Annehmen und Auflegen ohne Anruf beim Tippen erhalten", async () => {
    const d = dienst();
    const zustand = { annehmen: false, auflegen: false };
    d.b.wirksam = (befehl) => zustand[befehl];
    const huelle = document.createElement("div");
    huelle.innerHTML = '<input type="text"/>';
    document.body.appendChild(huelle);
    const feld = huelle.firstElementChild;
    const annehmen = () => taste(feld, { key: "Y", code: "KeyY", ...ALT_SHIFT });
    const auflegen = () => taste(feld, { key: "E", code: "KeyE", ...ALT_SHIFT });
    // kein Anruf: Taste geht an das Feld, kein Befehl
    expect([annehmen(), auflegen()].map((e) => e.defaultPrevented)).toEqual([false, false]);
    await animationFrame();
    expect(d.b.aufrufe).toEqual([]);
    // außerhalb von Textfeldern greift das Kürzel wie bisher (Hinweis „kein Anruf“)
    expect(BUCHSTABE("E")().defaultPrevented).toBe(true);
    // Anruf klingelt bzw. Leitung belegt: das Kürzel greift auch im Textfeld
    zustand.annehmen = true;
    zustand.auflegen = true;
    expect([annehmen(), auflegen()].map((e) => e.defaultPrevented)).toEqual([true, true]);
    // Neben-Tab (Zustand unbekannt): greift immer
    d.b.wirksam = () => null;
    expect(annehmen().defaultPrevented).toBe(true);
    await animationFrame();
    expect(d.b.aufrufe.map((a) => a[0])).toEqual(["auflegen", "annehmen", "auflegen", "annehmen"]);
    huelle.remove();
    d.stop();
});
