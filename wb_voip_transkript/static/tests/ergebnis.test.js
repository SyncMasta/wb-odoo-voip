import { describe, expect, test } from "@odoo/hoot";
import { click, queryAll } from "@odoo/hoot-dom";
import { animationFrame } from "@odoo/hoot-mock";
import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import { mountWithCleanup, onRpc } from "@web/../tests/web_test_helpers";
import { MainComponentsContainer } from "@web/core/main_components_container";

import { ErgebnisVorschlaege } from "@wb_voip_transkript/ergebnis/ergebnis";

describe.current.tags("desktop");

defineMailModels();

function auftrag(extra = {}) {
    return {
        id: 7,
        zustand: "angewendet",
        zustand_text: "Applied",
        darf_anlegen: true,
        aufgaben: [
            { index: 0, titel: "Angebot <b>senden</b>", notiz: "bis Freitag", faellig_in_tagen: 3, fuer: "ich", angelegt: true },
            { index: 1, titel: "Rückruf", notiz: "", faellig_in_tagen: 0, fuer: "kollege", angelegt: false },
            { index: 2, titel: "Unterlagen", notiz: "", faellig_in_tagen: 1, fuer: "ich", angelegt: false },
        ],
        ...extra,
    };
}

async function zeigen(ergebnisse) {
    const ladungen = [];
    onRpc("wb.voip.protokoll", "wb_voip_transkript_ergebnisse", ({ args }) => {
        ladungen.push(args);
        return typeof ergebnisse === "function" ? ergebnisse() : ergebnisse;
    });
    await mountWithCleanup(ErgebnisVorschlaege, { props: { protokollId: 5 } });
    await animationFrame();
    return ladungen;
}

test("ergebnis zeigt vorschläge mit häkchen", async () => {
    const ladungen = await zeigen([auftrag()]);
    expect(ladungen).toEqual([[[5]]]);
    expect(".o_wb_voip_transkript_vorschlag").toHaveCount(3);
    expect("input.o_wb_voip_transkript_vorschlag_haken").toHaveCount(3);
    // Titel nur als Text, nie als HTML
    expect(".o_wb_voip_transkript_vorschlag_titel:first").toHaveText("Angebot <b>senden</b>");
    expect(".o_wb_voip_transkript_vorschlag b").toHaveCount(0);
    // schon angelegt: abgehakt und gesperrt; die anderen nicht vorausgewählt
    const haken = queryAll("input.o_wb_voip_transkript_vorschlag_haken");
    expect(haken[0]).toBeChecked();
    expect(haken[0]).toHaveAttribute("disabled");
    expect(haken[1]).not.toBeChecked();
    expect(haken[2]).not.toBeChecked();
    expect(".o_wb_voip_transkript_vorschlag_angelegt").toHaveCount(1);
    // ohne Auswahl ist Übernehmen gesperrt
    expect(".o_wb_voip_transkript_uebernehmen").toHaveAttribute("disabled");
});

test("übernehmen ruft aufgaben_anlegen mit auswahl", async () => {
    const aufrufe = [];
    let angelegt = false;
    onRpc("wb.voip.transkript.auftrag", "wb_voip_transkript_aufgaben_anlegen", ({ args }) => {
        aufrufe.push(args);
        angelegt = true;
        return 1;
    });
    const ladungen = await zeigen(() => [
        auftrag(angelegt ? { aufgaben: auftrag().aufgaben.map((a) => ({ ...a, angelegt: a.index !== 1 })) } : {}),
    ]);
    await click(queryAll("input.o_wb_voip_transkript_vorschlag_haken")[2]);
    await animationFrame();
    expect(".o_wb_voip_transkript_uebernehmen").not.toHaveAttribute("disabled");
    await click(".o_wb_voip_transkript_uebernehmen");
    await animationFrame();
    expect(aufrufe).toEqual([[[7], [2]]]);
    // danach neu geladen: Aufgabe 2 angelegt, Auswahl leer
    expect(ladungen.length).toBe(2);
    expect(".o_wb_voip_transkript_vorschlag_angelegt").toHaveCount(2);
    expect(".o_wb_voip_transkript_uebernehmen").toHaveAttribute("disabled");
});

test("ohne recht oder vor dem anwenden kein übernehmen", async () => {
    await zeigen([
        auftrag({ darf_anlegen: false }),
        auftrag({ id: 8, zustand: "gesendet", zustand_text: "Sent", darf_anlegen: false, aufgaben: [] }),
    ]);
    expect(".o_wb_voip_transkript_ergebnis").toHaveCount(2);
    expect(".o_wb_voip_transkript_uebernehmen").toHaveCount(0);
    expect("input.o_wb_voip_transkript_vorschlag_haken:not([disabled])").toHaveCount(0);
    expect(".o_wb_voip_transkript_ergebnis_zustand:last").toHaveText("Sent");
});

test("leere liste zeigt nichts, fehler beim laden auch nicht", async () => {
    onRpc("wb.voip.protokoll", "wb_voip_transkript_ergebnisse", () => {
        throw new Error("kaputt");
    });
    await mountWithCleanup(ErgebnisVorschlaege, { props: { protokollId: 5 } });
    await animationFrame();
    expect(".o_wb_voip_transkript_ergebnisse").toHaveCount(0);
});

test("widerrufen nach dem stopp: nachfragen, dann widerruf am server", async () => {
    const aufrufe = [];
    let widerrufen = false;
    onRpc("wb.voip.anruf", "wb_voip_transkript_widerruf", ({ args }) => {
        aufrufe.push(args);
        widerrufen = true;
        return true;
    });
    await mountWithCleanup(MainComponentsContainer);
    await zeigen(() => [
        auftrag(
            widerrufen
                ? { zustand: "widerrufen", zustand_text: "Revoked", darf_widerrufen: false, aufgaben: [] }
                : { zustand: "gesendet", zustand_text: "Sent", darf_anlegen: false, darf_widerrufen: true, aufgaben: [] }
        ),
    ]);
    expect(".o_wb_voip_transkript_ergebnis_widerruf").toHaveCount(1);
    await click(".o_wb_voip_transkript_ergebnis_widerruf");
    await animationFrame();
    expect(".modal").toHaveCount(1);
    await click(".modal-footer .btn-primary");
    await animationFrame();
    expect(aufrufe).toEqual([[7]]);
    expect(".o_wb_voip_transkript_ergebnis_widerruf").toHaveCount(0);
    expect(".o_wb_voip_transkript_ergebnis_zustand").toHaveText("Revoked");
});

test("ohne darf_widerrufen kein widerruf-knopf", async () => {
    await zeigen([auftrag({ darf_widerrufen: false })]);
    expect(".o_wb_voip_transkript_ergebnis_widerruf").toHaveCount(0);
});
