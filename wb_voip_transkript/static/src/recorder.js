// Aufnahme im Browser: Mikrofon und Ton der Gegenstelle laufen über WebAudio in einen oder zwei
// MediaRecorder. Reine Funktionen ohne Zugriff auf Dienste: Kontext, Ströme und die
// MediaRecorder-Klasse werden übergeben und lassen sich mit Fakes testen (wie konferenz.js).
//
//   Format „kanaele“: Spur 0 = Mikrofon, Spur 1 = Gegenstelle (zwei Mono-Recorder)
//   Format „mix“:     Spur m = Mikrofon + Gegenstelle (ein Recorder)
//   Diktat:           Format „mix“ mit ``nurMikrofon``, Spur m = nur das Mikrofon
//
// Stumm regelt nur die Verstärkung des Mikrofons, die Gegenstelle bleibt hörbar. Nichts wird an
// ``ctx.destination`` ausgegeben: den Ton spielt weiterhin das Audio-Element der Leitung ab.

import { _t } from "@web/core/l10n/translation";

export const MIME = "audio/webm;codecs=opus";
export const BITS_JE_SEKUNDE = 32000;
// Höchstens so lange auf das letzte Stück eines Recorders warten (Browser ohne „stop“-Ereignis)
export const STOPP_WARTEN_MS = 3000;

/** Kontext schließen, ohne Fehler weiterzugeben. */
async function kontextSchliessen(ctx) {
    try {
        await ctx?.close?.();
    } catch {
        // schon geschlossen
    }
}

function trennen(knoten) {
    for (const k of knoten) {
        try {
            k.disconnect();
        } catch {
            // schon getrennt
        }
    }
}

function zielSpurenStoppen(ziele) {
    for (const ziel of ziele) {
        for (const spur of ziel.stream?.getAudioTracks?.() || []) {
            spur.stop?.();
        }
    }
}

/** Wartet auf ``stop`` eines Recorders, höchstens ``STOPP_WARTEN_MS``. */
function recorderStoppen(rec) {
    if (!rec || rec.state === "inactive") {
        return Promise.resolve();
    }
    return new Promise((resolve) => {
        const timer = setTimeout(resolve, STOPP_WARTEN_MS);
        rec.addEventListener(
            "stop",
            () => {
                clearTimeout(timer);
                resolve();
            },
            { once: true }
        );
        try {
            rec.stop();
        } catch {
            clearTimeout(timer);
            resolve();
        }
    });
}

/** Der Strom hat mindestens eine laufende Tonspur (``readyState`` „live“). */
function hatTonspur(strom) {
    const spuren = strom?.getAudioTracks?.() || [];
    return spuren.some((spur) => spur.readyState === "live");
}

/**
 * Checks that microphone and other party each deliver a live audio track. Without one,
 * ``createMediaStreamSource`` throws a raw browser message (Firefox: "No audio tracks in
 * MediaStream") or the recording stays silent.
 *
 * @param {{mikrofon?: MediaStream, empfang?: MediaStream}|null} medien
 * @returns {string|null}  translated reason, or null if both sides have audio
 */
export function tonFehlt(medien) {
    if (!hatTonspur(medien?.mikrofon)) {
        return _t(
            "No audio from your microphone – recording not possible. Please check the microphone or inform your administrator."
        );
    }
    if (!hatTonspur(medien?.empfang)) {
        return _t(
            "No audio from the other party – recording not possible. Please use another browser or inform your administrator."
        );
    }
    return null;
}

/**
 * Builds the recording graph and starts the recorder(s).
 *
 * @param {object} p
 * @param {AudioContext} p.ctx  running audio context (created in the click)
 * @param {MediaStream} p.mikrofon  own microphone
 * @param {MediaStream|null} p.empfang  audio of the other party (``null`` only with ``nurMikrofon``)
 * @param {boolean} [p.nurMikrofon]  dictation: only the own microphone, format ``mix`` (track ``m``)
 * @param {"kanaele"|"mix"} p.format
 * @param {number} p.stueckMs  length of one chunk in ms
 * @param {(stueck: {spur: string, folge: number, blob: Blob}) => void} p.onStueck
 * @param {typeof MediaRecorder} [p.Recorder]  MediaRecorder class (tests pass a fake)
 * @returns {{pause(): void, weiter(): void, stopp(): Promise<void>, stumm(an: boolean): void}}
 */
export function aufnahmeAufbauen({
    ctx,
    mikrofon,
    empfang,
    nurMikrofon = false,
    format,
    stueckMs,
    onStueck,
    Recorder = globalThis.MediaRecorder,
}) {
    // Gesprächsaufnahme braucht beide Seiten; nur das Diktat (nurMikrofon) kommt ohne Gegenstelle aus
    if (!ctx || !mikrofon || (!empfang && !nurMikrofon) || typeof onStueck !== "function" || !Recorder) {
        throw new Error(_t("Recording: the audio of the call is missing."));
    }
    if (!["kanaele", "mix"].includes(format) || (nurMikrofon && (format !== "mix" || empfang))) {
        throw new Error(_t("Recording: unknown format."));
    }
    const knoten = [];
    const ziele = [];
    const mikQuelle = ctx.createMediaStreamSource(mikrofon);
    const mikVerstaerkung = ctx.createGain();
    mikQuelle.connect(mikVerstaerkung);
    knoten.push(mikQuelle, mikVerstaerkung);
    let empfQuelle = null;
    let empfVerstaerkung = null;
    if (!nurMikrofon) {
        empfQuelle = ctx.createMediaStreamSource(empfang);
        empfVerstaerkung = ctx.createGain();
        empfQuelle.connect(empfVerstaerkung);
        knoten.push(empfQuelle, empfVerstaerkung);
    }

    const spuren = [];
    if (format === "kanaele") {
        const zuMik = ctx.createMediaStreamDestination();
        const zuEmpfang = ctx.createMediaStreamDestination();
        mikVerstaerkung.connect(zuMik);
        empfVerstaerkung.connect(zuEmpfang);
        spuren.push(["0", zuMik], ["1", zuEmpfang]);
    } else {
        const zuMix = ctx.createMediaStreamDestination();
        mikVerstaerkung.connect(zuMix);
        empfVerstaerkung?.connect(zuMix);
        spuren.push(["m", zuMix]);
    }
    const recorder = [];
    for (const [spur, ziel] of spuren) {
        knoten.push(ziel);
        ziele.push(ziel);
        const rec = new Recorder(ziel.stream, { mimeType: MIME, audioBitsPerSecond: BITS_JE_SEKUNDE });
        let folge = 0;
        rec.addEventListener("dataavailable", (ereignis) => {
            const blob = ereignis.data;
            if (blob && blob.size > 0) {
                onStueck({ spur, folge: folge++, blob });
            }
        });
        recorder.push(rec);
    }

    let gestoppt = null;
    let stumm = false;
    const handle = {
        recorder,
        pause() {
            for (const rec of recorder) {
                if (rec.state === "recording") {
                    rec.pause();
                }
            }
        },
        weiter() {
            for (const rec of recorder) {
                if (rec.state === "paused") {
                    rec.resume();
                }
            }
        },
        /** Spur 0 (bzw. der Mikrofonanteil der Mischung) still. */
        stumm(an) {
            stumm = Boolean(an);
            if (!gestoppt) {
                mikVerstaerkung.gain.value = stumm ? 0 : 1;
            }
        },
        /**
         * Stops at once: both sources are silenced and disconnected synchronously, so nothing heard
         * after this call ends up in the recording; then the recorders deliver their last chunk.
         */
        stopp() {
            if (gestoppt) {
                return gestoppt;
            }
            mikVerstaerkung.gain.value = 0;
            if (empfVerstaerkung) {
                empfVerstaerkung.gain.value = 0;
            }
            trennen([mikQuelle, empfQuelle].filter(Boolean));
            gestoppt = (async () => {
                await Promise.all(recorder.map(recorderStoppen));
                trennen(knoten);
                zielSpurenStoppen(ziele);
                await kontextSchliessen(ctx);
            })();
            return gestoppt;
        },
    };
    try {
        mikVerstaerkung.gain.value = stumm ? 0 : 1;
        for (const rec of recorder) {
            rec.start(stueckMs);
        }
    } catch (fehler) {
        handle.stopp();
        throw fehler;
    }
    return handle;
}

/**
 * Plays the announcement into the call: the sender gets the announcement track
 * (``replaceTrack``), the user hears it locally, afterwards the original microphone track goes
 * back to the sender (its enabled state – mute – is never touched).
 *
 * @param {object} p
 * @param {AudioContext} p.ctx  created in the click
 * @param {RTCRtpSender} p.sender  audio sender of the call
 * @param {() => Promise<ArrayBuffer>} p.laden  loads the announcement audio
 * @returns {{fertig: Promise<void>, abbrechen(): void}}
 */
export function ansageAbspielen({ ctx, sender, laden }) {
    let quelle = null;
    let abgebrochen = false;
    const fertig = (async () => {
        if (!ctx || !sender || typeof laden !== "function") {
            await kontextSchliessen(ctx);
            throw new Error(_t("The announcement cannot be played in this call."));
        }
        const original = sender.track;
        const knoten = [];
        let ziel = null;
        let ersetzt = false;
        try {
            await Promise.resolve(ctx.resume?.()).catch(() => {});
            const daten = await laden();
            const puffer = await ctx.decodeAudioData(daten);
            if (abgebrochen) {
                return;
            }
            if (ctx.state !== "running") {
                throw new Error(_t("Audio is not available – please click again."));
            }
            quelle = ctx.createBufferSource();
            quelle.buffer = puffer;
            ziel = ctx.createMediaStreamDestination();
            knoten.push(quelle, ziel);
            quelle.connect(ziel);
            // der Benutzer hört die Ansage mit
            quelle.connect(ctx.destination);
            const spur = ziel.stream?.getAudioTracks?.()[0];
            if (!spur) {
                throw new Error(_t("The announcement cannot be played in this call."));
            }
            const ende = new Promise((resolve) => {
                quelle.onended = resolve;
            });
            await sender.replaceTrack(spur);
            ersetzt = true;
            if (abgebrochen) {
                return;
            }
            quelle.start();
            await ende;
        } finally {
            if (ersetzt) {
                try {
                    await sender.replaceTrack(original || null);
                } catch {
                    // Leitung ist schon beendet
                }
            }
            trennen(knoten);
            zielSpurenStoppen(ziel ? [ziel] : []);
            await kontextSchliessen(ctx);
        }
    })();
    return {
        fertig,
        abbrechen() {
            abgebrochen = true;
            try {
                quelle?.stop?.();
            } catch {
                // noch nicht gestartet
            }
        },
    };
}
