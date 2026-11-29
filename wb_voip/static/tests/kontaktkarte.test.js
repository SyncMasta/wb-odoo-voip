import { describe, expect, test } from "@odoo/hoot";
import { click, queryAll, waitFor } from "@odoo/hoot-dom";
import { animationFrame } from "@odoo/hoot-mock";
import { Component, EventBus, reactive, xml } from "@odoo/owl";
import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import {
    getService,
    makeServerError,
    mockService,
    mountWithCleanup,
    onRpc,
    patchWithCleanup,
} from "@web/../tests/web_test_helpers";
import { MainComponentsContainer } from "@web/core/main_components_container";
import { session } from "@web/session";

import { FavoritenInhalt } from "@wb_voip/favoriten/favoriten_fenster";
import { Anrufliste } from "@wb_voip/softphone/anrufliste";
import { Kontaktliste } from "@wb_voip/softphone/kontaktliste";
import { Verpasstliste } from "@wb_voip/verpasst/verpasst_liste";

describe.current.tags("desktop");

defineMailModels();

const ERIKA = { id: 11, name: "Erika Muster", firma: "Muster GmbH", telefon: "+49 30 23125 101", email: "erika@example.com" };

function block(art, extra = {}) {
    return { art, titel: false, spalte: "1", anzahl: false, text: false, felder: [], ...extra };
}

/** Antwort von ``wb_voip_kontaktkarte`` mit dem ausgelieferten Standard-Layout. */
function karte(extra = {}) {
    return {
        layout: {
            id: 4,
            breite: "normal",
            bloecke: [
                block("kontaktkopf"),
                block("felder", {
                    felder: [
                        { name: "phone", label: "Phone", wert: "+49 30 23125 101" },
                        { name: "email", label: "Email", wert: "erika@example.com" },
                    ],
                }),
                block("protokolle", { anzahl: 5 }),
                block("aufgaben", { anzahl: 10 }),
                block("buttons"),
            ],
        },
        kontakt: ERIKA,
        protokolle: [
            { id: 1, datum: "2026-11-20 09:30:00", ergebnis_label: "Reached", dauer_sek: 65, beschreibung_text: "Angebot besprochen" },
        ],
        aufgaben: [{ id: 2, titel: "Rückruf", faellig: "2026-11-30", res_model: "res.partner", res_id: 11 }],
        nummern: [{ name: "phone", label: "Phone", nummer: "+49 30 23125 101" }],
        ...extra,
    };
}

/** Telefon-Attrappe mit protokollierten Wählaufträgen. */
function telefon() {
    const aufrufe = [];
    return {
        state: reactive({ status: "verbunden", anruf: null, fehler: null }),
        bus: new EventBus(),
        aufrufe,
        waehlen: async (nummer, optionen) => {
            aufrufe.push(["waehlen", nummer, optionen]);
            return true;
        },
    };
}

class Host extends Component {
    static components = { MainComponentsContainer, Kontaktliste, Anrufliste, Verpasstliste, FavoritenInhalt };
    static props = ["*"];
    static template = xml`<MainComponentsContainer/><t t-component="props.Liste"/>`;
}

/** Bereitet Dienste vor und hängt eine Liste samt Dialog-Container ein. */
async function vorbereiten(Liste, { antwort = karte(), fehler = null } = {}) {
    patchWithCleanup(session, { wb_voip_aktiv: true });
    const tel = telefon();
    mockService("wb_voip_telefon", () => tel);
    mockService("bus_service", { subscribe() {} });
    const angelegt = [];
    const aktionen = [];
    const aufrufe = [];
    mockService("action", {
        doAction(aktion) {
            aktionen.push(aktion);
            return Promise.resolve(true);
        },
    });
    onRpc("res.partner", "wb_voip_kontaktkarte", ({ args }) => {
        aufrufe.push(args[0]);
        if (fehler) {
            throw fehler;
        }
        return antwort;
    });
    onRpc("res.partner", "wb_voip_kontakte_suchen", () => [
        { id: 11, name: "Erika Muster", firma: "", nummer: "+49 30 23125 101" },
    ]);
    onRpc("wb.voip.anruf", "wb_voip_liste", () => [
        { id: 1, richtung: "eingehend", nummer: "+49 30 23125 101", zustand: "beendet", beginn: "2026-11-25 09:30:00", dauer_sek: 5, partner: [11, "Erika Muster"], res_model: false, res_id: false },
        { id: 2, richtung: "eingehend", nummer: "+49 30 23125 102", zustand: "verpasst", beginn: "2026-11-25 08:00:00", dauer_sek: 0, partner: false, res_model: false, res_id: false },
    ]);
    onRpc("wb.voip.anruf", "wb_voip_verpasst_liste", () => [
        { schluessel: "+493023125105", anruf_id: 7, anzahl: 1, art: "verpasst", nummer: "+49 30 23125 105", partner: [11, "Erika Muster"], letzter_beginn: "2026-11-25 09:30:00", kollege: false },
        { schluessel: "+493023125102", anruf_id: 9, anzahl: 1, art: "verpasst", nummer: "+49 30 23125 102", partner: false, letzter_beginn: "2026-11-25 08:00:00", kollege: false },
    ]);
    onRpc("wb.voip.anruf", "wb_voip_verpasst_gesehen", () => 0);
    onRpc("wb.voip.anruf", "wb_voip_verpasst_zaehler", () => 0);
    onRpc("res.users", "wb_voip_favoriten", () => ({
        gruppen: [
            {
                id: 5, name: "Kunden", farbe: 0, global_: false, dynamisch: false,
                eintraege: [
                    { id: 1, name: "Erika Muster", art: "kontakt", farbe: 0, ziel: "+49 30 23125 101", partner_id: 11, kollege_user_id: false, nebenstelle: false, gueltig: true, hinweis: false },
                    { id: 2, name: "Anna Kollegin", art: "kollege", farbe: 0, ziel: "102", partner_id: false, kollege_user_id: 2, nebenstelle: "102", gueltig: true, hinweis: false },
                    { id: 3, name: "Nur Nummer", art: "nummer", farbe: 0, ziel: "+49 30 23125 104", partner_id: false, kollege_user_id: false, nebenstelle: false, gueltig: true, hinweis: false },
                    { id: 4, name: "Toter Eintrag", art: "kontakt", farbe: 0, ziel: false, partner_id: 12, kollege_user_id: false, nebenstelle: false, gueltig: false, hinweis: "The contact no longer exists." },
                ],
            },
        ],
    }));
    onRpc("res.users", "wb_voip_team", () => ({ aktiv: false, heranholen_praefix: false, kollegen: [] }));
    onRpc("wb.voip.favorit", "create", ({ args }) => {
        angelegt.push(...args[0]);
        return [99];
    });
    await mountWithCleanup(Host, { props: { Liste } });
    await animationFrame();
    return { tel, angelegt, aktionen, aufrufe };
}

async function symbolKlicken(nr = 0) {
    await click(`.o_wb_voip_kontaktkarte:eq(${nr})`);
    await waitFor(".modal .o_wb_voip_kk");
    await animationFrame();
}

test("Klick auf das Kartensymbol in der Kontaktliste öffnet den Dialog mit den Blöcken", async () => {
    const w = await vorbereiten(Kontaktliste);
    expect(".o_wb_voip_kontaktkarte").toHaveCount(1);
    expect(".o_wb_voip_kontaktkarte").toHaveAttribute("aria-label", "Contact card");
    expect(".o_wb_voip_kontaktkarte").toHaveProperty("tagName", "BUTTON");
    await symbolKlicken();
    expect(w.aufrufe).toEqual([11]);
    expect(".modal .modal-dialog").toHaveClass("modal-lg");
    expect(".modal .o_wb_voip_lb_kontaktkopf").toHaveCount(1);
    expect(".modal .o_wb_voip_lb_name").toHaveText("Erika Muster");
    expect(".modal .o_wb_voip_lb_felder dd").toHaveCount(2);
    expect(".modal .o_wb_voip_lb_protokolle").toHaveText(/Angebot besprochen/);
    expect(".modal .o_wb_voip_lb_aufgaben").toHaveText(/Rückruf/);
    expect(".modal .o_wb_voip_lb_buttons .o_wb_voip_aktion").toHaveCount(2);
    expect(".modal .o_wb_voip_kk_fehler").toHaveCount(0);
});

test("Die Größe des Dialogs folgt der Breite des Layouts", async () => {
    const antwort = karte();
    antwort.layout.breite = "sehr_breit";
    await vorbereiten(Kontaktliste, { antwort });
    await symbolKlicken();
    expect(".modal .modal-dialog").toHaveClass("modal-fs");
});

test("„Anrufen“ wählt die Nummer des Feldblocks mit dem Kontakt als Ziel", async () => {
    const w = await vorbereiten(Kontaktliste);
    await symbolKlicken();
    expect(".modal .o_wb_voip_aktion:eq(0)").toHaveText("Call +49 30 23125 101");
    await click(".modal .o_wb_voip_aktion:eq(0)");
    await animationFrame();
    expect(w.tel.aufrufe).toEqual([["waehlen", "+49 30 23125 101", { resModel: "res.partner", resId: 11 }]]);
});

test("Mehrere Nummern: je ein Anruf-Knopf mit Feldname", async () => {
    const antwort = karte({
        nummern: [
            { name: "phone", label: "Phone", nummer: "+49 30 23125 101" },
            { name: "phone2", label: "Mobile", nummer: "+49 30 23125 106" },
        ],
    });
    const w = await vorbereiten(Kontaktliste, { antwort });
    await symbolKlicken();
    expect(".modal .o_wb_voip_aktion:eq(1)").toHaveText("Call +49 30 23125 106 (Mobile)");
    await click(".modal .o_wb_voip_aktion:eq(1)");
    await animationFrame();
    expect(w.tel.aufrufe[0][1]).toBe("+49 30 23125 106");
});

test("„Add to favourites“ legt den Kontakt als Favoriten an", async () => {
    const w = await vorbereiten(Kontaktliste);
    // Kontakt 31 ist noch kein Favorit (nur Erika, 11)
    getService("wb_voip_kontaktkarte").oeffnen(31);
    await waitFor(".modal .o_wb_voip_kk");
    await animationFrame();
    await click(".modal .o_wb_voip_lb_buttons .o_wb_voip_aktion:last");
    await animationFrame();
    expect(w.angelegt).toEqual([{ art: "kontakt", partner_id: 31 }]);
});

test("„Open contact“ schließt den Dialog und öffnet das Kontaktformular", async () => {
    const w = await vorbereiten(Kontaktliste);
    await symbolKlicken();
    await click(".modal .o_wb_voip_af_kontakt_oeffnen");
    await animationFrame();
    expect(".modal").toHaveCount(0);
    expect(w.aktionen).toHaveLength(1);
    expect(w.aktionen[0]).toMatchObject({ res_model: "res.partner", res_id: 11, target: "current" });
});

test("Ohne Leserecht: Meldung „No access“, keine Daten, kein Absturz", async () => {
    const w = await vorbereiten(Kontaktliste, {
        fehler: makeServerError({ type: "AccessError", message: "No access to this contact." }),
    });
    await symbolKlicken();
    expect(".modal .o_wb_voip_kk_fehler").toHaveCount(1);
    expect(".modal .o_wb_voip_kk_fehler").toHaveText("No access");
    expect(".modal .o_wb_voip_lb_kontaktkopf").toHaveCount(0);
    expect(".modal .o_wb_voip_lb_felder").toHaveCount(0);
    expect(w.aufrufe).toEqual([11]);
    // der Dialog lässt sich schließen
    await click(".modal .btn-close");
    await animationFrame();
    expect(".modal").toHaveCount(0);
});

test("Anderer Serverfehler: allgemeine Meldung", async () => {
    await vorbereiten(Kontaktliste, { fehler: makeServerError({ type: "UserError", message: "Kaputt" }) });
    await symbolKlicken();
    expect(".modal .o_wb_voip_kk_fehler").toHaveText(/Kaputt|could not be loaded/);
});

test("Ungültige Kontakt-ID öffnet keinen Dialog", async () => {
    const w = await vorbereiten(Kontaktliste);
    const dienst = getService("wb_voip_kontaktkarte");
    for (const falsch of [false, null, "11", -1, 0, 1.5, undefined]) {
        dienst.oeffnen(falsch);
    }
    await animationFrame();
    expect(".modal").toHaveCount(0);
    expect(w.aufrufe).toEqual([]);
});

test("Anrufliste: Symbol nur bei verknüpftem Kontakt", async () => {
    const w = await vorbereiten(Anrufliste);
    expect(".o_wb_voip_eintrag").toHaveCount(2);
    expect(".o_wb_voip_eintrag:eq(0) .o_wb_voip_kontaktkarte").toHaveCount(1);
    expect(".o_wb_voip_eintrag:eq(1) .o_wb_voip_kontaktkarte").toHaveCount(0);
    await symbolKlicken();
    expect(w.aufrufe).toEqual([11]);
});

test("Verpasst: Symbol nur bei verknüpftem Kontakt", async () => {
    const w = await vorbereiten(Verpasstliste);
    expect(".o_wb_voip_eintrag").toHaveCount(2);
    expect(".o_wb_voip_eintrag:eq(0) .o_wb_voip_kontaktkarte").toHaveCount(1);
    expect(".o_wb_voip_eintrag:eq(1) .o_wb_voip_kontaktkarte").toHaveCount(0);
    await symbolKlicken();
    expect(w.aufrufe).toEqual([11]);
});

test("Favoriten: Kartensymbol nur an gültigen Kontakten, nie an Kollegen oder Nummern", async () => {
    const w = await vorbereiten(FavoritenInhalt);
    await animationFrame();
    expect(".o_wb_voip_fav_eintrag").toHaveCount(4);
    const mitSymbol = queryAll(".o_wb_voip_fav_eintrag").map(
        (e) => e.querySelector(".o_wb_voip_kontaktkarte") !== null
    );
    expect(mitSymbol).toEqual([true, false, false, false]);
    expect(".o_wb_voip_kontaktkarte").toHaveAttribute("aria-label", "Contact card: Erika Muster");
    await symbolKlicken();
    expect(w.aufrufe).toEqual([11]);
});
