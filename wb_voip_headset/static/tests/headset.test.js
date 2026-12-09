import { afterEach, beforeEach, describe, expect, test } from "@odoo/hoot";
import { translatedTerms, translationLoaded } from "@web/core/l10n/translation";

import { HeadsetDienst, ECHO_MS, HAELT_MS, MOMENT_MS } from "@wb_voip_headset/headset_dienst";
import { TelefonBefehle } from "@wb_voip/dienste/telefon_befehle";
import { TelefonDienst } from "@wb_voip/dienste/telefon_dienst";
import {
    FakeAgentFabrik,
    FakeKanalNetz,
    FakeKlaenge,
    FakeOrm,
    FakeSperren,
    FakeUhr,
} from "@wb_voip/../tests/sip_fake";
import { EXT } from "./headset_fake";
import { PROFILE, ausgabeBauen, eingabeLesen, profilFuer } from "@wb_voip_headset/hid_profile";

import {
    FakeGeraet,
    FakeHid,
    FakeKanal,
    FakeSpeicher,
    befehleAttrappe,
    dongleSammlungen,
    geteiltesHeadset,
    jabraSammlungen,
    ruhe,
    telefonAttrappe,
    telefonieSammlungen,
    uhr,
} from "./headset_fake";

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

const report = (reportId, bytes) => ({ reportId, data: new DataView(Uint8Array.from(bytes).buffer) });

// --- Profil ------------------------------------------------------------------------

test("Profilwahl: Yealink über die Hersteller-ID, sonst allgemeines HID-Telefonie-Profil", () => {
    const yealink = profilFuer(new FakeGeraet({ vendorId: 0x6993 }));
    expect(yealink.art).toBe("yealink");
    expect(yealink.telefonie).toBe(true);
    const anderes = profilFuer(new FakeGeraet({ vendorId: 0x0b0e }));
    expect(anderes.art).toBe("allgemein");
    expect(anderes.telefonie).toBe(true);
    const maus = profilFuer(
        new FakeGeraet({
            collections: [{ usagePage: 0x01, usage: 0x02, children: [], inputReports: [], outputReports: [], featureReports: [] }],
        })
    );
    expect(maus.telefonie).toBe(false);
});

test("Eingabe: absolute Hook-Meldung, Mute und Flash aus den Report-Deskriptoren", () => {
    const profil = profilFuer(new FakeGeraet());
    expect(eingabeLesen(profil, report(1, [0b001]))).toEqual({ hook: true, stumm: false, flash: false });
    expect(eingabeLesen(profil, report(1, [0b000]))).toEqual({ hook: false, stumm: false, flash: false });
    expect(eingabeLesen(profil, report(1, [0b011]))).toEqual({ hook: true, stumm: true, flash: false });
    expect(eingabeLesen(profil, report(1, [0b100]))).toEqual({ hook: false, stumm: false, flash: true });
    // unbekannte Report-ID: nichts erkannt
    expect(eingabeLesen(profil, report(7, [0xff]))).toBe(null);
});

test("Eingabe: Bitlage folgt dem Deskriptor (Herstellerbyte davor)", () => {
    const profil = profilFuer(new FakeGeraet({ collections: telefonieSammlungen({ versatz: true }) }));
    expect(eingabeLesen(profil, report(1, [0xff, 0b001]))).toEqual({ hook: true, stumm: false, flash: false });
    expect(eingabeLesen(profil, report(1, [0x01, 0b000]))).toEqual({ hook: false, stumm: false, flash: false });
    // zu kurzer Report: Felder fehlen, nichts erfunden
    expect(eingabeLesen(profil, report(1, [0xff]))).toBe(null);
});

test("Eingabe: Hook als Impuls (relatives Feld)", () => {
    const profil = profilFuer(new FakeGeraet({ collections: telefonieSammlungen({ hookAbsolut: false }) }));
    expect(eingabeLesen(profil, report(1, [0b001]))).toEqual({ hookImpuls: true, stumm: false, flash: false });
    expect(eingabeLesen(profil, report(1, [0b000]))).toEqual({ hookImpuls: false, stumm: false, flash: false });
});

test("Eingabe: Tasten als Array-Feld", () => {
    const profil = profilFuer(new FakeGeraet({ collections: telefonieSammlungen({ alsArray: true }) }));
    expect(eingabeLesen(profil, report(1, [3]))).toEqual({ hook: false, stumm: false, flash: true });
    expect(eingabeLesen(profil, report(1, [1]))).toEqual({ hook: true, stumm: false, flash: false });
    expect(eingabeLesen(profil, report(1, [0]))).toEqual({ hook: false, stumm: false, flash: false });
});

test("Ausgabe: LEDs für Klingeln, Gespräch und Stumm", () => {
    const profil = profilFuer(new FakeGeraet());
    const z = (werte) => ({ klingelt: false, belegt: false, stumm: false, gehalten: false, ...werte });
    const bytes = (zustand) => ausgabeBauen(profil, zustand).map((r) => [r.reportId, Array.from(r.daten)]);
    // Off-Hook Bit 0, Mute Bit 1, Ring Bit 2
    expect(bytes(z({}))).toEqual([[2, [0]]]);
    expect(bytes(z({ klingelt: true }))).toEqual([[2, [0b100]]]);
    expect(bytes(z({ belegt: true }))).toEqual([[2, [0b001]]]);
    expect(bytes(z({ belegt: true, stumm: true }))).toEqual([[2, [0b011]]]);
    const ohneLed = profilFuer(new FakeGeraet({ collections: telefonieSammlungen({ mitLed: false }) }));
    expect(ausgabeBauen(ohneLed, z({ klingelt: true }))).toEqual([]);
});

// --- Dienst ------------------------------------------------------------------------

function welt({ halter = true, geraet = new FakeGeraet(), erlaubt = true, antwort, hid, speicher = null } = {}) {
    const telefon = telefonAttrappe(halter);
    const befehle = befehleAttrappe(antwort);
    const meldungen = [];
    const kanal = new FakeKanal();
    const u = uhr();
    const h = hid === undefined ? new FakeHid({ erlaubt: erlaubt && geraet ? [geraet] : [], angeboten: geraet ? [geraet] : [] }) : hid;
    const dienst = new HeadsetDienst({
        hid: h,
        befehle,
        telefon,
        notification: { add: (text, opt) => meldungen.push([text, opt?.type]) },
        kanalFabrik: () => kanal,
        jetzt: u.jetzt,
        speicher,
    });
    return { telefon, befehle, meldungen, kanal, uhr: u, hid: h, geraet, dienst };
}

test("nur im Telefon-Tab aktiv: Neben-Tab fragt keine Geräte ab, Wechsel startet und stoppt", async () => {
    const w = welt({ halter: false });
    w.dienst.start();
    await ruhe();
    expect(w.hid.abfragen).toBe(0);
    expect(w.geraet.opened).toBe(false);
    expect(w.dienst.state.aktiv).toBe(false);
    // Tab übernimmt das Telefon
    w.telefon.state.halter = true;
    await ruhe();
    expect(w.hid.abfragen).toBe(1);
    expect(w.geraet.opened).toBe(true);
    expect(w.dienst.state.verbunden).toBe(true);
    // Erste Ausgabe gleicht die LEDs ab
    expect(w.geraet.gesendet).toEqual([[2, [0]]]);
    // Tab gibt das Telefon ab: Gerät geschlossen, Eingaben wirkungslos
    w.telefon.state.halter = false;
    await ruhe();
    expect(w.geraet.opened).toBe(false);
    expect(w.dienst.state.aktiv).toBe(false);
    w.befehle._z.klingelt = true;
    w.geraet.druecken(1, [0b001]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual([]);
    w.dienst.stop();
});

test("Hook ist ein Zustand: abheben beim Klingeln nimmt an, auflegen im Gespräch legt auf", async () => {
    const w = welt();
    w.dienst.start();
    await ruhe();
    w.befehle.setzen({ klingelt: true });
    await ruhe();
    expect(w.geraet.gesendet.at(-1)).toEqual([2, [0b100]]);
    w.uhr.t += ECHO_MS + 1;
    w.geraet.druecken(1, [0b001]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["annehmen"]);
    w.befehle.setzen({ klingelt: false, belegt: true });
    await ruhe();
    expect(w.geraet.gesendet.at(-1)).toEqual([2, [0b001]]);
    w.uhr.t += ECHO_MS + 1;
    // Mute bei abgehobenem Hörer: Hook-Bit bleibt 1, kein zweites Annehmen
    w.geraet.druecken(1, [0b011]);
    w.geraet.druecken(1, [0b001]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["annehmen", "stumm"]);
    // Flash hält
    w.geraet.druecken(1, [0b101]);
    w.geraet.druecken(1, [0b001]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["annehmen", "stumm", "halten"]);
    // Auflegen am Headset
    w.geraet.druecken(1, [0b000]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["annehmen", "stumm", "halten", "auflegen"]);
    w.dienst.stop();
});

test("Echo nach eigener Ausgabe wird ignoriert; kein Auflegen durch ein spätes Echo", async () => {
    const w = welt();
    w.dienst.start();
    await ruhe();
    // Annahme über Odoo: LED Off-Hook an
    w.befehle.setzen({ belegt: true });
    await ruhe();
    // Gerät meldet erst den alten, dann den gespiegelten Zustand innerhalb von 300 ms
    w.uhr.t += 50;
    w.geraet.druecken(1, [0b000]);
    w.uhr.t += 50;
    w.geraet.druecken(1, [0b001]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual([]);
    expect(w.dienst.state.ereignisse.some((e) => e.text.includes("echo"))).toBe(true);
    // Stumm über Odoo: Mute-LED an, das Gerät spiegelt Mute innerhalb von 300 ms
    w.uhr.t += ECHO_MS + 1;
    w.befehle.setzen({ stumm: true });
    await ruhe();
    w.uhr.t += 20;
    w.geraet.druecken(1, [0b011]);
    w.geraet.druecken(1, [0b001]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual([]);
    // Nach Ablauf der Frist wirkt die Mute-Taste wieder
    w.uhr.t += ECHO_MS + 1;
    w.geraet.druecken(1, [0b011]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["stumm"]);
    // Auflegen über Odoo: Gerät spiegelt Hook 0, nichts passiert
    w.befehle.setzen({ belegt: false, stumm: false });
    await ruhe();
    w.uhr.t += 10;
    w.geraet.druecken(1, [0b000]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["stumm"]);
    w.dienst.stop();
});

test("Gerät ohne Off-Hook-LED: unbekannter Hook-Zustand legt nie auf", async () => {
    const geraet = new FakeGeraet({ collections: telefonieSammlungen({ mitLed: false }) });
    const w = welt({ geraet });
    w.dienst.start();
    await ruhe();
    expect(geraet.gesendet).toEqual([]);
    w.befehle.setzen({ belegt: true });
    await ruhe();
    // erste Meldung des Geräts: Hook 0 während des Gesprächs (Mute-Druck) – kein Auflegen
    geraet.druecken(1, [0b010]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["stumm"]);
    w.dienst.stop();
});

test("Impuls-Gerät: Hook-Taste nimmt beim Klingeln an und legt im Gespräch auf", async () => {
    const geraet = new FakeGeraet({ collections: telefonieSammlungen({ hookAbsolut: false }) });
    const w = welt({ geraet });
    w.dienst.start();
    await ruhe();
    w.befehle.setzen({ klingelt: true });
    w.uhr.t += ECHO_MS + 1;
    geraet.druecken(1, [0b001]);
    geraet.druecken(1, [0b000]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["annehmen"]);
    w.befehle.setzen({ klingelt: false, belegt: true });
    w.uhr.t += ECHO_MS + 1;
    geraet.druecken(1, [0b001]);
    geraet.druecken(1, [0b000]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["annehmen", "auflegen"]);
    w.dienst.stop();
});

test("Hinweis der Befehls-Schnittstelle erscheint als Benachrichtigung", async () => {
    const w = welt({ antwort: () => ({ ok: false, hinweis: "There is no active call." }) });
    w.dienst.start();
    await ruhe();
    w.geraet.druecken(1, [0b100]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["halten"]);
    expect(w.meldungen).toEqual([["There is no active call.", "warning"]]);
    w.dienst.stop();
});

test("Abziehen und Wiedereinstecken: Meldung ohne Fehler, Wiederverbindung ohne neue Anfrage", async () => {
    const w = welt();
    w.dienst.start();
    await ruhe();
    expect(w.dienst.state.verbunden).toBe(true);
    w.hid.abziehen(w.geraet);
    await ruhe();
    expect(w.dienst.state.verbunden).toBe(false);
    expect(w.meldungen).toEqual([["Headset disconnected.", "info"]]);
    // Zustandswechsel ohne Gerät: kein Senden, kein Fehler
    w.befehle.setzen({ klingelt: true });
    await ruhe();
    w.geraet.gesendet = [];
    w.hid.einstecken(w.geraet);
    await ruhe();
    expect(w.dienst.state.verbunden).toBe(true);
    expect(w.hid.anfragen).toEqual([]);
    // Wiederverbunden: LEDs zeigen gleich den aktuellen Zustand
    expect(w.geraet.gesendet).toEqual([[2, [0b100]]]);
    w.dienst.stop();
});

test("Senden scheitert: kein Fehler nach außen", async () => {
    const geraet = new FakeGeraet({ sendenFehler: true });
    const w = welt({ geraet });
    w.dienst.start();
    await ruhe();
    w.befehle.setzen({ klingelt: true });
    await ruhe();
    expect(w.dienst.state.verbunden).toBe(true);
    w.dienst.stop();
});

test("ohne WebHID: Hinweis statt Verbinden, nichts bricht", async () => {
    const w = welt({ hid: null });
    w.dienst.start();
    await ruhe();
    expect(w.dienst.state.unterstuetzt).toBe(false);
    expect(await w.dienst.verbinden()).toBe(false);
    w.telefon.state.halter = false;
    w.telefon.state.halter = true;
    await ruhe();
    w.dienst.stop();
});

test("ohne Gerät: kein Browser-Dialog, nur getDevices", async () => {
    const w = welt({ erlaubt: false });
    w.dienst.start();
    await ruhe();
    expect(w.hid.anfragen).toEqual([]);
    expect(w.hid.abfragen).toBe(1);
    expect(w.dienst.state.verbunden).toBe(false);
    w.dienst.stop();
});

test("Verbinden im Telefon-Tab: requestDevice mit Telefonie-Filter, öffnet das Gerät", async () => {
    const w = welt({ erlaubt: false });
    w.dienst.start();
    await ruhe();
    expect(await w.dienst.verbinden()).toBe(true);
    await ruhe();
    expect(w.hid.anfragen).toEqual([{ filters: [{ usagePage: 0x0b }] }]);
    expect(w.geraet.opened).toBe(true);
    expect(w.dienst.state.verbunden).toBe(true);
    expect(w.dienst.state.geraet).toEqual({
        name: "Test Headset",
        vendorId: "0x1234",
        productId: "0x00AB",
        profil: "HID Telephony",
        teile: 1,
    });
    w.dienst.stop();
});

test("Verbinden im Neben-Tab: Gerät bleibt zu, der Telefon-Tab wird angestoßen", async () => {
    const w = welt({ halter: false, erlaubt: false });
    w.dienst.start();
    expect(await w.dienst.verbinden()).toBe(true);
    await ruhe();
    expect(w.geraet.opened).toBe(false);
    expect(w.kanal.gesendet).toEqual([{ art: "geaendert" }]);
    expect(w.dienst.state.geraet.name).toBe("Test Headset");
    w.dienst.stop();
});

test("Anstoß aus einem anderen Tab: Telefon-Tab sucht erlaubte Geräte neu", async () => {
    const w = welt({ erlaubt: false });
    w.dienst.start();
    await ruhe();
    expect(w.dienst.state.verbunden).toBe(false);
    w.hid.erlaubt.push(w.geraet);
    w.kanal.empfangen({ art: "geaendert" });
    await ruhe();
    expect(w.dienst.state.verbunden).toBe(true);
    // Gerät im anderen Tab getrennt (vergessen): Telefon-Tab schließt es
    w.geraet.vergessen = true;
    w.kanal.empfangen({ art: "geaendert" });
    await ruhe();
    expect(w.dienst.state.verbunden).toBe(false);
    w.dienst.stop();
});

test("Trennen: Gerät geschlossen und vergessen, kein Wiederverbinden", async () => {
    const w = welt();
    w.dienst.start();
    await ruhe();
    await w.dienst.trennen();
    await ruhe();
    expect(w.geraet.vergessen).toBe(true);
    expect(w.dienst.state.verbunden).toBe(false);
    expect(w.dienst.state.geraet).toBe(null);
    // im Telefon-Tab selbst ist kein Anstoß nötig
    expect(w.kanal.gesendet).toEqual([]);
    w.dienst.stop();
});

test("Selbsttest: erkannte Ereignisse und unbekannte Reports nur mit Länge", async () => {
    const w = welt();
    w.dienst.start();
    await ruhe();
    w.geraet.druecken(1, [0b010]);
    w.geraet.druecken(9, [0xde, 0xad, 0xbe]);
    await ruhe();
    const texte = w.dienst.state.ereignisse.map((e) => e.text);
    expect(texte.some((t) => t.startsWith("Mute"))).toBe(true);
    expect(texte).toInclude("Report 9 not recognised (3 bytes)");
    // keine Rohdaten im Selbsttest
    expect(texte.join(" ")).not.toMatch(/222|0xde|dead/i);
    w.dienst.stop();
});

// --- Fix-Runde 1 ---------------------------------------------------------------------

test("Profil: weniger Usages als Felder – die letzte gilt für die übrigen; Array-LEDs übersprungen", () => {
    const geraet = new FakeGeraet({
        collections: [
            {
                usagePage: 0x0b,
                usage: 0x05,
                children: [],
                inputReports: [],
                outputReports: [
                    {
                        reportId: 4,
                        items: [
                            // Bit 0: Mute; Bit 1 und 2: Ring (eine Usage, zwei Felder)
                            { usages: [EXT(0x08, 0x09)], reportSize: 1, reportCount: 1, isAbsolute: true },
                            { usages: [EXT(0x08, 0x18)], reportSize: 1, reportCount: 2, isAbsolute: true },
                            // Array-LED (Byte 1): wird nie gesetzt, zählt aber zur Länge
                            {
                                usages: [EXT(0x08, 0x17)],
                                reportSize: 8,
                                reportCount: 1,
                                isArray: true,
                                logicalMinimum: 1,
                            },
                        ],
                    },
                ],
                featureReports: [],
            },
        ],
    });
    const profil = profilFuer(geraet);
    const bytes = (z) => ausgabeBauen(profil, z).map((r) => [r.reportId, Array.from(r.daten)]);
    expect(bytes({ klingelt: true })).toEqual([[4, [0b110, 0]]]);
    expect(bytes({ stumm: true, belegt: true })).toEqual([[4, [0b001, 0]]]);
});

test("Geteiltes Headset: Tasten und LEDs in zwei Objekten, beide offen, LEDs ans richtige Objekt", async () => {
    const [tasten, leds] = geteiltesHeadset();
    const w = welt({ geraet: tasten, hid: new FakeHid({ erlaubt: [tasten, leds], angeboten: [tasten] }) });
    w.dienst.start();
    await ruhe();
    expect(tasten.opened).toBe(true);
    expect(leds.opened).toBe(true);
    expect(w.dienst.state.geraet.teile).toBe(2);
    expect(tasten.gesendet).toEqual([]);
    expect(leds.gesendet).toEqual([[2, [0]]]);
    // Annahme in Odoo: Off-Hook-LED im LED-Objekt, Hook-Zustand gilt als abgehoben
    w.befehle.setzen({ belegt: true });
    await ruhe();
    expect(leds.gesendet.at(-1)).toEqual([2, [0b001]]);
    w.uhr.t += ECHO_MS + 1;
    // Ein Druck auf die Hörer-Taste legt auf (Gerät meldet 1, dann 0, aber 1 ist schon bekannt)
    tasten.druecken(1, [0b001]);
    tasten.druecken(1, [0b000]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["auflegen"]);
    w.dienst.stop();
});

test("Geteiltes Headset: LED-Teil abziehen und wieder einstecken, Verbindung bleibt", async () => {
    const [tasten, leds] = geteiltesHeadset();
    const w = welt({ geraet: tasten, hid: new FakeHid({ erlaubt: [tasten, leds] }) });
    w.dienst.start();
    await ruhe();
    w.hid.abziehen(leds);
    await ruhe();
    expect(w.dienst.state.verbunden).toBe(true);
    expect(w.meldungen).toEqual([]);
    w.befehle.setzen({ klingelt: true });
    await ruhe();
    leds.gesendet = [];
    w.hid.einstecken(leds);
    await ruhe();
    expect(leds.opened).toBe(true);
    // gleich der aktuelle Zustand
    expect(leds.gesendet).toEqual([[2, [0b100]]]);
    // Tasten-Teil abziehen: erst wenn alles weg ist, gilt das Headset als getrennt
    w.hid.abziehen(tasten);
    w.hid.abziehen(leds);
    await ruhe();
    expect(w.dienst.state.verbunden).toBe(false);
    expect(w.meldungen).toEqual([["Headset disconnected.", "info"]]);
    w.dienst.stop();
});

test("connect je Sammlung gleichzeitig mit der Suche: jedes Objekt wird genau einmal geöffnet", async () => {
    const [tasten, leds] = geteiltesHeadset();
    const hid = new FakeHid({ erlaubt: [] });
    const w = welt({ geraet: tasten, hid });
    w.dienst.start();
    hid.erlaubt.push(tasten, leds);
    hid.einstecken(tasten);
    hid.einstecken(leds);
    await ruhe();
    expect(tasten.oeffnungen).toBe(1);
    expect(leds.oeffnungen).toBe(1);
    expect(w.dienst.state.verbunden).toBe(true);
    w.dienst.stop();
});

test("Nur ein veraltetes Echo, danach echtes Auflegen am Headset legt auf", async () => {
    const w = welt();
    w.dienst.start();
    await ruhe();
    w.befehle.setzen({ belegt: true });
    await ruhe();
    w.uhr.t += 50;
    w.geraet.druecken(1, [0b000]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual([]);
    // Das Gerät übernimmt die LED still (keine 1-Meldung); der Nutzer legt am Headset auf → 0
    w.uhr.t += ECHO_MS + 1;
    w.geraet.druecken(1, [0b000]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["auflegen"]);
    w.dienst.stop();
});

test("Mute als Schalter (Wert bleibt stehen): jeder Druck wirkt, erkannt im Selbsttest", async () => {
    const geraet = new FakeGeraet({ collections: telefonieSammlungen({ stummAbsolut: true }) });
    const w = welt({ geraet });
    w.dienst.start();
    await ruhe();
    w.befehle.setzen({ belegt: true });
    w.uhr.t += 1000;
    // 1. Druck: stumm (Taste steht auf 1)
    geraet.druecken(1, [0b011]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["stumm"]);
    w.befehle.setzen({ stumm: true });
    w.uhr.t += HAELT_MS + 1000;
    // 2. Druck: Taste geht auf 0 → laut
    geraet.druecken(1, [0b001]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["stumm", "stumm"]);
    expect(w.dienst.state.ereignisse.map((e) => e.text)).toInclude("Mute button holds its state.");
    w.befehle.setzen({ stumm: false });
    w.uhr.t += 1000;
    // 3. Druck: wieder stumm
    geraet.druecken(1, [0b011]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["stumm", "stumm", "stumm"]);
    // Odoo schaltet selbst stumm, der Schalter steht schon auf 1: nichts
    w.befehle.setzen({ stumm: true });
    w.uhr.t += 1000;
    geraet.druecken(1, [0b011]);
    await ruhe();
    expect(w.befehle.aufrufe.length).toBe(3);
    w.dienst.stop();
});

test("Mute als Taster: kurzer Druck schaltet um, Loslassen nicht; erkannt im Selbsttest", async () => {
    const w = welt();
    w.dienst.start();
    await ruhe();
    w.befehle.setzen({ belegt: true });
    w.uhr.t += 1000;
    w.geraet.druecken(1, [0b011]);
    w.uhr.t += MOMENT_MS - 100;
    w.geraet.druecken(1, [0b001]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["stumm"]);
    expect(w.dienst.state.ereignisse.map((e) => e.text)).toInclude("Mute button is momentary.");
    // als Taster erkannt: auch ein langer Druck schaltet beim Loslassen nicht zurück
    w.befehle.setzen({ stumm: true });
    w.uhr.t += 1000;
    w.geraet.druecken(1, [0b011]);
    w.uhr.t += 2000;
    w.geraet.druecken(1, [0b001]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["stumm", "stumm"]);
    w.dienst.stop();
});

test("Profil-Merkmal stummHaelt: Schalter ohne Lernen", async () => {
    PROFILE.push({ art: "test", name: "Test", vendorId: 0x4242, stummHaelt: true });
    try {
        const geraet = new FakeGeraet({
            vendorId: 0x4242,
            collections: telefonieSammlungen({ stummAbsolut: true }),
        });
        const w = welt({ geraet });
        w.dienst.start();
        await ruhe();
        w.befehle.setzen({ belegt: true });
        w.uhr.t += 1000;
        geraet.druecken(1, [0b011]);
        await ruhe();
        w.befehle.setzen({ stumm: true });
        w.uhr.t += 100;
        // kurz danach 0: beim Schalter heißt das „laut“, nicht „Taster losgelassen“
        geraet.druecken(1, [0b001]);
        await ruhe();
        // ohne Merkmal hielte die Erkennung das für einen Taster; mit Merkmal: laut
        expect(w.befehle.aufrufe).toEqual(["stumm", "stumm"]);
        w.dienst.stop();
    } finally {
        PROFILE.pop();
    }
});

// --- Fix-Runde 2 ---------------------------------------------------------------------

test("Anderes Headset gewählt: das gewählte wird geöffnet, nicht das alte noch erlaubte", async () => {
    const alt = new FakeGeraet({ vendorId: 0x1111, productId: 0x0001, productName: "Alt" });
    const neu = new FakeGeraet({ vendorId: 0x2222, productId: 0x0002, productName: "Neu" });
    const hid = new FakeHid({ erlaubt: [alt, neu], angeboten: [neu] });
    const w = welt({ geraet: alt, hid });
    w.dienst.start();
    await ruhe();
    expect(alt.opened).toBe(true);
    expect(await w.dienst.verbinden()).toBe(true);
    await ruhe();
    expect(neu.opened).toBe(true);
    expect(alt.opened).toBe(false);
    expect(w.dienst.state.geraet.name).toBe("Neu");
    // auch eine spätere Suche (z. B. connect) bleibt beim gewählten
    hid.einstecken(alt);
    await ruhe();
    expect(alt.opened).toBe(false);
    expect(w.dienst.state.geraet.name).toBe("Neu");
    w.dienst.stop();
});

test("Mute-Art unklar: Taster beim ersten Druck 1 s gehalten bleibt stumm", async () => {
    const w = welt();
    w.dienst.start();
    await ruhe();
    w.befehle.setzen({ belegt: true });
    w.uhr.t += 1000;
    w.geraet.druecken(1, [0b011]);
    await ruhe();
    w.befehle.setzen({ stumm: true });
    w.uhr.t += 1000;
    w.geraet.druecken(1, [0b001]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["stumm"]);
    w.dienst.stop();
});

test("Zwei Headsets desselben Modells verschmelzen nicht: je Art nur ein Objekt", async () => {
    const eins = new FakeGeraet();
    const zwei = new FakeGeraet();
    const hid = new FakeHid({ erlaubt: [eins, zwei] });
    const w = welt({ geraet: eins, hid });
    w.dienst.start();
    await ruhe();
    expect(eins.opened).toBe(true);
    expect(zwei.opened).toBe(false);
    expect(w.dienst.state.geraet.teile).toBe(1);
    // nur das offene bekommt LEDs, Tasten des anderen wirken nicht
    w.befehle.setzen({ klingelt: true });
    await ruhe();
    expect(zwei.gesendet).toEqual([]);
    w.uhr.t += ECHO_MS + 1;
    zwei.druecken(1, [0b001]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual([]);
    w.dienst.stop();
});

// --- Fix-Runde 3 ---------------------------------------------------------------------

test("Im Neben-Tab gewählt: Telefon-Tab wechselt, nach Neuladen bleibt die Wahl; Trennen löscht sie", async () => {
    const alt = new FakeGeraet({ vendorId: 0x1111, productId: 0x0001, productName: "Alt" });
    const neu = new FakeGeraet({ vendorId: 0x2222, productId: 0x0002, productName: "Neu" });
    const speicher = new FakeSpeicher();
    const hid = new FakeHid({ erlaubt: [alt, neu], angeboten: [neu] });
    const telefonTab = welt({ geraet: alt, hid, speicher });
    telefonTab.dienst.start();
    await ruhe();
    expect(alt.opened).toBe(true);
    const nebenTab = welt({ halter: false, geraet: neu, hid, speicher });
    nebenTab.dienst.start();
    expect(await nebenTab.dienst.verbinden()).toBe(true);
    // Anstoß ohne Gerätedaten, Kennung nur im Browser-Speicher
    expect(nebenTab.kanal.gesendet).toEqual([{ art: "geaendert" }]);
    telefonTab.kanal.empfangen({ art: "geaendert" });
    await ruhe();
    expect(neu.opened).toBe(true);
    expect(alt.opened).toBe(false);
    expect(telefonTab.dienst.state.geraet.name).toBe("Neu");
    telefonTab.dienst.stop();
    nebenTab.dienst.stop();
    await ruhe();
    // Neuladen: neuer Dienst, gleiche Erlaubnisse, gleicher Speicher → wieder das gewählte
    const neuGeladen = welt({ geraet: alt, hid, speicher });
    neuGeladen.dienst.start();
    await ruhe();
    expect(neu.opened).toBe(true);
    expect(alt.opened).toBe(false);
    await neuGeladen.dienst.trennen();
    expect(speicher.getItem("wb_voip_headset.bevorzugt")).toBe(null);
    neuGeladen.dienst.stop();
});

test("Gemerkte Kennung ohne passendes Gerät: erstes Telefonie-Gerät, Speicherfehler brechen nichts", async () => {
    const speicher = new FakeSpeicher();
    speicher.setItem("wb_voip_headset.bevorzugt", "1:2:weg");
    const w = welt({ speicher });
    w.dienst.start();
    await ruhe();
    expect(w.geraet.opened).toBe(true);
    w.dienst.stop();
    const kaputt = {
        getItem() {
            throw new Error("gesperrt");
        },
        setItem() {
            throw new Error("gesperrt");
        },
        removeItem() {
            throw new Error("gesperrt");
        },
    };
    const w2 = welt({ speicher: kaputt, erlaubt: false });
    w2.dienst.start();
    await ruhe();
    expect(await w2.dienst.verbinden()).toBe(true);
    await ruhe();
    expect(w2.geraet.opened).toBe(true);
    await w2.dienst.trennen();
    w2.dienst.stop();
});

test("Trennen vergisst auch ein zweites Headset desselben Modells", async () => {
    const eins = new FakeGeraet();
    const zwei = new FakeGeraet();
    const hid = new FakeHid({ erlaubt: [eins, zwei] });
    const w = welt({ geraet: eins, hid });
    w.dienst.start();
    await ruhe();
    await w.dienst.trennen();
    expect(eins.vergessen).toBe(true);
    expect(zwei.vergessen).toBe(true);
    expect(await hid.getDevices()).toEqual([]);
    w.dienst.stop();
});

// --- Abschluss-Prüfung -----------------------------------------------------------------

test("Ausgehender Anruf klingelt: Off-Hook-LED an, Auflegen am Headset bricht ab", async () => {
    const w = welt();
    w.dienst.start();
    await ruhe();
    // Klick auf eine Nummer: Leitung belegt, noch kein Gespräch
    w.befehle.setzen({ belegt: true, imGespraech: false });
    await ruhe();
    expect(w.geraet.gesendet.at(-1)).toEqual([2, [0b001]]);
    w.uhr.t += ECHO_MS + 1;
    // Gerät folgt der LED (abgehoben), dann legt der Benutzer auf
    w.geraet.druecken(1, [0b001]);
    w.geraet.druecken(1, [0b000]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["auflegen"]);
    w.dienst.stop();
});

test("Impuls-Gerät: Hook-Taste bricht einen ausgehenden Anruf ab", async () => {
    const geraet = new FakeGeraet({ collections: telefonieSammlungen({ hookAbsolut: false }) });
    const w = welt({ geraet });
    w.dienst.start();
    await ruhe();
    w.befehle.setzen({ belegt: true });
    w.uhr.t += ECHO_MS + 1;
    geraet.druecken(1, [0b001]);
    geraet.druecken(1, [0b000]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["auflegen"]);
    w.dienst.stop();
});

test("Übergabe bei Annahme wartet: Off-Hook-LED bleibt an, Auflegen am Headset bricht die Übergabe ab", async () => {
    const w = welt();
    w.dienst.start();
    await ruhe();
    w.befehle.setzen({ belegt: true, imGespraech: true });
    await ruhe();
    const gesendet = w.geraet.gesendet.length;
    expect(w.geraet.gesendet.at(-1)).toEqual([2, [0b001]]);
    // Gespräch gehalten, Rückfrage klingelt: kein laufendes Gespräch, die Leitung bleibt belegt
    w.befehle.setzen({ belegt: true, imGespraech: false, gehalten: false });
    await ruhe();
    expect(w.geraet.gesendet.length).toBe(gesendet);
    w.uhr.t += ECHO_MS + 1;
    w.geraet.druecken(1, [0b000]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["auflegen"]);
    w.dienst.stop();
});

test("Nur klingelnder eingehender Anruf: Abheben nimmt an, Off-Hook-LED aus", async () => {
    const w = welt();
    w.dienst.start();
    await ruhe();
    w.befehle.setzen({ klingelt: true, belegt: false });
    await ruhe();
    expect(w.geraet.gesendet.at(-1)).toEqual([2, [0b100]]);
    w.uhr.t += ECHO_MS + 1;
    w.geraet.druecken(1, [0b001]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["annehmen"]);
    w.dienst.stop();
});

test("Telefon-Tab wählte X, Neben-Tab wählt Y: der Telefon-Tab wechselt auf Y", async () => {
    const x = new FakeGeraet({ vendorId: 0x1111, productId: 0x0001, productName: "X" });
    const y = new FakeGeraet({ vendorId: 0x2222, productId: 0x0002, productName: "Y" });
    const speicher = new FakeSpeicher();
    const hid = new FakeHid({ erlaubt: [], angeboten: [x] });
    const telefonTab = welt({ geraet: x, hid, speicher });
    telefonTab.dienst.start();
    await ruhe();
    expect(await telefonTab.dienst.verbinden()).toBe(true);
    await ruhe();
    expect(x.opened).toBe(true);
    hid.angeboten = [y];
    const nebenTab = welt({ halter: false, geraet: y, hid, speicher });
    nebenTab.dienst.start();
    expect(await nebenTab.dienst.verbinden()).toBe(true);
    telefonTab.kanal.empfangen({ art: "geaendert" });
    await ruhe();
    expect(y.opened).toBe(true);
    expect(x.opened).toBe(false);
    expect(telefonTab.dienst.state.geraet.name).toBe("Y");
    telefonTab.dienst.stop();
    nebenTab.dienst.stop();
});

// --- Auflegen ohne Hook-Bestätigung, Fehlauflegen, Selbsttest ---------------------------

const texte = (w) => w.dienst.state.ereignisse.map((e) => e.text);

test("Headset bestätigt die Off-Hook-LED nie: erstes Hook 0 nach der Ausgabe legt auf, auch beim nächsten Anruf", async () => {
    const geraet = new FakeGeraet({ vendorId: 0x6993, collections: dongleSammlungen() });
    const w = welt({ geraet });
    w.dienst.start();
    await ruhe();
    // Lauter/Leiser kommen nur als Consumer-Report; nichts geschieht
    w.uhr.t += ECHO_MS + 1;
    geraet.druecken(1, [1, 0]);
    geraet.druecken(1, [0, 0]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual([]);
    // Klick auf eine Nummer: Off-Hook-LED an, das Gerät meldet kein Hook 1
    w.befehle.setzen({ belegt: true });
    await ruhe();
    expect(geraet.gesendet.at(-1)).toEqual([3, [0b001]]);
    w.uhr.t += ECHO_MS + 1;
    // Große Taste im Gespräch: Hersteller-Impuls und Report 2 mit Hook 0 (erster Report 2 überhaupt)
    geraet.druecken(155, [4]);
    geraet.druecken(2, [0, 0]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["auflegen"]);
    // Odoo legt auf; nächster Anruf, wieder nur Hook 0 (Rohwert unverändert 0)
    w.befehle.setzen({ belegt: false });
    await ruhe();
    w.uhr.t += ECHO_MS + 1;
    w.befehle.setzen({ belegt: true });
    await ruhe();
    w.uhr.t += ECHO_MS + 1;
    geraet.druecken(2, [0, 0]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["auflegen", "auflegen"]);
    w.dienst.stop();
});

test("Schalter-Headset liegt aufgelegt: Wählen per Klick, Mute und Flash senden Hook 0 mit – kein Auflegen", async () => {
    const w = welt();
    w.dienst.start();
    await ruhe();
    // Das Headset liegt auf dem Tisch und hat Hook 0 gemeldet
    w.uhr.t += ECHO_MS + 1;
    w.geraet.druecken(1, [0b000]);
    await ruhe();
    w.befehle.setzen({ belegt: true });
    await ruhe();
    w.uhr.t += ECHO_MS + 1;
    // Jede andere Taste schickt den ganzen Report, Hook bleibt 0
    w.geraet.druecken(1, [0b010]);
    w.geraet.druecken(1, [0b000]);
    w.geraet.druecken(1, [0b100]);
    w.geraet.druecken(1, [0b000]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["stumm", "halten"]);
    // Echte Flanke: abheben (nichts), wieder auflegen → legt auf
    w.geraet.druecken(1, [0b001]);
    w.geraet.druecken(1, [0b000]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["stumm", "halten", "auflegen"]);
    w.dienst.stop();
});

test("Schalter-Headset ohne Vorwert: erster Report nach der Ausgabe mit Mute und Hook 0 legt nicht auf", async () => {
    const w = welt();
    w.dienst.start();
    await ruhe();
    w.befehle.setzen({ belegt: true });
    await ruhe();
    w.uhr.t += ECHO_MS + 1;
    w.geraet.druecken(1, [0b010]);
    w.geraet.druecken(1, [0b000]);
    await ruhe();
    expect(w.befehle.aufrufe).toEqual(["stumm"]);
    expect(texte(w)).toInclude("Hook: on-hook (sent with another button, ignored)");
    w.dienst.stop();
});

test("Selbsttest zeigt die LED-Ausgabe nur bei Änderung, ohne Gerätedaten", async () => {
    const w = welt();
    w.dienst.start();
    await ruhe();
    expect(texte(w)).toInclude("LEDs: ring off, off-hook off, mute off");
    w.befehle.setzen({ belegt: true });
    await ruhe();
    expect(texte(w)[0]).toBe("LEDs: ring off, off-hook on, mute off");
    const anzahl = texte(w).filter((t) => t.startsWith("LEDs:")).length;
    // Gespräch läuft an: LEDs unverändert, keine neue Zeile
    w.befehle.setzen({ imGespraech: true });
    await ruhe();
    expect(texte(w).filter((t) => t.startsWith("LEDs:")).length).toBe(anzahl);
    expect(texte(w).join(" ")).not.toMatch(/0x|1234|Test Headset/);
    w.dienst.stop();
});

test("Selbsttest: Report einer bekannten Sammlung ohne Telefonie-Funktion wird unterschieden", async () => {
    const geraet = new FakeGeraet({ collections: dongleSammlungen() });
    const w = welt({ geraet });
    w.dienst.start();
    await ruhe();
    geraet.druecken(1, [8, 0]);
    geraet.druecken(155, [4]);
    geraet.druecken(9, [1]);
    await ruhe();
    expect(texte(w)).toInclude("Report 1: no telephony function (2 bytes)");
    expect(texte(w)).toInclude("Report 155: no telephony function (1 bytes)");
    expect(texte(w)).toInclude("Report 9 not recognised (1 bytes)");
    w.dienst.stop();
});

test("Ohne Off-Hook-LED: der Selbsttest nennt die Grenze beim Verbinden", async () => {
    const geraet = new FakeGeraet({ collections: telefonieSammlungen({ mitLed: false }) });
    const w = welt({ geraet });
    w.dienst.start();
    await ruhe();
    expect(texte(w)).toInclude("No off-hook LED: the hook button hangs up only after the headset reported picking up.");
    // mit LED keine solche Zeile
    const mit = welt();
    mit.dienst.start();
    await ruhe();
    expect(texte(mit).some((t) => t.startsWith("No off-hook LED"))).toBe(false);
    w.dienst.stop();
    mit.dienst.stop();
});

// --- Zusammenspiel mit dem echten Telefon-Dienst ----------------------------------------

/** Echter Telefon-Dienst und echte Befehls-Schnittstelle (SIP, Sperren, ORM als Attrappen). */
function echteWelt(geraet) {
    const u = new FakeUhr();
    const fabrik = new FakeAgentFabrik(u);
    const telefon = new TelefonDienst({
        orm: new FakeOrm(),
        sperren: new FakeSperren(),
        kanal: new FakeKanalNetz().kanal(),
        uhr: u,
        tabId: "tab-1",
        agentFabrik: fabrik.fabrik,
        klaenge: new FakeKlaenge(),
    });
    const softphone = { state: {}, umschalten() {}, uebergabeOeffnen() {} };
    const befehle = new TelefonBefehle({ telefon, softphone, favoriten: {} });
    const hid = new FakeHid({ erlaubt: [geraet], angeboten: [geraet] });
    const dienst = new HeadsetDienst({
        hid,
        befehle,
        telefon,
        notification: { add() {} },
        jetzt: () => u.jetzt(),
    });
    return { uhr: u, fabrik, telefon, befehle, dienst, geraet };
}

test("Jabra-Dongle am echten Telefon-Dienst: ausgehender Anruf schaltet die Off-Hook-LED, Auflegen am Headset legt auf", async () => {
    const geraet = new FakeGeraet({
        vendorId: 0x0b0e,
        productId: 0x24c8,
        productName: "Jabra Link 380",
        collections: jabraSammlungen(),
    });
    const w = echteWelt(geraet);
    // Reihenfolge wie beim Laden der Seite: Telefon startet, dann Befehle und Headset
    w.telefon.start();
    w.dienst.start();
    await w.uhr.vorspulen(0);
    await ruhe();
    expect(w.telefon.state.halter).toBe(true);
    expect(w.dienst.state.verbunden).toBe(true);
    expect(geraet.gesendet.at(-1)).toEqual([2, [0]]);
    // ausgehender Anruf: Leitung belegt, Off-Hook-LED an
    expect(await w.telefon.waehlen("+49 30 23125 300")).toBe(true);
    await w.uhr.vorspulen(0);
    await ruhe();
    expect(w.befehle.zustand.belegt).toBe(true);
    expect(geraet.gesendet.at(-1)).toEqual([2, [0b00001]]);
    expect(texte(w)[0]).toBe("LEDs: ring off, off-hook on, mute off");
    // Gegenstelle nimmt an: Leitung bleibt belegt
    const sitzung = w.fabrik.agenten[0].invites.at(-1);
    sitzung.gegenstelleNimmtAn();
    await w.uhr.vorspulen(0);
    await ruhe();
    expect(w.telefon.state.anruf.zustand).toBe("laeuft");
    expect(geraet.gesendet.at(-1)).toEqual([2, [0b00001]]);
    // Jabra bestätigt das Abheben, dann legt der Benutzer am Headset auf
    w.uhr.t += ECHO_MS + 1;
    geraet.druecken(2, [0b0001]);
    geraet.druecken(2, [0b0000]);
    await w.uhr.vorspulen(0);
    await ruhe();
    expect(sitzung.hat("bye")).toHaveLength(1);
    expect(w.telefon.state.anruf).toBe(null);
    expect(geraet.gesendet.at(-1)).toEqual([2, [0]]);
    w.dienst.stop();
    w.telefon.stop();
});
