import { afterEach, describe, expect, test } from "@odoo/hoot";
import { click, queryAll } from "@odoo/hoot-dom";
import { advanceTime, animationFrame } from "@odoo/hoot-mock";
import { Component, EventBus, reactive, useState, xml } from "@odoo/owl";
import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import {
    getService,
    makeMockEnv,
    mockService,
    mountWithCleanup,
    onRpc,
    patchWithCleanup,
} from "@web/../tests/web_test_helpers";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { session } from "@web/session";

import { Anrufansicht } from "@wb_voip/softphone/anrufansicht";
import { Softphone } from "@wb_voip/softphone/softphone";
import { einstieg } from "@wb_voip_kampagne/einstieg/einstieg";
import { VorgangLeiste } from "@wb_voip_kampagne/leiste/vorgang_leiste";
import { REITER } from "@wb_voip_kampagne/reiter/listen_reiter";
import { ListenSteuerung } from "@wb_voip_kampagne/steuerung/listen_steuerung";

describe.current.tags("desktop");

defineMailModels();

const MODELL = "wb.voip.kampagne.eintrag";
const WURZEL = ".o_wb_voip_kampagne_steuerung";
const NUMMER = "+49 170 1234567";
const GRUPPE = "wb_voip_kampagne.group_agent";

const ABSCHLUESSE = [
    { id: 1, name: "Not reached", code: "nicht_erreicht", folge: "topf", braucht_pflichtfragen: false },
    { id: 4, name: "No interest", code: "kein_interesse", folge: "verloren", braucht_pflichtfragen: false },
];

function liste(extra = {}) {
    return { id: 1, name: "Herbst", modus: "preview", offen: 3, gesperrt: 0, mit_skript: false,
        abschluesse: ABSCHLUESSE, ...extra };
}

function karte(extra = {}) {
    return {
        eintrag_id: 11,
        lead_id: 5,
        name: "Solar Erika",
        partner_name: "Erika Muster",
        nummer: NUMMER,
        quelle: false,
        kampagne: "Herbst",
        einwilligung: { art: "ausdruecklich", datum: false, text: false },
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
function telefonAttrappe() {
    const telefon = {
        state: reactive({ status: "verbunden", anruf: null, fehler: null }),
        bus: new EventBus(),
        uhr: {
            jetzt: () => Date.now(),
            setTimeout: (f, ms) => setTimeout(f, ms),
            clearTimeout: (id) => clearTimeout(id),
        },
        gewaehlt: [],
        waehlen(nummer, optionen) {
            telefon.gewaehlt.push([nummer, optionen]);
            telefon.state.anruf = { id: false, richtung: "ausgehend", nummer };
            return Promise.resolve(true);
        },
        neuVerbinden: async () => {},
    };
    return telefon;
}

/** RPCs der Steuerung; ``holen`` liefert der Reihe nach die Antworten aus ``karten``. */
function rpcs({ listeDaten = liste(), karten = [karte()], nachbearbeitung = 15 } = {}) {
    const aufrufe = { holen: 0, freigeben: [], ergebnis: [], leiste: [] };
    const rest = [...karten];
    onRpc(MODELL, "wb_voip_kampagne_listen", () => [listeDaten]);
    onRpc(MODELL, "wb_voip_kampagne_holen", () => {
        aufrufe.holen++;
        return rest.length > 1 ? rest.shift() : rest[0];
    });
    onRpc(MODELL, "wb_voip_kampagne_freigeben", ({ args }) => {
        aufrufe.freigeben.push(args);
        return true;
    });
    onRpc(MODELL, "wb_voip_kampagne_ergebnis", ({ args }) => {
        aufrufe.ergebnis.push(args);
        return { ok: true, naechster_in_s: listeDaten.modus === "power" ? nachbearbeitung : null };
    });
    onRpc(MODELL, "wb_voip_kampagne_halten", () => ({ anrufbar: true }));
    onRpc(MODELL, "wb_voip_kampagne_vorschau", () => {
        expect.step("vorschau");
        return [{ name: "Erika", grund: "neu" }];
    });
    return aufrufe;
}

function zustand() {
    return queryAll(WURZEL)[0]?.dataset.zustand;
}

/** Spielt den eigenen Anruf wie der Telefon-Dienst ab (aktiv, angenommen, beendet). */
async function gespraechFuehren(telefon, { anrufId = 77, protokollId = 88 } = {}) {
    telefon.state.anruf = { id: anrufId, richtung: "ausgehend", nummer: NUMMER };
    telefon.bus.trigger("anruf-aktiv", { anrufId, eigenerTab: true });
    telefon.bus.trigger("anruf-angenommen", { anrufId });
    await animationFrame();
    telefon.state.anruf = null;
    telefon.bus.trigger("anruf-beendet", { anrufId, protokollId, eigenerTab: true, popup: false });
    await animationFrame();
}

afterEach(() => {
    registry.category("wb_voip_reiter").remove(REITER);
});

// --- Variante B: Softphone-Reiter ------------------------------------------------------------

const ANRUFANSICHT = xml`<div class="o_test_anrufansicht">Call</div>`;

function softphoneVorbereiten({ agent }) {
    patchWithCleanup(session, { wb_voip_aktiv: true, wb_voip_kampagne_variante: "reiter" });
    patchWithCleanup(user, {
        hasGroup: (gruppe) => {
            expect.step(`hasGroup ${gruppe}`);
            return Promise.resolve(agent && gruppe === GRUPPE);
        },
    });
    // Die Anrufansicht des Kerns braucht den echten Telefon-Dienst; hier zählt nur, dass sie da ist
    patchWithCleanup(Anrufansicht.prototype, { setup() {} });
    patchWithCleanup(Anrufansicht, { template: ANRUFANSICHT });
    onRpc("wb.voip.anruf", "wb_voip_verpasst_zaehler", () => 0);
    const telefon = telefonAttrappe();
    mockService("wb_voip_telefon", () => telefon);
    return telefon;
}

test("reiter_nur_fuer_agenten", async () => {
    softphoneVorbereiten({ agent: false });
    await mountWithCleanup(Softphone, { noMainContainer: true });
    await animationFrame();
    expect.verifySteps([`hasGroup ${GRUPPE}`]);
    expect(".o_wb_voip_reiter button:contains(Lists)").toHaveCount(0);
    expect(registry.category("wb_voip_reiter").contains(REITER)).toBe(false);
});

test("reiter_nur_bei_variante_reiter", async () => {
    softphoneVorbereiten({ agent: true });
    patchWithCleanup(session, { wb_voip_kampagne_variante: "voll" });
    await mountWithCleanup(Softphone, { noMainContainer: true });
    await animationFrame();
    // Andere Variante: keine Gruppenprüfung, kein Reiter
    expect.verifySteps([]);
    expect(".o_wb_voip_reiter button:contains(Lists)").toHaveCount(0);
});

test("reiter_fuer_agenten_kompakt_und_bleibt_im_gespraech", async () => {
    const telefon = softphoneVorbereiten({ agent: true });
    const aufrufe = rpcs();
    await mountWithCleanup(Softphone, { noMainContainer: true });
    await animationFrame();
    expect.verifySteps([`hasGroup ${GRUPPE}`]);
    await click(".o_wb_voip_reiter button:contains(Lists)");
    await animationFrame();
    expect(WURZEL).toHaveClass("o_wb_voip_kampagne_reiter");
    // Vorschau eingeklappt und erst beim Aufklappen geladen
    expect(".o_wb_voip_kampagne_vorschau").not.toHaveAttribute("open");
    expect.verifySteps([]);
    await click(".o_wb_voip_kampagne_naechster");
    await animationFrame();
    expect(zustand()).toBe("karte");
    await click(".o_wb_voip_kampagne_anrufen");
    await animationFrame();
    // Anruf läuft: Anrufansicht oben, die Steuerung bleibt eingehängt (gleiche Instanz, kein Freigeben)
    expect(".o_test_anrufansicht").toHaveCount(1);
    expect(".o_wb_voip_reiter").toHaveCount(0);
    expect(zustand()).toBe("waehlt");
    await gespraechFuehren(telefon);
    expect(zustand()).toBe("ergebnis");
    expect(aufrufe.freigeben).toEqual([]);
    await click(".o_wb_voip_kampagne_abschluss[data-code=nicht_erreicht]");
    await animationFrame();
    expect(aufrufe.ergebnis).toEqual([[[11], 1, 88, "", false, false]]);
    expect(zustand()).toBe("pause");
});

test("reiter_wechsel_im_ergebnis_fragt_nach", async () => {
    const telefon = softphoneVorbereiten({ agent: true });
    const dialoge = [];
    mockService("dialog", {
        add(_komponente, props) {
            dialoge.push(props.title);
            props.cancel();
            return () => {};
        },
    });
    rpcs();
    await mountWithCleanup(Softphone, { noMainContainer: true });
    await animationFrame();
    expect.verifySteps([`hasGroup ${GRUPPE}`]);
    await click(".o_wb_voip_reiter button:contains(Lists)");
    await animationFrame();
    await click(".o_wb_voip_kampagne_naechster");
    await animationFrame();
    await click(".o_wb_voip_kampagne_anrufen");
    await animationFrame();
    await gespraechFuehren(telefon);
    expect(zustand()).toBe("ergebnis");
    await click(".o_wb_voip_reiter button:contains(Calls)");
    await animationFrame();
    expect(dialoge).toEqual(["Leave the call list?"]);
    expect(zustand()).toBe("ergebnis");
});

// --- Variante C: Leiste am Vorgang -----------------------------------------------------------

/** Rahmen wie das Formular: die Leiste je Datensatz (Öffnen eines anderen Vorgangs ersetzt sie). */
class Formular extends Component {
    static components = { VorgangLeiste };
    static props = {};
    static template = xml`<VorgangLeiste t-if="state.an" t-key="state.resId" record="{ resId: state.resId }"/>`;
    setup() {
        this.state = useState({ resId: 5, an: true });
    }
}

function leisteVorbereiten({ antwort = { liste_id: 1, gesperrt: true } } = {}) {
    patchWithCleanup(session, { wb_voip_kampagne_variante: "leiste" });
    const telefon = telefonAttrappe();
    mockService("wb_voip_telefon", () => telefon);
    const geoeffnet = [];
    mockService("action", {
        doAction(aktion, optionen) {
            geoeffnet.push([aktion, optionen]);
            return Promise.resolve(true);
        },
    });
    onRpc("crm.lead", "wb_voip_kampagne_leiste", ({ args }) => {
        expect.step(`leiste ${args[0]}`);
        return typeof antwort === "function" ? antwort(args[0]) : antwort;
    });
    return { telefon, geoeffnet };
}

test("leiste_nur_bei_eigener_sperre", async () => {
    leisteVorbereiten({ antwort: (leadId) => (leadId === 5 ? { liste_id: 1, gesperrt: true } : false) });
    const aufrufe = rpcs();
    const formular = await mountWithCleanup(Formular);
    await animationFrame();
    // Eigene Sperre: Leiste da, die Sperre wird gleich übernommen (Holen liefert sie wieder, K11)
    expect.verifySteps(["leiste 5"]);
    expect(WURZEL).toHaveClass("o_wb_voip_kampagne_leiste");
    expect(aufrufe.holen).toBe(1);
    expect(zustand()).toBe("karte");
    // Fremder oder nicht eigener Vorgang: Server sagt nichts, keine Leiste, kein Holen
    formular.state.resId = 7;
    await animationFrame();
    await animationFrame();
    expect.verifySteps(["leiste 7"]);
    expect(WURZEL).toHaveCount(0);
    expect(aufrufe.holen).toBe(1);
    // Die beim Verlassen offene Karte des ersten Vorgangs ging zurück
    expect(aufrufe.freigeben).toEqual([[[11]]]);
});

/** Rahmen wie das Formular beim Blättern: dieselbe Leiste bekommt einen anderen Datensatz. */
class BlaetterFormular extends Component {
    static components = { VorgangLeiste };
    static props = {};
    static template = xml`<VorgangLeiste record="{ resId: state.resId }"/>`;
    setup() {
        this.state = useState({ resId: 5 });
    }
}

test("leiste_blaettern_in_karte_laedt_neu", async () => {
    leisteVorbereiten();
    const aufrufe = rpcs({ karten: [karte(), karte({ eintrag_id: 13, lead_id: 7, partner_name: "Max Muster" })] });
    const formular = await mountWithCleanup(BlaetterFormular);
    await animationFrame();
    expect.verifySteps(["leiste 5"]);
    expect(zustand()).toBe("karte");
    // Blättern ohne Anruf: Leiste prüft den neuen Vorgang, die eigene Karte des alten geht zurück
    formular.state.resId = 7;
    await animationFrame();
    await animationFrame();
    expect.verifySteps(["leiste 7"]);
    expect(zustand()).toBe("karte");
    expect(".o_wb_voip_kampagne_karte_name").toHaveText("Max Muster");
    expect(aufrufe.holen).toBe(2);
    // Nur die eigene Karte des verlassenen Vorgangs, nie die neue
    expect(aufrufe.freigeben).toEqual([[[11]]]);
});

test("leiste_blaettern_im_gespraech_bleibt", async () => {
    const { telefon } = leisteVorbereiten();
    const aufrufe = rpcs();
    const formular = await mountWithCleanup(BlaetterFormular);
    await animationFrame();
    expect.verifySteps(["leiste 5"]);
    await click(".o_wb_voip_kampagne_anrufen");
    await animationFrame();
    telefon.state.anruf = { id: 77, richtung: "ausgehend", nummer: NUMMER };
    telefon.bus.trigger("anruf-aktiv", { anrufId: 77, eigenerTab: true });
    telefon.bus.trigger("anruf-angenommen", { anrufId: 77 });
    await animationFrame();
    expect(zustand()).toBe("gespraech");
    // Blättern im Gespräch: Leiste und Steuerung bleiben, nichts geprüft, nichts freigegeben
    formular.state.resId = 7;
    await animationFrame();
    await animationFrame();
    expect.verifySteps([]);
    expect(zustand()).toBe("gespraech");
    expect(".o_wb_voip_kampagne_karte_name").toHaveText("Erika Muster");
    expect(aufrufe.freigeben).toEqual([]);
    // Nach dem Buchen gilt wieder der Datensatz des Formulars
    telefon.state.anruf = null;
    telefon.bus.trigger("anruf-beendet", { anrufId: 77, protokollId: 88, eigenerTab: true, popup: false });
    await animationFrame();
    await click(".o_wb_voip_kampagne_abschluss[data-code=nicht_erreicht]");
    await animationFrame();
    await animationFrame();
    expect(aufrufe.ergebnis).toEqual([[[11], 1, 88, "", false, false]]);
    expect.verifySteps(["leiste 7"]);
});

test("leiste_nur_mit_variante_leiste", async () => {
    leisteVorbereiten();
    patchWithCleanup(session, { wb_voip_kampagne_variante: "voll" });
    const aufrufe = rpcs();
    await mountWithCleanup(Formular);
    await animationFrame();
    expect.verifySteps([]);
    expect(WURZEL).toHaveCount(0);
    expect(aufrufe.holen).toBe(0);
});

test("leiste_next_oeffnet_naechsten_vorgang", async () => {
    const { telefon, geoeffnet } = leisteVorbereiten();
    const aufrufe = rpcs({
        karten: [karte(), karte({ eintrag_id: 12, lead_id: 6, partner_name: "Max Muster" }),
            karte({ eintrag_id: 12, lead_id: 6, partner_name: "Max Muster" })],
    });
    const formular = await mountWithCleanup(Formular);
    await animationFrame();
    expect.verifySteps(["leiste 5"]);
    await click(".o_wb_voip_kampagne_anrufen");
    await animationFrame();
    await gespraechFuehren(telefon);
    await click(".o_wb_voip_kampagne_abschluss[data-code=nicht_erreicht]");
    await animationFrame();
    expect(zustand()).toBe("pause");
    await click(".o_wb_voip_kampagne_naechster");
    await animationFrame();
    // Der nächste Lead gehört zu Vorgang 6: im selben Formular öffnen, hier nicht zeigen
    expect(geoeffnet).toEqual([
        [
            { type: "ir.actions.act_window", res_model: "crm.lead", res_id: 6, views: [[false, "form"]],
                target: "current" },
            { stackPosition: "replaceCurrentAction" },
        ],
    ]);
    expect(".o_wb_voip_kampagne_karte").toHaveCount(0);
    // Das Formular wechselt (alte Leiste aus, neue ein): die neue Sperre wird nie freigegeben
    formular.state.resId = 6;
    await animationFrame();
    await animationFrame();
    expect.verifySteps(["leiste 6"]);
    expect(zustand()).toBe("karte");
    expect(".o_wb_voip_kampagne_karte_name").toHaveText("Max Muster");
    expect(aufrufe.holen).toBe(3);
    expect(aufrufe.freigeben).toEqual([]);
});

test("leiste_power_uebergabe_mit_countdown", async () => {
    const { telefon, geoeffnet } = leisteVorbereiten();
    const power = { modus: "power" };
    const aufrufe = rpcs({
        listeDaten: liste(power),
        karten: [karte(power), karte({ ...power, eintrag_id: 12, lead_id: 6 }),
            karte({ ...power, eintrag_id: 12, lead_id: 6 })],
    });
    const formular = await mountWithCleanup(Formular);
    await animationFrame();
    expect.verifySteps(["leiste 5"]);
    // Übernommene Sperre: erst auf Klick wählen (kein Countdown ohne Übergabe)
    expect(zustand()).toBe("karte");
    await click(".o_wb_voip_kampagne_anrufen");
    await animationFrame();
    await gespraechFuehren(telefon);
    await click(".o_wb_voip_kampagne_abschluss[data-code=nicht_erreicht]");
    await animationFrame();
    expect(geoeffnet.map(([aktion]) => aktion.res_id)).toEqual([6]);
    formular.state.resId = 6;
    await animationFrame();
    await animationFrame();
    expect.verifySteps(["leiste 6"]);
    // Countdown geht im neuen Formular weiter, danach wird gewählt
    expect(zustand()).toBe("countdown");
    expect(".o_wb_voip_kampagne_rest").toHaveText("15");
    await advanceTime(15_000);
    await animationFrame();
    expect(telefon.gewaehlt.map(([, optionen]) => optionen.resId)).toEqual([5, 6]);
    expect(aufrufe.freigeben).toEqual([]);
});

test("leiste_verlassen_im_gespraech_fragt_nach", async () => {
    const { telefon } = leisteVorbereiten();
    rpcs();
    const dialoge = [];
    mockService("dialog", {
        add(_komponente, props) {
            dialoge.push(props.title);
            props.cancel();
            return () => {};
        },
    });
    let leiste;
    patchWithCleanup(VorgangLeiste.prototype, {
        setup() {
            super.setup(...arguments);
            leiste = this;
        },
    });
    await mountWithCleanup(Formular);
    await animationFrame();
    expect(leiste.verlassenErlaubt()).toBe(true);
    await click(".o_wb_voip_kampagne_anrufen");
    await animationFrame();
    telefon.state.anruf.id = 77;
    telefon.bus.trigger("anruf-aktiv", { anrufId: 77, eigenerTab: true });
    await animationFrame();
    expect(await leiste.verlassenErlaubt()).toBe(false);
    expect(dialoge).toEqual(["Leave the call list?"]);
    expect.verifySteps(["leiste 5"]);
});

// --- Menü „Call lists“ -----------------------------------------------------------------------

test("einstieg_je_variante", async () => {
    const hinweise = [];
    mockService("notification", { add: (text) => hinweise.push(text) });
    const antworten = [
        { variante: "voll", lead_id: false },
        { variante: "reiter", lead_id: false },
        { variante: "reiter", lead_id: false },
        { variante: "leiste", lead_id: 9 },
        { variante: "leiste", lead_id: false },
        new Error("License missing"),
    ];
    onRpc("res.users", "wb_voip_kampagne_einstieg", () => {
        const antwort = antworten.shift();
        if (antwort instanceof Error) {
            throw antwort;
        }
        return antwort;
    });
    const env = await makeMockEnv();
    expect(await einstieg(env)).toBe("wb_voip_kampagne.arbeitsplatz_action");
    // Reiter fehlt (kein Agent, Telefon aus): Vollbild mit Hinweis
    expect(await einstieg(env)).toBe("wb_voip_kampagne.arbeitsplatz_action");
    expect(hinweise.at(-1)).toInclude("softphone tab is not available");
    registry.category("wb_voip_reiter").add(REITER, { titel: "Lists", Component, sequence: 28 });
    expect(await einstieg(env)).toBe(undefined);
    const softphone = getService("wb_voip_softphone").state;
    expect([softphone.offen, softphone.reiter]).toEqual([true, REITER]);
    expect(await einstieg(env)).toEqual({
        type: "ir.actions.act_window",
        res_model: "crm.lead",
        res_id: 9,
        views: [[false, "form"]],
        target: "current",
    });
    expect(await einstieg(env)).toBe(undefined);
    expect(hinweise.at(-1)).toBe("No lead available right now.");
    // Fehler (z. B. ohne Lizenz): Vollbild mit Hinweis, das den Grund selbst zeigt
    expect(await einstieg(env)).toBe("wb_voip_kampagne.arbeitsplatz_action");
    expect(hinweise.at(-1)).toInclude("could not be opened");
});

// --- Skript-Lauf: Verknüpfung erst beim Buchen (K45) --------------------------------------------

test("skript_lauf_geht_mit_dem_ergebnis", async () => {
    const telefon = telefonAttrappe();
    mockService("wb_voip_telefon", () => telefon);
    onRpc("wb.voip.skript.lauf", "wb_voip_skript_starten", () => {
        expect.step("wb_voip_skript_starten");
        return LAUF_ZUSTAND;
    });
    const LAUF_ZUSTAND = {
        lauf_id: 70,
        beendet: false,
        schritt: { id: 1, name: "Start", text: "", ist_ende: false, abschluss_vorschlag: false, fragen: [],
            knoepfe: [] },
        einwaende: [],
        antworten_frueher: {},
        antworten_unlesbar: [],
        pflicht_offen: [],
        kann_zurueck: false,
    };
    // Früher verknüpfte der Client den Lauf beim Wählen; das darf nicht mehr vorkommen
    onRpc("wb.voip.skript.lauf", "wb_voip_kampagne_anruf_setzen", () => {
        expect.step("wb_voip_kampagne_anruf_setzen");
        return true;
    });
    const aufrufe = rpcs({ listeDaten: liste({ mit_skript: true }), karten: [karte({ skript_fassung_id: 3 })] });
    await mountWithCleanup(ListenSteuerung, { props: { listeId: 1, variante: "voll" } });
    await animationFrame();
    await click(".o_wb_voip_kampagne_naechster");
    await animationFrame();
    expect(".o_wb_voip_skript_lauf").toHaveCount(1);
    expect.verifySteps(["wb_voip_skript_starten"]);
    await click(".o_wb_voip_kampagne_anrufen");
    await animationFrame();
    await gespraechFuehren(telefon);
    // Während und nach dem Anruf: kein weiterer Aufruf am Lauf (er bliebe sonst nicht offen)
    expect.verifySteps([]);
    await click(".o_wb_voip_kampagne_abschluss[data-code=nicht_erreicht]");
    await animationFrame();
    // Lauf und Protokoll gehen mit dem Ergebnis an den Server, der verknüpft und beendet
    expect(aufrufe.ergebnis).toEqual([[[11], 1, 88, "", false, 70]]);
    expect.verifySteps([]);
});
