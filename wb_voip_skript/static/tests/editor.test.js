import { describe, expect, test } from "@odoo/hoot";
import { click, edit, queryAllTexts, select, waitFor } from "@odoo/hoot-dom";
import { animationFrame } from "@odoo/hoot-mock";
import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import { getService, makeServerError, mountWithCleanup, onRpc, patchWithCleanup } from "@web/../tests/web_test_helpers";
import { browser } from "@web/core/browser/browser";
import { WebClient } from "@web/webclient/webclient";

import "@wb_voip_skript/editor/editor";

describe.current.tags("desktop");

// Mail-Dienste laufen im Backend mit und brauchen ihre Modelle
defineMailModels();

const FASSUNG = "wb.voip.skript.fassung";
const KASTEN = ".o_wb_voip_skript_editor_kasten";

function schritt(id, name, extra = {}) {
    return {
        id,
        name,
        text: "",
        ist_ende: false,
        abschluss_vorschlag: false,
        standard_nachfolger_id: false,
        sichtbar_wenn: null,
        pos_x: 40,
        pos_y: 40,
        fragen: [],
        uebergaenge: [],
        ...extra,
    };
}

/** Daten wie ``wb_voip_skript_editor_laden``: Start mit Frage, daneben B ohne Nachfolger. */
function daten(extra = {}) {
    return {
        fassung: { id: 3, name: "Testskript – version 1 (Draft)", zustand: "entwurf", bearbeitbar: true, start_schritt_id: 1, stand: "4" },
        schritte: [
            schritt(1, "Start", {
                fragen: [
                    {
                        id: 11, key: "raucher", text: "Raucher?", typ: "janein", optionen: null, pflicht: true,
                        sichtbar_wenn: null, besondere_kategorie: false, ziel_modell: false, ziel_feld: false,
                    },
                ],
            }),
            schritt(2, "B", { pos_x: 320 }),
        ],
        einwaende: [],
        befunde: [],
        felder: { "crm.lead": [], "res.partner": [] },
        hilfe_url: "https://docs.wissen-beratung.de/wb-voip/19/scripts/",
        ...extra,
    };
}

async function oeffnen(geladen = daten()) {
    onRpc(FASSUNG, "wb_voip_skript_editor_laden", ({ args }) => {
        expect.step(`laden ${JSON.stringify(args)}`);
        // Jedes Laden liefert frische Daten (der Editor ändert sein Objekt)
        return structuredClone(geladen);
    });
    await mountWithCleanup(WebClient);
    await getService("action").doAction({
        type: "ir.actions.client",
        tag: "wb_voip_skript.editor",
        params: { fassung_id: 3 },
    });
    await waitFor(".o_wb_voip_skript_editor");
    expect.verifySteps(["laden [[3]]"]);
}

test("schritt_anlegen_und_verbinden", async () => {
    let gesendet = null;
    onRpc(FASSUNG, "wb_voip_skript_editor_speichern", ({ args }) => {
        gesendet = args[1];
        return { ...daten(), ids: {} };
    });
    await oeffnen();
    expect(KASTEN).toHaveCount(2);
    await click(".o_wb_voip_skript_editor_neu");
    await animationFrame();
    expect(KASTEN).toHaveCount(3);
    // Der neue Schritt ist gewählt und bekommt einen Namen
    expect(`${KASTEN}.o_ausgewaehlt`).toHaveCount(1);
    await click(".o_wb_voip_skript_editor_name");
    await edit("Zwei");
    await animationFrame();
    expect(queryAllTexts(`${KASTEN} .o_wb_voip_skript_editor_kasten_name`)).toEqual(["Start", "B", "Zwei"]);
    // Start auswählen und mit dem neuen Schritt verbinden
    await click(`${KASTEN}[data-id='1']`);
    await animationFrame();
    expect(".o_wb_voip_skript_editor_pfeil").toHaveCount(0);
    await click(".o_wb_voip_skript_editor_uebergang_neu");
    await animationFrame();
    await select("neu_1", { target: ".o_wb_voip_skript_editor_uebergang .o_wb_voip_skript_editor_ziel" });
    await animationFrame();
    await click(".o_wb_voip_skript_editor_uebergang .o_wb_voip_skript_editor_knopf_text");
    await edit("Interesse");
    await animationFrame();
    expect(".o_wb_voip_skript_editor_pfeil").toHaveCount(1);
    expect(".o_wb_voip_skript_editor_pfeil").toHaveText(/Interesse/);
    await click(".o_wb_voip_skript_editor_speichern");
    await animationFrame();
    expect(gesendet.stand).toBe("4");
    expect(gesendet.start_schritt_id).toBe(1);
    expect(gesendet.schritte.map((s) => s.id)).toEqual([1, 2, "neu_1"]);
    expect(gesendet.schritte[2].name).toBe("Zwei");
    expect(gesendet.schritte[0].fragen.map((f) => f.id)).toEqual([11]);
    expect(gesendet.schritte[0].uebergaenge).toEqual([
        { id: "neu_2", ziel_id: "neu_1", bedingung: null, knopf_text: "Interesse", pflicht_ignorieren: false },
    ]);
});

test("hilfe_oeffnet_anleitung_in_neuem_tab", async () => {
    patchWithCleanup(browser, {
        open: (url, ziel, merkmale) => expect.step(`open ${url} ${ziel} ${merkmale}`),
    });
    await oeffnen();
    expect(".o_wb_voip_skript_editor_hilfe").toHaveAttribute("aria-label", "Help");
    expect(".o_wb_voip_skript_editor_hilfe").toHaveAttribute("title", "Help");
    await click(".o_wb_voip_skript_editor_hilfe");
    await animationFrame();
    expect.verifySteps([
        "open https://docs.wissen-beratung.de/wb-voip/19/scripts/ _blank noopener,noreferrer",
    ]);
});

test("befunde_springen_zum_schritt", async () => {
    await oeffnen(
        daten({
            befunde: [
                { schritt_id: 2, text: 'Step "B" has no successor and is not an end step.' },
                { schritt_id: false, text: "No start step is set." },
            ],
        })
    );
    expect(".o_wb_voip_skript_editor_befund").toHaveCount(2);
    expect(`${KASTEN}.o_ausgewaehlt`).toHaveCount(0);
    await click(".o_wb_voip_skript_editor_befund:eq(0)");
    await animationFrame();
    expect(`${KASTEN}[data-id='2']`).toHaveClass("o_ausgewaehlt");
    expect(".o_wb_voip_skript_editor_name").toHaveValue("B");
    // Befund am Schritt ist auch am Kasten markiert
    expect(`${KASTEN}[data-id='2']`).toHaveClass("o_befund");
});

test("testen_startet_vorschau", async () => {
    onRpc(FASSUNG, "wb_voip_skript_vorschau", ({ args }) => {
        expect.step(`vorschau ${JSON.stringify(args)}`);
        const ende = args[1] === 1;
        return {
            lauf_id: false,
            beendet: false,
            schritt: {
                id: ende ? 2 : 1,
                name: ende ? "B" : "Start",
                text: "",
                ist_ende: ende,
                abschluss_vorschlag: false,
                fragen: ende
                    ? []
                    : [{ key: "raucher", text: "Raucher?", typ: "janein", optionen: [], pflicht: true, sichtbar_wenn: null, wert: null }],
                knoepfe: [],
            },
            einwaende: [],
            antworten_frueher: {},
            antworten_unlesbar: [],
            pflicht_offen: [],
            kann_zurueck: false,
            vorschau: { antworten: ende ? { raucher: true } : {} },
        };
    });
    await oeffnen();
    await click(".o_wb_voip_skript_editor_testen");
    await waitFor(".o_wb_voip_skript_editor_test .o_wb_voip_skript_lauf");
    expect.verifySteps(["vorschau [[3],false,{},false,false]"]);
    expect(".o_wb_voip_skript_editor_test .o_wb_voip_skript_schritt_name").toHaveText("Start");
    await click(".o_wb_voip_skript_editor_test .o_wb_voip_skript_frage input[value=ja]");
    await animationFrame();
    await click(".o_wb_voip_skript_editor_test .o_wb_voip_skript_weiter");
    await animationFrame();
    expect.verifySteps(['vorschau [[3],1,{"raucher":true},false,true]']);
    expect(".o_wb_voip_skript_editor_test .o_wb_voip_skript_schritt_name").toHaveText("B");
    // Zurück geht in der Vorschau ohne Server-Lauf (Pfad im Browser)
    expect(".o_wb_voip_skript_editor_test .o_wb_voip_skript_zurueck").toHaveCount(1);
});

test("Fassung ohne Bearbeitung: nur ansehen", async () => {
    await oeffnen(daten({ fassung: { id: 3, name: "v1", zustand: "veroeffentlicht", bearbeitbar: false, start_schritt_id: 1 } }));
    expect(".o_wb_voip_skript_editor_neu").toHaveCount(0);
    expect(".o_wb_voip_skript_editor_speichern").toHaveCount(0);
    await click(`${KASTEN}[data-id='1']`);
    await animationFrame();
    expect(".o_wb_voip_skript_editor_name").toHaveAttribute("disabled");
});

function vorschauZustand() {
    return {
        lauf_id: false,
        beendet: false,
        schritt: { id: 1, name: "Start", text: "", ist_ende: false, abschluss_vorschlag: false, fragen: [], knoepfe: [] },
        einwaende: [],
        antworten_frueher: {},
        antworten_unlesbar: [],
        pflicht_offen: [],
        kann_zurueck: false,
        vorschau: { antworten: {} },
    };
}

test("Testen mit ungespeicherten Änderungen fragt und speichert vorher", async () => {
    onRpc(FASSUNG, "wb_voip_skript_editor_speichern", () => {
        expect.step("speichern");
        return { ...daten(), ids: {} };
    });
    onRpc(FASSUNG, "wb_voip_skript_vorschau", () => {
        expect.step("vorschau");
        return vorschauZustand();
    });
    await oeffnen();
    await click(".o_wb_voip_skript_editor_neu");
    await animationFrame();
    await click(".o_wb_voip_skript_editor_testen");
    await waitFor(".modal");
    expect.verifySteps([]);
    // Abbrechen: weder speichern noch testen
    await click(".modal .btn-secondary");
    await animationFrame();
    expect(".modal").toHaveCount(0);
    expect(".o_wb_voip_skript_editor_test").toHaveCount(0);
    expect.verifySteps([]);
    await click(".o_wb_voip_skript_editor_testen");
    await waitFor(".modal");
    await click(".modal .btn-primary");
    await waitFor(".o_wb_voip_skript_editor_test .o_wb_voip_skript_lauf");
    expect.verifySteps(["speichern", "vorschau"]);
});

test("anderer Fehler beim Speichern: Meldung ohne Neu laden", async () => {
    onRpc(FASSUNG, "wb_voip_skript_editor_speichern", () => {
        throw makeServerError({ message: "Please fill in all names and texts." });
    });
    await oeffnen();
    await click(".o_wb_voip_skript_editor_neu");
    await animationFrame();
    await click(".o_wb_voip_skript_editor_speichern");
    await animationFrame();
    expect(".o_wb_voip_skript_editor_fehler").toHaveText(/fill in all names/);
    expect(".o_wb_voip_skript_editor_neu_laden").toHaveCount(0);
    // Ungespeicherte Änderungen bleiben erhalten
    expect(KASTEN).toHaveCount(3);
});

test("Konflikt beim Speichern: Meldung mit Neu laden", async () => {
    onRpc(FASSUNG, "wb_voip_skript_editor_speichern", () => {
        throw makeServerError({
            message: "The draft has been changed in the meantime. Please reload it.",
            errorName: "odoo.addons.wb_voip_skript.models.editor.EditorKonflikt",
        });
    });
    await oeffnen();
    await click(".o_wb_voip_skript_editor_neu");
    await animationFrame();
    expect(KASTEN).toHaveCount(3);
    await click(".o_wb_voip_skript_editor_speichern");
    await animationFrame();
    expect(".o_wb_voip_skript_editor_fehler").toHaveText(/changed in the meantime/);
    await click(".o_wb_voip_skript_editor_neu_laden");
    await animationFrame();
    expect.verifySteps(["laden [[3]]"]);
    expect(".o_wb_voip_skript_editor_fehler").toHaveCount(0);
    expect(KASTEN).toHaveCount(2);
});

/** Daten mit zwei Fragen und Bedingungen auf „raucher“ an Schritt, Frage und Übergang. */
function datenMitBedingungen() {
    const geladen = daten();
    const start = geladen.schritte[0];
    start.fragen.push({
        id: 12, key: "alter", text: "Alter?", typ: "zahl", optionen: null, pflicht: false,
        sichtbar_wenn: { frage: "raucher", op: "gleich", wert: true }, besondere_kategorie: false,
        ziel_modell: false, ziel_feld: false,
    });
    start.uebergaenge.push({
        id: 21, ziel_id: 2, knopf_text: false, pflicht_ignorieren: false,
        bedingung: { und: [{ frage: "raucher", op: "gleich", wert: true }, { frage: "alter", op: "groesser", wert: 30 }] },
    });
    geladen.schritte[1].sichtbar_wenn = { oder: [{ frage: "raucher", op: "nicht_leer" }] };
    return geladen;
}

async function keyEingeben(nr, text) {
    await click(`.o_wb_voip_skript_editor_frage_key:eq(${nr})`);
    await edit(text);
    await animationFrame();
}

test("Key umbenennen zieht die Bedingungen mit", async () => {
    let gesendet = null;
    onRpc(FASSUNG, "wb_voip_skript_editor_speichern", ({ args }) => {
        gesendet = args[1];
        return { ...datenMitBedingungen(), ids: {} };
    });
    await oeffnen(datenMitBedingungen());
    await click(`${KASTEN}[data-id='1']`);
    await animationFrame();
    await keyEingeben(0, "raucht");
    await click(".o_wb_voip_skript_editor_speichern");
    await animationFrame();
    const [start, b] = gesendet.schritte;
    expect(start.fragen.map((f) => f.key)).toEqual(["raucht", "alter"]);
    expect(start.fragen[1].sichtbar_wenn).toEqual({ frage: "raucht", op: "gleich", wert: true });
    expect(start.uebergaenge[0].bedingung).toEqual({
        und: [{ frage: "raucht", op: "gleich", wert: true }, { frage: "alter", op: "groesser", wert: 30 }],
    });
    expect(b.sichtbar_wenn).toEqual({ oder: [{ frage: "raucht", op: "nicht_leer" }] });
    // Hilfsfeld des Editors geht nicht an den Server
    expect("bedingungKey" in start.fragen[0]).toBe(false);
});

test("Key einer anderen Frage: Bedingungen verschmelzen nicht", async () => {
    let gesendet = null;
    onRpc(FASSUNG, "wb_voip_skript_editor_speichern", ({ args }) => {
        gesendet = args[1];
        return { ...datenMitBedingungen(), ids: {} };
    });
    await oeffnen(datenMitBedingungen());
    await click(`${KASTEN}[data-id='1']`);
    await animationFrame();
    // Zwischenstand gleich dem Key von „alter“: Bedingungen bleiben getrennt
    await keyEingeben(0, "alter");
    await keyEingeben(0, "alter_raucher");
    await click(".o_wb_voip_skript_editor_speichern");
    await animationFrame();
    const [start, b] = gesendet.schritte;
    expect(start.fragen[1].sichtbar_wenn).toEqual({ frage: "alter_raucher", op: "gleich", wert: true });
    expect(start.uebergaenge[0].bedingung).toEqual({
        und: [{ frage: "alter_raucher", op: "gleich", wert: true }, { frage: "alter", op: "groesser", wert: 30 }],
    });
    expect(b.sichtbar_wenn).toEqual({ oder: [{ frage: "alter_raucher", op: "nicht_leer" }] });
});

test("Verlassen mit ungespeicherten Änderungen fragt nach", async () => {
    await oeffnen();
    // Ohne Änderung kein Dialog
    await getService("action").doAction({ type: "ir.actions.client", tag: "wb_voip_skript.editor", params: { fassung_id: 3 } });
    await waitFor(".o_wb_voip_skript_editor");
    expect(".modal").toHaveCount(0);
    expect.verifySteps(["laden [[3]]"]);
    await click(".o_wb_voip_skript_editor_neu");
    await animationFrame();
    getService("action").doAction({ type: "ir.actions.client", tag: "wb_voip_skript.editor", params: { fassung_id: 3 } });
    await waitFor(".modal");
    expect(".modal-body").toHaveText(/not saved/);
    // Abbrechen: Editor bleibt mit der Änderung
    await click(".modal .btn-secondary");
    await animationFrame();
    expect(".modal").toHaveCount(0);
    expect(KASTEN).toHaveCount(3);
    expect.verifySteps([]);
    // Verwerfen: neue Aktion lädt
    getService("action").doAction({ type: "ir.actions.client", tag: "wb_voip_skript.editor", params: { fassung_id: 3 } });
    await waitFor(".modal");
    await click(".modal .btn-primary");
    await animationFrame();
    await waitFor(".o_wb_voip_skript_editor");
    expect.verifySteps(["laden [[3]]"]);
    expect(KASTEN).toHaveCount(2);
});

test("Schließen des Tabs mit ungespeicherten Änderungen warnt", async () => {
    await oeffnen();
    const sauber = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(sauber);
    expect(sauber.defaultPrevented).toBe(false);
    await click(".o_wb_voip_skript_editor_neu");
    await animationFrame();
    const geaendert = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(geaendert);
    expect(geaendert.defaultPrevented).toBe(true);
});
