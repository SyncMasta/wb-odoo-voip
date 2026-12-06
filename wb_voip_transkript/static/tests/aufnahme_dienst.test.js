import { afterEach, beforeEach, describe, expect, test } from "@odoo/hoot";
import { click, queryAll } from "@odoo/hoot-dom";
import { animationFrame } from "@odoo/hoot-mock";
import { reactive } from "@odoo/owl";
import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import { mockService, mountWithCleanup } from "@web/../tests/web_test_helpers";
import { translatedTerms, translationLoaded } from "@web/core/l10n/translation";

import { AufnahmeAnzeige, laufzeit } from "@wb_voip_transkript/aufnahme_anzeige";
import { AufnahmeDienst, BUS_STATUS } from "@wb_voip_transkript/aufnahme_dienst";

import { aufnahmeWelt, kundeVerbunden } from "./aufnahme_fake";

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

/** Welt mit laufender Aufnahme des Kundengesprächs. */
async function aufnahmeLaeuft(optionen) {
    const w = await aufnahmeWelt(optionen);
    const kunde = await kundeVerbunden(w);
    await w.aufnahme.starten(kunde.anrufId, "zugestimmt");
    await w.uhr.vorspulen(0);
    expect(w.aufnahme.state.laeuft).toBe(true);
    const ctx = w.kontexte.find((k) => k.aufnahme);
    /** Namen der Ströme, die beim Recorder ``nr`` hörbar ankommen. */
    const hoert = (nr) => {
        const ziel = ctx.knoten.find((k) => k.art === "ziel" && k.stream === w.Recorder.alle[nr].stream);
        return [...ctx.quellenVon(ziel)].map((s) => s.name);
    };
    return { ...w, ...kunde, ctx, hoert };
}

test("start: Server-Antwort, zwei Recorder auf Mikrofon und Gegenstelle", async () => {
    const w = await aufnahmeLaeuft();
    const start = w.orm.letzter("wb_voip_transkript_starten");
    expect(start.args).toEqual([[w.anrufId], "zugestimmt"]);
    expect(start.kwargs).toEqual({ dauerhaft_ablehnen: false, ansage_automatisch: false });
    expect(w.Recorder.alle.length).toBe(2);
    expect(w.hoert(0)).toEqual([w.sitzung.medien.mikrofon.name]);
    expect(w.hoert(1)).toEqual([w.sitzung.medien.empfang.name]);
    expect(w.aufnahme.state.auftragId).toBe(501);
    // Stück hochladen: mit Auftrag, Token, Spur und Folge
    w.Recorder.alle[1].liefern();
    await w.uhr.vorspulen(0);
    expect(w.uploads.map((u) => [u.auftragId, u.token, u.spur, u.folge])).toEqual([[501, "tok", "1", 0]]);
    w.telefon.stop();
});

test("aufnahme_stoppt_bei_konferenz", async () => {
    const w = await aufnahmeLaeuft();
    w.log.length = 0;
    // Team-Konferenz: Rückfrage an den Kollegen, gemischt wird bei seiner Annahme
    expect(await w.telefon.konferenz("102")).toBe(true);
    await w.uhr.vorspulen(0);
    w.agent.invites.at(-1).gegenstelleNimmtAn();
    await w.uhr.vorspulen(0);
    expect(w.telefon.state.konferenz).toBe(true);
    const stopp = w.log.indexOf("recorder0:stop");
    const halten = w.log.findIndex((e) => e.startsWith("hold:"));
    const erstesReplace = w.log.findIndex((e) => e.startsWith("replaceTrack:"));
    expect(stopp).toBeGreaterThan(-1);
    expect(halten).toBeGreaterThan(stopp);
    expect(erstesReplace).toBeGreaterThan(stopp);
    // letzte Stücke vor dem Ende, Ende mit Anlass „konferenz“
    expect(w.log.indexOf("server:ende:konferenz")).toBeGreaterThan(w.log.indexOf("upload:1-0"));
    expect(w.aufnahme.state.laeuft).toBe(false);
    w.telefon.stop();
});

test("aufnahme stoppt vor Weiterleiten und vor dem zweiten Anruf", async () => {
    const w = await aufnahmeLaeuft();
    w.log.length = 0;
    await w.telefon.weiterleiten("104");
    await w.uhr.vorspulen(0);
    expect(w.log.indexOf("recorder0:stop")).toBeLessThan(w.log.findIndex((e) => e.startsWith("refer:")));
    expect(w.log).toInclude("server:ende:uebergabe");
    w.telefon.stop();

    const w2 = await aufnahmeLaeuft();
    w2.log.length = 0;
    w2.agent.eingehend("0170 2222");
    await w2.uhr.vorspulen(0);
    await w2.telefon.annehmen();
    await w2.uhr.vorspulen(0);
    expect(w2.log).toInclude("server:ende:zweite_leitung");
    w2.telefon.stop();
});

test("Sicherheitsnetz: Konferenz ohne Vorab-Haken stoppt mit Anlass konferenz", async () => {
    const w = await aufnahmeLaeuft();
    // ein Ablauf, der den Haken nicht kennt, setzt den Zustand direkt
    w.telefon.state.konferenz = true;
    await w.uhr.vorspulen(0);
    expect(w.log).toInclude("server:ende:konferenz");
    w.telefon.state.konferenz = false;
    w.telefon.stop();
});

test("halten pausiert", async () => {
    const w = await aufnahmeLaeuft();
    await w.uhr.vorspulen(2000);
    expect(w.aufnahme.state.sekunden).toBe(2);
    await w.telefon.halten(true);
    await w.uhr.vorspulen(0);
    expect(w.aufnahme.state.pausiert).toBe(true);
    expect(w.Recorder.alle.map((r) => r.state)).toEqual(["paused", "paused"]);
    await w.uhr.vorspulen(5000);
    expect(w.aufnahme.state.sekunden).toBe(2);
    await w.telefon.halten(false);
    await w.uhr.vorspulen(3000);
    expect(w.aufnahme.state.pausiert).toBe(false);
    expect(w.Recorder.alle.map((r) => r.state)).toEqual(["recording", "recording"]);
    expect(w.aufnahme.state.sekunden).toBe(5);
    expect(w.aufnahme.state.laeuft).toBe(true);
    w.telefon.stop();
});

test("lebenszeichen beim halten", async () => {
    const w = await aufnahmeLaeuft();
    const lebenszeichen = () =>
        w.orm.aufrufe.filter((a) => a.methode === "wb_voip_transkript_lebenszeichen");
    // ohne Halten keins: Stücke genügen
    await w.uhr.vorspulen(61_000);
    expect(lebenszeichen().length).toBe(0);
    await w.telefon.halten(true);
    await w.uhr.vorspulen(0);
    await w.uhr.vorspulen(59_000);
    expect(lebenszeichen().length).toBe(0);
    await w.uhr.vorspulen(1000);
    expect(lebenszeichen().map((a) => a.args)).toEqual([[501, "tok"]]);
    await w.uhr.vorspulen(60_000);
    expect(lebenszeichen().length).toBe(2);
    w.telefon.stop();
});

test("stumm macht spur 0 still", async () => {
    const w = await aufnahmeLaeuft();
    w.telefon.stumm(true);
    await w.uhr.vorspulen(0);
    expect(w.hoert(0)).toEqual([]);
    expect(w.hoert(1)).toEqual([w.sitzung.medien.empfang.name]);
    w.telefon.stumm(false);
    await w.uhr.vorspulen(0);
    expect(w.hoert(0)).toEqual([w.sitzung.medien.mikrofon.name]);
    w.telefon.stop();
});

test("upload wiederholt dreimal dann stopp", async () => {
    const w = await aufnahmeLaeuft({ upload: false });
    w.Recorder.alle[0].liefern();
    await w.uhr.vorspulen(0);
    expect(w.uploads.length).toBe(1);
    await w.uhr.vorspulen(1000);
    expect(w.uploads.length).toBe(2);
    await w.uhr.vorspulen(3000);
    expect(w.uploads.length).toBe(3);
    expect(w.aufnahme.state.laeuft).toBe(true);
    await w.uhr.vorspulen(9000);
    // drei Wiederholungen, dann Hinweis und Stopp; die letzten Stücke werden nicht mehr versucht
    expect(w.uploads.map((u) => `${u.spur}-${u.folge}`)).toEqual(["0-0", "0-0", "0-0", "0-0"]);
    expect(w.aufnahme.state.laeuft).toBe(false);
    expect(w.aufnahme.state.hinweis).toBe("Upload failed – the recording was stopped.");
    // eigener Grund: Transkript und Ergebnis zeigen den Hinweis auf eine Teilaufnahme
    expect(w.log).toInclude("server:ende:upload_fehler");
    w.telefon.stop();
});

test("upload: Netzfehler zählt wie eine Ablehnung, danach klappt es", async () => {
    let versuche = 0;
    const w = await aufnahmeLaeuft({
        upload: () => {
            versuche++;
            if (versuche === 1) {
                throw new Error("netz weg");
            }
            return true;
        },
    });
    w.Recorder.alle[0].liefern();
    await w.uhr.vorspulen(1000);
    expect(versuche).toBe(2);
    expect(w.aufnahme.state.laeuft).toBe(true);
    expect(w.aufnahme.state.hinweis).toBe(null);
    w.telefon.stop();
});

test("auflegen und Höchstdauer beenden die Aufnahme", async () => {
    const w = await aufnahmeLaeuft();
    await w.telefon.auflegen();
    await w.uhr.vorspulen(0);
    expect(w.log).toInclude("server:ende:aufgelegt");
    expect(w.aufnahme.state.laeuft).toBe(false);
    w.telefon.stop();

    const w2 = await aufnahmeLaeuft({ maxDauerS: 3 });
    await w2.uhr.vorspulen(3000);
    expect(w2.log).toInclude("server:ende:max_dauer");
    expect(w2.aufnahme.state.laeuft).toBe(false);
    w2.telefon.stop();
});

test("widerruf ruft server und verwirft", async () => {
    const w = await aufnahmeLaeuft();
    await w.aufnahme.widerrufen();
    await w.uhr.vorspulen(0);
    expect(w.log).toInclude("server:widerruf");
    expect(w.log.some((e) => e.startsWith("server:ende"))).toBe(false);
    // die beim Stopp gelieferten letzten Stücke gehen nicht mehr hinaus
    expect(w.uploads.length).toBe(0);
    expect(w.aufnahme.state.laeuft).toBe(false);
    w.telefon.stop();
});

test("widerruf: Netzfehler wird wiederholt, bis der Server ihn hat", async () => {
    const w = await aufnahmeLaeuft();
    let versuche = 0;
    w.orm.antworten["wb.voip.anruf.wb_voip_transkript_widerruf"] = () => {
        versuche++;
        if (versuche <= 6) {
            throw new Error("netz weg");
        }
        return true;
    };
    let ergebnis = null;
    w.aufnahme.widerrufen().then((ok) => (ergebnis = ok));
    await w.uhr.vorspulen(0);
    // Aufnahme lokal sofort beendet, Widerruf unterwegs: Anzeige und Warnung beim Verlassen
    expect(w.aufnahme.state.laeuft).toBe(false);
    expect(w.aufnahme.state.widerrufLaeuft).toBe(true);
    expect(w.aufnahme.state.hinweis).toBe("Revocation is being sent …");
    expect(w.fenster.verlassen.size).toBe(1);
    // weit über die ersten Wiederholungen hinaus (1 + 3 + 9 + 30 + 60 + 60 s)
    await w.uhr.vorspulen(1000 + 3000 + 9000 + 30_000 + 60_000);
    expect(versuche).toBe(6);
    expect(w.aufnahme.state.widerrufLaeuft).toBe(true);
    await w.uhr.vorspulen(60_000);
    expect(versuche).toBe(7);
    expect(ergebnis).toBe(true);
    expect(w.aufnahme.state.widerrufLaeuft).toBe(false);
    expect(w.aufnahme.state.hinweis).toBe(null);
    expect(w.fenster.verlassen.size).toBe(0);
    expect(w.uploads.length).toBe(0);
    w.telefon.stop();
});

test("widerruf: fachlicher Fehler wird dauerhaft gemeldet, nicht wiederholt", async () => {
    const w = await aufnahmeLaeuft();
    let versuche = 0;
    w.orm.antworten["wb.voip.anruf.wb_voip_transkript_widerruf"] = () => {
        versuche++;
        const fehler = new Error("x");
        fehler.data = { name: "odoo.exceptions.UserError", message: "Already applied." };
        throw fehler;
    };
    expect(await w.aufnahme.widerrufen()).toBe(false);
    expect(w.log.some((e) => e.startsWith("token:"))).toBe(false);
    await w.uhr.vorspulen(120_000);
    expect(versuche).toBe(1);
    expect(w.meldungen).toEqual([
        { text: "The revocation was refused: Already applied.", type: "danger", sticky: true },
    ]);
    expect(w.aufnahme.state.hinweis).toBe("The revocation was refused: Already applied.");
    expect(w.aufnahme.state.widerrufLaeuft).toBe(false);
    expect(w.fenster.verlassen.size).toBe(0);
    w.telefon.stop();
});

test("widerruf: abgelaufene Sitzung geht über den Token-Weg", async () => {
    const w = await aufnahmeLaeuft({ tokenAntwort: 200 });
    w.orm.antworten["wb.voip.anruf.wb_voip_transkript_widerruf"] = () => {
        const fehler = new Error("Session expired");
        fehler.data = { name: "odoo.http.SessionExpiredException", message: "Session expired" };
        throw fehler;
    };
    expect(await w.aufnahme.widerrufen()).toBe(true);
    expect(w.log).toInclude("token:widerruf:501:tok");
    expect(w.meldungen).toEqual([]);
    // kein Ende gemeldet, kein Stück hochgeladen: der Ton wird nie gesendet
    await w.uhr.vorspulen(20_000);
    expect(w.log.some((e) => e.startsWith("server:ende"))).toBe(false);
    expect(w.uploads.length).toBe(0);
    w.telefon.stop();
});

test("widerruf: Token-Weg nicht erreichbar wird wiederholt, Ablehnung nicht", async () => {
    let tokenVersuche = 0;
    const w = await aufnahmeLaeuft({
        tokenAntwort: () => {
            tokenVersuche++;
            if (tokenVersuche === 1) {
                throw new Error("netz weg");
            }
            return 409;
        },
    });
    w.orm.antworten["wb.voip.anruf.wb_voip_transkript_widerruf"] = () => {
        const fehler = new Error("Session expired");
        fehler.data = { name: "odoo.http.SessionExpiredException", message: "Session expired" };
        throw fehler;
    };
    let ergebnis = null;
    w.aufnahme.widerrufen().then((ok) => (ergebnis = ok));
    await w.uhr.vorspulen(0);
    expect(tokenVersuche).toBe(1);
    expect(w.aufnahme.state.widerrufLaeuft).toBe(true);
    await w.uhr.vorspulen(1000);
    expect(tokenVersuche).toBe(2);
    expect(ergebnis).toBe(false);
    expect(w.meldungen.length).toBe(1);
    expect(w.meldungen[0].type).toBe("danger");
    await w.uhr.vorspulen(120_000);
    expect(tokenVersuche).toBe(2);
    w.telefon.stop();
});

test("nach dem stopp bleibt der widerruf, bis das ergebnis übernommen ist", async () => {
    const w = await aufnahmeLaeuft();
    await w.aufnahme.stoppen("stopp");
    await w.uhr.vorspulen(0);
    expect(w.log).toInclude("server:ende:stopp");
    expect(w.aufnahme.state.laeuft).toBe(false);
    expect(w.aufnahme.state.beendet).toEqual({ auftragId: 501, anrufId: w.anrufId });
    expect(await w.aufnahme.widerrufen()).toBe(true);
    expect(w.log).toInclude("server:widerruf");
    expect(w.orm.letzter("wb_voip_transkript_widerruf").args).toEqual([501]);
    expect(w.aufnahme.state.beendet).toBe(null);
    // ein zweiter Widerruf hat nichts mehr zu tun
    expect(await w.aufnahme.widerrufen()).toBe(false);
    w.telefon.stop();
});

test("nach dem stopp: übernommen oder widerrufen (bus) beendet das angebot", async () => {
    const w = await aufnahmeLaeuft();
    await w.aufnahme.stoppen("stopp");
    await w.uhr.vorspulen(0);
    // anderer Auftrag oder Zwischenstand: bleibt
    w.bus(BUS_STATUS, { anruf_id: w.anrufId, auftrag_id: 999, zustand: "angewendet" });
    w.bus(BUS_STATUS, { anruf_id: w.anrufId, auftrag_id: 501, zustand: "transkribiert" });
    expect(w.aufnahme.state.beendet).toEqual({ auftragId: 501, anrufId: w.anrufId });
    w.bus(BUS_STATUS, { anruf_id: w.anrufId, auftrag_id: 501, zustand: "angewendet" });
    expect(w.aufnahme.state.beendet).toBe(null);
    expect(await w.aufnahme.widerrufen()).toBe(false);
    expect(w.log).not.toInclude("server:widerruf");
    w.telefon.stop();
});

test("nach dem stopp: abgelaufene Sitzung, widerruf per Token", async () => {
    const w = await aufnahmeLaeuft({ tokenAntwort: 200 });
    await w.aufnahme.stoppen("stopp");
    await w.uhr.vorspulen(0);
    w.orm.antworten["wb.voip.anruf.wb_voip_transkript_widerruf"] = () => {
        const fehler = new Error("Session expired");
        fehler.data = { name: "odoo.http.SessionExpiredException", message: "Session expired" };
        throw fehler;
    };
    expect(await w.aufnahme.widerrufen()).toBe(true);
    expect(w.log).toInclude("token:widerruf:501:tok");
    w.telefon.stop();
});

test("ablehnen liefert die frage nach dem löschen", async () => {
    const w = await aufnahmeWelt();
    const kunde = await kundeVerbunden(w);
    expect(await w.aufnahme.starten(kunde.anrufId, "abgelehnt", { dauerhaftAblehnen: true })).toEqual({
        abgelehnt: true,
        loeschenFragen: true,
        manager: false,
    });
    w.orm.antworten["wb.voip.anruf.wb_voip_transkript_ablehnung_loeschen"] = () => ({ gemeldet: true });
    expect(await w.aufnahme.ablehnungLoeschen(kunde.anrufId)).toEqual({ gemeldet: true });
    expect(w.orm.letzter("wb_voip_transkript_ablehnung_loeschen").args).toEqual([[kunde.anrufId]]);
    w.telefon.stop();
});

test("ablehnung am kontakt: bus-meldung widerrufen stoppt und verwirft", async () => {
    const w = await aufnahmeLaeuft();
    // Meldung zu einem anderen Anruf ändert nichts
    w.bus(BUS_STATUS, { anruf_id: w.anrufId + 1, zustand: "widerrufen" });
    await w.uhr.vorspulen(0);
    expect(w.aufnahme.state.laeuft).toBe(true);
    w.bus(BUS_STATUS, { anruf_id: w.anrufId, zustand: "widerrufen" });
    await w.uhr.vorspulen(0);
    expect(w.aufnahme.state.laeuft).toBe(false);
    expect(w.aufnahme.state.hinweis).toBe("The recording was stopped and discarded.");
    // die beim Stopp gelieferten letzten Stücke gehen nicht mehr hinaus, kein Ende, kein Widerruf
    await w.uhr.vorspulen(20_000);
    expect(w.uploads.length).toBe(0);
    expect(w.log.some((e) => e.startsWith("server:"))).toBe(false);
    w.telefon.stop();
});

// Firefox im Labor (06.12.2026): Strom der Gegenstelle ohne Tonspur, createMediaStreamSource warf
// eine englische Browsermeldung. Jetzt: vorher prüfen, kein Auftrag, keine Einwilligung, klare Meldung.
const OHNE_GEGENSTELLE =
    "No audio from the other party – recording not possible. Please use another browser or inform your administrator.";
const OHNE_MIKROFON =
    "No audio from your microphone – recording not possible. Please check the microphone or inform your administrator.";

/** Startversuch ohne Ton: nichts beim Server, kein Recorder, kein AudioContext, danach startbar. */
async function startOhneTon(welt, kunde, meldung) {
    await expect(welt.aufnahme.starten(kunde.anrufId, "zugestimmt")).rejects.toThrow(meldung);
    await welt.uhr.vorspulen(20_000);
    expect(welt.orm.zaehle("wb_voip_transkript_starten")).toBe(0);
    expect(welt.orm.zaehle("wb_voip_transkript_ende")).toBe(0);
    expect(welt.Recorder.alle.length).toBe(0);
    expect(welt.kontexte.some((k) => k.aufnahme)).toBe(false);
    expect(welt.uploads.length).toBe(0);
    expect(welt.aufnahme.state.laeuft).toBe(false);
    // kein hängender Lauf: das Hindernis „läuft schon“ bleibt aus
    expect(welt.aufnahme.hindernis(kunde.anrufId)).toBe(null);
}

test("ohne tonspur der gegenstelle: kein start, klare meldung", async () => {
    const w = await aufnahmeWelt();
    const kunde = await kundeVerbunden(w);
    kunde.sitzung.medien.empfang.spuren = [];
    await startOhneTon(w, kunde, OHNE_GEGENSTELLE);
    w.telefon.stop();
});

test("beendete tonspur der gegenstelle zählt wie keine", async () => {
    const w = await aufnahmeWelt();
    const kunde = await kundeVerbunden(w);
    kunde.sitzung.medien.empfang.spuren[0].readyState = "ended";
    await startOhneTon(w, kunde, OHNE_GEGENSTELLE);
    w.telefon.stop();
});

test("ohne tonspur des mikrofons: kein start, klare meldung", async () => {
    const w = await aufnahmeWelt();
    const kunde = await kundeVerbunden(w);
    kunde.sitzung.medien.mikrofon.spuren = [];
    await startOhneTon(w, kunde, OHNE_MIKROFON);
    w.telefon.stop();
});

test("tonspur endet während der serverantwort: auftrag endet ohne stück (stopp)", async () => {
    const w = await aufnahmeWelt();
    const kunde = await kundeVerbunden(w);
    const starten = w.orm.antworten["wb.voip.anruf.wb_voip_transkript_starten"];
    w.orm.antworten["wb.voip.anruf.wb_voip_transkript_starten"] = (args, kwargs) => {
        kunde.sitzung.medien.empfang.spuren[0].readyState = "ended";
        return starten(args, kwargs);
    };
    await expect(w.aufnahme.starten(kunde.anrufId, "zugestimmt")).rejects.toThrow(OHNE_GEGENSTELLE);
    await w.uhr.vorspulen(20_000);
    // derselbe Weg wie andere Startfehler: Ende „stopp“, ohne Stück setzt der Server „abgebrochen“
    expect(w.orm.letzter("wb_voip_transkript_ende").args).toEqual([501, "stopp"]);
    expect(w.Recorder.alle.length).toBe(0);
    expect(w.uploads.length).toBe(0);
    expect(w.kontexte.find((k) => k.aufnahme).geschlossen).toBe(true);
    expect(w.aufnahme.state.laeuft).toBe(false);
    expect(w.aufnahme.state.beendet).toBe(null);
    expect(w.aufnahme.hindernis(kunde.anrufId)).toBe(null);
    w.telefon.stop();
});

test("kein localStorage", async () => {
    const vorher = [localStorage.length, sessionStorage.length];
    let idb = 0;
    const open = indexedDB.open;
    indexedDB.open = (...args) => {
        idb++;
        return open.apply(indexedDB, args);
    };
    try {
        const w = await aufnahmeLaeuft();
        w.Recorder.alle[0].liefern();
        w.Recorder.alle[1].liefern();
        await w.uhr.vorspulen(1000);
        await w.aufnahme.stoppen("stopp");
        await w.uhr.vorspulen(0);
        expect(w.uploads.length).toBe(4);
        w.telefon.stop();
    } finally {
        indexedDB.open = open;
    }
    expect([localStorage.length, sessionStorage.length]).toEqual(vorher);
    expect(idb).toBe(0);
});

test("Neben-Tab: keine Aufnahme, Zustand nur aus dem Bus", async () => {
    let busRueckruf = null;
    const dienst = new AufnahmeDienst({
        orm: { call: async () => ({}) },
        telefon: { state: reactive({ halter: false, anruf: null }), laufendeMedien: () => null },
        uhr: { setInterval() {}, clearInterval() {}, setTimeout() {}, clearTimeout() {} },
        busService: {
            subscribe(typ, rueckruf) {
                expect(typ).toBe(BUS_STATUS);
                busRueckruf = rueckruf;
            },
        },
    });
    expect(dienst.hindernis(7)).toBe("Recording is only possible in the browser tab that holds the phone.");
    await expect(dienst.starten(7, "zugestimmt")).rejects.toThrow();
    busRueckruf({ anruf_id: 7, zustand: "aufnahme" });
    expect(dienst.state.fremd).toEqual({ anrufId: 7, zustand: "aufnahme" });
    expect(dienst.aktiv).toBe(true);
    busRueckruf({ anruf_id: 7, zustand: "hochgeladen" });
    expect(dienst.state.fremd).toBe(null);
    // ungültige Nutzlast wird ignoriert
    busRueckruf({ anruf_id: "7", zustand: "aufnahme" });
    expect(dienst.state.fremd).toBe(null);
});

// --- Anzeige ---------------------------------------------------------------------------------

function fakeAufnahme(werte = {}) {
    const aufruf = [];
    return {
        aufruf,
        state: reactive({
            laeuft: true,
            pausiert: false,
            sekunden: 65,
            auftragId: 501,
            anrufId: 10,
            hinweis: null,
            fremd: null,
            widerrufLaeuft: false,
            beendet: null,
            ...werte,
        }),
        stoppen: async (grund) => aufruf.push(`stoppen:${grund}`),
        widerrufen: async () => {
            aufruf.push("widerrufen");
            return true;
        },
        ansageAbbrechen() {},
    };
}

test("anzeige bleibt sichtbar", async () => {
    const aufnahme = fakeAufnahme();
    mockService("wb_voip_transkript.aufnahme", aufnahme);
    await mountWithCleanup(AufnahmeAnzeige);
    expect(".o_wb_voip_transkript_anzeige").toHaveCount(1);
    expect(".o_wb_voip_transkript_zeit").toHaveText("1:05");
    // kein Schließen-Knopf, nur Stopp und Widerruf
    expect(".o_wb_voip_transkript_anzeige .btn-close").toHaveCount(0);
    expect(queryAll(".o_wb_voip_transkript_anzeige button").length).toBe(2);
    aufnahme.state.sekunden = 66;
    await animationFrame();
    expect(".o_wb_voip_transkript_zeit").toHaveText("1:06");
    aufnahme.state.pausiert = true;
    await animationFrame();
    expect(".o_wb_voip_transkript_anzeige").toHaveText(/Recording paused/);
    await click(".o_wb_voip_transkript_stopp");
    await click(".o_wb_voip_transkript_widerruf");
    await animationFrame();
    expect(aufnahme.aufruf).toEqual(["stoppen:stopp", "widerrufen"]);
});

test("anzeige kompakt: Punkt mit Laufzeit, im Neben-Tab nur der Punkt", async () => {
    const aufnahme = fakeAufnahme({ laeuft: false, fremd: { anrufId: 10, zustand: "aufnahme" } });
    mockService("wb_voip_transkript.aufnahme", aufnahme);
    await mountWithCleanup(AufnahmeAnzeige, { props: { kompakt: true } });
    expect(".o_wb_voip_transkript_anzeige_kompakt .o_wb_voip_transkript_punkt").toHaveCount(1);
    expect(".o_wb_voip_transkript_zeit").toHaveCount(0);
    aufnahme.state.fremd = null;
    await animationFrame();
    expect(".o_wb_voip_transkript_anzeige_kompakt").toHaveCount(0);
});

test("anzeige: nach dem stopp bleibt widerrufen sichtbar", async () => {
    const aufnahme = fakeAufnahme({ laeuft: false, beendet: { auftragId: 501, anrufId: 10 } });
    mockService("wb_voip_transkript.aufnahme", aufnahme);
    await mountWithCleanup(AufnahmeAnzeige, { props: { anrufId: 10 } });
    expect(".o_wb_voip_transkript_anzeige").toHaveCount(0);
    expect(".o_wb_voip_transkript_beendet").toHaveCount(1);
    await click(".o_wb_voip_transkript_widerruf_nachher");
    await animationFrame();
    expect(aufnahme.aufruf).toEqual(["widerrufen"]);
    aufnahme.state.beendet = null;
    await animationFrame();
    expect(".o_wb_voip_transkript_beendet").toHaveCount(0);
});

test("anzeige: nach dem stopp nur beim passenden anruf, nie kompakt", async () => {
    const aufnahme = fakeAufnahme({ laeuft: false, beendet: { auftragId: 501, anrufId: 10 } });
    mockService("wb_voip_transkript.aufnahme", aufnahme);
    await mountWithCleanup(AufnahmeAnzeige, { props: { anrufId: 11 } });
    expect(".o_wb_voip_transkript_beendet").toHaveCount(0);
    // Anruf noch ohne ID (Anrufansicht übergibt 0): nicht die Aufnahme eines anderen Anrufs zeigen
    await mountWithCleanup(AufnahmeAnzeige, { props: { anrufId: 0 } });
    expect(".o_wb_voip_transkript_beendet").toHaveCount(0);
    await mountWithCleanup(AufnahmeAnzeige, { props: { kompakt: true } });
    expect(".o_wb_voip_transkript_beendet").toHaveCount(0);
});

test("anzeige: Widerruf unterwegs bleibt sichtbar", async () => {
    const aufnahme = fakeAufnahme({
        laeuft: false,
        widerrufLaeuft: true,
        hinweis: "Revocation is being sent …",
    });
    mockService("wb_voip_transkript.aufnahme", aufnahme);
    await mountWithCleanup(AufnahmeAnzeige);
    expect(".o_wb_voip_transkript_widerruf_laeuft").toHaveText("Revocation is being sent …");
    aufnahme.state.widerrufLaeuft = false;
    aufnahme.state.hinweis = null;
    await animationFrame();
    expect(".o_wb_voip_transkript_widerruf_laeuft").toHaveCount(0);
});

test("laufzeit formatiert Minuten und Stunden", () => {
    expect(laufzeit(0)).toBe("0:00");
    expect(laufzeit(65)).toBe("1:05");
    expect(laufzeit(3725)).toBe("1:02:05");
});
