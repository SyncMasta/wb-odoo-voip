import { reactive } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { session } from "@web/session";

/** Favoriten-Plätze, die ein Kürzel ansprechen kann. */
const NUMMERN = [1, 2, 3, 4, 5, 6, 7, 8, 9];

/** Alle Befehle mit Kürzel, in der Reihenfolge der Anzeige. */
export const BEFEHLE_TASTEN = Object.freeze([
    "annehmen",
    "auflegen",
    "halten",
    "stumm",
    "uebergabe",
    "softphone",
    ...NUMMERN.map((n) => `favorit_${n}`),
]);

// Standardbelegung; gleiche Werte wie ``wb_voip/tools/tasten.py`` (der Python-Test vergleicht beide).
// Favoriten liegen auf Strg+Umschalt+Ziffer, weil Alt+Umschalt+4 in Odoo-Formularen belegt ist.
export const STANDARD = Object.freeze({
    annehmen: "Alt+Shift+Y",
    auflegen: "Alt+Shift+E",
    halten: "Alt+Shift+H",
    stumm: "Alt+Shift+S",
    uebergabe: "Alt+Shift+R",
    softphone: "Alt+Shift+P",
    ...Object.fromEntries(NUMMERN.map((n) => [`favorit_${n}`, `Ctrl+Shift+${n}`])),
});

// Tasten von Browser und Betriebssystem
const RESERVIERT_BROWSER = [
    "F1", "F3", "F5", "F6", "F10", "F11", "F12", "Alt+F4",
    "Ctrl+R", "Ctrl+W", "Ctrl+T", "Ctrl+N", "Ctrl+L", "Ctrl+Q", "Ctrl+F5",
    "Ctrl+Shift+R", "Ctrl+Shift+N", "Ctrl+Shift+T", "Ctrl+Shift+W", "Ctrl+Shift+Q",
    "Ctrl+Shift+B", "Ctrl+Shift+O", "Ctrl+Shift+M", "Ctrl+Shift+Y", "Ctrl+Shift+Delete", "F7",
    "Ctrl+C", "Ctrl+V", "Ctrl+X", "Ctrl+A", "Ctrl+Z", "Ctrl+Y", "Ctrl+S", "Ctrl+P", "Ctrl+F",
    "Ctrl+D", "Ctrl+H", "Ctrl+J", "Ctrl+U", "Ctrl+O", "Ctrl+B", "Ctrl+E", "Ctrl+G", "Ctrl+I",
    "Ctrl+M",
    "Ctrl+0", "Ctrl+1", "Ctrl+2", "Ctrl+3", "Ctrl+4", "Ctrl+5", "Ctrl+6", "Ctrl+7", "Ctrl+8", "Ctrl+9",
    "Ctrl+Shift+I", "Ctrl+Shift+J", "Ctrl+Shift+C", "Ctrl+Shift+P",
    "Meta+C", "Meta+V", "Meta+Q", "Meta+L", "Meta+D",
];

// Kürzel, die Odoo selbst belegt (Befehlspalette, Alt+Umschalt-Knöpfe der Standardansichten);
// dazu gehört jedes Alt+Buchstabe und Alt+Ziffer (Zugriffstasten, siehe ``kuerzelReserviert``)
const RESERVIERT_ODOO = [
    "Ctrl+K",
    "Alt+Shift+A", "Alt+Shift+C", "Alt+Shift+D", "Alt+Shift+G", "Alt+Shift+I", "Alt+Shift+M",
    "Alt+Shift+N", "Alt+Shift+O", "Alt+Shift+Q", "Alt+Shift+T", "Alt+Shift+U", "Alt+Shift+V",
    "Alt+Shift+X", "Alt+Shift+4",
];

/** Höchstens so viele eigene Einträge (wie auf dem Server). */
export const MAX_EINTRAEGE = 20;

const SCHREIBWEISE = /^(Ctrl\+)?(Alt\+)?(Shift\+)?(Meta\+)?([A-Z0-9]|F(?:[1-9]|1[0-2]))$/;
const NUR_MODIFIKATOR = ["Alt", "AltGraph", "Control", "Shift", "Meta", "OS", "CapsLock"];

/** Bezeichnung eines Befehls für Meldungen und die Tabelle. */
export function befehlName(befehl) {
    if (befehl.startsWith("favorit_")) {
        return _t("Favourite %s", befehl.split("_")[1]);
    }
    return {
        annehmen: _t("Answer"),
        auflegen: _t("Hang up"),
        halten: _t("Hold"),
        stumm: _t("Mute"),
        uebergabe: _t("Transfer"),
        softphone: _t("Show or hide the softphone"),
    }[befehl];
}

/**
 * Kürzel eines ``keydown``-Ereignisses in der Schreibweise ``Alt+Shift+A``
 * (Reihenfolge Ctrl, Alt, Shift, Meta, dann die Taste); ``null`` ohne verwertbare Taste.
 * Buchstaben und Ziffern folgen der Tastenbelegung (``key``); wo ``Alt``/``Shift`` die Taste verändern
 * (Mac, Umschalt+Ziffer), gilt die physische Taste (``code``).
 */
export function kuerzelAusEreignis(ev) {
    if (!ev || typeof ev.key !== "string" || NUR_MODIFIKATOR.includes(ev.key)) {
        return null;
    }
    let taste = null;
    const code = typeof ev.code === "string" ? ev.code : "";
    if (/^F([1-9]|1[0-2])$/.test(ev.key)) {
        taste = ev.key;
    } else if (/^[a-zA-Z0-9]$/.test(ev.key)) {
        taste = ev.key.toUpperCase();
    } else if (/^Key[A-Z]$/.test(code)) {
        taste = code.slice(3);
    } else if (/^Digit[0-9]$/.test(code)) {
        taste = code.slice(5);
    }
    if (!taste) {
        return null;
    }
    const teile = [];
    if (ev.ctrlKey) {
        teile.push("Ctrl");
    }
    if (ev.altKey) {
        teile.push("Alt");
    }
    if (ev.shiftKey) {
        teile.push("Shift");
    }
    if (ev.metaKey) {
        teile.push("Meta");
    }
    teile.push(taste);
    return teile.join("+");
}

/** Ist das Kürzel richtig geschrieben und nutzbar (Buchstaben/Ziffern brauchen Strg, Alt oder Meta)? */
export function kuerzelGueltig(kuerzel) {
    const treffer = typeof kuerzel === "string" && SCHREIBWEISE.exec(kuerzel);
    if (!treffer) {
        return false;
    }
    const [, ctrl, alt, , meta, taste] = treffer;
    return Boolean(ctrl || alt || meta) || (taste.startsWith("F") && taste.length > 1);
}

/** ``"browser"``, ``"altgr"``, ``"odoo"`` oder ``null`` für ein gültiges Kürzel. */
export function kuerzelReserviert(kuerzel) {
    // Ctrl+Alt ist AltGr auf deutschen Tastaturen und würde getippte Zeichen verschlucken
    if (kuerzel.startsWith("Ctrl+Alt+")) {
        return "altgr";
    }
    if (RESERVIERT_BROWSER.includes(kuerzel)) {
        return "browser";
    }
    if (RESERVIERT_ODOO.includes(kuerzel) || /^Alt\+[A-Z0-9]$/.test(kuerzel)) {
        return "odoo";
    }
    return null;
}

/** Wirksame Belegung: Standard, überschrieben durch die eigenen Einträge. */
export function belegungAus(eigene) {
    return { ...STANDARD, ...(eigene || {}) };
}

/**
 * Prüft, ob ``befehl`` das Kürzel ``kuerzel`` bekommen darf, bei der Belegung ``eigene``.
 *
 * @returns {string|null} Meldung mit Nennung der Kollision, sonst ``null``
 */
export function kuerzelPruefen(befehl, kuerzel, eigene) {
    if (!kuerzel) {
        return _t("This key cannot be used. Use a letter, a digit or F1 to F12.");
    }
    if (!kuerzelGueltig(kuerzel)) {
        return _t(
            "%s needs Ctrl, Alt or Meta together with a letter or digit.",
            kuerzel
        );
    }
    if (kuerzelReserviert(kuerzel)) {
        return _t(
            "%(kuerzel)s is reserved by the browser or by Odoo and cannot be used for %(befehl)s.",
            { kuerzel, befehl: befehlName(befehl) }
        );
    }
    const anderer = Object.entries(belegungAus(eigene)).find(
        ([name, wert]) => name !== befehl && wert === kuerzel
    );
    if (anderer) {
        return _t("%(kuerzel)s is already used for %(befehl)s.", {
            kuerzel,
            befehl: befehlName(anderer[0]),
        });
    }
    return null;
}

/** Steht der Fokus in einem Eingabefeld, in dem Tasten Text bedeuten? */
export function inEingabefeld(el) {
    if (!el || typeof el.tagName !== "string") {
        return false;
    }
    const tag = el.tagName.toUpperCase();
    if (tag === "TEXTAREA" || tag === "SELECT") {
        return true;
    }
    if (tag === "INPUT") {
        const art = (el.getAttribute("type") || "text").toLowerCase();
        return !["button", "checkbox", "radio", "submit", "reset", "range", "color", "image", "file"].includes(
            art
        );
    }
    if (el.isContentEditable) {
        return true;
    }
    return Boolean(el.closest && el.closest('[contenteditable=""], [contenteditable="true"]'));
}

/** Befehle, die auch im Eingabefeld gelten (Annehmen und Auflegen müssen immer erreichbar sein). */
const IM_EINGABEFELD = ["annehmen", "auflegen"];

/**
 * Tastenkürzel des Telefons: ein ``keydown``-Zuhörer am Fenster (Capture), der nur bei einem
 * Treffer eingreift (``preventDefault``) und den Befehl über die Befehls-Schnittstelle ausführt.
 */
export class TastenDienst {
    /**
     * @param {object} deps
     * @param {object} deps.befehle       Dienst ``wb_voip_befehle``
     * @param {object} deps.notification  Benachrichtigungen
     * @param {object} deps.orm           ORM
     * @param {number} deps.userId        eigener Benutzer
     * @param {boolean} deps.aktiv        nur bei eingerichtetem VoIP-Benutzer hören
     * @param {object} [deps.belegung]    wirksame Belegung aus der Sitzung
     * @param {object} [deps.ziel]        Ereignisziel (Standard: Fenster)
     */
    constructor({ befehle, notification, orm, userId, aktiv, belegung, ziel = browser }) {
        this.befehle = befehle;
        this.notification = notification;
        this.orm = orm;
        this.userId = userId;
        this.aktiv = aktiv;
        this.ziel = ziel;
        // ``aufnahme``: Befehl, dessen Kürzel gerade aufgenommen wird (Zuhörer schweigt dann)
        this.state = reactive({ belegung: { ...STANDARD, ...(belegung || {}) }, aufnahme: null });
        this._onKeydown = (ev) => this._taste(ev);
    }

    start() {
        if (this.aktiv) {
            this.ziel.addEventListener("keydown", this._onKeydown, true);
        }
    }

    stop() {
        this.ziel.removeEventListener("keydown", this._onKeydown, true);
    }

    /** Eigene Abweichungen vom Standard. */
    get eigene() {
        return Object.fromEntries(
            Object.entries(this.state.belegung).filter(([befehl, kuerzel]) => STANDARD[befehl] !== kuerzel)
        );
    }

    /** Befehl zu einem Kürzel oder ``null``. */
    befehlFuer(kuerzel) {
        const treffer = Object.entries(this.state.belegung).find(([, wert]) => wert === kuerzel);
        return treffer ? treffer[0] : null;
    }

    _taste(ev) {
        if (this.state.aufnahme || ev.isComposing) {
            return;
        }
        const kuerzel = kuerzelAusEreignis(ev);
        const befehl = kuerzel && this.befehlFuer(kuerzel);
        if (!befehl) {
            return;
        }
        if (inEingabefeld(ev.target)) {
            if (!IM_EINGABEFELD.includes(befehl)) {
                return;
            }
            // Im Textfeld nur eingreifen, wenn es etwas anzunehmen bzw. aufzulegen gibt: sonst bleibt
            // die Taste beim Tippen erhalten (macOS: Wahl+Umschalt+Buchstabe ist ein Zeichen). Im
            // Neben-Tab ist der Zustand unbekannt, dort greift das Kürzel immer.
            if (this.befehle.wirksam?.(befehl) === false) {
                return;
            }
        }
        // Ein eigenes Kürzel gewinnt gegen die Odoo-Zuhörer (kein doppelter Treffer)
        ev.preventDefault();
        ev.stopImmediatePropagation();
        if (ev.repeat) {
            return;
        }
        this._ausfuehren(befehl);
    }

    async _ausfuehren(befehl) {
        const [name, nummer] = befehl.split("_");
        try {
            const ergebnis = await this.befehle.ausfuehren(
                name,
                name === "favorit" ? { nummer: Number(nummer) } : {}
            );
            if (ergebnis && !ergebnis.ok && ergebnis.hinweis) {
                this.notification.add(ergebnis.hinweis, { type: "warning" });
            }
        } catch (fehler) {
            console.error(fehler);
            this.notification.add(_t("The action could not be executed."), { type: "danger" });
        }
    }

    /**
     * Speichert die eigenen Abweichungen am Benutzer; der Server prüft erneut.
     * Wirft bei einem Fehler (Meldung in ``fehler.data.message``); dann bleibt die Belegung unverändert.
     */
    async speichern(eigene) {
        const wert = Object.keys(eigene).length ? eigene : false;
        await this.orm.write("res.users", [this.userId], { wb_voip_tasten: wert });
        this.state.belegung = belegungAus(eigene);
    }
}

export const tastenDienst = {
    dependencies: ["orm", "notification", "wb_voip_befehle"],
    start(env, { orm, notification, wb_voip_befehle }) {
        const dienst = new TastenDienst({
            befehle: wb_voip_befehle,
            notification,
            orm,
            userId: user.userId,
            aktiv: Boolean(session.wb_voip_aktiv),
            belegung: session.wb_voip_tasten,
        });
        dienst.start();
        return dienst;
    },
};

registry.category("services").add("wb_voip_tasten", tastenDienst);
