/**
 * Reine Funktionen für Headsets der HID-Klasse „Telephony“ (Usage Page 0x0B) mit LEDs (Page 0x08).
 *
 * Die Lage der Tasten und LEDs im Report steht nicht fest im Code, sondern wird aus den
 * Report-Deskriptoren des Geräts (``device.collections``) gelesen. WebHID liefert die Usages als
 * erweiterte Usages (Seite << 16 | Nummer) und die Daten eines Eingabe-Reports ohne Report-ID-Byte.
 */

const ext = (seite, nummer) => ((seite << 16) | nummer) >>> 0;

export const SEITE_TELEFONIE = 0x0b;
export const SEITE_LED = 0x08;

/** Eingaben der Telephony-Seite → Funktion. */
const EINGABEN = new Map([
    [ext(SEITE_TELEFONIE, 0x20), "hook"], // Hook Switch
    [ext(SEITE_TELEFONIE, 0x2f), "stumm"], // Phone Mute
    [ext(SEITE_TELEFONIE, 0x21), "flash"], // Flash
]);

/** LEDs → Feld im Zustand der Befehls-Schnittstelle. */
const AUSGABEN = new Map([
    [ext(SEITE_LED, 0x18), "klingelt"], // Ring
    [ext(SEITE_LED, 0x17), "belegt"], // Off-Hook
    [ext(SEITE_LED, 0x09), "stumm"], // Mute
]);

/**
 * Herstellerprofile. Yealink: Hersteller-ID 0x6993 laut Plan, am echten Gerät (BH74 über den
 * USB-Dongle) noch zu prüfen. Besonderheiten eines Herstellers (z. B. feste Bitlagen) kämen hier
 * hinzu; bisher folgen alle Profile den Deskriptoren.
 */
export const PROFILE = [
    // ``stummHaelt``: Mute-Taste ist ein Schalter (1 = stumm, bleibt stehen); null = zur Laufzeit erkennen
    { art: "yealink", name: "Yealink", vendorId: 0x6993, stummHaelt: null },
];
const ALLGEMEIN = { art: "allgemein", name: "HID Telephony" };

function* alleSammlungen(sammlungen) {
    for (const sammlung of sammlungen || []) {
        yield sammlung;
        yield* alleSammlungen(sammlung.children);
    }
}

/** Hat das Gerät eine Sammlung der Telephony-Seite? */
export function istTelefonie(device) {
    for (const sammlung of alleSammlungen(device?.collections)) {
        if (sammlung.usagePage === SEITE_TELEFONIE) {
            return true;
        }
    }
    return false;
}

/** Usages eines Feldes in Reihenfolge (Bereich ausgeschrieben, höchstens ``grenze`` Stück). */
function usagesVon(item, grenze) {
    if (item.isRange) {
        const liste = [];
        for (let u = item.usageMinimum; u <= item.usageMaximum && liste.length < grenze; u++) {
            liste.push(u >>> 0);
        }
        return liste;
    }
    return (item.usages || []).map((u) => u >>> 0);
}

/**
 * Liest die Felder eines Reports: je bekannte Usage Bitlage und -größe.
 *
 * @param {object[]} items       Felder des Reports in Deskriptor-Reihenfolge
 * @param {Map} bekannt          Usage → Funktion
 * @param {boolean} mitArray     Array-Felder aufnehmen (nur für Eingaben; LEDs als Array gibt es
 *                               bei Telefonie-Headsets nicht, sie werden übersprungen)
 * @returns {{felder: object[], bits: number}}
 */
function felderLesen(items, bekannt, mitArray = true) {
    const felder = [];
    let bit = 0;
    for (const item of items || []) {
        const groesse = item.reportSize || 0;
        const anzahl = item.reportCount || 0;
        if (item.isArray) {
            if (!mitArray) {
                // Array-LEDs: nur die Bits zählen mit, gesetzt wird nichts
                bit += groesse * anzahl;
                continue;
            }
            // Array: jedes Feld nennt den Index der gerade aktiven Usage
            const usages = usagesVon(item, 4096);
            if (usages.some((u) => bekannt.has(u))) {
                felder.push({
                    array: true,
                    offset: bit,
                    groesse,
                    anzahl,
                    usages,
                    logMin: item.logicalMinimum || 0,
                    funktionen: [...new Set(usages.filter((u) => bekannt.has(u)).map((u) => bekannt.get(u)))],
                });
            }
        } else {
            const usages = usagesVon(item, anzahl);
            for (let i = 0; i < anzahl && usages.length; i++) {
                // HID: Gibt es weniger Usages als Felder, gilt die letzte für die übrigen
                const funktion = bekannt.get(usages[Math.min(i, usages.length - 1)]);
                if (funktion) {
                    felder.push({
                        funktion,
                        offset: bit + i * groesse,
                        groesse,
                        absolut: item.isAbsolute !== false,
                    });
                }
            }
        }
        bit += groesse * anzahl;
    }
    return { felder, bits: bit };
}

/**
 * Profil eines Geräts: Hersteller und die Lage aller bekannten Tasten und LEDs.
 *
 * @param {HIDDevice} device
 * @returns {{art: string, name: string, telefonie: boolean, eingaben: object, ausgaben: object,
 *   berichte: Set<number>}}
 */
export function profilFuer(device) {
    const basis = PROFILE.find((p) => p.vendorId === device?.vendorId) || ALLGEMEIN;
    const eingaben = {};
    const ausgaben = {};
    const berichte = new Set(); // alle Eingabe-Reports laut Deskriptor, auch ohne Telefonie-Funktion
    for (const sammlung of alleSammlungen(device?.collections)) {
        for (const rep of sammlung.inputReports || []) {
            berichte.add(rep.reportId || 0);
            const { felder } = felderLesen(rep.items, EINGABEN);
            if (felder.length) {
                eingaben[rep.reportId || 0] = (eingaben[rep.reportId || 0] || []).concat(felder);
            }
        }
        for (const rep of sammlung.outputReports || []) {
            const { felder, bits } = felderLesen(rep.items, AUSGABEN, false);
            if (felder.length) {
                ausgaben[rep.reportId || 0] = { laenge: Math.ceil(bits / 8), felder };
            }
        }
    }
    return {
        art: basis.art,
        name: basis.name,
        stummHaelt: basis.stummHaelt ?? null,
        telefonie: istTelefonie(device),
        eingaben,
        ausgaben,
        berichte,
    };
}

/** Steht der Eingabe-Report im Deskriptor des Geräts (auch ohne Telefonie-Funktion)? */
export function istBekannterBericht(profil, reportId) {
    return Boolean(profil?.berichte?.has(reportId || 0));
}

/** Hat das Profil eine LED für ``feld`` (``klingelt``, ``belegt``, ``stumm``)? */
export function hatLed(profil, feld) {
    return Object.values(profil.ausgaben).some((r) => r.felder.some((f) => f.funktion === feld));
}

function bitsLesen(daten, offset, groesse) {
    if (offset + groesse > daten.byteLength * 8) {
        return null;
    }
    let wert = 0;
    for (let i = 0; i < groesse && i < 31; i++) {
        const bit = offset + i;
        if (daten.getUint8(bit >> 3) & (1 << (bit & 7))) {
            wert |= 1 << i;
        }
    }
    return wert;
}

/**
 * Liest einen Eingabe-Report.
 *
 * @param {object} profil  aus ``profilFuer``
 * @param {{reportId: number, data: DataView}} report
 * @returns {{hook?: boolean, hookImpuls?: boolean, stumm?: boolean, flash?: boolean}|null}
 *   Werte aller im Report enthaltenen Felder (absoluter Hook als ``hook``, relativer als
 *   ``hookImpuls``); ``null``, wenn der Report keine bekannte Taste enthält.
 */
export function eingabeLesen(profil, report) {
    const felder = profil?.eingaben?.[report?.reportId || 0];
    if (!felder || !report.data) {
        return null;
    }
    const werte = {};
    for (const feld of felder) {
        if (feld.array) {
            const aktiv = new Set();
            for (let i = 0; i < feld.anzahl; i++) {
                const wert = bitsLesen(report.data, feld.offset + i * feld.groesse, feld.groesse);
                if (wert === null) {
                    return null;
                }
                const usage = feld.usages[wert - feld.logMin];
                if (usage !== undefined && EINGABEN.has(usage)) {
                    aktiv.add(EINGABEN.get(usage));
                }
            }
            for (const funktion of feld.funktionen) {
                werte[funktion] = Boolean(werte[funktion]) || aktiv.has(funktion);
            }
            continue;
        }
        const wert = bitsLesen(report.data, feld.offset, feld.groesse);
        if (wert === null) {
            return null;
        }
        const name = feld.funktion === "hook" && !feld.absolut ? "hookImpuls" : feld.funktion;
        // mehrere Felder derselben Funktion: gesetzt, wenn eines gesetzt ist
        werte[name] = Boolean(werte[name]) || wert !== 0;
    }
    return werte;
}

/**
 * Baut die Ausgabe-Reports für die LEDs.
 *
 * @param {object} profil
 * @param {{klingelt: boolean, belegt: boolean, stumm: boolean}} zustand
 * @returns {{reportId: number, daten: Uint8Array}[]}
 */
export function ausgabeBauen(profil, zustand) {
    const liste = [];
    for (const [reportId, rep] of Object.entries(profil?.ausgaben || {})) {
        const daten = new Uint8Array(rep.laenge);
        for (const feld of rep.felder) {
            if (feld.funktion && zustand?.[feld.funktion]) {
                daten[feld.offset >> 3] |= 1 << (feld.offset & 7);
            }
        }
        liste.push({ reportId: Number(reportId), daten });
    }
    return liste;
}
