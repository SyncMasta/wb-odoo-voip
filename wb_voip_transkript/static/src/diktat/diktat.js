// Diktat am Protokoll: der Benutzer spricht nach dem Gespräch eine Notiz ein (z. B. nach einem
// Anruf am Handy). Gleicher Recorder wie die Gesprächsaufnahme, aber nur das eigene Mikrofon
// (eine Spur „m“), deshalb ohne Einwilligung der Gegenseite. Ton nur im Arbeitsspeicher, nie in
// localStorage, sessionStorage oder IndexedDB. Das Ergebnis erscheint in der Ergebnisansicht und
// kommt erst nach „Diktat übernehmen“ ins Protokoll.

import { Component, onWillUnmount, reactive, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";

import { stueckHochladen, UPLOAD_WIEDERHOLUNG_MS } from "../aufnahme_dienst";
import { aufnahmeAufbauen } from "../recorder";

// Fallback, falls der Server keine Stücklänge nennt (Konstante STUECK_S auf dem Server)
const STUECK_S_STANDARD = 10;
// Merker für einen Abbruch während des Starts (kein Fehler für den Benutzer)
const ABGEBROCHEN = Symbol("diktat-abgebrochen");

/** Fehlertext eines RPC oder einer Ausnahme. */
function fehlertext(fehler) {
    return fehler?.data?.message || fehler?.message || _t("Unknown error");
}

/** Gibt die Spuren eines Mikrofon-Stroms frei (Aufnahme-Symbol des Browsers aus). */
function mikrofonFreigeben(strom) {
    for (const spur of strom?.getAudioTracks?.() || []) {
        try {
            spur.stop?.();
        } catch {
            // schon beendet
        }
    }
}

/** Grund, warum der Browser nicht diktieren kann, sonst null. */
export function diktatHindernis() {
    if (!globalThis.navigator?.mediaDevices?.getUserMedia) {
        return _t("This browser cannot access a microphone.");
    }
    if (!globalThis.MediaRecorder) {
        return _t("This browser cannot record audio.");
    }
    return null;
}

/** Holt das Mikrofon (nur Ton). */
async function mikrofonHolen() {
    return globalThis.navigator.mediaDevices.getUserMedia({ audio: true, video: false });
}

export class DiktatLauf {
    /**
     * @param {object} deps
     * @param {{call: Function}} deps.orm
     * @param {{setTimeout: Function, setInterval: Function, clearInterval: Function}} deps.uhr
     * @param {() => AudioContext} [deps.audioKontext]
     * @param {() => Promise<MediaStream>} [deps.mikrofonHolen]
     * @param {(stueck: object) => Promise<boolean>} [deps.hochladen]
     * @param {typeof MediaRecorder} [deps.Recorder]
     */
    constructor({
        orm,
        uhr,
        audioKontext = null,
        mikrofonHolen: holen = mikrofonHolen,
        hochladen = stueckHochladen,
        Recorder = undefined,
    }) {
        this.orm = orm;
        this.uhr = uhr;
        this._audioKontext =
            audioKontext || (() => new (window.AudioContext || window.webkitAudioContext)());
        this._mikrofonHolen = holen;
        this._hochladen = hochladen;
        this._Recorder = Recorder;
        this._lauf = null;
        this.state = reactive({ laeuft: false, startet: false, sekunden: 0, hinweis: null });
    }

    /**
     * Starts a dictation for call log ``protokollId``.
     *
     * @returns {Promise<{auftragId?: number, abgebrochen?: boolean}>}  ``abgebrochen`` if
     *     ``stoppen()`` was called while starting (microphone released, job ended)
     */
    async starten(protokollId) {
        if (this._lauf) {
            throw new Error(_t("A dictation is already running."));
        }
        // AudioContext noch im Klick anlegen (Autoplay-Regeln), erst danach Mikrofon und Server
        const ctx = this._audioKontext();
        Promise.resolve(ctx.resume?.()).catch(() => {});
        const lauf = { ctx, mikrofon: null, warteschlange: Promise.resolve() };
        this._lauf = lauf;
        this.state.startet = true;
        this.state.hinweis = null;
        let antwort;
        // Abbruch während des Starts (Formular/Popup geschlossen): nach jedem await prüfen, damit
        // nie eine Aufnahme ohne sichtbare Oberfläche weiterläuft
        const pruefen = () => {
            if (lauf.abgebrochen) {
                throw ABGEBROCHEN;
            }
        };
        try {
            lauf.mikrofon = await this._mikrofonHolen();
            pruefen();
            antwort = await this.orm.call("wb.voip.protokoll", "wb_voip_transkript_diktat_starten", [
                [protokollId],
            ]);
            lauf.auftragId = antwort.auftrag_id;
            pruefen();
            lauf.token = antwort.token;
            lauf.maxDauerS = antwort.max_dauer_s;
            lauf.handle = aufnahmeAufbauen({
                ctx,
                mikrofon: lauf.mikrofon,
                empfang: null,
                nurMikrofon: true,
                format: antwort.format,
                stueckMs: (antwort.stueck_s || STUECK_S_STANDARD) * 1000,
                onStueck: (stueck) => this._stueck(lauf, stueck),
                ...(this._Recorder ? { Recorder: this._Recorder } : {}),
            });
        } catch (fehler) {
            if (this._lauf === lauf) {
                this._lauf = null;
            }
            this.state.startet = false;
            mikrofonFreigeben(lauf.mikrofon);
            await Promise.resolve(ctx.close?.()).catch(() => {});
            if (lauf.auftragId) {
                // Auftrag schon angelegt, aber abgebrochen oder Recorder ging nicht: ohne Ton wird er
                // „abgebrochen“
                await this._endeMelden(lauf.auftragId, "stopp");
            }
            if (fehler === ABGEBROCHEN) {
                return { abgebrochen: true };
            }
            throw fehler;
        }
        Object.assign(this.state, { laeuft: true, startet: false, sekunden: 0 });
        lauf.takt = this.uhr.setInterval(() => this._takt(lauf), 1000);
        return { auftragId: lauf.auftragId };
    }

    /** Ends the dictation; repeated calls share the first end. During the start it aborts it. */
    stoppen(grund = "stopp") {
        const lauf = this._lauf;
        if (!lauf) {
            return Promise.resolve();
        }
        if (!lauf.handle) {
            // Start läuft noch (Mikrofon-Dialog, Server): starten() räumt nach dem nächsten await auf
            lauf.abgebrochen = true;
            return Promise.resolve();
        }
        lauf.ende ||= this._beenden(lauf, grund);
        return lauf.ende;
    }

    // --- intern ---

    _takt(lauf) {
        if (this._lauf !== lauf) {
            return;
        }
        this.state.sekunden++;
        if (lauf.maxDauerS && this.state.sekunden >= lauf.maxDauerS) {
            this.state.hinweis = _t("Maximum dictation length reached – the dictation was stopped and saved.");
            this.stoppen("max_dauer");
        }
    }

    async _beenden(lauf, grund) {
        // synchron: Mikrofon aus der Aufnahme nehmen, dann die letzten Stücke abwarten
        const gestoppt = lauf.handle.stopp();
        this.uhr.clearInterval(lauf.takt);
        Object.assign(this.state, { laeuft: false, sekunden: 0 });
        await gestoppt;
        mikrofonFreigeben(lauf.mikrofon);
        // erst alle Stücke, dann das Ende: danach nimmt der Server keine Stücke mehr an
        await lauf.warteschlange;
        if (this._lauf === lauf) {
            this._lauf = null;
        }
        await this._endeMelden(lauf.auftragId, grund);
    }

    async _endeMelden(auftragId, grund) {
        try {
            await this.orm.call("wb.voip.anruf", "wb_voip_transkript_ende", [auftragId, grund]);
        } catch (fehler) {
            // der Server-Cron beendet das Diktat ohne neue Stücke ohnehin
            this.state.hinweis = fehlertext(fehler);
        }
    }

    _stueck(lauf, stueck) {
        lauf.warteschlange = lauf.warteschlange.then(() => this._hochladenMitWiederholung(lauf, stueck));
    }

    async _hochladenMitWiederholung(lauf, { spur, folge, blob }) {
        for (let versuch = 0; ; versuch++) {
            if (lauf.uploadFehler) {
                return;
            }
            let ok = false;
            try {
                ok = await this._hochladen({ auftragId: lauf.auftragId, token: lauf.token, folge, spur, blob });
            } catch {
                ok = false; // Netzfehler
            }
            if (ok) {
                return;
            }
            if (versuch >= UPLOAD_WIEDERHOLUNG_MS.length) {
                break;
            }
            await new Promise((resolve) => this.uhr.setTimeout(resolve, UPLOAD_WIEDERHOLUNG_MS[versuch]));
        }
        lauf.uploadFehler = true;
        this.state.hinweis = _t("Upload failed – the dictation was stopped.");
        // nicht abwarten: das Ende wartet selbst auf diese Warteschlange
        this.stoppen("stopp");
    }
}

/** Knopf „Diktieren“ mit fester Datenschutz-Hinweiszeile (Protokoll-Popup und -Formular). */
export class DiktatKnopf extends Component {
    static template = "wb_voip_transkript.DiktatKnopf";
    static props = { protokollId: Number };

    setup() {
        this.notification = useService("notification");
        this.lauf = new DiktatLauf({ orm: useService("orm"), uhr: browser });
        this.state = useState(this.lauf.state);
        this.hindernis = diktatHindernis();
        // Formular geschlossen: Diktat beenden, damit kein Mikrofon offen bleibt
        onWillUnmount(() => this.lauf.stoppen("stopp"));
    }

    get dauer() {
        const s = this.state.sekunden;
        return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
    }

    async starten() {
        if (this.hindernis || this.state.laeuft || this.state.startet) {
            return;
        }
        try {
            await this.lauf.starten(this.props.protokollId);
        } catch (fehler) {
            this.notification.add(fehlertext(fehler), { type: "danger" });
        }
    }

    async stoppen() {
        await this.lauf.stoppen("stopp");
        if (this.state.hinweis) {
            // Hochladen oder Ende gescheitert: der Hinweis steht schon neben dem Knopf
            return;
        }
        this.notification.add(
            _t("Dictation saved. The result appears here for review when it is ready."),
            { type: "info" }
        );
    }
}
