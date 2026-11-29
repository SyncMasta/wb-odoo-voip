import { afterEach, beforeEach, describe, expect, test } from "@odoo/hoot";
import { translatedTerms, translationLoaded } from "@web/core/l10n/translation";

import { HeadsetDienst, ECHO_MS } from "@wb_voip_headset/headset_dienst";
import { ausgabeBauen, eingabeLesen, profilFuer } from "@wb_voip_headset/hid_profile";

import {
    FakeGeraet,
    FakeHid,
    FakeKanal,
    befehleAttrappe,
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
    const z = (werte) => ({ klingelt: false, imGespraech: false, stumm: false, gehalten: false, ...werte });
    const bytes = (zustand) => ausgabeBauen(profil, zustand).map((r) => [r.reportId, Array.from(r.daten)]);
    // Off-Hook Bit 0, Mute Bit 1, Ring Bit 2
    expect(bytes(z({}))).toEqual([[2, [0]]]);
    expect(bytes(z({ klingelt: true }))).toEqual([[2, [0b100]]]);
    expect(bytes(z({ imGespraech: true }))).toEqual([[2, [0b001]]]);
    expect(bytes(z({ imGespraech: true, stumm: true }))).toEqual([[2, [0b011]]]);
    const ohneLed = profilFuer(new FakeGeraet({ collections: telefonieSammlungen({ mitLed: false }) }));
    expect(ausgabeBauen(ohneLed, z({ klingelt: true }))).toEqual([]);
});

// --- Dienst ------------------------------------------------------------------------

function welt({ halter = true, geraet = new FakeGeraet(), erlaubt = true, antwort, hid } = {}) {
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
    w.befehle.setzen({ klingelt: false, imGespraech: true });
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
    w.befehle.setzen({ imGespraech: true });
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
    w.befehle.setzen({ imGespraech: false, stumm: false });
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
    w.befehle.setzen({ imGespraech: true });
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
    w.befehle.setzen({ klingelt: false, imGespraech: true });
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
