import { describe, expect, test } from "@odoo/hoot";

import {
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

test("Höhe: 0 ist automatisch, gesetzt mindestens 420 und höchstens vh - kopf", () => {
    expect(lageBerechnen(STANDARD_LAGE, VP).height).toBe(null);
    expect(lageBerechnen({ ...STANDARD_LAGE, hoehe: 100 }, VP).height).toBe(420);
    expect(lageBerechnen({ ...STANDARD_LAGE, hoehe: 5000 }, VP).height).toBe(720 - 46);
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
