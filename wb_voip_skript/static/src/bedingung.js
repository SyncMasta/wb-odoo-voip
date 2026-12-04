/**
 * Spiegel von ``wb_voip_skript/tools/bedingung.py`` für die Anzeige im Browser (Fragen ein- und
 * ausblenden). Maßgeblich ist immer der Server; beide Fassungen müssen sich gleich verhalten und
 * werden gemeinsam geändert. Ausgewertet wird nur durch Ablaufen der Objekte, nie per ``eval``.
 *
 * Format: ``{und: [...]}`` | ``{oder: [...]}`` | ``{frage, op, wert}``.
 * Ungültige Bäume werfen einen ``Error`` (im Python-Original ``ValidationError``).
 */

export const MAX_TIEFE = 5;
export const MAX_KNOTEN = 50;
const MAX_TEXT = 200;
const MAX_LISTE = 50;
const MAX_KEY = 64;
// Wie im Server: ganze Zahlen nur im exakt darstellbaren Bereich
const MAX_GANZZAHL = Number.MAX_SAFE_INTEGER;

const OPS_VERGLEICH = new Set(["gleich", "ungleich", "groesser", "kleiner", "enthaelt"]);
const OPS_LEER = new Set(["leer", "nicht_leer"]);
const ISO_DATUM = /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/;
const LEERRAUM = /^[ \t\n\r]+|[ \t\n\r]+$/g;

function istObjekt(wert) {
    return wert !== null && typeof wert === "object" && !Array.isArray(wert);
}

function istZahl(wert) {
    return typeof wert === "number" && Number.isFinite(wert);
}

function skalarGueltig(wert) {
    if (typeof wert === "boolean") {
        return true;
    }
    if (typeof wert === "string") {
        // Python zählt Codepunkte, JS UTF-16-Einheiten
        return [...wert].length <= MAX_TEXT;
    }
    if (istZahl(wert)) {
        return !Number.isInteger(wert) || Math.abs(wert) <= MAX_GANZZAHL;
    }
    return false;
}

function wertGueltig(wert) {
    if (Array.isArray(wert)) {
        return wert.length <= MAX_LISTE && wert.every(skalarGueltig);
    }
    return skalarGueltig(wert);
}

function ungueltig(text) {
    return new Error(text);
}

function hat(objekt, key) {
    return Object.prototype.hasOwnProperty.call(objekt, key);
}

/**
 * Prüft Aufbau und Grenzen und liefert die verwendeten Frage-Keys.
 * ``null``/``undefined`` heißt „keine Bedingung“.
 */
function struktur(baum) {
    const keys = new Set();
    if (baum === null || baum === undefined) {
        return keys;
    }
    let knoten = 0;
    const stapel = [[baum, 1]];
    while (stapel.length) {
        const [teil, tiefe] = stapel.pop();
        knoten += 1;
        if (tiefe > MAX_TIEFE) {
            throw ungueltig(`Bedingung tiefer als ${MAX_TIEFE} Ebenen`);
        }
        if (knoten > MAX_KNOTEN) {
            throw ungueltig(`Bedingung mit mehr als ${MAX_KNOTEN} Teilen`);
        }
        if (!istObjekt(teil)) {
            throw ungueltig("Ungültige Bedingung");
        }
        const felder = Object.keys(teil);
        if (felder.length === 1 && (felder[0] === "und" || felder[0] === "oder")) {
            const kinder = teil[felder[0]];
            if (!Array.isArray(kinder) || !kinder.length || kinder.length > MAX_KNOTEN) {
                throw ungueltig("Ungültige Bedingung");
            }
            for (const kind of kinder) {
                stapel.push([kind, tiefe + 1]);
            }
            continue;
        }
        const { frage, op } = teil;
        if (typeof frage !== "string" || frage.length < 1 || [...frage].length > MAX_KEY) {
            throw ungueltig("Ungültige Bedingung");
        }
        if (!OPS_VERGLEICH.has(op) && !OPS_LEER.has(op)) {
            throw ungueltig("Unbekannter Vergleich in der Bedingung");
        }
        const erlaubt = OPS_VERGLEICH.has(op) ? ["frage", "op", "wert"] : ["frage", "op"];
        if (felder.some((feld) => !erlaubt.includes(feld)) || (OPS_VERGLEICH.has(op) && !hat(teil, "wert"))) {
            throw ungueltig("Ungültige Bedingung");
        }
        if (hat(teil, "wert") && !wertGueltig(teil.wert)) {
            throw ungueltig("Ungültiger Wert in der Bedingung");
        }
        keys.add(frage);
    }
    return keys;
}

/** Wirft, wenn ``baum`` ungültig ist oder Keys außerhalb von ``erlaubteKeys`` nutzt. */
export function validieren(baum, erlaubteKeys) {
    const erlaubt = new Set(erlaubteKeys);
    for (const key of struktur(baum)) {
        if (!erlaubt.has(key)) {
            throw ungueltig("Bedingung verweist auf eine unbekannte Frage");
        }
    }
}

/** Menge der in ``baum`` verwendeten Frage-Keys. */
export function verwendeteKeys(baum) {
    return struktur(baum);
}

function leer(wert) {
    if (wert === null || wert === undefined) {
        return true;
    }
    if (typeof wert === "string") {
        return !wert.replace(LEERRAUM, "");
    }
    if (Array.isArray(wert)) {
        return !wert.length;
    }
    return false;
}

function gleichSkalar(links, rechts) {
    if (typeof links === "boolean" || typeof rechts === "boolean") {
        return links === rechts;
    }
    if (istZahl(links) || istZahl(rechts)) {
        return istZahl(links) && istZahl(rechts) && links === rechts;
    }
    return typeof links === "string" && typeof rechts === "string" && links === rechts;
}

function gleich(links, rechts) {
    if (Array.isArray(links) && Array.isArray(rechts)) {
        // Mehrfachauswahl: gleiche Menge, Reihenfolge egal; nur flache Listen
        return (
            links.length === rechts.length &&
            links.every((a) => rechts.some((b) => gleichSkalar(a, b))) &&
            rechts.every((b) => links.some((a) => gleichSkalar(a, b)))
        );
    }
    return gleichSkalar(links, rechts);
}

function vergleichbar(links, rechts) {
    if (istZahl(links) && istZahl(rechts)) {
        return true;
    }
    return [links, rechts].every((w) => typeof w === "string" && ISO_DATUM.test(w));
}

function blatt(teil, antworten) {
    const { op } = teil;
    // Nur eigene Einträge, nie geerbte (z. B. "constructor")
    const antwort = hat(antworten, teil.frage) ? antworten[teil.frage] : null;
    if (op === "leer") {
        return leer(antwort);
    }
    if (op === "nicht_leer") {
        return !leer(antwort);
    }
    // Unbeantwortete Fragen erfüllen keinen Vergleich, auch nicht „ungleich“
    if (leer(antwort)) {
        return false;
    }
    const { wert } = teil;
    switch (op) {
        case "gleich":
            return gleich(antwort, wert);
        case "ungleich":
            return !gleich(antwort, wert);
        case "groesser":
            return vergleichbar(antwort, wert) && antwort > wert;
        case "kleiner":
            return vergleichbar(antwort, wert) && antwort < wert;
        default: // enthaelt
            if (Array.isArray(antwort)) {
                return antwort.some((teilAntwort) => gleichSkalar(teilAntwort, wert));
            }
            return typeof antwort === "string" && typeof wert === "string" && antwort.includes(wert);
    }
}

function auswerten(teil, antworten) {
    if (hat(teil, "und")) {
        return teil.und.every((kind) => auswerten(kind, antworten));
    }
    if (hat(teil, "oder")) {
        return teil.oder.some((kind) => auswerten(kind, antworten));
    }
    return blatt(teil, antworten);
}

/**
 * Ob ``baum`` für ``antworten`` (Frage-Key → Antwort, fehlend = leer) gilt.
 * ``null`` (keine Bedingung) gilt immer; ein ungültiger Baum wirft.
 */
export function pruefen(baum, antworten) {
    struktur(baum);
    if (baum === null || baum === undefined) {
        return true;
    }
    if (!istObjekt(antworten)) {
        throw ungueltig("Ungültige Antworten");
    }
    return auswerten(baum, antworten);
}
