import { afterEach, beforeEach, describe, expect, test } from "@odoo/hoot";
import { translatedTerms, translationLoaded } from "@web/core/l10n/translation";

import { FakeSender, FakeSpur } from "@wb_voip/../tests/sip_fake";

import { aufnahmeAufbauen, ansageAbspielen, BITS_JE_SEKUNDE, MIME } from "@wb_voip_transkript/recorder";

import { FakeAnsageKontext, fakeRecorderKlasse } from "./aufnahme_fake";

describe.current.tags("desktop");

let uebersetzungVorher;
beforeEach(() => {
    uebersetzungVorher = translatedTerms[translationLoaded];
    translatedTerms[translationLoaded] = true;
});
afterEach(() => {
    translatedTerms[translationLoaded] = uebersetzungVorher;
});

function aufbauen(format) {
    const ctx = new FakeAnsageKontext();
    const Recorder = fakeRecorderKlasse();
    const stuecke = [];
    const handle = aufnahmeAufbauen({
        ctx,
        mikrofon: { name: "mikrofon" },
        empfang: { name: "gegenstelle" },
        format,
        stueckMs: 10_000,
        onStueck: (stueck) => stuecke.push(stueck),
        Recorder,
    });
    /** Namen der Ströme, die hörbar beim Recorder ``nr`` ankommen. */
    const hoert = (nr) => {
        const ziel = ctx.knoten.find((k) => k.art === "ziel" && k.stream === Recorder.alle[nr].stream);
        return [...ctx.quellenVon(ziel)].map((s) => s.name).sort();
    };
    return { ctx, Recorder, stuecke, handle, hoert };
}

test("recorder kanaele baut zwei Recorder", async () => {
    const { Recorder, stuecke, handle, hoert, ctx } = aufbauen("kanaele");
    expect(Recorder.alle.length).toBe(2);
    expect(hoert(0)).toEqual(["mikrofon"]);
    expect(hoert(1)).toEqual(["gegenstelle"]);
    for (const rec of Recorder.alle) {
        expect(rec.optionen).toEqual({ mimeType: MIME, audioBitsPerSecond: BITS_JE_SEKUNDE });
        expect(rec.state).toBe("recording");
        expect(rec.timeslice).toBe(10_000);
    }
    // nichts in den Lautsprecher (das spielt das Audio-Element der Leitung)
    expect(ctx.quellenVon(ctx.destination).size).toBe(0);
    Recorder.alle[0].liefern();
    Recorder.alle[1].liefern();
    Recorder.alle[0].liefern();
    // leere Stücke zählen nicht
    Recorder.alle[1].liefern(new Blob([]));
    expect(stuecke.map((s) => `${s.spur}-${s.folge}`)).toEqual(["0-0", "1-0", "0-1"]);
    await handle.stopp();
});

test("recorder mix baut einen Recorder mit beiden Quellen", async () => {
    const { Recorder, stuecke, handle, hoert } = aufbauen("mix");
    expect(Recorder.alle.length).toBe(1);
    expect(hoert(0)).toEqual(["gegenstelle", "mikrofon"]);
    Recorder.alle[0].liefern();
    expect(stuecke.map((s) => s.spur)).toEqual(["m"]);
    await handle.stopp();
});

test("recorder: stumm macht spur 0 still, Gegenstelle bleibt", async () => {
    const { handle, hoert } = aufbauen("kanaele");
    handle.stumm(true);
    expect(hoert(0)).toEqual([]);
    expect(hoert(1)).toEqual(["gegenstelle"]);
    handle.stumm(false);
    expect(hoert(0)).toEqual(["mikrofon"]);
    await handle.stopp();
});

test("recorder: Pause und Weiter", async () => {
    const { Recorder, handle } = aufbauen("kanaele");
    handle.pause();
    expect(Recorder.alle.map((r) => r.state)).toEqual(["paused", "paused"]);
    handle.weiter();
    expect(Recorder.alle.map((r) => r.state)).toEqual(["recording", "recording"]);
    await handle.stopp();
});

test("recorder: stopp trennt sofort, liefert das letzte Stück und räumt auf", async () => {
    const { Recorder, stuecke, handle, hoert, ctx } = aufbauen("kanaele");
    const fertig = handle.stopp();
    // synchron: nichts Neues kommt mehr an
    expect(hoert(0)).toEqual([]);
    expect(hoert(1)).toEqual([]);
    await fertig;
    expect(Recorder.alle.every((r) => r.state === "inactive")).toBe(true);
    expect(stuecke.map((s) => `${s.spur}-${s.folge}`)).toEqual(["0-0", "1-0"]);
    expect(ctx.geschlossen).toBe(true);
    expect(ctx.knoten.filter((k) => k.art !== "ziel").every((k) => k.getrennt)).toBe(true);
    // zweites Stopp ohne Wirkung
    await handle.stopp();
    expect(stuecke.length).toBe(2);
});

test("recorder: unbekanntes Format oder fehlender Ton wird abgelehnt", () => {
    const ctx = new FakeAnsageKontext();
    const Recorder = fakeRecorderKlasse();
    const basis = { ctx, mikrofon: {}, empfang: {}, stueckMs: 1000, onStueck: () => {}, Recorder };
    expect(() => aufnahmeAufbauen({ ...basis, format: "stereo" })).toThrow();
    expect(() => aufnahmeAufbauen({ ...basis, format: "mix", empfang: null })).toThrow();
});

test("ansage abspielen nutzt replaceTrack und stellt mikro zurück", async () => {
    const ctx = new FakeAnsageKontext();
    const mikro = new FakeSpur("mikro");
    mikro.enabled = false; // stumm geschaltet: bleibt so
    const sender = new FakeSender(mikro);
    const ansage = ansageAbspielen({ ctx, sender, laden: async () => new ArrayBuffer(4) });
    for (let i = 0; i < 20; i++) {
        await Promise.resolve();
    }
    expect(sender.ersetzungen.length).toBe(1);
    expect(sender.track).not.toBe(mikro);
    expect(ctx.ansage.gestartet).toBe(true);
    // der Benutzer hört mit
    expect(ctx.ansage.ziele).toInclude(ctx.destination);
    ctx.ansage.fertig();
    await ansage.fertig;
    expect(sender.ersetzungen.length).toBe(2);
    expect(sender.track).toBe(mikro);
    expect(mikro.enabled).toBe(false);
    expect(ctx.geschlossen).toBe(true);
});

test("ansage abbrechen gibt das Mikrofon zurück", async () => {
    const ctx = new FakeAnsageKontext();
    const mikro = new FakeSpur("mikro");
    const sender = new FakeSender(mikro);
    const ansage = ansageAbspielen({ ctx, sender, laden: async () => new ArrayBuffer(4) });
    for (let i = 0; i < 20; i++) {
        await Promise.resolve();
    }
    ansage.abbrechen();
    await ansage.fertig;
    expect(sender.track).toBe(mikro);
    expect(ctx.geschlossen).toBe(true);
});
