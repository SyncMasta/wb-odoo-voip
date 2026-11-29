import { afterEach, beforeEach, describe, expect, test } from "@odoo/hoot";
import { translatedTerms, translationLoaded } from "@web/core/l10n/translation";

import { TelefonDienst } from "@wb_voip/dienste/telefon_dienst";
import {
    PRUEF_ANNAHME_MS,
    PRUEF_DTMF_MS,
    PRUEF_TON_MS,
    anlagePruefen,
} from "@wb_voip/pruefung/pruefung";

import {
    FakeAgentFabrik,
    FakeAudioContext,
    FakeKanalNetz,
    FakeKlaenge,
    FakeOrm,
    FakeSperren,
    FakeUhr,
} from "./sip_fake";

describe.current.tags("headless");

let uebersetzungVorher;
beforeEach(() => {
    uebersetzungVorher = translatedTerms[translationLoaded];
    translatedTerms[translationLoaded] = true;
});
afterEach(() => {
    translatedTerms[translationLoaded] = uebersetzungVorher;
});

const ANLAGE_ID = 1;

/** Testumgebung: Dienst-Fabrik wie in telefon_dienst.test.js, dazu Anlage und Audio-Kontext. */
function umgebung({ pruefNummer = "600", moeglich = true } = {}) {
    const uhr = new FakeUhr();
    const welt = {
        uhr,
        sperren: new FakeSperren(),
        netz: new FakeKanalNetz(),
        fabrik: new FakeAgentFabrik(uhr),
        orm: new FakeOrm(),
        dienste: [],
        kontexte: [],
        pegel: 0,
    };
    welt.orm.antworten["wb.voip.anlage.read"] = () => [
        { id: ANLAGE_ID, pruef_nummer: pruefNummer, pruefen_moeglich: moeglich },
    ];
    welt.orm.antworten["wb.voip.anlage.wb_voip_pruefung_speichern"] = () => 42;
    welt.dienst = (tabId) => {
        const dienst = new TelefonDienst({
            orm: welt.orm,
            sperren: welt.sperren,
            kanal: welt.netz.kanal(),
            uhr,
            tabId,
            agentFabrik: welt.fabrik.fabrik,
            klaenge: new FakeKlaenge(),
        });
        welt.dienste.push(dienst);
        return dienst;
    };
    welt.audioKontext = () => {
        const kontext = new (welt.KontextKlasse || FakeAudioContext)();
        kontext.pegel = welt.pegel;
        welt.kontexte.push(kontext);
        return kontext;
    };
    welt.pruefen = (dienst) =>
        anlagePruefen({
            dienst,
            orm: welt.orm,
            anlageId: ANLAGE_ID,
            browser: "Testbrowser",
            audioKontext: welt.audioKontext,
        });
    return welt;
}

async function verbunden(welt, tabId = "tab-1") {
    const dienst = welt.dienst(tabId);
    dienst.start();
    await welt.uhr.vorspulen(0);
    expect(dienst.state.status).toBe("verbunden");
    return dienst;
}

function gespeichert(welt) {
    const aufruf = welt.orm.letzter("wb_voip_pruefung_speichern");
    return aufruf && { ids: aufruf.args[0], ergebnis: aufruf.args[1] };
}

test("Anlage prüfen: Ablauf registriert → Anruf → Ton → DTMF → Auflegen → Speichern", async () => {
    const welt = umgebung();
    welt.pegel = 0.2;
    const dienst = await verbunden(welt);
    const popups = [];
    dienst.bus.addEventListener("protokoll-oeffnen", ({ detail }) => popups.push(detail));
    const lauf = welt.pruefen(dienst);
    await welt.uhr.vorspulen(0);
    const sitzung = welt.fabrik.letzterAgent.invites[0];
    expect(sitzung.ziel).toBe("600");
    // keine zweite Registrierung, kein Anruf-Datensatz auf dem Server
    expect(welt.fabrik.anzahlRegister).toBe(1);
    expect(welt.orm.zaehle("wb_voip_beginnen")).toBe(0);
    // während des Prüfanrufs ist das Telefon belegt
    expect(await dienst.waehlen("123")).toBe(false);
    sitzung.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(500);
    const antwort = await lauf;
    expect(antwort.ergebnis).toEqual({ registriert: true, anruf: true, ton: true, dtmf: true });
    expect(antwort.gespeichert).toBe(42);
    expect(sitzung.aufrufe.map((a) => a[0])).toEqual(["dtmf", "bye"]);
    expect(sitzung.hat("dtmf")).toEqual([["dtmf", "1"]]);
    const speichern = gespeichert(welt);
    expect(speichern.ids).toEqual([ANLAGE_ID]);
    expect(speichern.ergebnis).toEqual({
        registriert: true,
        anruf: true,
        ton: true,
        dtmf: true,
        meldung: "",
        browser: "Testbrowser",
    });
    // Ton über AnalyserNode an der Empfangsspur, Kontext danach geschlossen
    const kontext = welt.kontexte[0];
    const quelle = kontext.knoten.find((k) => k.art === "quelle");
    expect(quelle.strom).toBe(sitzung.medien.empfang);
    expect(quelle.ziele[0].art).toBe("analyse");
    expect(kontext.geschlossen).toBe(true);
    // kein Protokoll, kein Popup, Telefon wieder frei
    expect(welt.orm.zaehle("wb_voip_beendet")).toBe(0);
    expect(popups).toEqual([]);
    await welt.uhr.vorspulen(0);
    expect(await dienst.waehlen("123")).toBe(true);
    dienst.stop();
});

test("Anlage prüfen: ohne Prüfnummer kein Anruf", async () => {
    const welt = umgebung({ pruefNummer: false });
    const dienst = await verbunden(welt);
    const antwort = await welt.pruefen(dienst);
    expect(antwort.abbruch).toBe("Please enter a test number at the PBX.");
    expect(welt.fabrik.letzterAgent.invites).toEqual([]);
    expect(gespeichert(welt)).toBe(undefined);
    dienst.stop();
});

test("Anlage prüfen: ohne Nebenstelle an der Anlage kein Anruf", async () => {
    const welt = umgebung({ moeglich: false });
    const dienst = await verbunden(welt);
    const antwort = await welt.pruefen(dienst);
    expect(antwort.abbruch).toBe("You need an extension at this PBX to check it.");
    expect(welt.fabrik.letzterAgent.invites).toEqual([]);
    dienst.stop();
});

test("Anlage prüfen: im Neben-Tab Hinweis statt zweitem Agenten", async () => {
    const welt = umgebung();
    const haupt = await verbunden(welt);
    const neben = welt.dienst("tab-2");
    neben.start();
    await welt.uhr.vorspulen(0);
    expect(neben.state.status).toBe("anderer_tab");
    const antwort = await welt.pruefen(neben);
    expect(antwort.abbruch).toBe("The phone runs in another Odoo tab. Start the check there.");
    expect(welt.fabrik.agenten.length).toBe(1);
    expect(welt.fabrik.letzterAgent.invites).toEqual([]);
    expect(gespeichert(welt)).toBe(undefined);
    neben.stop();
    haupt.stop();
});

test("Anlage prüfen: laufendes Gespräch wird nicht gestört", async () => {
    const welt = umgebung();
    const dienst = await verbunden(welt);
    await dienst.waehlen("123");
    const antwort = await welt.pruefen(dienst);
    expect(antwort.abbruch).toBe("Please hang up first.");
    expect(welt.fabrik.letzterAgent.invites.length).toBe(1);
    dienst.stop();
});

test("Anlage prüfen: nicht registriert wird gespeichert, ohne Anruf", async () => {
    const welt = umgebung();
    welt.fabrik.registerFehler = true;
    const dienst = welt.dienst("tab-1");
    dienst.start();
    await welt.uhr.vorspulen(0);
    expect(dienst.state.status).toBe("getrennt");
    const antwort = await welt.pruefen(dienst);
    expect(antwort.ergebnis).toEqual({ registriert: false, anruf: false, ton: false, dtmf: false });
    expect(gespeichert(welt).ergebnis.meldung).toMatch(/^Not registered on the PBX/);
    expect(welt.fabrik.letzterAgent?.invites || []).toEqual([]);
    dienst.stop();
});

test("Anlage prüfen: nicht angenommen binnen 10 s → abbrechen", async () => {
    const welt = umgebung();
    const dienst = await verbunden(welt);
    const lauf = welt.pruefen(dienst);
    await welt.uhr.vorspulen(PRUEF_ANNAHME_MS - 1);
    const sitzung = welt.fabrik.letzterAgent.invites[0];
    expect(sitzung.hat("cancel")).toEqual([]);
    await welt.uhr.vorspulen(1);
    const antwort = await lauf;
    expect(antwort.ergebnis).toEqual({ registriert: true, anruf: false, ton: false, dtmf: false });
    expect(sitzung.hat("cancel").length).toBe(1);
    expect(sitzung.hat("bye")).toEqual([]);
    expect(gespeichert(welt).ergebnis.meldung).toBe("Test call not answered within 10 s.");
    // Telefon wieder frei
    expect(await dienst.waehlen("123")).toBe(true);
    dienst.stop();
});

test("Anlage prüfen: Anlage lehnt den Anruf ab", async () => {
    const welt = umgebung();
    const dienst = await verbunden(welt);
    const lauf = welt.pruefen(dienst);
    await welt.uhr.vorspulen(0);
    const sitzung = welt.fabrik.letzterAgent.invites[0];
    sitzung.gegenstelleLegtAuf("404");
    const antwort = await lauf;
    expect(antwort.ergebnis.anruf).toBe(false);
    expect(gespeichert(welt).ergebnis.meldung).toBe("Test call ended without answer (404).");
    expect(sitzung.hat("cancel")).toEqual([]);
    dienst.stop();
});

test("Anlage prüfen: kein Ton binnen 5 s, DTMF trotzdem, danach auflegen", async () => {
    const welt = umgebung();
    welt.pegel = 0;
    const dienst = await verbunden(welt);
    const lauf = welt.pruefen(dienst);
    await welt.uhr.vorspulen(0);
    const sitzung = welt.fabrik.letzterAgent.invites[0];
    sitzung.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(PRUEF_TON_MS - 200);
    expect(sitzung.hat("dtmf")).toEqual([]);
    await welt.uhr.vorspulen(400);
    const antwort = await lauf;
    expect(antwort.ergebnis).toEqual({ registriert: true, anruf: true, ton: false, dtmf: true });
    expect(gespeichert(welt).ergebnis.meldung).toBe("No audio received within 5 s.");
    expect(sitzung.hat("bye").length).toBe(1);
    expect(welt.kontexte[0].geschlossen).toBe(true);
    dienst.stop();
});

test("Anlage prüfen: Gegenstelle legt während der Tonmessung auf", async () => {
    const welt = umgebung();
    const dienst = await verbunden(welt);
    const lauf = welt.pruefen(dienst);
    await welt.uhr.vorspulen(0);
    const sitzung = welt.fabrik.letzterAgent.invites[0];
    sitzung.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(300);
    sitzung.gegenstelleLegtAuf();
    await welt.uhr.vorspulen(200);
    const antwort = await lauf;
    expect(antwort.ergebnis).toEqual({ registriert: true, anruf: true, ton: false, dtmf: false });
    expect(sitzung.hat("dtmf")).toEqual([]);
    expect(sitzung.hat("bye")).toEqual([]);
    expect(welt.kontexte[0].geschlossen).toBe(true);
    dienst.stop();
});

test("Anlage prüfen: eingehender Anruf während der Prüfung wird mit 480 abgewiesen", async () => {
    const welt = umgebung();
    welt.pegel = 0.2;
    const dienst = await verbunden(welt);
    const lauf = welt.pruefen(dienst);
    await welt.uhr.vorspulen(0);
    const eingehend = welt.fabrik.letzterAgent.eingehend("0301234567");
    await welt.uhr.vorspulen(0);
    expect(eingehend.hat("reject")).toEqual([["reject", { statusCode: 480 }]]);
    expect(dienst.state.anruf).toBe(null);
    welt.fabrik.letzterAgent.invites[0].gegenstelleNimmtAn();
    await welt.uhr.vorspulen(500);
    expect((await lauf).ergebnis.ton).toBe(true);
    dienst.stop();
});

test("Anlage prüfen: Speichern scheitert → Meldung, Anruf trotzdem beendet", async () => {
    const welt = umgebung();
    welt.pegel = 0.2;
    welt.orm.antworten["wb.voip.anlage.wb_voip_pruefung_speichern"] = () => {
        throw new Error("Zugriff verweigert");
    };
    const dienst = await verbunden(welt);
    const lauf = welt.pruefen(dienst);
    await welt.uhr.vorspulen(0);
    const sitzung = welt.fabrik.letzterAgent.invites[0];
    sitzung.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(500);
    const antwort = await lauf;
    expect(antwort.gespeichert).toBe(false);
    expect(antwort.fehler).toBe("Zugriff verweigert");
    expect(sitzung.hat("bye").length).toBe(1);
    dienst.stop();
});

/** AudioContext, dessen resume() nie fertig wird (Autoplay ohne Benutzeraktion). */
class HaengenderKontext extends FakeAudioContext {
    resume() {
        return new Promise(() => {});
    }
}

test("Anlage prüfen: hängendes resume() → Ton false, Auflegen und Speichern in der Frist", async () => {
    const welt = umgebung();
    welt.pegel = 0.2;
    welt.KontextKlasse = HaengenderKontext;
    const dienst = await verbunden(welt);
    const lauf = welt.pruefen(dienst);
    await welt.uhr.vorspulen(0);
    const sitzung = welt.fabrik.letzterAgent.invites[0];
    sitzung.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(PRUEF_TON_MS - 1);
    expect(sitzung.hat("bye")).toEqual([]);
    await welt.uhr.vorspulen(1);
    const antwort = await lauf;
    expect(antwort.ergebnis).toEqual({ registriert: true, anruf: true, ton: false, dtmf: true });
    expect(sitzung.hat("bye").length).toBe(1);
    expect(antwort.gespeichert).toBe(42);
    expect(welt.kontexte[0].geschlossen).toBe(true);
    dienst.stop();
});

test("Anlage prüfen: DTMF nicht bestätigt → dtmf false", async () => {
    const welt = umgebung();
    welt.pegel = 0.2;
    const dienst = await verbunden(welt);
    const lauf = welt.pruefen(dienst);
    await welt.uhr.vorspulen(0);
    const sitzung = welt.fabrik.letzterAgent.invites[0];
    sitzung.dtmfErgebnis = false;
    sitzung.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(500);
    const antwort = await lauf;
    expect(antwort.ergebnis).toEqual({ registriert: true, anruf: true, ton: true, dtmf: false });
    expect(antwort.meldung).toBe("DTMF 1 not confirmed within 3 s.");
    expect(sitzung.hat("bye").length).toBe(1);
    dienst.stop();
});

test("Anlage prüfen: DTMF ohne Antwort → nach 3 s false und auflegen", async () => {
    const welt = umgebung();
    welt.pegel = 0.2;
    const dienst = await verbunden(welt);
    const lauf = welt.pruefen(dienst);
    await welt.uhr.vorspulen(0);
    const sitzung = welt.fabrik.letzterAgent.invites[0];
    sitzung.dtmfErgebnis = new Promise(() => {});
    sitzung.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(PRUEF_DTMF_MS - 1);
    expect(sitzung.hat("bye")).toEqual([]);
    await welt.uhr.vorspulen(1);
    const antwort = await lauf;
    expect(antwort.ergebnis.dtmf).toBe(false);
    expect(sitzung.hat("bye").length).toBe(1);
    dienst.stop();
});
