import { afterEach, describe, expect, test } from "@odoo/hoot";
import { click, edit, queryAll, queryAllTexts } from "@odoo/hoot-dom";
import { Deferred, advanceTime, animationFrame } from "@odoo/hoot-mock";
import { Component, EventBus, reactive, useState, xml } from "@odoo/owl";
import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import {
    makeServerError,
    mockService,
    mountWithCleanup,
    onRpc,
} from "@web/../tests/web_test_helpers";

import { LayoutBloecke } from "@wb_voip/layout/bloecke";
import { Arbeitsplatz } from "@wb_voip_kampagne/arbeitsplatz/arbeitsplatz";
import { HALTEN_MS, ListenSteuerung } from "@wb_voip_kampagne/steuerung/listen_steuerung";
import "@wb_voip_kampagne/bloecke_listeneintrag";

describe.current.tags("desktop");

defineMailModels();

const MODELL = "wb.voip.kampagne.eintrag";
const WURZEL = ".o_wb_voip_kampagne_steuerung";
const NUMMER = "+49 170 1234567";

const ABSCHLUESSE = [
    { id: 1, name: "Not reached", code: "nicht_erreicht", folge: "topf", braucht_pflichtfragen: false },
    { id: 2, name: "Callback", code: "wiedervorlage", folge: "wiedervorlage", braucht_pflichtfragen: false },
    { id: 3, name: "Appointment", code: "termin", folge: "weiter", braucht_pflichtfragen: true },
    { id: 4, name: "No interest", code: "kein_interesse", folge: "verloren", braucht_pflichtfragen: false },
];

function liste(extra = {}) {
    return {
        id: 1,
        name: "Herbst",
        modus: "preview",
        offen: 3,
        gesperrt: 0,
        mit_skript: false,
        abschluesse: ABSCHLUESSE,
        ...extra,
    };
}

function karte(extra = {}) {
    return {
        eintrag_id: 11,
        lead_id: 5,
        name: "Solar Erika",
        partner_name: "Erika Muster",
        nummer: NUMMER,
        quelle: "Website",
        kampagne: "Herbst",
        einwilligung: { art: "ausdruecklich", datum: "2026-11-01 10:00:00", text: "Form A" },
        versuche: 0,
        versuche_max: 5,
        letztes_ergebnis: false,
        letzter_versuch: false,
        formular_felder: false,
        skript_fassung_id: false,
        letzte_notiz: false,
        modus: "preview",
        nachbearbeitung_s: 15,
        ...extra,
    };
}

/** Telefon-Dienst wie wb_voip: Zustand, Bus, ``waehlen`` merkt sich die Aufrufe. */
function telefonAttrappe({ ok = true } = {}) {
    const telefon = {
        state: reactive({ status: "verbunden", anruf: null, fehler: null }),
        bus: new EventBus(),
        // Uhr wie wb_voip (das Anrufer-Fenster des Kerns hört im Test mit)
        uhr: {
            jetzt: () => Date.now(),
            setTimeout: (f, ms) => setTimeout(f, ms),
            clearTimeout: (id) => clearTimeout(id),
        },
        gewaehlt: [],
        aufgelegt: 0,
        waehlen(nummer, optionen) {
            telefon.gewaehlt.push([nummer, optionen]);
            if (!ok) {
                telefon.state.fehler = "The phone is not connected.";
                return Promise.resolve(false);
            }
            telefon.state.anruf = { id: false, richtung: "ausgehend", nummer };
            return Promise.resolve(true);
        },
        auflegen() {
            telefon.aufgelegt++;
        },
    };
    return telefon;
}

/** Hängt die Steuerung ein; ``holen`` liefert der Reihe nach die Antworten aus ``karten``. */
async function einhaengen({
    listeDaten = liste(),
    karten = [karte()],
    telefon = telefonAttrappe(),
    nachbearbeitung = 15,
    halten = () => ({ bis: "2026-12-04 10:10:00", anrufbar: true }),
} = {}) {
    mockService("wb_voip_telefon", () => telefon);
    const aufrufe = { holen: 0, freigeben: [], ergebnis: [], halten: [] };
    const rest = [...karten];
    onRpc(MODELL, "wb_voip_kampagne_listen", () => [listeDaten]);
    onRpc(MODELL, "wb_voip_kampagne_holen", ({ args }) => {
        expect(args).toEqual([1]);
        aufrufe.holen++;
        const antwort = rest.length > 1 ? rest.shift() : rest[0];
        if (antwort instanceof Error) {
            throw antwort;
        }
        return antwort;
    });
    onRpc(MODELL, "wb_voip_kampagne_freigeben", ({ args }) => {
        aufrufe.freigeben.push(args);
        return true;
    });
    onRpc(MODELL, "wb_voip_kampagne_ergebnis", ({ args }) => {
        aufrufe.ergebnis.push(args);
        return { ok: true, naechster_in_s: listeDaten.modus === "power" ? nachbearbeitung : null };
    });
    onRpc(MODELL, "wb_voip_kampagne_halten", ({ args }) => {
        aufrufe.halten.push(args);
        return halten();
    });
    await mountWithCleanup(ListenSteuerung, { props: { listeId: 1, variante: "voll" } });
    await animationFrame();
    return { telefon, aufrufe };
}

function zustand() {
    return queryAll(WURZEL)[0]?.dataset.zustand;
}

async function naechster() {
    await click(".o_wb_voip_kampagne_naechster");
    await animationFrame();
}

/** Spielt das Ende des eigenen Anrufs wie der Telefon-Dienst ab (aktiv, angenommen, beendet). */
async function gespraechFuehren(telefon, { anrufId = 77, protokollId = 88 } = {}) {
    telefon.state.anruf = { id: anrufId, richtung: "ausgehend", nummer: NUMMER };
    telefon.bus.trigger("anruf-aktiv", { anrufId, eigenerTab: true });
    telefon.bus.trigger("anruf-angenommen", { anrufId });
    await animationFrame();
    telefon.state.anruf = null;
    telefon.bus.trigger("anruf-beendet", { anrufId, protokollId, eigenerTab: true, popup: false });
    await animationFrame();
}

function abschlussKnopf(code) {
    return `.o_wb_voip_kampagne_abschluss[data-code=${code}]`;
}

afterEach(() => {
    delete document.visibilityState;
});

test("preview_waehlt_erst_auf_klick", async () => {
    const { telefon, aufrufe } = await einhaengen();
    // Öffnen allein holt nichts (Holen erst, wenn der Agent frei ist)
    expect(aufrufe.holen).toBe(0);
    expect(zustand()).toBe("pause");
    await naechster();
    expect(aufrufe.holen).toBe(1);
    expect(zustand()).toBe("karte");
    expect(".o_wb_voip_kampagne_karte_name").toHaveText("Erika Muster");
    expect(telefon.gewaehlt).toEqual([]);
    await click(".o_wb_voip_kampagne_anrufen");
    await animationFrame();
    expect(telefon.gewaehlt.length).toBe(1);
    expect(zustand()).toBe("waehlt");
});

test("power_waehlt_sofort", async () => {
    const { telefon } = await einhaengen({
        listeDaten: liste({ modus: "power" }),
        karten: [karte({ modus: "power" })],
    });
    await naechster();
    expect(telefon.gewaehlt.map(([nummer]) => nummer)).toEqual([NUMMER]);
    expect(zustand()).toBe("waehlt");
});

test("waehlt_ohne_popup", async () => {
    const { telefon } = await einhaengen();
    await naechster();
    await click(".o_wb_voip_kampagne_anrufen");
    await animationFrame();
    expect(telefon.gewaehlt).toEqual([[NUMMER, { resModel: "crm.lead", resId: 5, popup: false }]]);
});

test("ergebnis_knoepfe_aus_liste", async () => {
    const { telefon, aufrufe } = await einhaengen();
    await naechster();
    await click(".o_wb_voip_kampagne_anrufen");
    await animationFrame();
    // Ein fremder Anruf beendet nichts
    telefon.bus.trigger("anruf-beendet", { anrufId: 5, protokollId: 6, eigenerTab: true, popup: false });
    await animationFrame();
    expect(zustand()).toBe("waehlt");
    await gespraechFuehren(telefon);
    expect(zustand()).toBe("ergebnis");
    expect(queryAllTexts(".o_wb_voip_kampagne_abschluss")).toEqual([
        "Not reached",
        "Callback",
        "Appointment",
        "No interest",
    ]);
    await click(".o_wb_voip_kampagne_notiz");
    await edit("Wants an offer");
    await animationFrame();
    // Freitext nie im Browser-Speicher
    expect(JSON.stringify({ ...window.localStorage })).not.toInclude("Wants an offer");
    await click(abschlussKnopf("kein_interesse"));
    await animationFrame();
    expect(aufrufe.ergebnis).toEqual([[[11], 4, 88, "Wants an offer", false, false]]);
    // Preview: danach Pause, der nächste kommt erst auf Klick
    expect(zustand()).toBe("pause");
    expect(aufrufe.holen).toBe(1);
});

test("wiedervorlage_braucht_termin", async () => {
    const { telefon, aufrufe } = await einhaengen();
    await naechster();
    await click(".o_wb_voip_kampagne_anrufen");
    await animationFrame();
    await gespraechFuehren(telefon);
    await click(abschlussKnopf("wiedervorlage"));
    await animationFrame();
    expect(aufrufe.ergebnis).toEqual([]);
    expect(".o_wb_voip_kampagne_hinweis").toHaveText("Please enter the callback date.");
    // Hoot-``edit`` kennt datetime-local nicht (valueAsDate): Wert setzen wie der Browser
    const feld = queryAll(".o_wb_voip_kampagne_termin")[0];
    feld.value = "2026-12-10T14:30";
    feld.dispatchEvent(new Event("input", { bubbles: true }));
    await animationFrame();
    await click(abschlussKnopf("wiedervorlage"));
    await animationFrame();
    expect(aufrufe.ergebnis.length).toBe(1);
    const termin = aufrufe.ergebnis[0][4];
    expect(termin).toBe(new Date("2026-12-10T14:30").toISOString());
});

test("countdown_waehlt_nach_ablauf", async () => {
    const { telefon, aufrufe } = await einhaengen({
        listeDaten: liste({ modus: "power" }),
        karten: [karte({ modus: "power" }), karte({ modus: "power", eintrag_id: 12, lead_id: 6 })],
    });
    await naechster();
    await gespraechFuehren(telefon);
    await click(abschlussKnopf("nicht_erreicht"));
    await animationFrame();
    // Nach der Buchung: nächster Lead geholt, Countdown der Nachbearbeitung läuft
    expect(aufrufe.holen).toBe(2);
    expect(zustand()).toBe("countdown");
    expect(".o_wb_voip_kampagne_rest").toHaveText("15");
    expect(telefon.gewaehlt.length).toBe(1);
    await advanceTime(14_000);
    await animationFrame();
    expect(telefon.gewaehlt.length).toBe(1);
    await advanceTime(1_000);
    await animationFrame();
    expect(telefon.gewaehlt.length).toBe(2);
    expect(telefon.gewaehlt[1][1]).toEqual({ resModel: "crm.lead", resId: 6, popup: false });
    expect(zustand()).toBe("waehlt");
});

async function imCountdown() {
    const welt = await einhaengen({
        listeDaten: liste({ modus: "power" }),
        karten: [karte({ modus: "power" }), karte({ modus: "power", eintrag_id: 12, lead_id: 6 })],
    });
    await naechster();
    await gespraechFuehren(welt.telefon);
    await click(abschlussKnopf("nicht_erreicht"));
    await animationFrame();
    expect(zustand()).toBe("countdown");
    return welt;
}

test("countdown_pause_bei_eingehend", async () => {
    const { telefon, aufrufe } = await imCountdown();
    // Eingehender fremder Anruf im Telefon-Tab
    telefon.state.anruf = { id: 99, richtung: "eingehend", nummer: "+49 30 1111" };
    telefon.bus.trigger("anruf-aktiv", { anrufId: 99, eigenerTab: true });
    await animationFrame();
    expect(zustand()).toBe("pause");
    // Der schon geholte Lead geht zurück, damit er nicht gesperrt bleibt
    expect(aufrufe.freigeben).toEqual([[[12]]]);
    await advanceTime(30_000);
    await animationFrame();
    expect(telefon.gewaehlt.length).toBe(1);
});

test("countdown_stoppt_bei_unload", async () => {
    const { telefon } = await imCountdown();
    window.dispatchEvent(new Event("beforeunload"));
    await animationFrame();
    expect(zustand()).toBe("pause");
    await advanceTime(30_000);
    await animationFrame();
    expect(telefon.gewaehlt.length).toBe(1);
});

test("countdown_stoppt_wenn_tab_versteckt", async () => {
    const { telefon } = await imCountdown();
    Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
    await animationFrame();
    expect(zustand()).toBe("pause");
    await advanceTime(30_000);
    await animationFrame();
    expect(telefon.gewaehlt.length).toBe(1);
});

test("countdown_skip_gibt_frei_und_jetzt_waehlt", async () => {
    const { telefon, aufrufe } = await imCountdown();
    await click(".o_wb_voip_kampagne_ueberspringen");
    await animationFrame();
    expect(aufrufe.freigeben).toEqual([[[12]]]);
    expect(aufrufe.holen).toBe(3);
    expect(zustand()).toBe("countdown");
    await click(".o_wb_voip_kampagne_jetzt");
    await animationFrame();
    expect(telefon.gewaehlt.length).toBe(2);
    expect(zustand()).toBe("waehlt");
});

test("termin_gesperrt_bis_pflichtfragen", async () => {
    const lauf = (pflichtOffen) => ({
        lauf_id: 70,
        beendet: false,
        schritt: {
            id: 1,
            name: "Start",
            text: "",
            ist_ende: false,
            abschluss_vorschlag: false,
            fragen: [],
            knoepfe: [],
        },
        einwaende: [],
        antworten_frueher: {},
        antworten_unlesbar: [],
        pflicht_offen: pflichtOffen,
        kann_zurueck: false,
    });
    onRpc("wb.voip.skript.lauf", "wb_voip_skript_starten", ({ args }) => {
        expect(args).toEqual([3, false, 5, false]);
        return lauf(["Smoker?"]);
    });
    onRpc("wb.voip.skript.lauf", "wb_voip_skript_weiter", () => lauf([]));
    // Lauf und Anruf verknüpft die Steuerung, sobald die Anruf-ID bekannt ist (Task 11)
    const { telefon, aufrufe } = await einhaengen({
        listeDaten: liste({ mit_skript: true }),
        karten: [karte({ skript_fassung_id: 3 })],
    });
    await naechster();
    expect(".o_wb_voip_skript_lauf").toHaveCount(1);
    await click(".o_wb_voip_kampagne_anrufen");
    await animationFrame();
    await gespraechFuehren(telefon);
    expect(abschlussKnopf("termin")).toHaveAttribute("disabled");
    expect(abschlussKnopf("nicht_erreicht")).not.toHaveAttribute("disabled");
    await click(".o_wb_voip_skript_weiter");
    await animationFrame();
    expect(abschlussKnopf("termin")).not.toHaveAttribute("disabled");
    await click(abschlussKnopf("termin"));
    await animationFrame();
    // Der Lauf geht mit in die Buchung
    expect(aufrufe.ergebnis).toEqual([[[11], 3, 88, "", false, 70]]);
});

test("skript_vorschlag_hebt_knopf_hervor", async () => {
    onRpc("wb.voip.skript.lauf", "wb_voip_skript_starten", () => ({
        lauf_id: 70,
        beendet: true,
        schritt: {
            id: 9,
            name: "End",
            text: "",
            ist_ende: true,
            abschluss_vorschlag: "kein_interesse",
            fragen: [],
            knoepfe: [],
        },
        einwaende: [],
        antworten_frueher: {},
        antworten_unlesbar: [],
        pflicht_offen: [],
        kann_zurueck: false,
    }));
    const { telefon, aufrufe } = await einhaengen({
        listeDaten: liste({ mit_skript: true }),
        karten: [karte({ skript_fassung_id: 3 })],
    });
    await naechster();
    await click(".o_wb_voip_kampagne_anrufen");
    await animationFrame();
    await gespraechFuehren(telefon);
    expect(".o_wb_voip_kampagne_vorschlag").toHaveCount(1);
    expect(abschlussKnopf("kein_interesse")).toHaveClass("o_wb_voip_kampagne_vorschlag");
    // Nur hervorgehoben, nie automatisch gebucht
    expect(aufrufe.ergebnis).toEqual([]);
    expect(zustand()).toBe("ergebnis");
});

test("leer_zeigt_grund_anrufzeit", async () => {
    const { telefon } = await einhaengen({ karten: [{ leer: true, grund: "anrufzeit" }] });
    await naechster();
    expect(zustand()).toBe("leer");
    expect(".o_wb_voip_kampagne_hinweis").toHaveText("Outside the call time of this list.");
    expect(telefon.gewaehlt).toEqual([]);
});

test("lizenz_abgelaufen_zeigt_hinweis", async () => {
    const { telefon } = await einhaengen({ karten: [makeServerError({ message: "License expired." })] });
    await naechster();
    expect(".o_wb_voip_kampagne_hinweis").toHaveText("License expired.");
    expect(zustand()).toBe("pause");
    expect(telefon.gewaehlt).toEqual([]);
});

test("arbeitsplatz_lizenz_abgelaufen_zeigt_hinweis", async () => {
    mockService("wb_voip_telefon", () => telefonAttrappe());
    onRpc(MODELL, "wb_voip_kampagne_listen", () => {
        throw makeServerError({ message: "License expired." });
    });
    await mountWithCleanup(Arbeitsplatz, { props: { action: {} } });
    await animationFrame();
    expect(".o_wb_voip_kampagne_arbeitsplatz_hinweis").toHaveText("License expired.");
    expect(WURZEL).toHaveCount(0);
});

test("halten_alle_vier_minuten", async () => {
    const { aufrufe } = await einhaengen();
    await naechster();
    expect(aufrufe.halten).toEqual([]);
    await advanceTime(HALTEN_MS);
    await animationFrame();
    expect(aufrufe.halten).toEqual([[[11]]]);
    // Nach dem Freigeben (Überspringen) nicht mehr
    await click(".o_wb_voip_kampagne_ueberspringen");
    await animationFrame();
    const bisher = aufrufe.halten.length;
    expect(zustand()).toBe("karte");
    // die nächste Karte hält selbst wieder, die alte nicht mehr
    await advanceTime(HALTEN_MS);
    await animationFrame();
    expect(aufrufe.halten.length).toBe(bisher + 1);
    expect(aufrufe.halten.at(-1)).toEqual([[11]]);
});

test("halten_fehler_zeigt_hinweis_ohne_auflegen", async () => {
    const telefon = telefonAttrappe();
    mockService("wb_voip_telefon", () => telefon);
    onRpc(MODELL, "wb_voip_kampagne_listen", () => [liste()]);
    onRpc(MODELL, "wb_voip_kampagne_holen", () => karte());
    // Die Prüfung vor dem Wählen (K54) besteht, erst das Halten im Gespräch scheitert
    let haltenAufrufe = 0;
    onRpc(MODELL, "wb_voip_kampagne_halten", () => {
        if (haltenAufrufe++ === 0) {
            return { anrufbar: true };
        }
        throw makeServerError({ message: "Lead no longer available." });
    });
    const ergebnis = [];
    onRpc(MODELL, "wb_voip_kampagne_ergebnis", ({ args }) => ergebnis.push(args));
    await mountWithCleanup(ListenSteuerung, { props: { listeId: 1, variante: "voll" } });
    await animationFrame();
    await naechster();
    await click(".o_wb_voip_kampagne_anrufen");
    await animationFrame();
    telefon.state.anruf = { id: 77, richtung: "ausgehend", nummer: NUMMER };
    telefon.bus.trigger("anruf-aktiv", { anrufId: 77, eigenerTab: true });
    telefon.bus.trigger("anruf-angenommen", { anrufId: 77 });
    await animationFrame();
    expect(zustand()).toBe("gespraech");
    await advanceTime(HALTEN_MS);
    await animationFrame();
    expect(".o_wb_voip_kampagne_hinweis").toHaveText("Lead no longer available.");
    // Gespräch läuft weiter, nichts gebucht, nicht aufgelegt
    expect(zustand()).toBe("gespraech");
    expect(telefon.aufgelegt).toBe(0);
    expect(ergebnis).toEqual([]);
});

test("arbeitsplatz_zeigt_vorschau_und_tageszahlen", async () => {
    mockService("wb_voip_telefon", () => telefonAttrappe());
    onRpc(MODELL, "wb_voip_kampagne_listen", () => [liste()]);
    onRpc(MODELL, "wb_voip_kampagne_vorschau", ({ args }) => {
        expect(args).toEqual([1]);
        return [
            { name: "Rückruf <b>Rudi</b>", grund: "wiedervorlage" },
            { name: "Erika", grund: "neu" },
        ];
    });
    onRpc(MODELL, "wb_voip_kampagne_tag", () => ({ anrufe: 12, erreicht: 5, dauer_s: 95 }));
    await mountWithCleanup(Arbeitsplatz, { props: { action: {} } });
    await animationFrame();
    expect(queryAllTexts(".o_wb_voip_kampagne_vorschau_name")).toEqual(["Rückruf <b>Rudi</b>", "Erika"]);
    expect(queryAllTexts(".o_wb_voip_kampagne_vorschau_grund")).toEqual(["Callback due", "New"]);
    expect(".o_wb_voip_kampagne_tag_anrufe").toHaveText("12");
    expect(".o_wb_voip_kampagne_tag_erreicht").toHaveText("5");
    expect(".o_wb_voip_kampagne_tag_dauer").toHaveText("1:35");
    expect(WURZEL).toHaveCount(1);
    expect(WURZEL).toHaveClass("o_wb_voip_kampagne_voll");
});

test("block_listeneintrag_zeigt_zustaendig", async () => {
    await mountWithCleanup(LayoutBloecke, {
        props: {
            layout: {
                id: 9,
                breite: "normal",
                bloecke: [
                    {
                        art: "listeneintrag",
                        titel: false,
                        spalte: "1",
                        anzahl: false,
                        text: false,
                        felder: [],
                        daten: [
                            { liste: "Herbst <i>2026</i>", zustand: "Callback", ansprechpartner: "Anna Agent" },
                            { liste: "Winter", zustand: "Open", ansprechpartner: false },
                            null,
                        ],
                    },
                ],
            },
            ort: "anrufer_fenster",
            anruf: { id: 10 },
        },
    });
    await animationFrame();
    expect(".o_wb_voip_kampagne_lb_eintrag").toHaveCount(2);
    expect(queryAllTexts(".o_wb_voip_kampagne_lb_liste")).toEqual(["Herbst <i>2026</i>", "Winter"]);
    expect(".o_wb_voip_kampagne_lb_eintrag i").toHaveCount(0);
    expect(queryAllTexts(".o_wb_voip_kampagne_lb_zustand")).toEqual(["Callback", "Open"]);
    expect(".o_wb_voip_kampagne_lb_ansprechpartner").toHaveCount(1);
    expect(".o_wb_voip_kampagne_lb_ansprechpartner").toHaveText("Contact person: Anna Agent");
});

test("anruf_beendet_ohne_aktiv_fuehrt_zum_ergebnis", async () => {
    const { telefon, aufrufe } = await einhaengen();
    await naechster();
    await click(".o_wb_voip_kampagne_anrufen");
    await animationFrame();
    expect(".o_wb_voip_kampagne_ohne_anruf").toHaveCount(1);
    // Besetzt vor dem Klingeln: der Dienst trägt die Server-ID ein, meldet aber nie „anruf-aktiv“
    telefon.state.anruf.id = 77;
    telefon.state.anruf = null;
    telefon.bus.trigger("anruf-beendet", { anrufId: 77, protokollId: 88, eigenerTab: true, popup: false });
    await animationFrame();
    expect(zustand()).toBe("ergebnis");
    await click(abschlussKnopf("nicht_erreicht"));
    await animationFrame();
    expect(aufrufe.ergebnis).toEqual([[[11], 1, 88, "", false, false]]);
});

test("ohne_anruf_knopf_nur_bis_der_anruf_bekannt_ist", async () => {
    const { telefon } = await einhaengen();
    await naechster();
    await click(".o_wb_voip_kampagne_anrufen");
    await animationFrame();
    expect(".o_wb_voip_kampagne_ohne_anruf").toHaveCount(1);
    telefon.state.anruf.id = 77;
    telefon.bus.trigger("anruf-aktiv", { anrufId: 77, eigenerTab: true });
    await animationFrame();
    expect(zustand()).toBe("waehlt");
    expect(".o_wb_voip_kampagne_ohne_anruf").toHaveCount(0);
});

test("aushaengen_waehrend_holen_gibt_frei", async () => {
    const telefon = telefonAttrappe();
    mockService("wb_voip_telefon", () => telefon);
    const holen = new Deferred();
    const aufrufe = { freigeben: [], halten: 0 };
    onRpc(MODELL, "wb_voip_kampagne_listen", () => [liste({ modus: "power" })]);
    onRpc(MODELL, "wb_voip_kampagne_holen", () => holen);
    onRpc(MODELL, "wb_voip_kampagne_freigeben", ({ args }) => {
        aufrufe.freigeben.push(args);
        return true;
    });
    onRpc(MODELL, "wb_voip_kampagne_halten", () => {
        aufrufe.halten++;
        return { anrufbar: true };
    });
    class Rahmen extends Component {
        static components = { ListenSteuerung };
        static props = {};
        static template = xml`<ListenSteuerung t-if="state.an" listeId="1" variante="'voll'"/>`;
        setup() {
            this.state = useState({ an: true });
        }
    }
    const rahmen = await mountWithCleanup(Rahmen);
    await animationFrame();
    await click(".o_wb_voip_kampagne_naechster");
    await animationFrame();
    rahmen.state.an = false;
    await animationFrame();
    expect(WURZEL).toHaveCount(0);
    holen.resolve(karte({ modus: "power" }));
    await animationFrame();
    await advanceTime(HALTEN_MS + 30_000);
    await animationFrame();
    expect(telefon.gewaehlt).toEqual([]);
    expect(aufrufe.halten).toBe(0);
    expect(aufrufe.freigeben).toEqual([[[11]]]);
});

test("aushaengen_im_countdown_gibt_frei", async () => {
    const telefon = telefonAttrappe();
    mockService("wb_voip_telefon", () => telefon);
    const freigeben = [];
    onRpc(MODELL, "wb_voip_kampagne_listen", () => [liste({ modus: "power" })]);
    onRpc(MODELL, "wb_voip_kampagne_holen", () => karte({ modus: "power", eintrag_id: 12, lead_id: 6 }));
    onRpc(MODELL, "wb_voip_kampagne_halten", () => ({ anrufbar: true }));
    onRpc(MODELL, "wb_voip_kampagne_ergebnis", () => ({ ok: true, naechster_in_s: 15 }));
    onRpc(MODELL, "wb_voip_kampagne_freigeben", ({ args }) => {
        freigeben.push(args);
        return true;
    });
    class Rahmen extends Component {
        static components = { ListenSteuerung };
        static props = {};
        static template = xml`<ListenSteuerung t-if="state.an" listeId="1" variante="'voll'"/>`;
        setup() {
            this.state = useState({ an: true });
        }
    }
    const rahmen = await mountWithCleanup(Rahmen);
    await animationFrame();
    await naechster();
    await gespraechFuehren(telefon);
    await click(abschlussKnopf("nicht_erreicht"));
    await animationFrame();
    expect(zustand()).toBe("countdown");
    rahmen.state.an = false;
    await animationFrame();
    await advanceTime(30_000);
    await animationFrame();
    expect(freigeben).toEqual([[[12]]]);
    expect(telefon.gewaehlt.length).toBe(1);
});

test("verlassen_im_gespraech_fragt_nach", async () => {
    const telefon = telefonAttrappe();
    mockService("wb_voip_telefon", () => telefon);
    const dialoge = [];
    let antwort = false;
    mockService("dialog", {
        add(_komponente, props) {
            dialoge.push(props.title);
            if (antwort) {
                props.confirm();
            } else {
                props.cancel();
            }
            return () => {};
        },
    });
    onRpc(MODELL, "wb_voip_kampagne_listen", () => [liste()]);
    onRpc(MODELL, "wb_voip_kampagne_vorschau", () => []);
    onRpc(MODELL, "wb_voip_kampagne_tag", () => ({ anrufe: 0, erreicht: 0, dauer_s: 0 }));
    onRpc(MODELL, "wb_voip_kampagne_holen", () => karte());
    onRpc(MODELL, "wb_voip_kampagne_halten", () => ({ anrufbar: true }));
    const arbeitsplatz = await mountWithCleanup(Arbeitsplatz, { props: { action: {} } });
    await animationFrame();
    // Ohne Anruf: verlassen ohne Rückfrage
    expect(await arbeitsplatz.verlassenErlaubt()).toBe(true);
    await naechster();
    await click(".o_wb_voip_kampagne_anrufen");
    await animationFrame();
    telefon.state.anruf.id = 77;
    telefon.bus.trigger("anruf-aktiv", { anrufId: 77, eigenerTab: true });
    telefon.bus.trigger("anruf-angenommen", { anrufId: 77 });
    await animationFrame();
    expect(zustand()).toBe("gespraech");
    expect(dialoge).toEqual([]);
    expect(await arbeitsplatz.verlassenErlaubt()).toBe(false);
    antwort = true;
    expect(await arbeitsplatz.verlassenErlaubt()).toBe(true);
    expect(dialoge.length).toBe(2);
    // Seite schließen: der Browser fragt nach
    const ereignis = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(ereignis);
    expect(ereignis.defaultPrevented).toBe(true);
    expect(zustand()).toBe("gespraech");
});

test("countdown_startet_nicht_bei_laufendem_anruf", async () => {
    const { telefon, aufrufe } = await einhaengen({
        listeDaten: liste({ modus: "power" }),
        karten: [karte({ modus: "power" }), karte({ modus: "power", eintrag_id: 12, lead_id: 6 })],
    });
    await naechster();
    await gespraechFuehren(telefon);
    // Während des Buchens klingelt ein eingehender Anruf
    telefon.state.anruf = { id: 99, richtung: "eingehend", nummer: "+49 30 1111" };
    await click(abschlussKnopf("nicht_erreicht"));
    await animationFrame();
    expect(zustand()).toBe("pause");
    expect(aufrufe.freigeben).toEqual([[[12]]]);
    await advanceTime(30_000);
    await animationFrame();
    expect(telefon.gewaehlt.length).toBe(1);
});

test("halten_fehler_im_countdown_stoppt", async () => {
    let haltenAufrufe = 0;
    const { telefon } = await einhaengen({
        listeDaten: liste({ modus: "power" }),
        karten: [karte({ modus: "power" }), karte({ modus: "power", eintrag_id: 12, lead_id: 6 })],
        nachbearbeitung: 300,
        // Die Prüfung vor dem ersten Wählen (K54) besteht, erst das Halten im Countdown scheitert
        halten: () => {
            if (haltenAufrufe++ === 0) {
                return { anrufbar: true };
            }
            throw makeServerError({ message: "Lead no longer available." });
        },
    });
    await naechster();
    await gespraechFuehren(telefon);
    await click(abschlussKnopf("nicht_erreicht"));
    await animationFrame();
    expect(zustand()).toBe("countdown");
    await advanceTime(HALTEN_MS);
    await animationFrame();
    expect(zustand()).toBe("karte");
    expect(".o_wb_voip_kampagne_hinweis").toHaveText("Lead no longer available.");
    expect(".o_wb_voip_kampagne_anrufen").toHaveAttribute("disabled");
    await advanceTime(120_000);
    await animationFrame();
    expect(telefon.gewaehlt.length).toBe(1);
});

// --- K54: Prüfung beim Server unmittelbar vor dem Wählen -----------------------------------------

test("vor_waehlen_halten_nicht_anrufbar_waehlt_nicht", async () => {
    const { telefon, aufrufe } = await einhaengen({ halten: () => ({ bis: false, anrufbar: false }) });
    await naechster();
    await click(".o_wb_voip_kampagne_anrufen");
    await animationFrame();
    expect(aufrufe.halten).toEqual([[[11]]]);
    expect(telefon.gewaehlt).toEqual([]);
    expect(zustand()).toBe("karte");
    expect(".o_wb_voip_kampagne_hinweis").toHaveText("This lead may no longer be called.");
    expect(".o_wb_voip_kampagne_anrufen").toHaveAttribute("disabled");
});

test("vor_waehlen_halten_fehler_waehlt_nicht", async () => {
    const { telefon, aufrufe } = await einhaengen({
        listeDaten: liste({ modus: "power" }),
        karten: [karte({ modus: "power" })],
        halten: () => {
            throw makeServerError({ message: "Lead no longer available." });
        },
    });
    // Power: „Next“ wählt sofort, aber erst nach der Prüfung
    await naechster();
    await animationFrame();
    expect(aufrufe.halten.length).toBe(1);
    expect(telefon.gewaehlt).toEqual([]);
    expect(zustand()).toBe("karte");
    expect(".o_wb_voip_kampagne_hinweis").toHaveText("Lead no longer available.");
});

test("vor_waehlen_laufender_anruf_waehlt_nicht", async () => {
    const { telefon, aufrufe } = await einhaengen();
    await naechster();
    // Eingehender Anruf läuft schon
    telefon.state.anruf = { id: 99, richtung: "eingehend", nummer: "+49 30 1111" };
    await click(".o_wb_voip_kampagne_anrufen");
    await animationFrame();
    expect(telefon.gewaehlt).toEqual([]);
    expect(aufrufe.halten).toEqual([]);
    expect(zustand()).toBe("karte");
    expect(".o_wb_voip_kampagne_hinweis").toHaveText("Another call is running. Please finish it first.");
});

test("countdown_jetzt_prueft_vor_waehlen", async () => {
    let aufruf = 0;
    const { telefon, aufrufe } = await einhaengen({
        listeDaten: liste({ modus: "power" }),
        karten: [karte({ modus: "power" }), karte({ modus: "power", eintrag_id: 12, lead_id: 6 })],
        nachbearbeitung: 300,
        // erste Wahl erlaubt, danach ist der Lead nicht mehr anrufbar (z. B. Sperrliste)
        halten: () => ({ anrufbar: aufruf++ === 0 }),
    });
    await naechster();
    expect(telefon.gewaehlt.length).toBe(1);
    await gespraechFuehren(telefon);
    await click(abschlussKnopf("nicht_erreicht"));
    await animationFrame();
    expect(zustand()).toBe("countdown");
    await click(".o_wb_voip_kampagne_jetzt");
    await animationFrame();
    expect(aufrufe.halten.at(-1)).toEqual([[12]]);
    expect(telefon.gewaehlt.length).toBe(1);
    expect(zustand()).toBe("karte");
});

test("countdown_ablauf_prueft_vor_waehlen", async () => {
    let aufruf = 0;
    const { telefon } = await einhaengen({
        listeDaten: liste({ modus: "power" }),
        karten: [karte({ modus: "power" }), karte({ modus: "power", eintrag_id: 12, lead_id: 6 })],
        halten: () => {
            if (aufruf++ === 0) {
                return { anrufbar: true };
            }
            throw makeServerError({ message: "Lead no longer available." });
        },
    });
    await naechster();
    await gespraechFuehren(telefon);
    await click(abschlussKnopf("nicht_erreicht"));
    await animationFrame();
    expect(zustand()).toBe("countdown");
    await advanceTime(15_000);
    await animationFrame();
    expect(telefon.gewaehlt.length).toBe(1);
    expect(zustand()).toBe("karte");
    expect(".o_wb_voip_kampagne_hinweis").toHaveText("Lead no longer available.");
});
