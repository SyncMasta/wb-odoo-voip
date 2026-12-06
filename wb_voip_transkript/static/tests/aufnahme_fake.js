// Test-Doubles für die Aufnahme: MediaRecorder, AudioContext mit Ansage-Wiedergabe und eine
// verbundene Telefon-Welt (echter TelefonDienst mit den SIP-Fakes aus wb_voip).

import { TelefonDienst } from "@wb_voip/dienste/telefon_dienst";
import {
    FakeAgentFabrik,
    FakeAudioContext,
    FakeKanalNetz,
    FakeKlaenge,
    FakeOrm,
    FakeSperren,
    FakeSpur,
    FakeUhr,
} from "@wb_voip/../tests/sip_fake";

import { AufnahmeDienst } from "@wb_voip_transkript/aufnahme_dienst";

/** Erzeugt eine MediaRecorder-Klasse, die jede Instanz und jeden Aufruf in ``log`` festhält. */
export function fakeRecorderKlasse(log = []) {
    const alle = [];
    class FakeRecorder extends EventTarget {
        constructor(stream, optionen) {
            super();
            this.stream = stream;
            this.optionen = optionen;
            this.state = "inactive";
            this.timeslice = null;
            this.nr = alle.length;
            alle.push(this);
        }
        start(timeslice) {
            this.state = "recording";
            this.timeslice = timeslice;
            log.push(`recorder${this.nr}:start`);
        }
        pause() {
            this.state = "paused";
            log.push(`recorder${this.nr}:pause`);
        }
        resume() {
            this.state = "recording";
            log.push(`recorder${this.nr}:resume`);
        }
        stop() {
            if (this.state === "inactive") {
                return;
            }
            this.state = "inactive";
            log.push(`recorder${this.nr}:stop`);
            // wie der Browser: letztes Stück, dann „stop“
            this.liefern(new Blob([`ende-${this.nr}`]));
            this.dispatchEvent(new Event("stop"));
        }
        /** Ein Stück liefern (wie nach Ablauf der timeslice). */
        liefern(blob = new Blob([`ton-${this.nr}`])) {
            const ereignis = new Event("dataavailable");
            ereignis.data = blob;
            this.dispatchEvent(ereignis);
        }
    }
    FakeRecorder.alle = alle;
    FakeRecorder.log = log;
    return FakeRecorder;
}

/** AudioContext-Ersatz, der zusätzlich eine Ansage dekodieren und abspielen kann. */
export class FakeAnsageKontext extends FakeAudioContext {
    constructor() {
        super();
        this.dekodiert = [];
    }
    decodeAudioData(daten) {
        this.dekodiert.push(daten);
        return Promise.resolve({ laenge: daten?.byteLength || 0 });
    }
    createBufferSource() {
        const quelle = {
            art: "ansage",
            ziele: [],
            getrennt: false,
            gestartet: false,
            buffer: null,
            onended: null,
            connect(ziel) {
                quelle.ziele.push(ziel);
                return ziel;
            },
            disconnect() {
                quelle.ziele = [];
                quelle.getrennt = true;
            },
            start() {
                quelle.gestartet = true;
            },
            stop() {
                quelle.onended?.();
            },
            /** Test: Ansage zu Ende gespielt. */
            fertig() {
                quelle.onended?.();
            },
        };
        this.knoten.push(quelle);
        return quelle;
    }
    get ansage() {
        return this.knoten.find((k) => k.art === "ansage");
    }
}

/**
 * Verbundener Telefon-Dienst plus Aufnahme-Dienst. ``hochladen`` antwortet nach ``upload``
 * (true/false oder Funktion), ``orm`` kennt die Transkript-Methoden.
 */
export async function aufnahmeWelt({
    upload = true,
    format = "kanaele",
    maxDauerS = 5400,
    // Token-Widerruf ohne Sitzung: HTTP-Status oder Funktion; Standard Netzfehler
    tokenAntwort = () => {
        throw new Error("netz weg");
    },
} = {}) {
    const uhr = new FakeUhr();
    const fabrik = new FakeAgentFabrik(uhr);
    const orm = new FakeOrm();
    const log = [];
    const kontexte = [];
    orm.antworten["wb.voip.anruf.wb_voip_transkript_starten"] = (args) =>
        args[1] === "abgelehnt"
            ? { abgelehnt: true, loeschen_fragen: true, manager: false }
            : { auftrag_id: 501, token: "tok", format, stueck_s: 10, max_dauer_s: maxDauerS };
    orm.antworten["wb.voip.anruf.wb_voip_transkript_ende"] = (args) => {
        log.push(`server:ende:${args[1]}`);
        return { zustand: "hochgeladen" };
    };
    orm.antworten["wb.voip.anruf.wb_voip_transkript_lebenszeichen"] = () => ({ zustand: "aufnahme" });
    orm.antworten["wb.voip.anruf.wb_voip_transkript_widerruf"] = () => {
        log.push("server:widerruf");
        return true;
    };
    const telefon = new TelefonDienst({
        orm,
        sperren: new FakeSperren(),
        kanal: new FakeKanalNetz().kanal(),
        uhr,
        tabId: "tab-aufnahme",
        agentFabrik: fabrik.fabrik,
        klaenge: new FakeKlaenge(),
        audioKontext: () => {
            const ctx = new FakeAnsageKontext();
            kontexte.push(ctx);
            return ctx;
        },
    });
    telefon.start();
    await uhr.vorspulen(0);
    const Recorder = fakeRecorderKlasse(log);
    const uploads = [];
    const meldungen = [];
    // window-Ersatz: merkt sich die angemeldeten beforeunload-Rückrufe
    const fenster = {
        verlassen: new Set(),
        addEventListener(typ, fn) {
            if (typ === "beforeunload") {
                fenster.verlassen.add(fn);
            }
        },
        removeEventListener(typ, fn) {
            if (typ === "beforeunload") {
                fenster.verlassen.delete(fn);
            }
        },
    };
    // Bus-Ersatz: ``bus(typ, nutzlast)`` stellt eine Server-Meldung zu
    const busRueckrufe = {};
    const bus = (typ, nutzlast) => busRueckrufe[typ]?.(nutzlast);
    const aufnahme = new AufnahmeDienst({
        orm,
        telefon,
        uhr,
        busService: {
            subscribe(typ, rueckruf) {
                busRueckrufe[typ] = rueckruf;
            },
        },
        Recorder,
        audioKontext: () => {
            const ctx = new FakeAnsageKontext();
            ctx.aufnahme = true;
            kontexte.push(ctx);
            return ctx;
        },
        hochladen: async (stueck) => {
            uploads.push(stueck);
            log.push(`upload:${stueck.spur}-${stueck.folge}`);
            return typeof upload === "function" ? upload(stueck) : upload;
        },
        tokenWiderruf: async (lauf) => {
            log.push(`token:widerruf:${lauf.auftragId}:${lauf.token}`);
            return typeof tokenAntwort === "function" ? tokenAntwort(lauf) : tokenAntwort;
        },
        laden: async () => new ArrayBuffer(8),
        meldung: (text, optionen) => meldungen.push({ text, ...optionen }),
        fenster,
    });
    const agent = fabrik.letzterAgent;
    // hold, refer und replaceTrack jeder neuen Sitzung ins gemeinsame Log
    const invite = agent.invite.bind(agent);
    agent.invite = (ziel) => {
        const sitzung = invite(ziel);
        for (const name of ["hold", "refer"]) {
            const original = sitzung[name].bind(sitzung);
            sitzung[name] = (...a) => {
                log.push(`${name}:${ziel}`);
                return original(...a);
            };
        }
        // wie ein echter MediaStream: je eine laufende Tonspur (Tests leeren ``spuren`` oder setzen
        // ``readyState`` auf „ended“, um einen Strom ohne Ton nachzustellen)
        for (const strom of [sitzung.medien.mikrofon, sitzung.medien.empfang]) {
            const spur = new FakeSpur(`${strom.name}-spur`);
            spur.readyState = "live";
            strom.spuren = [spur];
            strom.getAudioTracks = () => strom.spuren;
        }
        const sender = sitzung.medien.sender;
        const ersetzen = sender.replaceTrack.bind(sender);
        sender.replaceTrack = (spur) => {
            log.push(`replaceTrack:${ziel}`);
            return ersetzen(spur);
        };
        return sitzung;
    };
    return { uhr, orm, telefon, aufnahme, agent, log, kontexte, Recorder, uploads, meldungen, fenster, bus };
}

/** Kunde anrufen und annehmen lassen; liefert Sitzung und Anruf-ID. */
export async function kundeVerbunden(welt) {
    await welt.telefon.waehlen("0170 1111");
    const sitzung = welt.agent.invites.at(-1);
    sitzung.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(0);
    return { sitzung, anrufId: welt.telefon.state.anruf.id };
}
