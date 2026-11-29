import { describe, expect, test } from "@odoo/hoot";

import {
    andockEinrasten,
    andockLage,
    einrasten,
    istStandard,
    lageBerechnen,
    seiteVon,
    STANDARD_LAGE,
} from "@wb_voip/softphone/fenster_lage";

describe.current.tags("desktop");

const VP = { vw: 1280, vh: 720, kopf: 46 };

test("Standard ergibt unten rechts mit 380 px", () => {
    const lage = lageBerechnen(STANDARD_LAGE, VP);
    expect(lage.width).toBe(380);
    expect(lage.height).toBe(null);
    expect(lage.left).toBe(1280 - 16 - 380);
    expect(istStandard(STANDARD_LAGE)).toBe(true);
});

test("Ecken ohne eigene Größe", () => {
    const links = lageBerechnen({ ...STANDARD_LAGE, ecke: "oben_links" }, VP);
    expect([links.left, links.top]).toEqual([16, 46 + 16]);
    const rechts = lageBerechnen({ ...STANDARD_LAGE, ecke: "oben_rechts" }, VP);
    expect([rechts.left, rechts.top]).toEqual([884, 62]);
    // automatische Höhe: gemessene Höhe bestimmt die Lage unten
    const unten = lageBerechnen({ ...STANDARD_LAGE, ecke: "unten_links" }, VP, 500);
    expect([unten.left, unten.top]).toEqual([16, 720 - 16 - 500]);
});

test("gespeicherte Lage außerhalb von 1280×720 wird hineingeklammert", () => {
    const lage = lageBerechnen(
        { ecke: "frei", x: 5000, y: 5000, breite: 0, hoehe: 600 },
        VP
    );
    expect(lage.left).toBe(1280 - 16 - 380);
    expect(lage.top).toBe(720 - 16 - 600);
    const negativ = lageBerechnen({ ecke: "frei", x: -50, y: -50, breite: 0, hoehe: 0 }, VP);
    expect(negativ.left).toBe(16);
    expect(negativ.top).toBe(62);
});

test("Breite unter 320 wird 320, über vw/2 wird vw/2", () => {
    expect(lageBerechnen({ ...STANDARD_LAGE, breite: 100 }, VP).width).toBe(320);
    expect(lageBerechnen({ ...STANDARD_LAGE, breite: 5000 }, VP).width).toBe(640);
    expect(lageBerechnen({ ...STANDARD_LAGE, breite: 500 }, VP).width).toBe(500);
});

test("Höhe: 0 ist automatisch, gesetzt mindestens 420 und höchstens vh - kopf - 2·Rand", () => {
    expect(lageBerechnen(STANDARD_LAGE, VP).height).toBe(null);
    expect(lageBerechnen({ ...STANDARD_LAGE, hoehe: 100 }, VP).height).toBe(420);
    expect(lageBerechnen({ ...STANDARD_LAGE, hoehe: 5000 }, VP).height).toBe(720 - 46 - 32);
    expect(lageBerechnen({ ...STANDARD_LAGE, hoehe: 500 }, VP).height).toBe(500);
});

test("Loslassen 30 px vor der Ecke oben links rastet ein, 200 px davor bleibt frei", () => {
    const nah = { left: 16 + 30, top: 62 + 30, width: 380, height: 500 };
    expect(einrasten(nah, VP)).toBe("oben_links");
    const weit = { left: 16 + 200, top: 62 + 200, width: 380, height: 500 };
    expect(einrasten(weit, VP)).toBe("frei");
    const unten = { left: 1280 - 16 - 380 - 10, top: 720 - 16 - 500 + 5, width: 380, height: 500 };
    expect(einrasten(unten, VP)).toBe("unten_rechts");
    expect(einrasten(nah, VP, 10)).toBe("frei");
});

test("Seite des Softphones: Ecke oder Mitte bei frei", () => {
    expect(seiteVon({ ecke: "unten_rechts", left: 0, width: 380 }, VP)).toBe("rechts");
    expect(seiteVon({ ecke: "oben_links", left: 0, width: 380 }, VP)).toBe("links");
    expect(seiteVon({ ecke: "frei", left: 100, width: 380 }, VP)).toBe("links");
    expect(seiteVon({ ecke: "frei", left: 700, width: 380 }, VP)).toBe("rechts");
});

// --- Andocken des Favoriten-Fensters ------------------------------------------------------

/** Softphone mitten im Bild, damit auf jeder Seite Platz ist. */
const SP = { left: 400, top: 300, width: 380, height: 300 };

test("andockLage rechts, links, oben, unten an 1280×720", () => {
    const rechts = andockLage(SP, "rechts", { breite: 0, hoehe: 0 }, VP);
    expect([rechts.left, rechts.top, rechts.width, rechts.height]).toEqual([780, 300, 240, 300]);
    expect(rechts.andock).toBe("rechts");
    const links = andockLage(SP, "links", { breite: 0, hoehe: 0 }, VP);
    expect([links.left, links.top, links.width, links.height]).toEqual([160, 300, 240, 300]);
    const oben = andockLage(SP, "oben", { breite: 0, hoehe: 0 }, VP);
    expect([oben.left, oben.top, oben.width]).toEqual([400, 300 - oben.height, 380]);
    expect(oben.andock).toBe("oben");
    const unten = andockLage({ ...SP, top: 200 }, "unten", { breite: 0, hoehe: 0 }, VP);
    expect([unten.left, unten.top, unten.width]).toEqual([400, 500, 380]);
});

test("andockLage: eigene Breite und Höhe gelten nur in der freien Richtung", () => {
    const rechts = andockLage(SP, "rechts", { breite: 300, hoehe: 100 }, VP);
    expect([rechts.width, rechts.height]).toEqual([300, 300]);
    const unten = andockLage(SP, "unten", { breite: 100, hoehe: 150 }, VP);
    expect([unten.width, unten.height]).toEqual([380, 150]);
});

test("andockLage: Platzmangel rechts führt nach links, ohne zu speichern", () => {
    const unten_rechts = { left: 1280 - 16 - 380, top: 204, width: 380, height: 500 };
    const lage = andockLage(unten_rechts, "rechts", { breite: 0, hoehe: 0 }, VP);
    expect([lage.left, lage.top, lage.width, lage.height]).toEqual([644, 204, 240, 500]);
    expect(lage.andock).toBe("links");
    const links_oben = { left: 16, top: 62, width: 380, height: 500 };
    expect(andockLage(links_oben, "links", { breite: 0, hoehe: 0 }, VP).andock).toBe("rechts");
    // oben ohne Platz: unten
    const hoch = { left: 400, top: 62, width: 380, height: 300 };
    expect(andockLage(hoch, "oben", { breite: 0, hoehe: 0 }, VP).andock).toBe("unten");
});

test("andockLage frei: eigene, geklammerte Lage", () => {
    const frei = andockLage(null, "frei", { x: 5000, y: -5, breite: 0, hoehe: 0 }, VP);
    expect(frei.width).toBe(240);
    expect(frei.left).toBe(1280 - 16 - 240);
    expect(frei.top).toBe(62);
    expect(frei.andock).toBe("frei");
    expect(andockLage(null, "rechts", { breite: 0, hoehe: 0 }, VP)).toBe(null);
});

test("andockEinrasten: nahe einer Softphone-Seite dockt an, sonst frei", () => {
    // rechte Kante des Fensters 20 px vor der linken Softphone-Kante, gleiche Höhe
    expect(andockEinrasten({ left: 140, top: 320, width: 240, height: 300 }, SP)).toBe("links");
    expect(andockEinrasten({ left: 790, top: 320, width: 240, height: 300 }, SP)).toBe("rechts");
    expect(andockEinrasten({ left: 420, top: 620, width: 240, height: 100 }, SP)).toBe("unten");
    expect(andockEinrasten({ left: 420, top: 190, width: 240, height: 100 }, SP)).toBe("oben");
    // 33 px entfernt: frei; auf anderer Höhe nebenan: frei
    expect(andockEinrasten({ left: 790 + 23, top: 320, width: 240, height: 300 }, SP)).toBe("frei");
    expect(andockEinrasten({ left: 790, top: 10, width: 240, height: 100 }, SP)).toBe("frei");
    expect(andockEinrasten({ left: 0, top: 0, width: 10, height: 10 }, null)).toBe("frei");
});

test("niedriges Fenster: Höhe höchstens vh - kopf - 2·Rand, Mindesthöhe weicht", () => {
    const niedrig = { vw: 1280, vh: 500, kopf: 46 };
    // Platz: 500 - 46 - 32 = 422 (> 420), 400 hoch: Platz 322 < 420
    const knapp = { vw: 1280, vh: 400, kopf: 46 };
    const feste = lageBerechnen({ ...STANDARD_LAGE, ecke: "oben_links", hoehe: 900 }, niedrig);
    expect(feste.height).toBe(422);
    const winzig = lageBerechnen({ ...STANDARD_LAGE, ecke: "oben_links", hoehe: 900 }, knapp);
    expect(winzig.height).toBe(322);
    expect(winzig.top + winzig.height + 16).toBeLessThan(401);
    // automatische Höhe ohne Messung: Mindesthöhe, aber nie über den Platz
    const auto = lageBerechnen({ ...STANDARD_LAGE, ecke: "unten_links" }, knapp);
    expect(auto.top).toBe(400 - 16 - 322);
    // gemessene Höhe über dem Platz wird gekappt
    const gemessen = lageBerechnen({ ...STANDARD_LAGE, ecke: "unten_links" }, niedrig, 900);
    expect(gemessen.top).toBe(500 - 16 - 422);
});
