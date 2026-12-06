// Dienst „Gesprächsaufnahme“: Start nach dem Einwilligungsdialog, Upload der Stücke, Stopp,
// Widerruf und Auto-Stopp. Läuft nur im Telefon-Tab (der die SIP-Sitzung hält); andere Tabs zeigen
// nur den Zustand aus dem Bus. Ton liegt nur im Arbeitsspeicher und wird nach dem Upload
// verworfen, nie in localStorage, sessionStorage oder IndexedDB.

import { reactive } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { effect } from "@web/core/utils/reactive";

import { aufnahmeAufbauen, ansageAbspielen, tonFehlt } from "./recorder";

export const BUS_STATUS = "wb_voip_transkript/status";
export const STUECK_URL = "/wb_voip_transkript/stueck";
export const WIDERRUF_URL = "/wb_voip_transkript/widerruf";
// Wartezeiten vor den Wiederholungen eines gescheiterten Uploads
export const UPLOAD_WIEDERHOLUNG_MS = [1000, 3000, 9000];
// Widerruf bei Netz- oder Serverfehlern: Wartezeiten, danach jede Minute weiter, bis er ankommt.
// Ohne Widerruf setzte der Server-Cron die Aufnahme nach 5 min auf „hochgeladen“ und sendete sie.
export const WIDERRUF_WIEDERHOLUNG_MS = [1000, 3000, 9000, 30_000, 60_000];
// Lebenszeichen beim Halten (keine Stücke): Abstand in Sekunden, deutlich unter den 5 min, nach
// denen der Server eine Aufnahme ohne Stück als abgebrochen beendet (ABBRUCH_OHNE_STUECK_MIN)
export const LEBENSZEICHEN_S = 60;
// Fallback, falls der Server keine Stücklänge nennt (Konstante STUECK_S auf dem Server)
const STUECK_S_STANDARD = 10;
// Fachliche Ablehnung des Widerrufs: nicht wiederholen. Alles andere (Netz, abgelaufene Sitzung,
// fremde Sitzung) geht über den Token-Weg weiter, sonst würde widerrufener Ton gesendet (M-3).
const FACHLICHE_FEHLER = new Set(["odoo.exceptions.UserError", "odoo.exceptions.ValidationError"]);
// Antworten des Token-Wegs, die eine Wiederholung nicht ändert (ungültig, fremd, schon übernommen)
const WIDERRUF_ABGELEHNT = new Set([400, 403, 409]);
// Nach dem Stopp bleibt „Widerrufen“, bis das Ergebnis übernommen oder widerrufen ist
const NACH_STOPP_ENDE = new Set(["angewendet", "widerrufen"]);

/** Fehlertext eines RPC oder einer Ausnahme. */
function fehlertext(fehler) {
    return fehler?.data?.message || fehler?.message || _t("Unknown error");
}

/** Lädt ein Stück hoch; liefert true nur bei HTTP 200 mit ``{ok: true}``. */
export async function stueckHochladen({ auftragId, token, folge, spur, blob }) {
    const daten = new FormData();
    daten.append("auftrag_id", String(auftragId));
    daten.append("token", token);
    daten.append("folge", String(folge));
    daten.append("spur", spur);
    daten.append("daten", blob, `${spur}-${folge}.webm`);
    daten.append("csrf_token", globalThis.odoo?.csrf_token || "");
    const antwort = await browser.fetch(STUECK_URL, {
        method: "POST",
        body: daten,
        credentials: "same-origin",
    });
    if (antwort.status !== 200) {
        return false;
    }
    const inhalt = await antwort.json().catch(() => null);
    return Boolean(inhalt?.ok);
}

/**
 * Revokes job ``auftragId`` with its revocation token, without a session (expired or logged out).
 *
 * @returns {Promise<number>} HTTP status (200 revoked, 400/403/409 refused)
 */
export async function widerrufPerToken({ auftragId, token }) {
    const daten = new FormData();
    daten.append("auftrag_id", String(auftragId));
    daten.append("token", token);
    const antwort = await browser.fetch(WIDERRUF_URL, {
        method: "POST",
        body: daten,
        credentials: "same-origin",
    });
    return antwort.status;
}

/** Lädt das Ansage-Audio (gleicher Ursprung, Sitzungs-Cookie). */
async function ansageLaden(url) {
    const antwort = await browser.fetch(url, { credentials: "same-origin" });
    if (!antwort.ok) {
        throw new Error(_t("The announcement audio could not be loaded."));
    }
    return antwort.arrayBuffer();
}

export class AufnahmeDienst {
    /**
     * @param {object} deps
     * @param {{call: Function}} deps.orm
     * @param {object} deps.telefon  phone service (wb_voip_telefon)
     * @param {{setTimeout: Function, clearTimeout: Function, setInterval: Function,
     *          clearInterval: Function}} deps.uhr
     * @param {() => AudioContext} [deps.audioKontext]
     * @param {(stueck: object) => Promise<boolean>} [deps.hochladen]
     * @param {(lauf: {auftragId: number, token: string}) => Promise<number>} [deps.tokenWiderruf]
     * @param {(url: string) => Promise<ArrayBuffer>} [deps.laden]
     * @param {object} [deps.busService]
     * @param {typeof MediaRecorder} [deps.Recorder]
     * @param {(text: string, optionen: object) => void} [deps.meldung]  notification to the user
     * @param {EventTarget} [deps.fenster]  window (``beforeunload`` while a revocation is pending)
     */
    constructor({
        orm,
        telefon,
        uhr,
        audioKontext = null,
        hochladen = stueckHochladen,
        tokenWiderruf = widerrufPerToken,
        laden = ansageLaden,
        busService = null,
        Recorder = undefined,
        meldung = null,
        fenster = null,
    }) {
        this.orm = orm;
        this.telefon = telefon;
        this.uhr = uhr;
        this._audioKontext =
            audioKontext || (() => new (window.AudioContext || window.webkitAudioContext)());
        this._hochladen = hochladen;
        this._tokenWiderruf = tokenWiderruf;
        this._laden = laden;
        this._Recorder = Recorder;
        this._lauf = null;
        // zuletzt gestoppte Aufnahme dieses Tabs (Kennung und Token): bleibt widerrufbar, bis sie
        // übernommen ist (Entscheidung 06.12.2026); nur im Arbeitsspeicher
        this._nachStopp = null;
        this._ansage = null;
        this._meldung = meldung;
        this._fenster = fenster;
        // Tab schließen, solange ein Widerruf noch nicht beim Server ist: Browser fragt nach
        this._beiVerlassen = (ereignis) => {
            ereignis.preventDefault();
            ereignis.returnValue = "";
        };
        /**
         * laeuft/pausiert/sekunden/auftragId/anrufId: Aufnahme in diesem Tab; hinweis: letzte
         * Meldung (z. B. Upload gescheitert); fremd: ``{anrufId, zustand}`` aus dem Bus für Tabs
         * ohne Telefon.
         */
        this.state = reactive({
            laeuft: false,
            pausiert: false,
            sekunden: 0,
            auftragId: null,
            anrufId: null,
            hinweis: null,
            fremd: null,
            // Widerruf noch unterwegs (Anzeige bleibt sichtbar, Warnung beim Verlassen)
            widerrufLaeuft: false,
            // gestoppte, noch widerrufbare Aufnahme: ``{auftragId, anrufId}``
            beendet: null,
        });
        // Vorrang vor Konferenz, Übergabe, Rückfrage und zweiter Leitung: der Telefon-Dienst wartet
        // auf diesen Haken, bevor er hält, mischt (replaceTrack) oder übergibt (REFER)
        telefon.vorMehrparteien?.((grund) => this._vorMehrparteien(grund));
        busService?.subscribe?.(BUS_STATUS, (nutzlast) => this._busStatus(nutzlast));
    }

    /** Dieser Tab hält die Telefon-Sperre (nur er nimmt auf). */
    get telefonTab() {
        return Boolean(this.telefon.state.halter);
    }

    /** Eine Aufnahme läuft, hier oder (laut Bus) im Telefon-Tab. */
    get aktiv() {
        return this.state.laeuft || this.state.fremd?.zustand === "aufnahme";
    }

    /** Server status of call ``anrufId`` for the button and the consent dialog. */
    status(anrufId) {
        return this.orm.call("wb.voip.anruf", "wb_voip_transkript_status", [[anrufId]]);
    }

    /** Grund, warum in diesem Tab gerade nicht aufgenommen werden kann, sonst null. */
    hindernis(anrufId) {
        if (!this.telefonTab) {
            return _t("Recording is only possible in the browser tab that holds the phone.");
        }
        if (this._lauf) {
            return _t("A recording is already running.");
        }
        if (!this.telefon.laufendeMedien?.(anrufId)) {
            return _t("Recording is only possible with exactly one connected call.");
        }
        return null;
    }

    /**
     * Records the dialog answer and starts recording ``anrufId``.
     *
     * @param {number} anrufId
     * @param {"zugestimmt"|"schriftlich"|"abgelehnt"} art
     * @param {{dauerhaftAblehnen?: boolean, ansageAutomatisch?: boolean}} [optionen]
     * @returns {Promise<{abgelehnt?: boolean, loeschenFragen?: boolean, manager?: boolean,
     *          auftragId?: number}>}  ``loeschenFragen``: the contact refused for good and recordings
     *          of the contact exist (ask whether to delete them, ``ablehnungLoeschen``)
     */
    async starten(anrufId, art, { dauerhaftAblehnen = false, ansageAutomatisch = false } = {}) {
        const kwargs = {
            dauerhaft_ablehnen: Boolean(dauerhaftAblehnen),
            ansage_automatisch: Boolean(ansageAutomatisch),
        };
        if (art === "abgelehnt") {
            const antwort = await this.orm.call(
                "wb.voip.anruf",
                "wb_voip_transkript_starten",
                [[anrufId], art],
                kwargs
            );
            return {
                abgelehnt: true,
                loeschenFragen: Boolean(antwort?.loeschen_fragen),
                manager: Boolean(antwort?.manager),
            };
        }
        const grund = this.hindernis(anrufId);
        if (grund) {
            throw new Error(grund);
        }
        // vor dem Server prüfen: ohne Ton auf beiden Seiten weder Auftrag noch Einwilligungsnachweis
        const ohneTon = tonFehlt(this.telefon.laufendeMedien(anrufId));
        if (ohneTon) {
            throw new Error(ohneTon);
        }
        // AudioContext noch im Klick anlegen (Autoplay-Regeln), erst danach zum Server
        const ctx = this._audioKontext();
        Promise.resolve(ctx.resume?.()).catch(() => {});
        const lauf = { anrufId, ctx, warteschlange: Promise.resolve(), verworfen: false };
        this._lauf = lauf;
        this._nachStoppVergessen();
        let antwort;
        try {
            antwort = await this.orm.call(
                "wb.voip.anruf",
                "wb_voip_transkript_starten",
                [[anrufId], art],
                kwargs
            );
        } catch (fehler) {
            this._lauf = null;
            Promise.resolve(ctx.close?.()).catch(() => {});
            throw fehler;
        }
        lauf.auftragId = antwort.auftrag_id;
        lauf.token = antwort.token;
        lauf.maxDauerS = antwort.max_dauer_s;
        // inzwischen gestoppt (Konferenz, Auflegen) oder die Leitung ist nicht mehr allein
        const medien = this.telefon.laufendeMedien?.(anrufId);
        if (this._lauf !== lauf || !medien) {
            this._lauf = null;
            Promise.resolve(ctx.close?.()).catch(() => {});
            await this._endeMelden(lauf.auftragId, lauf.grund || "aufgelegt");
            throw new Error(_t("The call changed before the recording could start."));
        }
        try {
            // Spur kann während der Server-Antwort geendet haben: gleicher Weg wie andere Startfehler
            const ohneTonJetzt = tonFehlt(medien);
            if (ohneTonJetzt) {
                throw new Error(ohneTonJetzt);
            }
            lauf.handle = aufnahmeAufbauen({
                ctx,
                mikrofon: medien.mikrofon,
                empfang: medien.empfang,
                format: antwort.format,
                stueckMs: (antwort.stueck_s || STUECK_S_STANDARD) * 1000,
                onStueck: (stueck) => this._stueck(lauf, stueck),
                ...(this._Recorder ? { Recorder: this._Recorder } : {}),
            });
        } catch (fehler) {
            this._lauf = null;
            Promise.resolve(ctx.close?.()).catch(() => {});
            await this._endeMelden(lauf.auftragId, "stopp");
            throw fehler;
        }
        Object.assign(this.state, {
            laeuft: true,
            pausiert: false,
            sekunden: 0,
            auftragId: lauf.auftragId,
            anrufId,
            hinweis: null,
        });
        lauf.takt = this.uhr.setInterval(() => this._takt(lauf), 1000);
        this._beobachten(lauf);
        return { auftragId: lauf.auftragId };
    }

    /** Ends the running recording; repeated calls share the first end. */
    stoppen(grund = "stopp") {
        const lauf = this._lauf;
        if (!lauf || !lauf.handle) {
            if (lauf) {
                // Start läuft noch: nach der Server-Antwort sofort beenden
                lauf.grund ||= grund;
                this._lauf = null;
            }
            return Promise.resolve();
        }
        if (!lauf.ende) {
            lauf.ende = this._beenden(lauf, grund);
        }
        return lauf.ende;
    }

    /**
     * After a refusal for good in the consent dialog: delete the existing recordings of the contact
     * (transcript managers) or ask the transcript managers to do it (other users).
     *
     * @returns {Promise<{geloescht?: number, gemeldet?: boolean}>}
     */
    ablehnungLoeschen(anrufId) {
        return this.orm.call("wb.voip.anruf", "wb_voip_transkript_ablehnung_loeschen", [[anrufId]]);
    }

    /**
     * Revokes the consent of the running recording, or of the last one stopped in this tab until
     * its result is applied: stops at once, drops unsent chunks and deletes the audio on the server
     * (and at the provider). Network errors, an expired session and the like are retried, also
     * through the revocation token without a session, until the server has it (otherwise the audio
     * could be sent later); a business refusal is shown as a sticky notification.
     *
     * @returns {Promise<boolean>} true once the server confirmed the revocation
     */
    async widerrufen() {
        let lauf = this._lauf;
        if (lauf?.handle) {
            lauf.verworfen = true;
            this._lokalBeenden(lauf);
        } else if (this._nachStopp) {
            lauf = this._nachStopp;
            // falls Stücke oder das Ende noch unterwegs sind: nichts mehr senden
            lauf.verworfen = true;
        } else {
            return false;
        }
        this._nachStoppVergessen();
        this.state.widerrufLaeuft = true;
        this.state.hinweis = _t("Revocation is being sent …");
        this._fenster?.addEventListener("beforeunload", this._beiVerlassen);
        try {
            await lauf.lokalGestoppt;
            for (let versuch = 0; ; versuch++) {
                const ergebnis = await this._widerrufSenden(lauf);
                if (ergebnis === true) {
                    this.state.hinweis = null;
                    return true;
                }
                if (typeof ergebnis === "string") {
                    // fachlich abgelehnt (z. B. Ergebnis schon übernommen): nicht wiederholen, deutlich melden
                    const text = _t("The revocation was refused: %s", ergebnis);
                    this.state.hinweis = text;
                    this._meldung?.(text, { type: "danger", sticky: true });
                    return false;
                }
                const ms = WIDERRUF_WIEDERHOLUNG_MS[Math.min(versuch, WIDERRUF_WIEDERHOLUNG_MS.length - 1)];
                await new Promise((resolve) => this.uhr.setTimeout(resolve, ms));
            }
        } finally {
            this.state.widerrufLaeuft = false;
            this._fenster?.removeEventListener("beforeunload", this._beiVerlassen);
        }
    }

    /**
     * Plays the announcement of the company into call ``anrufId`` (``replaceTrack``) and gives the
     * microphone back afterwards.
     *
     * @returns {Promise<void>} resolved when it has been played (or cancelled)
     */
    ansageAbspielen(anrufId, url) {
        const medien = this.telefon.laufendeMedien?.(anrufId);
        if (!medien || !url) {
            return Promise.reject(new Error(_t("The announcement cannot be played in this call.")));
        }
        this.ansageAbbrechen();
        const ctx = this._audioKontext();
        Promise.resolve(ctx.resume?.()).catch(() => {});
        const ansage = ansageAbspielen({ ctx, sender: medien.sender, laden: () => this._laden(url) });
        this._ansage = ansage;
        return ansage.fertig.finally(() => {
            if (this._ansage === ansage) {
                this._ansage = null;
            }
        });
    }

    ansageAbbrechen() {
        this._ansage?.abbrechen();
    }

    // --- intern ---

    /**
     * One revocation attempt: RPC with the session, else the token route.
     *
     * @returns {Promise<true|string|null>} true done, text refused for good, null retry later
     */
    async _widerrufSenden(lauf) {
        try {
            await this.orm.call("wb.voip.anruf", "wb_voip_transkript_widerruf", [lauf.auftragId]);
            return true;
        } catch (fehler) {
            if (FACHLICHE_FEHLER.has(fehler?.data?.name)) {
                return fehlertext(fehler);
            }
        }
        // Sitzung abgelaufen, abgemeldet, Netz- oder Serverfehler: mit dem Widerrufs-Token
        let status;
        try {
            status = await this._tokenWiderruf({ auftragId: lauf.auftragId, token: lauf.token });
        } catch {
            return null; // Netzfehler: später erneut
        }
        if (status === 200) {
            return true;
        }
        if (WIDERRUF_ABGELEHNT.has(status)) {
            return _t("The result has already been applied or the recording is unknown.");
        }
        return null;
    }

    _nachStoppVergessen() {
        this._nachStopp = null;
        this.state.beendet = null;
    }

    _busStatus(nutzlast) {
        const anrufId = nutzlast?.anruf_id;
        const zustand = nutzlast?.zustand;
        if (!Number.isInteger(anrufId) || typeof zustand !== "string") {
            return;
        }
        if (
            NACH_STOPP_ENDE.has(zustand) &&
            this._nachStopp &&
            nutzlast.auftrag_id === this._nachStopp.auftragId
        ) {
            this._nachStoppVergessen();
        }
        const lauf = this._lauf;
        if (zustand === "widerrufen" && lauf?.handle && lauf.anrufId === anrufId) {
            // Server hat die Aufnahme widerrufen (z. B. Kontakt lehnt ab): sofort anhalten, offene
            // Stücke verwerfen; der Server nimmt ohnehin keine mehr an
            lauf.verworfen = true;
            this._lokalBeenden(lauf);
            this.state.hinweis = _t("The recording was stopped and discarded.");
        }
        // im Telefon-Tab gilt der eigene Zustand
        this.state.fremd = !this.telefonTab && zustand === "aufnahme" ? { anrufId, zustand } : null;
    }

    async _vorMehrparteien(grund) {
        const lauf = this._lauf;
        if (!lauf) {
            return;
        }
        // stoppen() trennt die Quellen synchron (handle.stopp): ab hier gelangt nichts mehr in die
        // Aufnahme. Letztes Stück, Upload und Server-Ende laufen im Hintergrund weiter.
        this.stoppen(grund);
    }

    _beobachten(lauf) {
        effect(
            (telefon) => {
                if (this._lauf !== lauf || lauf.ende) {
                    return; // nichts lesen: der Beobachter endet
                }
                const anruf = telefon.anruf;
                if (!anruf || anruf.id !== lauf.anrufId) {
                    this.stoppen("aufgelegt");
                    return;
                }
                if (telefon.konferenz) {
                    // Sicherheitsnetz, falls ein Ablauf den Vorab-Haken nicht kennt
                    this.stoppen("konferenz");
                    return;
                }
                if (telefon.gehaltener) {
                    this.stoppen("zweite_leitung");
                    return;
                }
                this._pausieren(lauf, Boolean(anruf.gehalten));
                lauf.handle.stumm(Boolean(anruf.stumm));
            },
            [this.telefon.state]
        );
    }

    _pausieren(lauf, an) {
        if (this.state.pausiert === an) {
            return;
        }
        this.state.pausiert = an;
        if (an) {
            lauf.handle.pause();
        } else {
            lauf.handle.weiter();
        }
    }

    _takt(lauf) {
        if (this._lauf !== lauf) {
            return;
        }
        if (this.state.pausiert) {
            lauf.pauseSekunden = (lauf.pauseSekunden || 0) + 1;
            if (lauf.pauseSekunden % LEBENSZEICHEN_S === 0) {
                this._lebenszeichen(lauf);
            }
            return;
        }
        this.state.sekunden++;
        if (lauf.maxDauerS && this.state.sekunden >= lauf.maxDauerS) {
            this.stoppen("max_dauer");
        }
    }

    /** Meldet dem Server, dass die pausierte Aufnahme noch läuft; Fehler nur still (nächster Takt). */
    _lebenszeichen(lauf) {
        Promise.resolve(
            this.orm.call("wb.voip.anruf", "wb_voip_transkript_lebenszeichen", [lauf.auftragId, lauf.token])
        ).catch(() => {});
    }

    /** Hält die Aufnahme sofort an (synchron stumm, dann letzte Stücke) und setzt die Anzeige zurück. */
    _lokalBeenden(lauf) {
        if (lauf.lokalGestoppt) {
            return;
        }
        lauf.lokalGestoppt = lauf.handle.stopp();
        this.uhr.clearInterval(lauf.takt);
        if (this._lauf === lauf) {
            this._lauf = null;
        }
        Object.assign(this.state, {
            laeuft: false,
            pausiert: false,
            sekunden: 0,
            auftragId: null,
            anrufId: null,
        });
    }

    async _beenden(lauf, grund) {
        this._lokalBeenden(lauf);
        if (!lauf.verworfen) {
            // bis zur Übernahme bleibt der Widerruf möglich (Anzeige „Aufnahme beendet“)
            this._nachStopp = lauf;
            this.state.beendet = { auftragId: lauf.auftragId, anrufId: lauf.anrufId };
        }
        await lauf.lokalGestoppt;
        // erst alle Stücke, dann das Ende: danach nimmt der Server keine Stücke mehr an
        await lauf.warteschlange;
        if (!lauf.verworfen) {
            await this._endeMelden(lauf.auftragId, grund);
        }
    }

    async _endeMelden(auftragId, grund) {
        try {
            await this.orm.call("wb.voip.anruf", "wb_voip_transkript_ende", [auftragId, grund]);
        } catch (fehler) {
            // der Server-Cron beendet die Aufnahme ohne neue Stücke ohnehin
            this.state.hinweis = fehlertext(fehler);
        }
    }

    _stueck(lauf, stueck) {
        lauf.warteschlange = lauf.warteschlange.then(() => this._hochladenMitWiederholung(lauf, stueck));
    }

    async _hochladenMitWiederholung(lauf, { spur, folge, blob }) {
        for (let versuch = 0; ; versuch++) {
            if (lauf.verworfen || lauf.uploadFehler) {
                return; // Widerruf oder schon gescheitert: Stück verwerfen
            }
            let ok = false;
            try {
                ok = await this._hochladen({
                    auftragId: lauf.auftragId,
                    token: lauf.token,
                    folge,
                    spur,
                    blob,
                });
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
        this.state.hinweis = _t("Upload failed – the recording was stopped.");
        // nicht abwarten: das Ende wartet selbst auf diese Warteschlange; der Grund kennzeichnet
        // Transkript und Ergebnis als Teilaufnahme
        this.stoppen("upload_fehler");
    }
}

export const aufnahmeDienst = {
    dependencies: ["orm", "wb_voip_telefon", "bus_service", "notification"],
    start(env, { orm, wb_voip_telefon, bus_service, notification }) {
        return new AufnahmeDienst({
            orm,
            telefon: wb_voip_telefon,
            uhr: browser,
            busService: bus_service,
            meldung: (text, optionen) => notification.add(text, optionen),
            fenster: window,
        });
    },
};

registry.category("services").add("wb_voip_transkript.aufnahme", aufnahmeDienst);
