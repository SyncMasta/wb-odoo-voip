import { afterEach, beforeEach, describe, expect, test } from "@odoo/hoot";
import { patchWithCleanup } from "@web/../tests/web_test_helpers";
import { translatedTerms, translationLoaded } from "@web/core/l10n/translation";

import { TelefonDienst } from "@wb_voip/dienste/telefon_dienst";

import {
    FakeAgentFabrik,
    FakeAudioContext,
    FakeKanalNetz,
    FakeKlaenge,
    FakeOrm,
    FakeSperren,
    FakeUhr,
} from "./sip_fake";

describe.current.tags("desktop");

let uebersetzungVorher;
beforeEach(() => {
    uebersetzungVorher = translatedTerms[translationLoaded];
    translatedTerms[translationLoaded] = true;
});
afterEach(() => {
    translatedTerms[translationLoaded] = uebersetzungVorher;
});

/** Verbundener Dienst mit Aufruf-Log: Haken, hold, refer und replaceTrack in Reihenfolge. */
async function welt() {
    const uhr = new FakeUhr();
    const fabrik = new FakeAgentFabrik(uhr);
    const log = [];
    const dienst = new TelefonDienst({
        orm: new FakeOrm(),
        sperren: new FakeSperren(),
        kanal: new FakeKanalNetz().kanal(),
        uhr,
        tabId: "tab-vor",
        agentFabrik: fabrik.fabrik,
        klaenge: new FakeKlaenge(),
        audioKontext: () => new FakeAudioContext(),
    });
    dienst.start();
    await uhr.vorspulen(0);
    const agent = fabrik.letzterAgent;
    // jede neue Sitzung protokolliert hold, refer und replaceTrack ins gemeinsame Log
    const invite = agent.invite.bind(agent);
    const eingehend = agent.eingehend.bind(agent);
    const beobachten = (sitzung) => {
        for (const name of ["hold", "refer"]) {
            const original = sitzung[name].bind(sitzung);
            sitzung[name] = (...args) => {
                log.push(`${name}:${sitzung.ziel || sitzung.remoteNummer}`);
                return original(...args);
            };
        }
        const sender = sitzung.medien.sender;
        const ersetzen = sender.replaceTrack.bind(sender);
        sender.replaceTrack = (spur) => {
            log.push(`replaceTrack:${sitzung.ziel || sitzung.remoteNummer}`);
            return ersetzen(spur);
        };
        return sitzung;
    };
    agent.invite = (ziel) => beobachten(invite(ziel));
    agent.eingehend = (nummer) => {
        // die Sitzung entsteht im Agenten; vor dem Ereignis beobachten geht nur über invite,
        // daher hier nachträglich (das Ereignis ist synchron schon verarbeitet)
        const sitzung = eingehend(nummer);
        return beobachten(sitzung);
    };
    const haken = (name) => async (grund) => {
        await Promise.resolve();
        log.push(`${name}:${grund}`);
    };
    return { dienst, uhr, agent, log, haken };
}

async function kunde(w) {
    await w.dienst.waehlen("0170 1111");
    w.agent.invites.at(-1).gegenstelleNimmtAn();
    await w.uhr.vorspulen(0);
}

test("Vorab-Haken: Rückfrage wartet auf den Haken, dann erst Halten", async () => {
    const w = await welt();
    await kunde(w);
    w.dienst.vorMehrparteien(w.haken("haken"));
    expect(await w.dienst.rueckfrage("102")).toBe(true);
    expect(w.log).toEqual(["haken:zweite_leitung", `hold:${w.agent.invites[0].ziel}`]);
    w.dienst.stop();
});

test("Vorab-Haken: Konferenz läuft vor dem ersten replaceTrack", async () => {
    const w = await welt();
    await kunde(w);
    expect(await w.dienst.rueckfrage("102")).toBe(true);
    await w.uhr.vorspulen(0);
    w.agent.invites.at(-1).gegenstelleNimmtAn();
    await w.uhr.vorspulen(0);
    w.log.length = 0;
    w.dienst.vorMehrparteien(w.haken("haken"));
    expect(await w.dienst.konferenz()).toBe(true);
    expect(w.log[0]).toBe("haken:konferenz");
    expect(w.log.filter((e) => e.startsWith("replaceTrack")).length).toBe(2);
    w.dienst.stop();
});

test("Vorab-Haken: Team-Konferenz und Übergabe bei Annahme melden ihren Anlass", async () => {
    const w = await welt();
    await kunde(w);
    const gruende = [];
    w.dienst.vorMehrparteien((grund) => gruende.push(grund));
    expect(await w.dienst.konferenz("102")).toBe(true);
    expect(gruende).toEqual(["konferenz"]);
    w.dienst.stop();

    const w2 = await welt();
    await kunde(w2);
    const gruende2 = [];
    w2.dienst.vorMehrparteien((grund) => gruende2.push(grund));
    w2.dienst.uebergabeBeiAnnahme("103", { wartezeit: 5000 });
    await w2.uhr.vorspulen(0);
    expect(gruende2).toEqual(["uebergabe"]);
    w2.dienst.stop();
});

test("Vorab-Haken: Weiterleiten wartet vor dem REFER", async () => {
    const w = await welt();
    await kunde(w);
    w.dienst.vorMehrparteien(w.haken("haken"));
    expect(await w.dienst.weiterleiten("104")).toBe(true);
    expect(w.log).toEqual(["haken:uebergabe", `refer:${w.agent.invites[0].ziel}`]);
    w.dienst.stop();
});

test("Vorab-Haken: zweiten Anruf annehmen wartet vor dem Halten des ersten", async () => {
    const w = await welt();
    await kunde(w);
    w.dienst.vorMehrparteien(w.haken("haken"));
    w.agent.eingehend("0170 2222");
    await w.uhr.vorspulen(0);
    await w.dienst.annehmen();
    await w.uhr.vorspulen(0);
    expect(w.log.slice(0, 2)).toEqual(["haken:zweite_leitung", `hold:${w.agent.invites[0].ziel}`]);
    w.dienst.stop();
});

test("Vorab-Haken: Fehler blockiert nicht, Abmelden entfernt den Haken", async () => {
    const w = await welt();
    await kunde(w);
    const fehler = [];
    patchWithCleanup(console, { error: (...args) => fehler.push(args.join(" ")) });
    const abmelden = w.dienst.vorMehrparteien(() => {
        throw new TypeError("kaputt 0170 1111");
    });
    expect(await w.dienst.rueckfrage("102")).toBe(true);
    // Ablauf läuft weiter (gehalten, Rückfrage gewählt), Fehler mit Anlass und Typ geloggt, ohne Inhalt
    expect(w.dienst.state.gehaltener).not.toBe(null);
    expect(fehler).toEqual(["wb_voip: Haken vor Mehrparteien fehlgeschlagen (zweite_leitung): TypeError"]);
    abmelden();
    expect(w.dienst._vorMehrparteienHaken.size).toBe(0);
    w.dienst.stop();
});

test("laufendeMedien: nur bei genau einer laufenden Leitung", async () => {
    const w = await welt();
    expect(w.dienst.laufendeMedien(10)).toBe(null);
    await kunde(w);
    const erste = w.agent.invites.at(-1);
    const id = w.dienst.state.anruf.id;
    expect(w.dienst.laufendeMedien(id)).toBe(erste.medien);
    expect(w.dienst.laufendeMedien(id + 1)).toBe(null);
    await w.dienst.halten(true);
    expect(w.dienst.laufendeMedien(id)).toBe(null);
    await w.dienst.halten(false);
    expect(await w.dienst.rueckfrage("102")).toBe(true);
    expect(w.dienst.laufendeMedien(id)).toBe(null);
    w.dienst.stop();
});
