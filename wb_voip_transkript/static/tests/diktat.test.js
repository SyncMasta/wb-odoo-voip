import { afterEach, beforeEach, describe, expect, test } from "@odoo/hoot";
import { click, queryAll } from "@odoo/hoot-dom";
import { animationFrame } from "@odoo/hoot-mock";
import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import { mountWithCleanup, onRpc } from "@web/../tests/web_test_helpers";
import { translatedTerms, translationLoaded } from "@web/core/l10n/translation";

import { FakeOrm, FakeSpur, FakeUhr } from "@wb_voip/../tests/sip_fake";

import { DiktatLauf } from "@wb_voip_transkript/diktat/diktat";
import { ErgebnisVorschlaege } from "@wb_voip_transkript/ergebnis/ergebnis";
import { aufnahmeAufbauen } from "@wb_voip_transkript/recorder";

import { FakeAnsageKontext, fakeRecorderKlasse } from "./aufnahme_fake";

describe.current.tags("desktop");

defineMailModels();

let uebersetzungVorher;
beforeEach(() => {
    uebersetzungVorher = translatedTerms[translationLoaded];
    translatedTerms[translationLoaded] = true;
});
afterEach(() => {
    translatedTerms[translationLoaded] = uebersetzungVorher;
});

/** Diktat-Lauf mit Fakes: Mikrofon-Strom, ein Recorder, Server-Antworten. */
function diktatWelt({ upload = true } = {}) {
    const uhr = new FakeUhr();
    const orm = new FakeOrm();
    const log = [];
    const ctx = new FakeAnsageKontext();
    const Recorder = fakeRecorderKlasse(log);
    const mikroSpur = new FakeSpur("mikro");
    const mikrofon = { name: "mikrofon", getAudioTracks: () => [mikroSpur] };
    const uploads = [];
    orm.antworten["wb.voip.protokoll.wb_voip_transkript_diktat_starten"] = () => ({
        auftrag_id: 601,
        token: "tok",
        format: "mix",
        stueck_s: 10,
        max_dauer_s: 60,
    });
    orm.antworten["wb.voip.anruf.wb_voip_transkript_ende"] = (args) => {
        log.push(`server:ende:${args[1]}`);
        return { zustand: "hochgeladen" };
    };
    const lauf = new DiktatLauf({
        orm,
        uhr,
        Recorder,
        audioKontext: () => ctx,
        mikrofonHolen: async () => mikrofon,
        hochladen: async (stueck) => {
            uploads.push(stueck);
            log.push(`upload:${stueck.spur}-${stueck.folge}`);
            return upload;
        },
    });
    return { uhr, orm, log, ctx, Recorder, mikroSpur, uploads, lauf };
}

test("diktat nimmt nur mikro auf", async () => {
    const welt = diktatWelt();
    await welt.lauf.starten(5);
    expect(welt.orm.letzter("wb_voip_transkript_diktat_starten").args).toEqual([[5]]);
    // genau ein Recorder, der nur das eigene Mikrofon hört
    expect(welt.Recorder.alle.length).toBe(1);
    const ziel = welt.ctx.knoten.find((k) => k.art === "ziel" && k.stream === welt.Recorder.alle[0].stream);
    expect([...welt.ctx.quellenVon(ziel)].map((s) => s.name)).toEqual(["mikrofon"]);
    expect(welt.ctx.quellenVon(welt.ctx.destination).size).toBe(0);
    expect(welt.lauf.state.laeuft).toBe(true);
    welt.Recorder.alle[0].liefern();
    await welt.uhr.vorspulen(0);
    expect(welt.uploads.map((s) => [s.auftragId, s.token, s.spur, s.folge])).toEqual([[601, "tok", "m", 0]]);
    await welt.lauf.stoppen();
    // erst das letzte Stück, dann das Ende; Mikrofon freigegeben, Kontext geschlossen
    expect(welt.log.slice(-3)).toEqual(["recorder0:stop", "upload:m-1", "server:ende:stopp"]);
    expect(welt.mikroSpur.gestoppt).toBe(true);
    expect(welt.ctx.geschlossen).toBe(true);
    expect(welt.lauf.state.laeuft).toBe(false);
});

test("diktat stoppt bei höchstdauer", async () => {
    const welt = diktatWelt();
    await welt.lauf.starten(5);
    await welt.uhr.vorspulen(60_000);
    await welt.uhr.vorspulen(0);
    expect(welt.log).toInclude("server:ende:max_dauer");
    expect(welt.lauf.state.laeuft).toBe(false);
    // der Benutzer erfährt, warum das Diktat endete
    expect(welt.lauf.state.hinweis).toInclude("Maximum dictation length");
});

/** Promise mit Auflöser von außen. */
function aufschub() {
    let aufloesen;
    const promise = new Promise((resolve) => {
        aufloesen = resolve;
    });
    return { promise, aufloesen };
}

test("unmount während start gibt mikrofon frei", async () => {
    const welt = diktatWelt();
    const mikro = aufschub();
    welt.lauf._mikrofonHolen = () => mikro.promise;
    const start = welt.lauf.starten(5);
    // Formular geschlossen, während der Browser noch nach dem Mikrofon fragt
    await welt.lauf.stoppen();
    mikro.aufloesen({ name: "mikrofon", getAudioTracks: () => [welt.mikroSpur] });
    expect(await start).toEqual({ abgebrochen: true });
    expect(welt.orm.zaehle("wb_voip_transkript_diktat_starten")).toBe(0);
    expect(welt.Recorder.alle.length).toBe(0);
    expect(welt.mikroSpur.gestoppt).toBe(true);
    expect(welt.ctx.geschlossen).toBe(true);
    expect(welt.lauf.state.laeuft).toBe(false);
    expect(welt.lauf.state.startet).toBe(false);
    // keine Uhr läuft weiter
    expect(welt.uhr.anzahlTimer).toBe(0);
});

test("abbruch während server-start beendet den auftrag", async () => {
    const welt = diktatWelt();
    const server = aufschub();
    welt.orm.antworten["wb.voip.protokoll.wb_voip_transkript_diktat_starten"] = () => server.promise;
    const start = welt.lauf.starten(5);
    await welt.uhr.vorspulen(0);
    welt.lauf.stoppen();
    server.aufloesen({ auftrag_id: 602, token: "tok", format: "mix", stueck_s: 10, max_dauer_s: 60 });
    expect(await start).toEqual({ abgebrochen: true });
    expect(welt.Recorder.alle.length).toBe(0);
    expect(welt.log).toEqual(["server:ende:stopp"]);
    expect(welt.orm.letzter("wb_voip_transkript_ende").args).toEqual([602, "stopp"]);
    expect(welt.mikroSpur.gestoppt).toBe(true);
    expect(welt.ctx.geschlossen).toBe(true);
    // danach lässt sich neu starten
    await welt.lauf.starten(5);
    expect(welt.lauf.state.laeuft).toBe(true);
    await welt.lauf.stoppen();
});

test("diktat ohne server-start gibt mikrofon frei", async () => {
    const welt = diktatWelt();
    welt.orm.antworten["wb.voip.protokoll.wb_voip_transkript_diktat_starten"] = () => {
        throw new Error("Keine Lizenz");
    };
    await expect(welt.lauf.starten(5)).rejects.toThrow("Keine Lizenz");
    expect(welt.Recorder.alle.length).toBe(0);
    expect(welt.mikroSpur.gestoppt).toBe(true);
    expect(welt.ctx.geschlossen).toBe(true);
    expect(welt.lauf.state.laeuft).toBe(false);
});

test("recorder nur mikrofon nur auf ausdrücklichen wunsch", async () => {
    const ctx = new FakeAnsageKontext();
    const Recorder = fakeRecorderKlasse();
    const basis = { ctx, mikrofon: { name: "mikrofon" }, empfang: null, stueckMs: 1000, onStueck: () => {}, Recorder };
    // ohne nurMikrofon bleibt fehlender Ton der Gegenstelle ein Fehler (Gesprächsaufnahme)
    expect(() => aufnahmeAufbauen({ ...basis, format: "mix" })).toThrow();
    // nur Mikrofon gibt es nur als Mischung (eine Spur)
    expect(() => aufnahmeAufbauen({ ...basis, format: "kanaele", nurMikrofon: true })).toThrow();
    const handle = aufnahmeAufbauen({ ...basis, format: "mix", nurMikrofon: true });
    expect(Recorder.alle.length).toBe(1);
    await handle.stopp();
});

function diktatErgebnis(extra = {}) {
    return {
        id: 9,
        art: "diktat",
        zustand: "zusammengefasst",
        zustand_text: "Summarised",
        darf_anlegen: false,
        darf_uebernehmen: true,
        vorschau: {
            zusammenfassung: "<p>Kurz <b>besprochen</b></p>",
            anfang: ["[00:00] Ich: Angebot <i>senden</i>"],
        },
        aufgaben: [],
        ...extra,
    };
}

test("diktat-vorschau und übernehmen nach bestätigung", async () => {
    const aufrufe = [];
    let uebernommen = false;
    onRpc("wb.voip.protokoll", "wb_voip_transkript_ergebnisse", () => [
        uebernommen
            ? diktatErgebnis({ zustand: "angewendet", zustand_text: "Applied", darf_uebernehmen: false, vorschau: false })
            : diktatErgebnis(),
    ]);
    onRpc("wb.voip.transkript.auftrag", "wb_voip_transkript_diktat_uebernehmen", ({ args }) => {
        aufrufe.push(args);
        uebernommen = true;
        return { zustand: "angewendet" };
    });
    await mountWithCleanup(ErgebnisVorschlaege, { props: { protokollId: 5 } });
    await animationFrame();
    // Zusammenfassung (vom Server bereinigt) als HTML, Transkriptanfang nur als Text
    expect(".o_wb_voip_transkript_vorschau b").toHaveCount(1);
    expect(".o_wb_voip_transkript_vorschau_anfang").toHaveText("[00:00] Ich: Angebot <i>senden</i>");
    expect(".o_wb_voip_transkript_vorschau i").toHaveCount(0);
    await click(".o_wb_voip_transkript_diktat_uebernehmen");
    await animationFrame();
    expect(aufrufe).toEqual([[[9]]]);
    expect(".o_wb_voip_transkript_vorschau").toHaveCount(0);
    expect(".o_wb_voip_transkript_diktat_uebernehmen").toHaveCount(0);
    expect(queryAll(".o_wb_voip_transkript_ergebnis_zustand")[0]).toHaveText("Applied");
});

test("diktat verwerfen nach rückfrage", async () => {
    const aufrufe = [];
    let verworfen = false;
    onRpc("wb.voip.protokoll", "wb_voip_transkript_ergebnisse", () => [
        verworfen
            ? diktatErgebnis({
                  zustand: "widerrufen",
                  zustand_text: "Revoked",
                  darf_uebernehmen: false,
                  darf_verwerfen: false,
                  vorschau: false,
              })
            : diktatErgebnis({ darf_verwerfen: true }),
    ]);
    onRpc("wb.voip.transkript.auftrag", "wb_voip_transkript_diktat_verwerfen", ({ args }) => {
        aufrufe.push(args);
        verworfen = true;
        return { zustand: "widerrufen" };
    });
    await mountWithCleanup(ErgebnisVorschlaege, { props: { protokollId: 5 } });
    await animationFrame();
    await click(".o_wb_voip_transkript_diktat_verwerfen");
    await animationFrame();
    // erst nach Bestätigung im Dialog
    expect(aufrufe).toEqual([]);
    await click(".modal-footer .btn-primary");
    await animationFrame();
    expect(aufrufe).toEqual([[[9]]]);
    expect(".o_wb_voip_transkript_vorschau").toHaveCount(0);
    expect(".o_wb_voip_transkript_diktat_verwerfen").toHaveCount(0);
});
