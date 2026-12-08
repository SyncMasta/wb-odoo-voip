import { describe, expect, test } from "@odoo/hoot";
import { click, edit, queryAllTexts, waitFor } from "@odoo/hoot-dom";
import { animationFrame } from "@odoo/hoot-mock";
import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import {
    getService,
    makeServerError,
    mountWithCleanup,
    onRpc,
} from "@web/../tests/web_test_helpers";
import { WebClient } from "@web/webclient/webclient";

import { SkriptLauf } from "@wb_voip_skript/skript_lauf/skript_lauf";
import "@wb_voip_skript/skript_lauf/skript_lauf_fenster";

describe.current.tags("desktop");

// Mail-Dienste laufen im Backend mit und brauchen ihre Modelle
defineMailModels();

const MODELL = "wb.voip.skript.lauf";

function frage(key, typ, extra = {}) {
    return { key, text: `${key}?`, typ, optionen: [], pflicht: false, sichtbar_wenn: null, wert: null, ...extra };
}

/** Zustand wie ``wb.voip.skript.lauf._zustand``: Start mit Raucherfrage und Folgefrage. */
function zustand(extra = {}, schritt = {}) {
    return {
        lauf_id: 7,
        beendet: false,
        schritt: {
            id: 1,
            name: "Start",
            text: "<p>Hallo Erika</p>",
            ist_ende: false,
            abschluss_vorschlag: false,
            fragen: [
                frage("raucher", "janein", { pflicht: true }),
                frage("seit", "text", { sichtbar_wenn: { frage: "raucher", op: "gleich", wert: true } }),
            ],
            knoepfe: [{ id: 30, text: "Kein Interesse", bedingung: null, pflicht_ignorieren: true }],
            ...schritt,
        },
        einwaende: [
            { id: 50, name: "Keine Zeit", antwort: "<p>Nur zwei Minuten.</p>" },
            { id: 51, name: "Zu teuer", antwort: "<p>Lohnt sich.</p>" },
        ],
        antworten_frueher: {},
        pflicht_offen: [],
        kann_zurueck: true,
        ...extra,
    };
}

async function starten(props = {}, start = zustand()) {
    onRpc(MODELL, "wb_voip_skript_starten", ({ args }) => {
        expect.step(`starten ${JSON.stringify(args)}`);
        return start;
    });
    await mountWithCleanup(SkriptLauf, {
        props: { fassungId: 3, anrufId: 4, leadId: 5, partnerId: false, ...props },
    });
    await animationFrame();
    expect.verifySteps(["starten [3,4,5,false]"]);
}

const FRAGE = ".o_wb_voip_skript_frage";

test("blendet_frage_bei_bedingung_ein", async () => {
    await starten();
    expect(FRAGE).toHaveCount(1);
    expect(`${FRAGE}[data-key=raucher]`).toHaveCount(1);
    await click(`${FRAGE}[data-key=raucher] input[value=ja]`);
    await animationFrame();
    expect(FRAGE).toHaveCount(2);
    expect(`${FRAGE}[data-key=seit]`).toHaveCount(1);
    await click(`${FRAGE}[data-key=raucher] input[value=nein]`);
    await animationFrame();
    expect(FRAGE).toHaveCount(1);
});

test("weiter_sendet_nur_sichtbare_antworten", async () => {
    onRpc(MODELL, "wb_voip_skript_weiter", ({ args }) => {
        expect.step(`weiter ${JSON.stringify(args)}`);
        return zustand({}, { id: 2, name: "Zwei", fragen: [], knoepfe: [] });
    });
    const zustaende = [];
    await starten({ onZustand: (z) => zustaende.push(z.schritt.id) });
    await click(`${FRAGE}[data-key=raucher] input[value=ja]`);
    await animationFrame();
    await click(`${FRAGE}[data-key=seit] textarea`);
    await edit("seit 2010");
    await animationFrame();
    // Folgefrage wieder ausblenden: ihre Antwort geht nicht mit
    await click(`${FRAGE}[data-key=raucher] input[value=nein]`);
    await animationFrame();
    await click(".o_wb_voip_skript_weiter");
    await animationFrame();
    expect.verifySteps(['weiter [[7],{"raucher":false},false,1]']);
    expect(".o_wb_voip_skript_schritt_name").toHaveText("Zwei");
    expect(zustaende).toEqual([1, 2]);
});

test("knopf sendet seine Übergangs-ID, gesperrt bei falscher Bedingung", async () => {
    onRpc(MODELL, "wb_voip_skript_weiter", ({ args }) => {
        expect.step(`weiter ${JSON.stringify(args)}`);
        return zustand({ beendet: true });
    });
    await starten(
        {},
        zustand(
            { antworten_frueher: { vorher: "b" } },
            {
                fragen: [frage("menge", "zahl", { sichtbar_wenn: { frage: "vorher", op: "gleich", wert: "b" } })],
                knoepfe: [
                    { id: 30, text: "Termin", bedingung: { frage: "vorher", op: "gleich", wert: "a" }, pflicht_ignorieren: false },
                    { id: 31, text: "Kein Interesse", bedingung: null, pflicht_ignorieren: true },
                ],
            }
        )
    );
    // frühere Antwort aus dem Server-Zustand gilt für Fragen und Knöpfe
    expect(`${FRAGE}[data-key=menge]`).toHaveCount(1);
    expect(".o_wb_voip_skript_knopf:eq(0)").toHaveAttribute("disabled");
    expect(".o_wb_voip_skript_knopf:eq(1)").not.toHaveAttribute("disabled");
    await click(`${FRAGE}[data-key=menge] input`);
    await edit("12");
    await animationFrame();
    await click(".o_wb_voip_skript_knopf:eq(1)");
    await animationFrame();
    expect.verifySteps(['weiter [[7],{"menge":12},31,1]']);
    expect(".o_wb_voip_skript_beendet").toHaveCount(1);
    expect(".o_wb_voip_skript_weiter").toHaveCount(0);
});

test("zurueck_mit_rueckfrage_zeigt_dialog", async () => {
    onRpc(MODELL, "wb_voip_skript_zurueck", ({ args }) => {
        expect.step(`zurueck ${JSON.stringify(args)}`);
        return args[1] ? zustand({ kann_zurueck: false }, { id: 0, name: "Davor" }) : { rueckfrage: ["raucher"] };
    });
    await starten();
    await click(".o_wb_voip_skript_zurueck");
    await waitFor(".modal");
    expect(".modal .modal-body").toHaveText(/raucher\?/);
    expect.verifySteps(["zurueck [[7],false]"]);
    await click(".modal .btn-primary");
    await animationFrame();
    expect.verifySteps(["zurueck [[7],true]"]);
    expect(".o_wb_voip_skript_schritt_name").toHaveText("Davor");
    expect(".o_wb_voip_skript_zurueck").toHaveCount(0);
});

test("einwand_knopf_zeigt_antwort", async () => {
    onRpc(MODELL, "wb_voip_skript_einwand", ({ args }) => {
        expect.step(`einwand ${JSON.stringify(args)}`);
        return zustand();
    });
    await starten();
    expect(queryAllTexts(".o_wb_voip_skript_einwand")).toEqual(["Keine Zeit", "Zu teuer"]);
    expect(".o_wb_voip_skript_einwand_antwort").toHaveCount(0);
    await click(".o_wb_voip_skript_einwand:eq(0)");
    await animationFrame();
    expect.verifySteps(["einwand [[7],50]"]);
    expect(".o_wb_voip_skript_einwand_antwort").toHaveText("Nur zwei Minuten.");
});

test("kompakt_klappt_ein", async () => {
    await starten({ kompakt: true });
    expect(".o_wb_voip_skript_text").toHaveCount(0);
    expect(".o_wb_voip_skript_einwaende").toHaveCount(0);
    expect(FRAGE).toHaveCount(1);
    await click(".o_wb_voip_skript_aufklappen");
    await animationFrame();
    expect(".o_wb_voip_skript_text").toHaveText("Hallo Erika");
    expect(".o_wb_voip_skript_einwaende").toHaveCount(1);
});

test("Fehler des Servers wird angezeigt, Eingaben bleiben", async () => {
    onRpc(MODELL, "wb_voip_skript_weiter", () => {
        throw makeServerError({ message: "Please answer the required questions: raucher?" });
    });
    await starten();
    await click(`${FRAGE}[data-key=raucher] input[value=ja]`);
    await animationFrame();
    await click(".o_wb_voip_skript_weiter");
    await animationFrame();
    expect(".o_wb_voip_skript_fehler").toHaveText(/required questions/);
    expect(`${FRAGE}[data-key=seit]`).toHaveCount(1);
});

test("Client-Aktion startet den Lauf aus den Parametern", async () => {
    onRpc(MODELL, "wb_voip_skript_starten", ({ args }) => {
        expect.step(`starten ${JSON.stringify(args)}`);
        return zustand();
    });
    await mountWithCleanup(WebClient);
    await getService("action").doAction({
        type: "ir.actions.client",
        tag: "wb_voip_skript.lauf_fenster",
        target: "new",
        params: { fassung_id: 3, anruf_id: 4, lead_id: false, partner_id: 9 },
    });
    await waitFor(".modal .o_wb_voip_skript_lauf");
    expect.verifySteps(["starten [3,4,false,9]"]);
});

test("Client-Aktion ohne gültige Fassung startet nichts", async () => {
    onRpc(MODELL, "wb_voip_skript_starten", () => {
        expect.step("starten");
        return zustand();
    });
    await mountWithCleanup(WebClient);
    await getService("action").doAction({
        type: "ir.actions.client",
        tag: "wb_voip_skript.lauf_fenster",
        target: "new",
        params: { fassung_id: "3", anruf_id: 4 },
    });
    await waitFor(".modal .o_wb_voip_skript_ungueltig");
    expect.verifySteps([]);
});

test("Einwand behält Eingaben", async () => {
    onRpc(MODELL, "wb_voip_skript_einwand", ({ args }) => {
        expect.step(`einwand ${JSON.stringify(args)}`);
        // Einwand ohne Sprung: derselbe Schritt, Server kennt die ungesendeten Eingaben nicht
        return zustand();
    });
    await starten();
    await click(`${FRAGE}[data-key=raucher] input[value=ja]`);
    await animationFrame();
    await click(`${FRAGE}[data-key=seit] textarea`);
    await edit("seit 2010");
    await animationFrame();
    await click(".o_wb_voip_skript_einwand:eq(1)");
    await animationFrame();
    expect.verifySteps(["einwand [[7],51]"]);
    expect(".o_wb_voip_skript_einwand_antwort").toHaveText("Lohnt sich.");
    expect(`${FRAGE}[data-key=raucher] input[value=ja]`).toBeChecked();
    expect(`${FRAGE}[data-key=seit] textarea`).toHaveValue("seit 2010");
});

test("unlesbare frühere Antwort: abhängige Frage und Knopf bleiben sichtbar", async () => {
    await starten(
        {},
        zustand(
            { antworten_frueher: {}, antworten_unlesbar: ["vorher"] },
            {
                fragen: [
                    frage("menge", "zahl", { sichtbar_wenn: { frage: "vorher", op: "gleich", wert: "b" } }),
                    frage("sonst", "text", { sichtbar_wenn: { frage: "anders", op: "gleich", wert: "b" } }),
                ],
                knoepfe: [
                    { id: 30, text: "Termin", bedingung: { frage: "vorher", op: "gleich", wert: "a" }, pflicht_ignorieren: false },
                ],
            }
        )
    );
    // Rückfall nur für unlesbare Keys; unbeantwortete frühere Fragen blenden weiter aus
    expect(`${FRAGE}[data-key=menge]`).toHaveCount(1);
    expect(`${FRAGE}[data-key=sonst]`).toHaveCount(0);
    expect(".o_wb_voip_skript_knopf").not.toHaveAttribute("disabled");
});

test("veraltetes Fenster: Neu laden holt den bestehenden Lauf", async () => {
    let zweiterStart = false;
    onRpc(MODELL, "wb_voip_skript_weiter", () => {
        throw makeServerError({ message: "The script has moved on in another window. Please reload it." });
    });
    onRpc(MODELL, "wb_voip_skript_starten", ({ args }) => {
        expect.step(`starten ${JSON.stringify(args)}`);
        const ergebnis = zweiterStart ? zustand({}, { id: 2, name: "Zwei", fragen: [], knoepfe: [] }) : zustand();
        zweiterStart = true;
        return ergebnis;
    });
    await mountWithCleanup(SkriptLauf, { props: { fassungId: 3, anrufId: 4, leadId: 5, partnerId: false } });
    await animationFrame();
    expect.verifySteps(["starten [3,4,5,false]"]);
    await click(`${FRAGE}[data-key=raucher] input[value=nein]`);
    await animationFrame();
    await click(".o_wb_voip_skript_weiter");
    await animationFrame();
    expect(".o_wb_voip_skript_fehler").toHaveText(/another window/);
    await click(".o_wb_voip_skript_neu_laden");
    await animationFrame();
    expect.verifySteps(["starten [3,4,5,false]"]);
    expect(".o_wb_voip_skript_fehler").toHaveCount(0);
    expect(".o_wb_voip_skript_schritt_name").toHaveText("Zwei");
});

test("ohne Anruf kein Neu laden", async () => {
    onRpc(MODELL, "wb_voip_skript_weiter", () => {
        throw makeServerError({ message: "The script has moved on in another window. Please reload it." });
    });
    onRpc(MODELL, "wb_voip_skript_starten", () => zustand());
    await mountWithCleanup(SkriptLauf, { props: { fassungId: 3, anrufId: false } });
    await animationFrame();
    await click(".o_wb_voip_skript_weiter");
    await animationFrame();
    expect(".o_wb_voip_skript_fehler").toHaveCount(1);
    expect(".o_wb_voip_skript_neu_laden").toHaveCount(0);
});

test("Einwand-Antwort bleibt, bis Weiter erfolgreich war", async () => {
    let fehlschlag = true;
    onRpc(MODELL, "wb_voip_skript_einwand", () => zustand());
    onRpc(MODELL, "wb_voip_skript_weiter", () => {
        if (fehlschlag) {
            throw makeServerError({ message: "Please answer the required questions: raucher?" });
        }
        return zustand({}, { id: 2, name: "Zwei", fragen: [], knoepfe: [] });
    });
    await starten();
    await click(".o_wb_voip_skript_einwand:eq(0)");
    await animationFrame();
    expect(".o_wb_voip_skript_einwand_antwort").toHaveCount(1);
    await click(".o_wb_voip_skript_weiter");
    await animationFrame();
    expect(".o_wb_voip_skript_fehler").toHaveCount(1);
    expect(".o_wb_voip_skript_einwand_antwort").toHaveCount(1);
    fehlschlag = false;
    await click(".o_wb_voip_skript_weiter");
    await animationFrame();
    expect(".o_wb_voip_skript_schritt_name").toHaveText("Zwei");
    expect(".o_wb_voip_skript_einwand_antwort").toHaveCount(0);
});

test("Neu laden auf anderen Schritt schließt die Einwand-Antwort", async () => {
    let zweiterStart = false;
    onRpc(MODELL, "wb_voip_skript_einwand", () => zustand());
    onRpc(MODELL, "wb_voip_skript_weiter", () => {
        throw makeServerError({ message: "The script has moved on in another window. Please reload it." });
    });
    onRpc(MODELL, "wb_voip_skript_starten", () => {
        const ergebnis = zweiterStart ? zustand({}, { id: 2, name: "Zwei", fragen: [], knoepfe: [] }) : zustand();
        zweiterStart = true;
        return ergebnis;
    });
    await mountWithCleanup(SkriptLauf, { props: { fassungId: 3, anrufId: 4 } });
    await animationFrame();
    await click(".o_wb_voip_skript_einwand:eq(0)");
    await animationFrame();
    expect(".o_wb_voip_skript_einwand_antwort").toHaveCount(1);
    await click(".o_wb_voip_skript_weiter");
    await animationFrame();
    await click(".o_wb_voip_skript_neu_laden");
    await animationFrame();
    expect(".o_wb_voip_skript_schritt_name").toHaveText("Zwei");
    expect(".o_wb_voip_skript_einwand_antwort").toHaveCount(0);
});

test("Einwand mit Sprung zeigt die Antwort im neuen Schritt", async () => {
    onRpc(MODELL, "wb_voip_skript_einwand", () => zustand({}, { id: 2, name: "Zwei", fragen: [], knoepfe: [] }));
    await starten();
    await click(".o_wb_voip_skript_einwand:eq(1)");
    await animationFrame();
    expect(".o_wb_voip_skript_schritt_name").toHaveText("Zwei");
    expect(".o_wb_voip_skript_einwand_antwort").toHaveText("Lohnt sich.");
});

test("Weiter auf denselben Schritt (Schleife) übernimmt die Werte des Servers", async () => {
    onRpc(MODELL, "wb_voip_skript_weiter", () =>
        // Schleife: derselbe Schritt, der Server liefert die gespeicherten Werte (hier: leer)
        zustand({}, { fragen: [frage("raucher", "janein", { pflicht: true, wert: null })] })
    );
    await starten();
    await click(`${FRAGE}[data-key=raucher] input[value=ja]`);
    await animationFrame();
    expect(`${FRAGE}[data-key=raucher] input[value=ja]`).toBeChecked();
    await click(".o_wb_voip_skript_weiter");
    await animationFrame();
    expect(`${FRAGE}[data-key=raucher] input[value=ja]`).not.toBeChecked();
    expect(`${FRAGE}[data-key=raucher] input[value=nein]`).not.toBeChecked();
});

test("Vorschlag aus der Anfrage ist vorbelegt und gekennzeichnet", async () => {
    onRpc(MODELL, "wb_voip_skript_weiter", ({ args }) => {
        expect.step(`weiter ${JSON.stringify(args)}`);
        return zustand({}, { id: 2, name: "Zwei", fragen: [], knoepfe: [] });
    });
    await starten(
        {},
        zustand({}, {
            fragen: [
                frage("raucher", "janein", { pflicht: true, vorschlag: true }),
                frage("seit", "text", { sichtbar_wenn: { frage: "raucher", op: "gleich", wert: true }, vorschlag: "2010" }),
            ],
        })
    );
    // Vorschlag gilt als Eingabe: Folgefrage ist sichtbar, beide tragen den Hinweis
    expect(`${FRAGE}[data-key=raucher] input[value=ja]`).toBeChecked();
    expect(`${FRAGE}[data-key=seit] textarea`).toHaveValue("2010");
    expect(".o_wb_voip_skript_vorschlag").toHaveCount(2);
    // Geändert: Hinweis weg, gesendet wird die Eingabe des Agenten
    await click(`${FRAGE}[data-key=seit] textarea`);
    await edit("seit 2012");
    await animationFrame();
    expect(`${FRAGE}[data-key=seit] .o_wb_voip_skript_vorschlag`).toHaveCount(0);
    expect(`${FRAGE}[data-key=raucher] .o_wb_voip_skript_vorschlag`).toHaveCount(1);
    await click(".o_wb_voip_skript_weiter");
    await animationFrame();
    expect.verifySteps(['weiter [[7],{"raucher":true,"seit":"seit 2012"},false,1]']);
});

test("gespeicherte Antwort hat Vorrang vor dem Vorschlag", async () => {
    await starten({}, zustand({}, { fragen: [frage("raucher", "janein", { wert: false })] }));
    expect(`${FRAGE}[data-key=raucher] input[value=nein]`).toBeChecked();
    expect(".o_wb_voip_skript_vorschlag").toHaveCount(0);
});
