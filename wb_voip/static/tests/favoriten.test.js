import { describe, expect, test } from "@odoo/hoot";
import { click, edit, press, queryAll, queryOne } from "@odoo/hoot-dom";
import { advanceTime, animationFrame } from "@odoo/hoot-mock";
import { Component, EventBus, reactive, xml } from "@odoo/owl";
import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import {
    getService,
    mockService,
    mountWithCleanup,
    onRpc,
    patchWithCleanup,
} from "@web/../tests/web_test_helpers";
import { browser } from "@web/core/browser/browser";
import { session } from "@web/session";

import { FavoritenFenster } from "@wb_voip/favoriten/favoriten_fenster";
import { Kontaktliste } from "@wb_voip/softphone/kontaktliste";
import { Softphone, SoftphoneFenster } from "@wb_voip/softphone/softphone";

describe.current.tags("desktop");

defineMailModels();

const STANDARD = { offen: true, andock: "rechts", x: 0, y: 0, breite: 0, hoehe: 0 };
/** Softphone mitten im 1280×720-Bild, damit rechts und links Platz ist. */
const SP = { left: 400, top: 200, width: 380, height: 400 };

function eintrag(werte) {
    return {
        id: 1,
        name: "Erika Muster",
        art: "kontakt",
        farbe: 0,
        ziel: "+49 30 23125 101",
        partner_id: 11,
        kollege_user_id: false,
        nebenstelle: false,
        gueltig: true,
        hinweis: false,
        ...werte,
    };
}

const ERIKA = eintrag({});
const ANNA = eintrag({
    id: 2,
    name: "Anna Frei",
    art: "kollege",
    ziel: "102",
    partner_id: false,
    kollege_user_id: 2,
    nebenstelle: "102",
});
const KARL = eintrag({
    id: 3,
    name: "Karl Klingelt",
    art: "kollege",
    ziel: "103",
    partner_id: false,
    kollege_user_id: 3,
    nebenstelle: "103",
});
const TOT = eintrag({
    id: 4,
    name: "Toter Eintrag",
    ziel: false,
    partner_id: 12,
    gueltig: false,
    hinweis: "The contact no longer exists.",
});
const DYN = eintrag({ id: false, name: "Dora Dynamisch", partner_id: 13, ziel: "+49 30 23125 102" });

const GRUPPEN = [
    { id: 5, name: "Kunden", farbe: 0, global_: false, dynamisch: false, eintraege: [ERIKA, TOT] },
    { id: 6, name: "Kollegen", farbe: 0, global_: false, dynamisch: false, eintraege: [ANNA, KARL] },
    { id: 7, name: "Verteiler", farbe: 0, global_: true, dynamisch: true, eintraege: [DYN] },
];

function kollege(user_id, name, nebenstelle, status, seit = false) {
    return { user_id, name, nebenstelle, status, seit };
}

/** Dienst-Attrappe des Telefons mit protokollierten Aufträgen. */
function telefon({ status = "verbunden", anruf = null, extra = {}, state = {} } = {}) {
    const aufrufe = [];
    return {
        state: reactive({
            status,
            anruf,
            gehaltener: null,
            klopfend: null,
            verbindet: false,
            konferenz: false,
            rueckfrageErlaubt: true,
            fehler: null,
            ...state,
        }),
        bus: new EventBus(),
        uhr: { jetzt: () => Date.now() },
        aufrufe,
        waehlen: async (nummer, optionen) => {
            aufrufe.push(["waehlen", nummer, optionen]);
            return true;
        },
        weiterleiten: async (nummer) => {
            aufrufe.push(["weiterleiten", nummer]);
            return true;
        },
        rueckfrage: async (nummer) => {
            aufrufe.push(["rueckfrage", nummer]);
            return true;
        },
        ...extra,
    };
}

const IM_GESPRAECH = { id: 1, richtung: "ausgehend", nummer: "+49 30 23125 103", zustand: "laeuft" };

/**
 * Favoriten-Fenster mit Attrappen: Favoriten und Team per RPC, Bus-Abos, Speichern und Anlegen
 * als Protokoll. ``rect`` ist die Lage des Softphones (null = Softphone zu).
 */
async function oeffnen({
    einst = STANDARD,
    gruppen = GRUPPEN,
    team = { aktiv: true, heranholen_praefix: "**", kollegen: [kollege(2, "Anna Frei", "102", "frei"), kollege(3, "Karl Klingelt", "103", "klingelt")] },
    tel = telefon(),
    rect = SP,
    breite = 1280,
    hoehe = 720,
    uebergabe = "blind",
} = {}) {
    const gespeichert = [];
    const angelegt = [];
    const abos = [];
    patchWithCleanup(session, {
        wb_voip_aktiv: true,
        wb_voip_favoriten: { ...einst },
        wb_voip_favorit_uebergabe: uebergabe,
    });
    patchWithCleanup(browser, { innerWidth: breite, innerHeight: hoehe });
    mockService("bus_service", {
        subscribe(typ, rueckruf) {
            abos.push([typ, rueckruf]);
        },
    });
    mockService("wb_voip_telefon", () => tel);
    const zustand = { gruppen, team, ladungen: 0, teamLadungen: 0 };
    onRpc("res.users", "wb_voip_favoriten", () => {
        zustand.ladungen++;
        return { gruppen: zustand.gruppen };
    });
    onRpc("res.users", "wb_voip_team", () => {
        zustand.teamLadungen++;
        return zustand.team;
    });
    onRpc("res.users", "write", ({ args }) => {
        gespeichert.push(args);
        return true;
    });
    onRpc("wb.voip.favorit", "create", ({ args }) => {
        angelegt.push(...args[0]);
        return [99];
    });
    onRpc("wb.voip.anruf", "wb_voip_verpasst_zaehler", () => 0);
    await mountWithCleanup(FavoritenFenster, { noMainContainer: true });
    getService("wb_voip_softphone").state.rect = rect;
    await animationFrame();
    // die Favoriten laden nach dem Öffnen per RPC
    await advanceTime(100);
    await animationFrame();
    const busSenden = () =>
        abos.filter(([typ]) => typ === "wb_voip/team").forEach(([, rueckruf]) => rueckruf({}));
    return { gespeichert, angelegt, zustand, tel, busSenden };
}

function knopf(name) {
    return [...document.querySelectorAll(".o_wb_voip_fav_eintrag")].find((e) =>
        e.textContent.includes(name)
    );
}

function zeiger(ziel, art, x, y) {
    ziel.dispatchEvent(
        new PointerEvent(art, {
            bubbles: true,
            cancelable: true,
            clientX: x,
            clientY: y,
            button: 0,
            pointerId: 1,
        })
    );
}

async function ziehen(selektor, vonX, vonY, nachX, nachY) {
    zeiger(queryOne(selektor), "pointerdown", vonX, vonY);
    zeiger(document, "pointermove", (vonX + nachX) / 2, (vonY + nachY) / 2);
    zeiger(document, "pointermove", nachX, nachY);
    zeiger(document, "pointerup", nachX, nachY);
    await animationFrame();
}

// --- Fenster und Lage ---------------------------------------------------------------------

test("Ohne eigene Einstellungen ist das Fenster geschlossen und lädt nichts", async () => {
    const { zustand } = await oeffnen({ einst: { ...STANDARD, offen: false } });
    expect(".o_wb_voip_favoriten_fenster").toHaveCount(0);
    expect(zustand.ladungen).toBe(0);
    expect(zustand.teamLadungen).toBe(0);
});

test("Angedockt rechts: 240 px breit, Höhe des Softphones, bewegt sich mit", async () => {
    await oeffnen();
    let fenster = queryOne(".o_wb_voip_favoriten_fenster").getBoundingClientRect();
    expect([fenster.left, fenster.top, fenster.width, fenster.height]).toEqual([780, 200, 240, 400]);
    // das Softphone wandert: das Fenster folgt
    getService("wb_voip_softphone").state.rect = { left: 100, top: 100, width: 380, height: 300 };
    await animationFrame();
    fenster = queryOne(".o_wb_voip_favoriten_fenster").getBoundingClientRect();
    expect([fenster.left, fenster.top, fenster.height]).toEqual([480, 100, 300]);
});

test("Platzmangel rechts: das Fenster steht links, ohne zu speichern", async () => {
    const { gespeichert } = await oeffnen({ rect: { left: 884, top: 100, width: 380, height: 500 } });
    const fenster = queryOne(".o_wb_voip_favoriten_fenster").getBoundingClientRect();
    expect(fenster.left).toBe(884 - 240);
    await advanceTime(1000);
    expect(gespeichert).toHaveLength(0);
});

test("Softphone zu: ein angedocktes Fenster ist ausgeblendet, ein schwebendes bleibt", async () => {
    await oeffnen({ rect: null });
    expect(".o_wb_voip_favoriten_fenster").toHaveCount(0);
    getService("wb_voip_favoriten").einst.andock = "frei";
    await animationFrame();
    expect(".o_wb_voip_favoriten_fenster").toHaveCount(1);
});

test("Ziehen löst das Fenster, Loslassen nahe der linken Kante dockt links an und speichert einmal", async () => {
    const { gespeichert } = await oeffnen();
    const kopf = queryOne(".o_wb_voip_fav_kopf").getBoundingClientRect();
    // Fenster steht rechts (780..1020); die rechte Kante soll 10 px vor dem Softphone (400) landen
    const dx = 390 - 1020;
    await ziehen(".o_wb_voip_fav_kopf", kopf.left + 50, kopf.top + 8, kopf.left + 50 + dx, kopf.top + 8);
    expect(gespeichert).toHaveLength(0);
    await advanceTime(500);
    expect(gespeichert).toHaveLength(1);
    expect(gespeichert[0][1]).toMatchObject({
        wb_voip_favoriten_andock: "links",
        wb_voip_favoriten_x: 0,
        wb_voip_favoriten_y: 0,
    });
    await advanceTime(2000);
    expect(gespeichert).toHaveLength(1);
    expect(queryOne(".o_wb_voip_favoriten_fenster").getBoundingClientRect().right).toBe(400);
});

test("Ziehen weit weg vom Softphone macht das Fenster schwebend und speichert die Lage", async () => {
    const { gespeichert } = await oeffnen();
    const kopf = queryOne(".o_wb_voip_fav_kopf").getBoundingClientRect();
    await ziehen(".o_wb_voip_fav_kopf", kopf.left + 50, kopf.top + 8, kopf.left + 50 - 700, kopf.top + 8 + 60);
    await advanceTime(500);
    expect(gespeichert).toHaveLength(1);
    const werte = gespeichert[0][1];
    expect(werte.wb_voip_favoriten_andock).toBe("frei");
    expect(werte.wb_voip_favoriten_x).toBe(80);
    expect(Math.abs(werte.wb_voip_favoriten_y - (kopf.top + 60))).toBeLessThan(1.01);
    // schwebend bleibt es bei geschlossenem Softphone
    getService("wb_voip_softphone").state.rect = null;
    await animationFrame();
    expect(".o_wb_voip_favoriten_fenster").toHaveCount(1);
});

test("Ziehen auf einem Knopf im Kopf verschiebt nichts", async () => {
    const { gespeichert } = await oeffnen();
    const k = queryOne(".o_wb_voip_fav_kopf .o_wb_voip_fav_position").getBoundingClientRect();
    await ziehen(".o_wb_voip_fav_kopf .o_wb_voip_fav_position", k.left + 2, k.top + 2, 100, 100);
    await advanceTime(1000);
    expect(gespeichert).toHaveLength(0);
});

test("Menü: Schwebend, Seite wählen, Pfeiltasten und Escape", async () => {
    const { gespeichert } = await oeffnen();
    await click(".o_wb_voip_fav_position");
    await animationFrame();
    expect(".o_wb_voip_fav_menue [role^=menuitem]").toHaveCount(7);
    // Tastatur: Pfeil runter wandert über die Einträge, Escape schließt und gibt den Fokus zurück
    await press("ArrowDown");
    await press("ArrowDown");
    expect(document.activeElement.closest(".o_wb_voip_fav_menue")).not.toBe(null);
    await press("Escape");
    await animationFrame();
    expect(".o_wb_voip_fav_menue").toHaveCount(0);
    expect(document.activeElement).toBe(queryOne(".o_wb_voip_fav_position"));
    await click(".o_wb_voip_fav_position");
    await animationFrame();
    await click(".o_wb_voip_fav_menue [role^=menuitem]:contains(Floating)");
    await advanceTime(500);
    expect(gespeichert).toHaveLength(1);
    expect(gespeichert[0][1].wb_voip_favoriten_andock).toBe("frei");
    expect(".o_wb_voip_fav_menue").toHaveCount(0);
    // Seite wählen
    await click(".o_wb_voip_fav_position");
    await animationFrame();
    await click(".o_wb_voip_fav_menue [role^=menuitem]:contains(Dock bottom)");
    await advanceTime(500);
    expect(gespeichert).toHaveLength(2);
    expect(gespeichert[1][1].wb_voip_favoriten_andock).toBe("unten");
});

test("Größe: angedockt nur die freie Richtung, schwebend beide", async () => {
    const { gespeichert } = await oeffnen();
    // rechts angedockt: nur die Breite (die Höhe folgt dem Softphone)
    expect(".o_wb_voip_fav_anfasser").toHaveCount(1);
    await click(".o_wb_voip_fav_anfasser");
    await press("ArrowRight");
    await press("ArrowDown");
    await advanceTime(500);
    expect(gespeichert).toHaveLength(1);
    expect(gespeichert[0][1].wb_voip_favoriten_breite).not.toBe(0);
    expect(gespeichert[0][1].wb_voip_favoriten_hoehe).toBe(0);
    getService("wb_voip_favoriten").einst.andock = "frei";
    await animationFrame();
    expect(".o_wb_voip_fav_anfasser").toHaveCount(2);
});

// --- Inhalt --------------------------------------------------------------------------------

test("Gruppen sind einklappbar, der Zustand bleibt im Browser", async () => {
    await oeffnen();
    expect(".o_wb_voip_fav_gruppe").toHaveCount(3);
    expect(".o_wb_voip_fav_eintrag").toHaveCount(5);
    await click(".o_wb_voip_fav_gruppe_kopf:contains(Kunden)");
    await animationFrame();
    expect(".o_wb_voip_fav_eintrag").toHaveCount(3);
    expect(".o_wb_voip_fav_gruppe_kopf:contains(Kunden)").toHaveAttribute("aria-expanded", "false");
    expect(JSON.parse(browser.localStorage.getItem("wb_voip.favoriten.zu"))).toEqual(["5"]);
});

test("Eingeklappter Zustand wird beim nächsten Öffnen gelesen", async () => {
    browser.localStorage.setItem("wb_voip.favoriten.zu", JSON.stringify(["6"]));
    await oeffnen();
    expect(".o_wb_voip_fav_gruppe_kopf:contains(Kollegen)").toHaveAttribute("aria-expanded", "false");
    expect(".o_wb_voip_fav_eintrag").toHaveCount(3);
});

test("Kaputter oder gesperrter Speicher stört nicht", async () => {
    // nur der Schlüssel der Favoriten ist gesperrt, andere Dienste lesen weiter
    patchWithCleanup(browser.localStorage, {
        getItem(schluessel) {
            if (schluessel === "wb_voip.favoriten.zu") {
                throw new Error("gesperrt");
            }
            return super.getItem(schluessel);
        },
        setItem(schluessel, wert) {
            if (schluessel === "wb_voip.favoriten.zu") {
                throw new Error("gesperrt");
            }
            return super.setItem(schluessel, wert);
        },
    });
    await oeffnen();
    expect(".o_wb_voip_fav_eintrag").toHaveCount(5);
    await click(".o_wb_voip_fav_gruppe_kopf:contains(Kunden)");
    await animationFrame();
    expect(".o_wb_voip_fav_eintrag").toHaveCount(3);
});

test("Suche filtert über alle Gruppen, auch eingeklappte", async () => {
    await oeffnen();
    await click(".o_wb_voip_fav_gruppe_kopf:contains(Kunden)");
    await click(".o_wb_voip_fav_suche");
    await edit("an");
    await animationFrame();
    // nur „Anna Frei“ enthält „an“: Treffer bleiben, leere Gruppen verschwinden
    expect(".o_wb_voip_fav_eintrag").toHaveCount(1);
    expect(".o_wb_voip_fav_gruppe").toHaveCount(1);
    await edit("muster");
    await animationFrame();
    expect(".o_wb_voip_fav_eintrag").toHaveCount(1);
    expect(knopf("Erika")).not.toBe(undefined);
    await edit("zzz");
    await animationFrame();
    expect(".o_wb_voip_fav_eintrag").toHaveCount(0);
});

test("Eine dynamische Gruppe zeigt „Übernehmen“, eigene Einträge „Bearbeiten“", async () => {
    const { angelegt } = await oeffnen();
    expect(knopf("Erika").querySelector(".o_wb_voip_fav_bearbeiten")).not.toBe(null);
    expect(knopf("Erika").querySelector(".o_wb_voip_fav_uebernehmen")).toBe(null);
    expect(knopf("Dora").querySelector(".o_wb_voip_fav_bearbeiten")).toBe(null);
    await click(".o_wb_voip_fav_eintrag:contains(Dora) .o_wb_voip_fav_uebernehmen");
    await animationFrame();
    expect(angelegt).toEqual([{ art: "kontakt", partner_id: 13, farbe: 0 }]);
});

test("Ein globaler Favorit in „Allgemein“ hat für Nicht-Manager keinen Bearbeiten-Knopf", async () => {
    const globaler = eintrag({ id: 8, name: "Globale Zentrale", global_: true });
    await oeffnen({
        gruppen: [
            { id: false, name: "General", farbe: 0, global_: false, dynamisch: false, eintraege: [globaler, ERIKA] },
        ],
    });
    expect(knopf("Globale Zentrale").querySelector(".o_wb_voip_fav_bearbeiten")).toBe(null);
    expect(knopf("Erika").querySelector(".o_wb_voip_fav_bearbeiten")).not.toBe(null);
});

test("Ein Laden während eines laufenden Abrufs löst danach noch einen aus", async () => {
    const { zustand } = await oeffnen();
    const dienst = getService("wb_voip_favoriten");
    const vorher = zustand.ladungen;
    const erstes = dienst.laden();
    const zweites = dienst.laden();
    await Promise.all([erstes, zweites]);
    await advanceTime(100);
    expect(zustand.ladungen).toBe(vorher + 2);
});

test("Ein ungültiges Ziel ist grau mit Hinweis und tut beim Klick nichts", async () => {
    const { tel } = await oeffnen();
    const k = knopf("Toter Eintrag").querySelector(".o_wb_voip_fav_knopf");
    expect(k).toHaveAttribute("aria-disabled", "true");
    expect(knopf("Toter Eintrag")).toHaveText(/The contact no longer exists\./);
    await click(k);
    await animationFrame();
    expect(tel.aufrufe).toEqual([]);
});

// --- Status und Team-Freigabe ------------------------------------------------------------

test("Status-Punkt bei Kollegen kommt aus dem Team und folgt dem Bus", async () => {
    const { zustand, busSenden } = await oeffnen();
    expect(knopf("Anna").querySelector(".o_wb_voip_fav_punkt")).toHaveClass("text-success");
    expect(knopf("Karl").querySelector(".o_wb_voip_fav_punkt")).toHaveClass("text-warning");
    // Kontakte haben keinen Punkt
    expect(knopf("Erika").querySelector(".o_wb_voip_fav_punkt")).toBe(null);
    zustand.team = {
        ...zustand.team,
        kollegen: [kollege(2, "Anna Frei", "102", "telefoniert"), kollege(3, "Karl Klingelt", "103", "frei")],
    };
    busSenden();
    await animationFrame();
    expect(knopf("Anna").querySelector(".o_wb_voip_fav_punkt")).toHaveClass("text-danger");
    expect(knopf("Karl").querySelector(".o_wb_voip_fav_punkt")).toHaveClass("text-success");
});

test("Ohne Team-Freigabe: kein Punkt, neutraler Zustand, kein Heranholen, Anrufen geht", async () => {
    const { tel } = await oeffnen({
        team: { aktiv: false, heranholen_praefix: "**", kollegen: [] },
    });
    for (const name of ["Anna", "Karl"]) {
        expect(knopf(name).querySelector(".o_wb_voip_fav_punkt")).toBe(null);
        expect(knopf(name)).not.toHaveText(/Free|Ringing|On a call|Signed out/);
        expect(knopf(name).querySelector(".o_wb_voip_fav_knopf")).not.toHaveAttribute(
            "aria-disabled",
            "true"
        );
    }
    await click(".o_wb_voip_fav_eintrag:contains(Karl) .o_wb_voip_fav_knopf");
    await animationFrame();
    // „Karl“ klingelt vielleicht, ohne Freigabe weiß das Fenster es nicht: wählen, nicht heranholen
    expect(tel.aufrufe).toEqual([["waehlen", "103", { resModel: false, resId: false }]]);
});

test("Ein abgemeldeter Kollege ist grau und lässt sich nicht anrufen", async () => {
    const { tel } = await oeffnen({
        team: { aktiv: true, heranholen_praefix: "**", kollegen: [kollege(2, "Anna Frei", "102", "abgemeldet")] },
    });
    expect(knopf("Anna").querySelector(".o_wb_voip_fav_knopf")).toHaveAttribute("aria-disabled", "true");
    await click(".o_wb_voip_fav_eintrag:contains(Anna) .o_wb_voip_fav_knopf");
    expect(tel.aufrufe).toEqual([]);
});

test("Die Dauer erscheint nur, wenn der Server sie liefert", async () => {
    const seit = "2026-11-29 10:00:00";
    await oeffnen({
        team: {
            aktiv: true,
            heranholen_praefix: "**",
            kollegen: [kollege(2, "Anna Frei", "102", "telefoniert", seit), kollege(3, "Karl Klingelt", "103", "telefoniert")],
        },
    });
    expect(knopf("Anna")).toHaveText(/On a call \d+:\d\d/);
    expect(knopf("Karl")).toHaveText(/On a call$/);
});

// --- Klick-Logik -------------------------------------------------------------------------

test("Klick ohne Gespräch wählt und merkt sich den Kontakt", async () => {
    const { tel } = await oeffnen();
    await click(".o_wb_voip_fav_eintrag:contains(Erika) .o_wb_voip_fav_knopf");
    await animationFrame();
    expect(tel.aufrufe).toEqual([["waehlen", "+49 30 23125 101", { resModel: "res.partner", resId: 11 }]]);
});

test("Klick bei klingelndem Kollegen holt heran (mit Präfix und Freigabe)", async () => {
    const { tel } = await oeffnen();
    await click(".o_wb_voip_fav_eintrag:contains(Karl) .o_wb_voip_fav_knopf");
    await animationFrame();
    expect(tel.aufrufe).toEqual([["waehlen", "**103", { resModel: false, resId: false }]]);
});

test("Ohne Präfix wird auch ein klingelnder Kollege normal gewählt", async () => {
    const { tel } = await oeffnen({
        team: { aktiv: true, heranholen_praefix: false, kollegen: [kollege(3, "Karl Klingelt", "103", "klingelt")] },
    });
    await click(".o_wb_voip_fav_eintrag:contains(Karl) .o_wb_voip_fav_knopf");
    await animationFrame();
    expect(tel.aufrufe[0][1]).toBe("103");
});

test("Im Gespräch übergibt der Klick direkt (blind), auch bei klingelndem Kollegen", async () => {
    const tel = telefon({ anruf: IM_GESPRAECH });
    await oeffnen({ tel });
    await click(".o_wb_voip_fav_eintrag:contains(Karl) .o_wb_voip_fav_knopf");
    await animationFrame();
    expect(tel.aufrufe).toEqual([["weiterleiten", "103"]]);
});

test("Im Gespräch mit Übergabeart Rückfrage fragt zurück, wenn die Anlage es erlaubt", async () => {
    const tel = telefon({ anruf: IM_GESPRAECH });
    await oeffnen({ tel, uebergabe: "rueckfrage" });
    await click(".o_wb_voip_fav_eintrag:contains(Erika) .o_wb_voip_fav_knopf");
    await animationFrame();
    expect(tel.aufrufe).toEqual([["rueckfrage", "+49 30 23125 101"]]);
});

test("Rückfrage von der Anlage nicht erlaubt: blind übergeben", async () => {
    const tel = telefon({ anruf: IM_GESPRAECH, state: { rueckfrageErlaubt: false } });
    await oeffnen({ tel, uebergabe: "rueckfrage" });
    await click(".o_wb_voip_fav_eintrag:contains(Erika) .o_wb_voip_fav_knopf");
    await animationFrame();
    expect(tel.aufrufe).toEqual([["weiterleiten", "+49 30 23125 101"]]);
});

async function hinweisPruefen(state) {
    const meldungen = [];
    mockService("notification", {
        add: (text) => meldungen.push(text),
    });
    const tel = telefon({ anruf: IM_GESPRAECH, state });
    await oeffnen({ tel });
    await click(".o_wb_voip_fav_eintrag:contains(Erika) .o_wb_voip_fav_knopf");
    await animationFrame();
    expect(tel.aufrufe).toEqual([]);
    expect(meldungen).toHaveLength(1);
    expect(meldungen[0]).toMatch(/connecting or in a conference/);
}

test("Beim Verbinden gibt es einen Hinweis statt Wählen oder Übergeben", async () => {
    await hinweisPruefen({ verbindet: true });
});

test("In der Konferenz gibt es einen Hinweis statt Wählen oder Übergeben", async () => {
    await hinweisPruefen({ konferenz: true });
});

test("Übergabeart im Menü wird am Benutzer gespeichert und nur mit Rückfrage der Anlage angeboten", async () => {
    const { gespeichert } = await oeffnen();
    await click(".o_wb_voip_fav_position");
    await animationFrame();
    await click(".o_wb_voip_fav_uebergabe_rueckfrage");
    await advanceTime(500);
    expect(gespeichert.at(-1)[1].wb_voip_favorit_uebergabe).toBe("rueckfrage");
});

test("Das Menü stellt „Transfer on answer“ ein und wieder zurück auf direkt", async () => {
    const { gespeichert } = await oeffnen();
    await click(".o_wb_voip_fav_position");
    await animationFrame();
    await click(".o_wb_voip_fav_uebergabe_annahme");
    await advanceTime(500);
    expect(gespeichert.at(-1)[1].wb_voip_favorit_uebergabe).toBe("bei_annahme");
    await click(".o_wb_voip_fav_position");
    await animationFrame();
    expect(".o_wb_voip_fav_uebergabe_annahme").toHaveAttribute("aria-checked", "true");
    await click(".o_wb_voip_fav_uebergabe_annahme");
    await advanceTime(500);
    expect(gespeichert.at(-1)[1].wb_voip_favorit_uebergabe).toBe("blind");
});

test("Im Gespräch mit Übergabeart bei Annahme wartet der Klick nicht auf den Ausgang und meldet ihn", async () => {
    const meldungen = [];
    mockService("notification", { add: (text, o) => meldungen.push([text, o.type]) });
    let fertig;
    const tel = telefon({
        anruf: IM_GESPRAECH,
        extra: {
            uebergabeBeiAnnahme: (nummer) => {
                tel.aufrufe.push(["uebergabeBeiAnnahme", nummer]);
                return new Promise((resolve) => (fertig = resolve));
            },
        },
    });
    await oeffnen({ tel, uebergabe: "bei_annahme" });
    await click(".o_wb_voip_fav_eintrag:contains(Erika) .o_wb_voip_fav_knopf");
    await animationFrame();
    expect(tel.aufrufe).toEqual([["uebergabeBeiAnnahme", "+49 30 23125 101"]]);
    expect(meldungen).toEqual([]);
    fertig({ ok: false, hinweis: "+49 30 23125 101 did not answer, the call is back with you." });
    await animationFrame();
    expect(meldungen).toEqual([["+49 30 23125 101 did not answer, the call is back with you.", "warning"]]);
});

test("Übergabe bei Annahme: ein Fehler im Dienst wird gemeldet statt unbehandelt zu bleiben", async () => {
    const meldungen = [];
    mockService("notification", { add: (text, o) => meldungen.push([text, o.type]) });
    const tel = telefon({
        anruf: IM_GESPRAECH,
        state: { fehler: "Boom" },
        extra: { uebergabeBeiAnnahme: () => Promise.reject(new Error("kaputt")) },
    });
    await oeffnen({ tel, uebergabe: "bei_annahme" });
    await click(".o_wb_voip_fav_eintrag:contains(Erika) .o_wb_voip_fav_knopf");
    await animationFrame();
    expect(meldungen).toEqual([["Boom", "danger"]]);
});

test("Übergabe bei Annahme ohne Rückfrage der Anlage: Hinweis und direkt übergeben", async () => {
    const meldungen = [];
    mockService("notification", { add: (text) => meldungen.push(text) });
    const tel = telefon({
        anruf: IM_GESPRAECH,
        state: { rueckfrageErlaubt: false },
        extra: { uebergabeBeiAnnahme: async () => ({ ok: false }) },
    });
    await oeffnen({ tel, uebergabe: "bei_annahme" });
    await click(".o_wb_voip_fav_eintrag:contains(Erika) .o_wb_voip_fav_knopf");
    await animationFrame();
    expect(tel.aufrufe).toEqual([["weiterleiten", "+49 30 23125 101"]]);
    expect(meldungen).toEqual(["Transfer on answer is not available for this PBX, transferred directly."]);
});

test("Das Menü bietet die Übergabeart nicht an, wenn die Anlage keine Rückfrage kennt", async () => {
    await oeffnen({ tel: telefon({ state: { rueckfrageErlaubt: false } }) });
    await click(".o_wb_voip_fav_position");
    await animationFrame();
    expect(".o_wb_voip_fav_menue [role=menuitemcheckbox]").toHaveCount(0);
});

// --- Anlegen aus Listen ------------------------------------------------------------------

test("„Als Favorit“ in der Kontaktliste legt einen Favoriten an, ein zweites Mal nicht", async () => {
    const angelegt = [];
    patchWithCleanup(session, { wb_voip_aktiv: true });
    mockService("wb_voip_telefon", () => telefon());
    onRpc("res.partner", "wb_voip_kontakte_suchen", () => [
        { id: 11, name: "Erika Muster", firma: "", nummer: "+49 30 23125 101" },
    ]);
    onRpc("res.users", "wb_voip_favoriten", () => ({ gruppen: GRUPPEN }));
    onRpc("wb.voip.favorit", "create", ({ args }) => {
        angelegt.push(...args[0]);
        return [98];
    });
    await mountWithCleanup(Kontaktliste);
    await animationFrame();
    await click(".o_wb_voip_als_favorit");
    await animationFrame();
    // Erika ist schon Favorit (Gruppe „Kunden“): nichts wird angelegt
    expect(angelegt).toEqual([]);
});

test("„Als Favorit“ legt einen neuen Kontakt an", async () => {
    const angelegt = [];
    patchWithCleanup(session, { wb_voip_aktiv: true });
    mockService("wb_voip_telefon", () => telefon());
    onRpc("res.partner", "wb_voip_kontakte_suchen", () => [
        { id: 21, name: "Neu Kontakt", firma: "", nummer: "+49 30 23125 104" },
    ]);
    onRpc("res.users", "wb_voip_favoriten", () => ({ gruppen: GRUPPEN }));
    onRpc("wb.voip.favorit", "create", ({ args }) => {
        angelegt.push(...args[0]);
        return [98];
    });
    await mountWithCleanup(Kontaktliste);
    await animationFrame();
    await click(".o_wb_voip_als_favorit");
    await animationFrame();
    expect(angelegt).toEqual([{ art: "kontakt", partner_id: 21 }]);
});

// --- Schmal -------------------------------------------------------------------------------

test("Unter 576 px erscheint „Favoriten“ als Reiter im Softphone statt als Fenster", async () => {
    patchWithCleanup(session, {
        wb_voip_aktiv: true,
        wb_voip_favoriten: { ...STANDARD },
        wb_voip_favorit_uebergabe: "blind",
    });
    mockService("wb_voip_telefon", () => telefon());
    onRpc("res.users", "wb_voip_favoriten", () => ({ gruppen: GRUPPEN }));
    onRpc("res.users", "wb_voip_team", () => ({ aktiv: true, heranholen_praefix: false, kollegen: [] }));
    onRpc("wb.voip.anruf", "wb_voip_verpasst_zaehler", () => 0);
    await mountWithCleanup(Softphone, { props: { schmal: true } });
    await animationFrame();
    const titel = queryAll(".o_wb_voip_reiter button").map((b) => b.textContent.trim());
    expect(titel).toInclude("Favourites");
    await click(".o_wb_voip_reiter button:contains(Favourites)");
    await advanceTime(100);
    await animationFrame();
    expect(".o_wb_voip_favoriten .o_wb_voip_fav_eintrag").toHaveCount(5);
});

test("Ohne eigene Einstellung hat das Softphone unter 576 px keinen Favoriten-Reiter", async () => {
    patchWithCleanup(session, { wb_voip_aktiv: true });
    mockService("wb_voip_telefon", () => telefon());
    onRpc("wb.voip.anruf", "wb_voip_verpasst_zaehler", () => 0);
    await mountWithCleanup(Softphone, { props: { schmal: true } });
    await animationFrame();
    expect(".o_wb_voip_reiter button:contains(Favourites)").toHaveCount(0);
});

test("Der Knopf „Favoriten“ im Kopf schaltet das Fenster und speichert", async () => {
    const gespeichert = [];
    patchWithCleanup(session, { wb_voip_aktiv: true });
    mockService("wb_voip_telefon", () => telefon());
    onRpc("res.users", "write", ({ args }) => {
        gespeichert.push(args);
        return true;
    });
    onRpc("wb.voip.anruf", "wb_voip_verpasst_zaehler", () => 0);
    await mountWithCleanup(Softphone);
    await click(".o_wb_voip_kopf .o_wb_voip_favoriten_umschalten");
    await advanceTime(500);
    expect(getService("wb_voip_favoriten").einst.offen).toBe(true);
    expect(gespeichert).toHaveLength(1);
    expect(gespeichert[0][1].wb_voip_favoriten_offen).toBe(true);
});

// --- Im Gespräch und Anrufer-Fenster -------------------------------------------------------

test("Im Gespräch gibt es den Favoriten-Stern auch auf breiten Bildschirmen", async () => {
    patchWithCleanup(session, {
        wb_voip_aktiv: true,
        wb_voip_favoriten: { ...STANDARD },
        wb_voip_favorit_uebergabe: "blind",
    });
    patchWithCleanup(browser, { innerWidth: 1280, innerHeight: 720 });
    const tel = telefon({ anruf: IM_GESPRAECH });
    mockService("wb_voip_telefon", () => tel);
    onRpc("res.users", "wb_voip_favoriten", () => ({ gruppen: GRUPPEN }));
    onRpc("res.users", "wb_voip_team", () => ({ aktiv: true, heranholen_praefix: false, kollegen: [] }));
    onRpc("wb.voip.anruf", "wb_voip_verpasst_zaehler", () => 0);
    onRpc("wb.voip.anruf", "wb_voip_aktionen", () => []);
    await mountWithCleanup(Softphone, { noMainContainer: true });
    await animationFrame();
    expect(".o_wb_voip_favoriten_im_gespraech").toHaveCount(1);
    await click(".o_wb_voip_favoriten_im_gespraech");
    await advanceTime(100);
    await animationFrame();
    await click(".o_wb_voip_fav_auswahl .o_wb_voip_fav_eintrag:contains(Erika) .o_wb_voip_fav_knopf");
    await animationFrame();
    expect(tel.aufrufe).toEqual([["weiterleiten", "+49 30 23125 101"]]);
});

class FensterHuelle extends Component {
    static template = xml`<SoftphoneFenster/><FavoritenFenster/>`;
    static components = { SoftphoneFenster, FavoritenFenster };
    static props = ["*"];
}

test("Das angedockte Favoriten-Fenster folgt dem Softphone, wenn das Anrufer-Fenster es verschiebt", async () => {
    patchWithCleanup(session, {
        wb_voip_aktiv: true,
        wb_voip_favoriten: { ...STANDARD },
        wb_voip_favorit_uebergabe: "blind",
    });
    patchWithCleanup(browser, { innerWidth: 1280, innerHeight: 720 });
    mockService("bus_service", { subscribe() {} });
    mockService("wb_voip_telefon", () => telefon());
    onRpc("res.users", "wb_voip_favoriten", () => ({ gruppen: GRUPPEN }));
    onRpc("res.users", "wb_voip_team", () => ({ aktiv: true, heranholen_praefix: false, kollegen: [] }));
    onRpc("wb.voip.anruf", "wb_voip_verpasst_zaehler", () => 0);
    await mountWithCleanup(FensterHuelle, { noMainContainer: true });
    const ui = getService("wb_voip_softphone").state;
    ui.offen = true;
    await animationFrame();
    await advanceTime(100);
    await animationFrame();
    const softphone = () => queryOne(".o_wb_voip_fenster").getBoundingClientRect();
    const favoriten = () => queryOne(".o_wb_voip_favoriten_fenster").getBoundingClientRect();
    // Standardecke: kein Platz rechts, das Fenster steht links vom Softphone
    expect(favoriten().right).toBe(softphone().left);
    const vorher = softphone().left;
    // Das Anrufer-Fenster schiebt das Softphone nach links (nur CSS, kein Größenwechsel)
    queryOne(".o_wb_voip_fenster").style.right = "736px";
    ui.anruferOffen = true;
    await animationFrame();
    await animationFrame();
    expect(softphone().left).toBeLessThan(vorher);
    expect(ui.rect.left).toBe(softphone().left);
    expect(Math.abs(favoriten().left - softphone().right)).toBeLessThan(1);
    // Breitenwechsel des Panels: ein anderer Flag-Wert misst das Rechteck neu
    queryOne(".o_wb_voip_fenster").style.right = "976px";
    ui.anruferOffen = "breit";
    await animationFrame();
    await animationFrame();
    expect(ui.rect.left).toBe(softphone().left);
    expect(Math.abs(favoriten().left - softphone().right)).toBeLessThan(1);
    // Anrufer-Fenster sichtbar (in jeder Ecke): das Favoriten-Fenster liegt darüber
    const ohne = Number(getComputedStyle(queryOne(".o_wb_voip_favoriten_fenster")).zIndex);
    document.body.classList.add("o_wb_voip_af_sichtbar");
    await animationFrame();
    const mit = Number(getComputedStyle(queryOne(".o_wb_voip_favoriten_fenster")).zIndex);
    document.body.classList.remove("o_wb_voip_af_sichtbar");
    expect(mit).toBe(ohne + 2);
});
