import { describe, expect, test } from "@odoo/hoot";

import { pruefen, validieren, verwendeteKeys } from "@wb_voip_skript/bedingung";

// Gleiche Fälle wie tests/test_bedingung.py: der Spiegel muss sich wie der Server verhalten

function blatt(frage, op, wert) {
    const knoten = { frage, op };
    if (wert !== undefined) {
        knoten.wert = wert;
    }
    return knoten;
}

function verschachtelt(tiefe) {
    let baum = blatt("alter", "nicht_leer");
    for (let i = 1; i < tiefe; i++) {
        baum = { und: [baum] };
    }
    return baum;
}

describe.current.tags("desktop");

test("gleich, und, oder", () => {
    const baum = {
        und: [
            blatt("raucher", "gleich", true),
            { oder: [blatt("alter", "groesser", 50), blatt("alter", "kleiner", 18)] },
        ],
    };
    expect(pruefen(baum, { raucher: true, alter: 51 })).toBe(true);
    expect(pruefen(baum, { raucher: true, alter: 49 })).toBe(false);
    expect(pruefen(baum, { raucher: false, alter: 51 })).toBe(false);
});

test("fehlende Antwort ist leer", () => {
    expect(pruefen(blatt("raucher", "leer"), {})).toBe(true);
    expect(pruefen(blatt("raucher", "gleich", true), {})).toBe(false);
    expect(pruefen(blatt("raucher", "nicht_leer"), {})).toBe(false);
    for (const wert of [null, "", " \t", []]) {
        expect(pruefen(blatt("x", "leer"), { x: wert })).toBe(true);
        expect(pruefen(blatt("x", "ungleich", "a"), { x: wert })).toBe(false);
    }
    for (const wert of [false, 0]) {
        expect(pruefen(blatt("x", "nicht_leer"), { x: wert })).toBe(true);
    }
    // Geerbte Eigenschaften zählen nie als Antwort
    expect(pruefen(blatt("constructor", "leer"), {})).toBe(true);
});

test("Tiefe begrenzt", () => {
    validieren(verschachtelt(5), ["alter"]);
    expect(() => validieren(verschachtelt(6), ["alter"])).toThrow();
    expect(() => pruefen(verschachtelt(6), { alter: 1 })).toThrow();
});

test("unbekannter Key abgelehnt", () => {
    validieren(blatt("alter", "groesser", 50), ["alter"]);
    expect(() => validieren(blatt("raucher", "gleich", true), ["alter"])).toThrow();
    expect(() =>
        validieren({ oder: [blatt("alter", "leer"), blatt("raucher", "leer")] }, ["alter"])
    ).toThrow();
});

test("unbekannter Vergleich abgelehnt", () => {
    expect(() => validieren(blatt("alter", "regex", ".*"), ["alter"])).toThrow();
    expect(() => pruefen(blatt("alter", "__proto__", 1), { alter: 1 })).toThrow();
    for (const op of [["gleich"], { a: 1 }, null, 1]) {
        expect(() => validieren({ frage: "alter", op, wert: 1 }, ["alter"])).toThrow();
    }
});

test("Knotenzahl und Wert begrenzt", () => {
    validieren({ oder: Array(49).fill(blatt("alter", "leer")) }, ["alter"]);
    expect(() => validieren({ oder: Array(50).fill(blatt("alter", "leer")) }, ["alter"])).toThrow();
    const ungueltig = ["x".repeat(201), Array(51).fill("a"), [["a"]], { a: 1 }, NaN, Infinity, 2 ** 53];
    for (const wert of ungueltig) {
        expect(() => validieren(blatt("alter", "gleich", wert), ["alter"])).toThrow();
    }
    for (const wert of ["x".repeat(200), Array(50).fill("a"), 1.5, -3, false, [1, "a", true]]) {
        validieren(blatt("alter", "gleich", wert), ["alter"]);
    }
});

test("Aufbau abgelehnt, keine Bedingung gilt immer", () => {
    const falsch = [
        [], "x", {}, { und: [] }, { und: "x" }, { und: [], oder: [] },
        { frage: "alter" }, { frage: "alter", op: "gleich" },
        { frage: "alter", op: "leer", extra: 1 }, { frage: "", op: "leer" },
        { frage: 1, op: "leer" }, { frage: "alter", op: "leer", wert: 1 },
    ];
    for (const baum of falsch) {
        expect(() => validieren(baum, ["alter", ""])).toThrow();
    }
    validieren(null, []);
    expect(pruefen(null, {})).toBe(true);
});

test("Vergleiche streng wie im Server", () => {
    expect(pruefen(blatt("x", "gleich", 1), { x: true })).toBe(false);
    expect(pruefen(blatt("x", "gleich", true), { x: 1 })).toBe(false);
    expect(pruefen(blatt("x", "gleich", 2), { x: 2.0 })).toBe(true);
    expect(pruefen(blatt("x", "gleich", "2"), { x: 2 })).toBe(false);
    expect(pruefen(blatt("x", "groesser", true), { x: 2 })).toBe(false);
    expect(pruefen(blatt("x", "ungleich", "a"), { x: "b" })).toBe(true);
    expect(pruefen(blatt("d", "groesser", "2026-01-31"), { d: "2026-02-01" })).toBe(true);
    expect(pruefen(blatt("d", "groesser", "a"), { d: "b" })).toBe(false);
    expect(pruefen(blatt("m", "gleich", ["a", "b"]), { m: ["b", "a"] })).toBe(true);
    expect(pruefen(blatt("m", "gleich", ["a", "b"]), { m: ["a", "a"] })).toBe(false);
    expect(pruefen(blatt("m", "enthaelt", "b"), { m: ["a", "b"] })).toBe(true);
    expect(pruefen(blatt("t", "enthaelt", "iet"), { t: "Miete" })).toBe(true);
    expect(pruefen(blatt("t", "enthaelt", "mie"), { t: "Miete" })).toBe(false);
});

test("verwendete Keys", () => {
    const baum = {
        und: [blatt("a", "leer"), { oder: [blatt("b", "leer"), blatt("a", "gleich", 1)] }],
    };
    expect([...verwendeteKeys(baum)].sort()).toEqual(["a", "b"]);
    expect(verwendeteKeys(null).size).toBe(0);
});
