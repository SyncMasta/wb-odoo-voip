// Reine Rechenfunktionen für Lage und Größe des Softphone-Fensters (ohne DOM, ohne Dienste).

export const ECKEN = ["unten_rechts", "unten_links", "oben_rechts", "oben_links"];
export const BREITE_STANDARD = 380;
export const BREITE_MIN = 320;
export const HOEHE_MIN = 420;
/** Abstand zum Rand des Sichtbereichs. */
export const RAND = 16;
/** Ab dieser Breite (Bootstrap „sm“ endet bei 576) gilt die freie Lage; darunter das Sheet. */
export const SCHMAL_BIS = 576;
/** Schrittweite der Pfeiltasten am Anfasser. */
export const SCHRITT = 16;

export const STANDARD_LAGE = Object.freeze({
    ecke: "unten_rechts",
    x: 0,
    y: 0,
    breite: 0,
    hoehe: 0,
});

function klammern(wert, min, max) {
    return Math.min(Math.max(wert, min), Math.max(min, max));
}

/** True, wenn die Einstellungen dem Standard entsprechen (dann setzt das Fenster keine eigenen Maße). */
export function istStandard(lage) {
    return (
        (lage.ecke || "unten_rechts") === "unten_rechts" &&
        !lage.breite &&
        !lage.hoehe
    );
}

/**
 * Rechnet die gespeicherten Einstellungen in eine sichtbare Lage um.
 *
 * ``hoehe`` 0 heißt automatische Höhe (``height`` ist dann ``null``; der Inhalt bestimmt sie,
 * höchstens ``vh - kopf``). ``istHoehe`` ist die gemessene Höhe des Fensters und dient nur der
 * Ortung bei automatischer Höhe. Breite 0 ist die Standardbreite 380 px.
 */
export function lageBerechnen({ ecke, x, y, breite, hoehe }, { vw, vh, kopf = 0 }, istHoehe = 0) {
    // höchstens der Platz unter der Leiste mit Abstand oben und unten; auf niedrigen Fenstern
    // hat dieser Vorrang vor der Mindesthöhe
    const hoechstHoehe = vh - kopf - 2 * RAND;
    const mindestHoehe = Math.min(HOEHE_MIN, hoechstHoehe);
    const width = breite > 0
        ? klammern(breite, BREITE_MIN, Math.floor(vw / 2))
        : Math.min(BREITE_STANDARD, Math.max(BREITE_MIN, vw - 2 * RAND));
    const height = hoehe > 0 ? klammern(hoehe, mindestHoehe, hoechstHoehe) : null;
    const hohe = height ?? (istHoehe > 0 ? Math.min(istHoehe, hoechstHoehe) : mindestHoehe);
    const links = RAND;
    const rechts = vw - RAND - width;
    const oben = kopf + RAND;
    const unten = vh - RAND - hohe;
    let left;
    let top;
    switch (ecke) {
        case "unten_links":
            [left, top] = [links, unten];
            break;
        case "oben_rechts":
            [left, top] = [rechts, oben];
            break;
        case "oben_links":
            [left, top] = [links, oben];
            break;
        case "frei":
            left = klammern(x || 0, links, rechts);
            top = klammern(y || 0, oben, unten);
            break;
        default:
            [left, top] = [rechts, unten];
    }
    return { left, top, width, height };
}

/**
 * Wohin rastet eine losgelassene Lage ein? Liegt sie höchstens ``abstand`` px (waagerecht und
 * senkrecht) von einer Ecke, ist es diese (bei mehreren die nächste), sonst ``"frei"``.
 */
export function einrasten({ left, top, width, height }, { vw, vh, kopf = 0 }, abstand = 48) {
    const ziele = {
        oben_links: [RAND, kopf + RAND],
        oben_rechts: [vw - RAND - width, kopf + RAND],
        unten_links: [RAND, vh - RAND - height],
        unten_rechts: [vw - RAND - width, vh - RAND - height],
    };
    let bester = "frei";
    let besterAbstand = Infinity;
    for (const [ecke, [zielLinks, zielOben]] of Object.entries(ziele)) {
        const weite = Math.max(Math.abs(left - zielLinks), Math.abs(top - zielOben));
        if (weite <= abstand && weite < besterAbstand) {
            bester = ecke;
            besterAbstand = weite;
        }
    }
    return bester;
}

/** Auf welcher Seite steht das Softphone? Bei ``frei`` entscheidet seine Mitte. */
export function seiteVon({ ecke, left, width }, { vw }) {
    if (ecke === "frei") {
        return left + width / 2 < vw / 2 ? "links" : "rechts";
    }
    return ecke.endsWith("_links") ? "links" : "rechts";
}

// --- Favoriten-Fenster: am Softphone angedockt oder schwebend ---------------------------

export const FAV_BREITE_STANDARD = 240;
export const FAV_BREITE_MIN = 160;
/** Standardhöhe oben und unten angedockt sowie Mindesthöhe. */
export const FAV_HOEHE_OBEN_UNTEN = 200;
export const FAV_HOEHE_MIN = 120;
/** Standardhöhe schwebend. */
export const FAV_HOEHE_FREI = 360;
/** Ab diesem Abstand (px) zur Softphone-Seite dockt das Fenster beim Loslassen an. */
export const ANDOCK_ABSTAND = 32;

/**
 * Rechnet die Einstellungen des Favoriten-Fensters in eine sichtbare Lage um.
 *
 * ``softphone`` ist das Rechteck des Softphones (``{left, top, width, height}``), ``andock`` die
 * gewählte Seite. Seitlich hat das Fenster die Höhe, oben/unten die Breite des Softphones; eigene
 * Maße gelten nur in der freien Richtung. Reicht der Platz auf der gewählten Seite nicht, gilt
 * die gegenüberliegende (ohne zu speichern). ``frei`` ist eine eigene, geklammerte Lage mit
 * ``x``/``y``. Ohne Softphone-Rechteck gibt es angedockt keine Lage (``null``).
 *
 * @returns {{left: number, top: number, width: number, height: number, andock: string}|null}
 */
export function andockLage(softphone, andock, { breite = 0, hoehe = 0, x = 0, y = 0 }, { vw, vh, kopf = 0 }) {
    const breiteEigen = breite > 0
        ? klammern(breite, FAV_BREITE_MIN, Math.floor(vw / 2))
        : FAV_BREITE_STANDARD;
    if (andock === "frei" || andock === undefined) {
        const height = hoehe > 0
            ? klammern(hoehe, FAV_HOEHE_MIN, vh - kopf - 2 * RAND)
            : Math.min(FAV_HOEHE_FREI, Math.max(FAV_HOEHE_MIN, vh - kopf - 2 * RAND));
        return {
            left: klammern(x || 0, RAND, vw - RAND - breiteEigen),
            top: klammern(y || 0, kopf + RAND, vh - RAND - height),
            width: breiteEigen,
            height,
            andock: "frei",
        };
    }
    if (!softphone) {
        return null;
    }
    if (andock === "rechts" || andock === "links") {
        const rechts = softphone.left + softphone.width;
        const links = softphone.left - breiteEigen;
        const passtRechts = rechts + breiteEigen <= vw;
        const passtLinks = links >= 0;
        let seite = andock;
        if (andock === "rechts" && !passtRechts && passtLinks) {
            seite = "links";
        } else if (andock === "links" && !passtLinks && passtRechts) {
            seite = "rechts";
        }
        const left = seite === "rechts" ? rechts : links;
        return {
            left: klammern(left, 0, vw - breiteEigen),
            top: softphone.top,
            width: breiteEigen,
            height: softphone.height,
            andock: seite,
        };
    }
    const height = hoehe > 0
        ? klammern(hoehe, FAV_HOEHE_MIN, Math.floor((vh - kopf) / 2))
        : FAV_HOEHE_OBEN_UNTEN;
    const unten = softphone.top + softphone.height;
    const oben = softphone.top - height;
    const passtUnten = unten + height <= vh;
    const passtOben = oben >= kopf;
    let seite = andock === "oben" ? "oben" : "unten";
    if (seite === "oben" && !passtOben && passtUnten) {
        seite = "unten";
    } else if (seite === "unten" && !passtUnten && passtOben) {
        seite = "oben";
    }
    const top = seite === "unten" ? unten : oben;
    return {
        left: softphone.left,
        top: klammern(top, kopf, vh - height),
        width: softphone.width,
        height,
        andock: seite,
    };
}

/**
 * Wo dockt ein losgelassenes Fenster an? Liegt eine seiner Kanten höchstens ``abstand`` px neben
 * der gegenüberliegenden Kante des Softphones und überlappen sich beide in der anderen Richtung,
 * ist es diese Seite (bei mehreren die nächste), sonst ``"frei"``.
 */
export function andockEinrasten({ left, top, width, height }, softphone, abstand = ANDOCK_ABSTAND) {
    if (!softphone) {
        return "frei";
    }
    const senkrecht = top < softphone.top + softphone.height && top + height > softphone.top;
    const waagerecht = left < softphone.left + softphone.width && left + width > softphone.left;
    const kandidaten = [];
    if (senkrecht) {
        kandidaten.push(
            ["rechts", Math.abs(left - (softphone.left + softphone.width))],
            ["links", Math.abs(left + width - softphone.left)]
        );
    }
    if (waagerecht) {
        kandidaten.push(
            ["unten", Math.abs(top - (softphone.top + softphone.height))],
            ["oben", Math.abs(top + height - softphone.top)]
        );
    }
    let bester = "frei";
    let besterAbstand = Infinity;
    for (const [seite, weite] of kandidaten) {
        if (weite <= abstand && weite < besterAbstand) {
            bester = seite;
            besterAbstand = weite;
        }
    }
    return bester;
}
