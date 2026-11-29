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
    const hoechstHoehe = Math.max(HOEHE_MIN, vh - kopf);
    const width = breite > 0
        ? klammern(breite, BREITE_MIN, Math.floor(vw / 2))
        : Math.min(BREITE_STANDARD, Math.max(BREITE_MIN, vw - 2 * RAND));
    const height = hoehe > 0 ? klammern(hoehe, HOEHE_MIN, hoechstHoehe) : null;
    const hohe = height ?? (istHoehe > 0 ? Math.min(istHoehe, vh - kopf) : HOEHE_MIN);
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
