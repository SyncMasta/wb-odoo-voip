import { afterEach, beforeEach, describe, expect, test } from "@odoo/hoot";
import { translatedTerms, translationLoaded } from "@web/core/l10n/translation";

import { TelefonBefehle, BEFEHLE } from "@wb_voip/dienste/telefon_befehle";
import { TelefonDienst } from "@wb_voip/dienste/telefon_dienst";

import {
    FakeAgentFabrik,
    FakeKanalNetz,
    FakeKlaenge,
    FakeOrm,
    FakeSperren,
    FakeUhr,
} from "./sip_fake";

describe.current.tags("headless");

// Die Dienste übersetzen ihre Texte mit _t; ohne Web-Umgebung gelten sie als geladen (Quelltext)
let uebersetzungVorher;
beforeEach(() => {
    uebersetzungVorher = translatedTerms[translationLoaded];
    translatedTerms[translationLoaded] = true;
});
afterEach(() => {
    translatedTerms[translationLoaded] = uebersetzungVorher;
});

const EINTRAG = (id, werte = {}) => ({
    id,
    name: `Eintrag ${id}`,
    art: "nummer",
    ziel: `+49 30 23125 ${100 + id}`,
    gueltig: true,
    hinweis: false,
    ...werte,
});

/** Favoriten-Attrappe: Gruppen wie im Fenster, ``klicken`` merkt sich die Einträge. */
function favoritenAttrappe() {
    const gruppen = [
        { id: 1, eintraege: [EINTRAG(1), EINTRAG(2, { gueltig: false, hinweis: "Contact is gone." })] },
        { id: 2, eintraege: [EINTRAG(3)] },
    ];
    const f = {
        geklickt: [],
        bereit: 0,
        eintraege: gruppen.flatMap((g) => g.eintraege),
        bereitMachen() {
            f.bereit++;
        },
        gesperrt: (e) => !e.gueltig || !e.ziel,
        async klicken(e) {
            f.geklickt.push(e.id);
            return "waehlen";
        },
    };
    return f;
}

function softphoneAttrappe() {
    return {
        aufrufe: [],
        umschalten() {
            this.aufrufe.push("umschalten");
        },
        uebergabeOeffnen() {
            this.aufrufe.push("uebergabe");
        },
    };
}

/** Telefon-Dienste mit gemeinsamer Sperre und Kanal; je Tab ein Befehls-Dienst. */
function umgebung() {
    const uhr = new FakeUhr();
    const welt = {
        uhr,
        sperren: new FakeSperren(),
        netz: new FakeKanalNetz(),
        fabrik: new FakeAgentFabrik(uhr),
        orm: new FakeOrm(),
        tabs: [],
    };
    welt.tab = (tabId) => {
        const telefon = new TelefonDienst({
            orm: welt.orm,
            sperren: welt.sperren,
            kanal: welt.netz.kanal(),
            uhr,
            tabId,
            agentFabrik: welt.fabrik.fabrik,
            klaenge: new FakeKlaenge(),
        });
        const softphone = softphoneAttrappe();
        const favoriten = favoritenAttrappe();
        const befehle = new TelefonBefehle({ telefon, softphone, favoriten });
        const tab = { telefon, softphone, favoriten, befehle };
        welt.tabs.push(tab);
        return tab;
    };
    welt.aufraeumen = () => welt.tabs.forEach((t) => t.telefon.stop());
    return welt;
}

async function telefonTab(welt, tabId = "tab-1") {
    const tab = welt.tab(tabId);
    tab.telefon.start();
    await welt.uhr.vorspulen(0);
    expect(tab.telefon.state.status).toBe("verbunden");
    return tab;
}

async function nebenTab(welt, tabId = "tab-2") {
    const tab = welt.tab(tabId);
    tab.telefon.start();
    await welt.uhr.vorspulen(0);
    expect(tab.telefon.state.status).toBe("anderer_tab");
    return tab;
}

/** Eingehender Anruf, angenommen und laufend. */
async function imGespraech(welt, tab) {
    const sitzung = welt.fabrik.agenten[0].eingehend("+49 30 23125 200");
    await welt.uhr.vorspulen(0);
    await tab.telefon.annehmen();
    await welt.uhr.vorspulen(0);
    expect(tab.telefon.state.anruf.zustand).toBe("laeuft");
    return sitzung;
}

test("unbekannter Befehl: ok false, ohne Wirkung", async () => {
    const welt = umgebung();
    const tab = await telefonTab(welt);
    expect(await tab.befehle.ausfuehren("raketenstart")).toEqual({ ok: false });
    expect(await tab.befehle.ausfuehren("")).toEqual({ ok: false });
    expect(BEFEHLE).toEqual(["annehmen", "auflegen", "halten", "stumm", "uebergabe", "softphone", "favorit"]);
    welt.aufraeumen();
});

test("annehmen: nur beim Klingeln, sonst Hinweis ohne Wirkung", async () => {
    const welt = umgebung();
    const tab = await telefonTab(welt);
    const ohne = await tab.befehle.ausfuehren("annehmen");
    expect(ohne.ok).toBe(false);
    expect(typeof ohne.hinweis).toBe("string");
    const sitzung = welt.fabrik.agenten[0].eingehend("+49 30 23125 200");
    await welt.uhr.vorspulen(0);
    expect(await tab.befehle.ausfuehren("annehmen")).toEqual({ ok: true });
    await welt.uhr.vorspulen(0);
    expect(sitzung.hat("accept").length).toBe(1);
    expect(tab.telefon.state.anruf.zustand).toBe("laeuft");
    // im Gespräch ohne zweiten Anruf: nichts mehr anzunehmen
    expect((await tab.befehle.ausfuehren("annehmen")).ok).toBe(false);
    expect(sitzung.hat("accept").length).toBe(1);
    welt.aufraeumen();
});

test("annehmen: wartender zweiter Anruf wird angenommen", async () => {
    const welt = umgebung();
    const tab = await telefonTab(welt);
    const erste = await imGespraech(welt, tab);
    const zweite = welt.fabrik.agenten[0].eingehend("+49 30 23125 201");
    await welt.uhr.vorspulen(0);
    expect(tab.telefon.state.klopfend).not.toBe(null);
    expect(await tab.befehle.ausfuehren("annehmen")).toEqual({ ok: true });
    await welt.uhr.vorspulen(0);
    expect(zweite.hat("accept").length).toBe(1);
    expect(erste.hat("hold").length).toBe(1);
    welt.aufraeumen();
});

test("auflegen: lehnt beim Klingeln ab, legt im Gespräch auf, sonst Hinweis", async () => {
    const welt = umgebung();
    const tab = await telefonTab(welt);
    expect((await tab.befehle.ausfuehren("auflegen")).ok).toBe(false);
    const klingelnd = welt.fabrik.agenten[0].eingehend("+49 30 23125 200");
    await welt.uhr.vorspulen(0);
    expect(await tab.befehle.ausfuehren("auflegen")).toEqual({ ok: true });
    await welt.uhr.vorspulen(0);
    expect(klingelnd.hat("reject").length).toBe(1);
    expect(klingelnd.hat("bye").length).toBe(0);
    expect(tab.telefon.state.anruf).toBe(null);
    const laufend = await imGespraech(welt, tab);
    expect(await tab.befehle.ausfuehren("auflegen")).toEqual({ ok: true });
    await welt.uhr.vorspulen(0);
    expect(laufend.hat("bye").length).toBe(1);
    expect(tab.telefon.state.anruf).toBe(null);
    welt.aufraeumen();
});

test("halten: schaltet um, ohne Gespräch Hinweis ohne Wirkung", async () => {
    const welt = umgebung();
    const tab = await telefonTab(welt);
    expect((await tab.befehle.ausfuehren("halten")).ok).toBe(false);
    const sitzung = await imGespraech(welt, tab);
    expect(await tab.befehle.ausfuehren("halten")).toEqual({ ok: true });
    expect(sitzung.hat("hold").length).toBe(1);
    expect(tab.telefon.state.anruf.gehalten).toBe(true);
    expect(await tab.befehle.ausfuehren("halten")).toEqual({ ok: true });
    expect(sitzung.hat("unhold").length).toBe(1);
    expect(tab.telefon.state.anruf.gehalten).toBe(false);
    welt.aufraeumen();
});

test("halten: während „Verbinden“ oder Konferenz nicht möglich", async () => {
    const welt = umgebung();
    const tab = await telefonTab(welt);
    const sitzung = await imGespraech(welt, tab);
    tab.telefon.state.konferenz = true;
    const ergebnis = await tab.befehle.ausfuehren("halten");
    expect(ergebnis.ok).toBe(false);
    expect(typeof ergebnis.hinweis).toBe("string");
    expect(sitzung.hat("hold").length).toBe(0);
    welt.aufraeumen();
});

test("stumm: schaltet um, ohne Gespräch Hinweis ohne Wirkung", async () => {
    const welt = umgebung();
    const tab = await telefonTab(welt);
    expect((await tab.befehle.ausfuehren("stumm")).ok).toBe(false);
    const sitzung = await imGespraech(welt, tab);
    expect(await tab.befehle.ausfuehren("stumm")).toEqual({ ok: true });
    expect(tab.telefon.state.anruf.stumm).toBe(true);
    expect(await tab.befehle.ausfuehren("stumm")).toEqual({ ok: true });
    expect(tab.telefon.state.anruf.stumm).toBe(false);
    expect(sitzung.hat("mute")).toEqual([["mute", true], ["mute", false]]);
    welt.aufraeumen();
});

test("uebergabe: öffnet die Übergabe-Eingabe nur im laufenden Gespräch", async () => {
    const welt = umgebung();
    const tab = await telefonTab(welt);
    const ohne = await tab.befehle.ausfuehren("uebergabe");
    expect(ohne.ok).toBe(false);
    expect(typeof ohne.hinweis).toBe("string");
    expect(tab.softphone.aufrufe).toEqual([]);
    await imGespraech(welt, tab);
    expect(await tab.befehle.ausfuehren("uebergabe")).toEqual({ ok: true });
    expect(tab.softphone.aufrufe).toEqual(["uebergabe"]);
    tab.telefon.state.verbindet = true;
    expect((await tab.befehle.ausfuehren("uebergabe")).ok).toBe(false);
    expect(tab.softphone.aufrufe).toEqual(["uebergabe"]);
    welt.aufraeumen();
});

test("softphone: schaltet die Oberfläche dieses Tabs um, auch im Neben-Tab", async () => {
    const welt = umgebung();
    const eins = await telefonTab(welt);
    const zwei = await nebenTab(welt);
    expect(await eins.befehle.ausfuehren("softphone")).toEqual({ ok: true });
    expect(await zwei.befehle.ausfuehren("softphone")).toEqual({ ok: true });
    expect(eins.softphone.aufrufe).toEqual(["umschalten"]);
    expect(zwei.softphone.aufrufe).toEqual(["umschalten"]);
    welt.aufraeumen();
});

test("favorit: n-ter Eintrag über alle Gruppen, ungültige zählen mit und lösen nur ihren Hinweis aus", async () => {
    const welt = umgebung();
    const tab = await telefonTab(welt);
    expect(await tab.befehle.ausfuehren("favorit", { nummer: 1 })).toEqual({ ok: true });
    expect(await tab.befehle.ausfuehren("favorit", { nummer: 3 })).toEqual({ ok: true });
    expect(tab.favoriten.geklickt).toEqual([1, 3]);
    // Platz 2 ist ungültig: nur der Hinweis des Eintrags, kein Klick
    expect(await tab.befehle.ausfuehren("favorit", { nummer: 2 })).toEqual({
        ok: false,
        hinweis: "Contact is gone.",
    });
    expect(tab.favoriten.geklickt).toEqual([1, 3]);
    // Platz ohne Eintrag
    const leer = await tab.befehle.ausfuehren("favorit", { nummer: 4 });
    expect(leer.ok).toBe(false);
    expect(typeof leer.hinweis).toBe("string");
    // ungültige Nummern
    for (const nummer of [0, 10, 1.5, "1", null, undefined]) {
        expect(await tab.befehle.ausfuehren("favorit", { nummer })).toEqual({ ok: false });
    }
    expect(await tab.befehle.ausfuehren("favorit")).toEqual({ ok: false });
    expect(tab.favoriten.geklickt).toEqual([1, 3]);
    // die Liste wird vor jedem Befehl bereitgemacht
    expect(tab.favoriten.bereit).toBeGreaterThan(0);
    welt.aufraeumen();
});

test("favorit: Absage der Klick-Logik wird gemeldet, nichts doppelt", async () => {
    const welt = umgebung();
    const tab = await telefonTab(welt);
    tab.favoriten.klicken = async (e) => {
        tab.favoriten.geklickt.push(e.id);
        return "gesperrt";
    };
    const ergebnis = await tab.befehle.ausfuehren("favorit", { nummer: 1 });
    expect(ergebnis.ok).toBe(false);
    expect(tab.favoriten.geklickt).toEqual([1]);
    welt.aufraeumen();
});

test("zustand-Ereignis: Klingeln, Annahme, Stumm, Halten, Auflegen", async () => {
    const welt = umgebung();
    const tab = await telefonTab(welt);
    const ereignisse = [];
    tab.befehle.bus.addEventListener("zustand", (e) => ereignisse.push(e.detail));
    expect(tab.befehle.zustand).toEqual({ klingelt: false, imGespraech: false, belegt: false, stumm: false, gehalten: false });
    welt.fabrik.agenten[0].eingehend("+49 30 23125 200");
    await welt.uhr.vorspulen(0);
    expect(ereignisse.at(-1)).toEqual({ klingelt: true, imGespraech: false, belegt: false, stumm: false, gehalten: false });
    await tab.befehle.ausfuehren("annehmen");
    await welt.uhr.vorspulen(0);
    expect(ereignisse.at(-1)).toEqual({ klingelt: false, imGespraech: true, belegt: true, stumm: false, gehalten: false });
    await tab.befehle.ausfuehren("stumm");
    expect(ereignisse.at(-1)).toEqual({ klingelt: false, imGespraech: true, belegt: true, stumm: true, gehalten: false });
    await tab.befehle.ausfuehren("halten");
    expect(ereignisse.at(-1)).toEqual({ klingelt: false, imGespraech: true, belegt: true, stumm: true, gehalten: true });
    await tab.befehle.ausfuehren("auflegen");
    await welt.uhr.vorspulen(0);
    expect(ereignisse.at(-1)).toEqual({ klingelt: false, imGespraech: false, belegt: false, stumm: false, gehalten: false });
    // genau ein Ereignis je Änderung, keine Wiederholung gleicher Zustände
    expect(ereignisse.length).toBe(5);
    for (let i = 1; i < ereignisse.length; i++) {
        expect(JSON.stringify(ereignisse[i])).not.toBe(JSON.stringify(ereignisse[i - 1]));
    }
    welt.aufraeumen();
});

test("zustand: wartender zweiter Anruf zählt als Klingeln", async () => {
    const welt = umgebung();
    const tab = await telefonTab(welt);
    await imGespraech(welt, tab);
    const ereignisse = [];
    tab.befehle.bus.addEventListener("zustand", (e) => ereignisse.push(e.detail));
    welt.fabrik.agenten[0].eingehend("+49 30 23125 201");
    await welt.uhr.vorspulen(0);
    expect(ereignisse.at(-1)).toEqual({ klingelt: true, imGespraech: true, belegt: true, stumm: false, gehalten: false });
    welt.aufraeumen();
});

test("Neben-Tab: Befehl läuft genau einmal im Telefon-Tab", async () => {
    const welt = umgebung();
    const eins = await telefonTab(welt);
    const zwei = await nebenTab(welt);
    const sitzung = await imGespraech(welt, eins);
    const antwort = zwei.befehle.ausfuehren("stumm");
    await welt.uhr.vorspulen(0);
    expect(await antwort).toEqual({ ok: true });
    expect(sitzung.hat("mute")).toEqual([["mute", true]]);
    expect(eins.telefon.state.anruf.stumm).toBe(true);
    // genau eine Befehlsnachricht und eine Antwort im Kanal
    expect(welt.netz.verlauf.filter((n) => n.art === "befehl").length).toBe(1);
    expect(welt.netz.verlauf.filter((n) => n.art === "befehl_antwort").length).toBe(1);
    welt.aufraeumen();
});

test("Neben-Tab: Hinweis des Telefon-Tabs kommt zurück, ohne Wirkung", async () => {
    const welt = umgebung();
    const eins = await telefonTab(welt);
    const zwei = await nebenTab(welt);
    const antwort = zwei.befehle.ausfuehren("annehmen");
    await welt.uhr.vorspulen(0);
    const ergebnis = await antwort;
    expect(ergebnis.ok).toBe(false);
    expect(typeof ergebnis.hinweis).toBe("string");
    expect(eins.telefon.state.anruf).toBe(null);
    welt.aufraeumen();
});

test("Neben-Tab: annehmen und favorit werden im Telefon-Tab ausgeführt", async () => {
    const welt = umgebung();
    const eins = await telefonTab(welt);
    const zwei = await nebenTab(welt);
    const sitzung = welt.fabrik.agenten[0].eingehend("+49 30 23125 200");
    await welt.uhr.vorspulen(0);
    let antwort = zwei.befehle.ausfuehren("annehmen");
    await welt.uhr.vorspulen(0);
    expect(await antwort).toEqual({ ok: true });
    expect(sitzung.hat("accept").length).toBe(1);
    antwort = zwei.befehle.ausfuehren("favorit", { nummer: 3 });
    await welt.uhr.vorspulen(0);
    expect(await antwort).toEqual({ ok: true });
    expect(eins.favoriten.geklickt).toEqual([3]);
    expect(zwei.favoriten.geklickt).toEqual([]);
    welt.aufraeumen();
});

test("Neben-Tab: unbekannter Befehl wird gar nicht erst weitergereicht", async () => {
    const welt = umgebung();
    await telefonTab(welt);
    const zwei = await nebenTab(welt);
    expect(await zwei.befehle.ausfuehren("raketenstart")).toEqual({ ok: false });
    expect(welt.netz.verlauf.filter((n) => n.art === "befehl").length).toBe(0);
    welt.aufraeumen();
});

test("kein Telefon-Tab: Hinweis statt Stille", async () => {
    const welt = umgebung();
    // nie gestartet: niemand hält das Telefon
    const allein = welt.tab("tab-9");
    expect(await allein.befehle.ausfuehren("annehmen")).toEqual({
        ok: false,
        hinweis: "The phone is not running in any Odoo tab.",
    });
    // Neben-Tab, dessen Telefon-Tab nicht antwortet
    const neben = welt.tab("tab-8");
    neben.telefon.state.status = "anderer_tab";
    const antwort = neben.befehle.ausfuehren("auflegen");
    await welt.uhr.vorspulen(1000);
    expect(await antwort).toEqual({
        ok: false,
        hinweis: "The phone is not running in any Odoo tab.",
    });
    expect(welt.netz.verlauf.filter((n) => n.art === "befehl").length).toBe(0);
    welt.aufraeumen();
});

test("Telefon-Tab ignoriert veraltete, fremde, kaputte und doppelte Befehle", async () => {
    const welt = umgebung();
    const eins = await telefonTab(welt);
    const sitzung = await imGespraech(welt, eins);
    const fremd = welt.netz.kanal();
    const nachricht = (extra = {}) => ({
        art: "befehl",
        ziel: "tab-1",
        von: "tab-x",
        id: "tab-x:1",
        befehl: "stumm",
        daten: {},
        zeit: welt.uhr.jetzt(),
        ...extra,
    });
    fremd.postMessage(nachricht({ zeit: welt.uhr.jetzt() - 3000 })); // zu alt
    fremd.postMessage(nachricht({ ziel: "tab-y" })); // anderer Empfänger
    fremd.postMessage(nachricht({ id: 5 })); // Kennung kaputt
    fremd.postMessage(nachricht({ daten: [1] })); // Daten kaputt
    fremd.postMessage(nachricht({ zeit: "jetzt" })); // Zeit kaputt
    await welt.uhr.vorspulen(0);
    expect(sitzung.hat("mute").length).toBe(0);
    // gültig, zweimal mit derselben Kennung: genau eine Ausführung
    fremd.postMessage(nachricht());
    fremd.postMessage(nachricht());
    await welt.uhr.vorspulen(0);
    expect(sitzung.hat("mute")).toEqual([["mute", true]]);
    // unbekannter Befehl aus dem Kanal bleibt wirkungslos
    fremd.postMessage(nachricht({ id: "tab-x:2", befehl: "raketenstart" }));
    await welt.uhr.vorspulen(0);
    expect(sitzung.hat("mute")).toEqual([["mute", true]]);
    welt.aufraeumen();
});

test("Neben-Tab führt Befehle aus dem Kanal nie selbst aus", async () => {
    const welt = umgebung();
    await telefonTab(welt);
    const zwei = await nebenTab(welt);
    const fremd = welt.netz.kanal();
    fremd.postMessage({
        art: "befehl",
        ziel: "tab-2",
        von: "tab-x",
        id: "tab-x:1",
        befehl: "softphone",
        daten: {},
        zeit: welt.uhr.jetzt(),
    });
    await welt.uhr.vorspulen(0);
    expect(zwei.softphone.aufrufe).toEqual([]);
    welt.aufraeumen();
});

test("Dienst startet mitten im Gespräch: Zustand stimmt von Anfang an", async () => {
    const welt = umgebung();
    const eins = await telefonTab(welt);
    await imGespraech(welt, eins);
    await eins.befehle.ausfuehren("stumm");
    const spaet = new TelefonBefehle({
        telefon: eins.telefon,
        softphone: softphoneAttrappe(),
        favoriten: favoritenAttrappe(),
    });
    expect(spaet.zustand).toEqual({ klingelt: false, imGespraech: true, belegt: true, stumm: true, gehalten: false });
    welt.aufraeumen();
});

test("auflegen: laufendes Gespräch endet, der wartende Anruf klingelt weiter", async () => {
    const welt = umgebung();
    const tab = await telefonTab(welt);
    const erste = await imGespraech(welt, tab);
    const zweite = welt.fabrik.agenten[0].eingehend("+49 30 23125 201");
    await welt.uhr.vorspulen(0);
    expect(tab.telefon.state.klopfend).not.toBe(null);
    expect(await tab.befehle.ausfuehren("auflegen")).toEqual({ ok: true });
    await welt.uhr.vorspulen(0);
    expect(erste.hat("bye").length).toBe(1);
    expect(zweite.hat("reject").length).toBe(0);
    expect(zweite.hat("bye").length).toBe(0);
    welt.aufraeumen();
});

test("Übergabe-Anfrage verfällt, wenn das Gespräch endet", async () => {
    const welt = umgebung();
    const tab = await telefonTab(welt);
    tab.softphone.state = { uebergabeAnfrage: false };
    await imGespraech(welt, tab);
    await tab.befehle.ausfuehren("uebergabe");
    tab.softphone.state.uebergabeAnfrage = true; // wie von uebergabeOeffnen gesetzt
    await tab.befehle.ausfuehren("auflegen");
    await welt.uhr.vorspulen(0);
    expect(tab.softphone.state.uebergabeAnfrage).toBe(false);
    welt.aufraeumen();
});

// --- Abschluss-Prüfung -----------------------------------------------------------------

test("zustand: ausgehender Anruf belegt die Leitung, auflegen bricht ihn ab (CANCEL)", async () => {
    const welt = umgebung();
    const tab = await telefonTab(welt);
    const ereignisse = [];
    tab.befehle.bus.addEventListener("zustand", (e) => ereignisse.push(e.detail));
    await tab.telefon.waehlen("+49 30 23125 300");
    await welt.uhr.vorspulen(0);
    const sitzung = welt.fabrik.agenten[0].invites.at(-1);
    expect(tab.befehle.zustand).toEqual({
        klingelt: false,
        imGespraech: false,
        belegt: true,
        stumm: false,
        gehalten: false,
    });
    expect(ereignisse.at(-1).belegt).toBe(true);
    expect(await tab.befehle.ausfuehren("auflegen")).toEqual({ ok: true });
    await welt.uhr.vorspulen(0);
    expect(sitzung.hat("cancel")).toHaveLength(1);
    expect(tab.telefon.state.anruf).toBe(null);
    expect(tab.befehle.zustand.belegt).toBe(false);
    welt.aufraeumen();
});

test("zustand: wartende Übergabe hält die Leitung belegt, auflegen bricht ab und holt den Anrufer zurück", async () => {
    const welt = umgebung();
    welt.orm.antworten["wb.voip.anruf.wb_voip_beendet"] = (args) => ({
        id: args[0][0],
        zustand: "beendet",
        protokoll_id: false,
    });
    const tab = await telefonTab(welt);
    const erste = await imGespraech(welt, tab);
    const ereignisse = [];
    tab.befehle.bus.addEventListener("zustand", (e) => ereignisse.push(e.detail));
    const versprechen = tab.telefon.uebergabeBeiAnnahme("+49 30 23125 301");
    await welt.uhr.vorspulen(0);
    const zweite = welt.fabrik.agenten[0].invites.at(-1);
    expect(tab.telefon.state.uebergabeWartet).not.toBe(null);
    expect(tab.befehle.zustand.imGespraech).toBe(false);
    expect(tab.befehle.zustand.belegt).toBe(true);
    // die Leitung war nie frei: keine Meldung mit belegt false
    expect(ereignisse.every((z) => z.belegt)).toBe(true);
    expect(await tab.befehle.ausfuehren("auflegen")).toEqual({ ok: true });
    await welt.uhr.vorspulen(0);
    const ergebnis = await versprechen;
    expect(ergebnis.ok).toBe(false);
    expect(ergebnis.hinweis).toBe("Transfer cancelled, the call is back with you.");
    expect(zweite.hat("cancel")).toHaveLength(1);
    expect(erste.hat("unhold")).toHaveLength(1);
    expect(erste.hat("bye")).toHaveLength(0);
    expect(tab.telefon.state.anruf.nummer).toBe("+49 30 23125 200");
    expect(tab.telefon.state.uebergabeWartet).toBe(null);
    expect(tab.befehle.zustand.imGespraech).toBe(true);
    expect(ereignisse.every((z) => z.belegt)).toBe(true);
    welt.aufraeumen();
});

test("uebergabe aus einem Neben-Tab: Hinweis, nichts wird weitergereicht", async () => {
    const welt = umgebung();
    const eins = await telefonTab(welt);
    const zwei = await nebenTab(welt);
    await imGespraech(welt, eins);
    expect(await zwei.befehle.ausfuehren("uebergabe")).toEqual({
        ok: false,
        hinweis: "Transfer is available in the phone tab.",
    });
    expect(welt.netz.verlauf.filter((n) => n.art === "befehl").length).toBe(0);
    expect(eins.softphone.aufrufe).toEqual([]);
    // auch eine Übergabe-Nachricht aus dem Kanal öffnet im Telefon-Tab nichts
    const fremd = welt.netz.kanal();
    fremd.postMessage({
        art: "befehl",
        ziel: "tab-1",
        von: "tab-x",
        id: "tab-x:1",
        befehl: "uebergabe",
        daten: {},
        zeit: welt.uhr.jetzt(),
    });
    await welt.uhr.vorspulen(0);
    expect(eins.softphone.aufrufe).toEqual([]);
    welt.aufraeumen();
});

test("wirksam: im Telefon-Tab nach Zustand, im Neben-Tab unbekannt", async () => {
    const welt = umgebung();
    const eins = await telefonTab(welt);
    const zwei = await nebenTab(welt);
    expect([eins.befehle.wirksam("annehmen"), eins.befehle.wirksam("auflegen")]).toEqual([false, false]);
    welt.fabrik.agenten[0].eingehend("+49 30 23125 200");
    await welt.uhr.vorspulen(0);
    expect([eins.befehle.wirksam("annehmen"), eins.befehle.wirksam("auflegen")]).toEqual([true, true]);
    expect(eins.befehle.wirksam("halten")).toBe(null);
    expect(zwei.befehle.wirksam("annehmen")).toBe(null);
    welt.aufraeumen();
});
