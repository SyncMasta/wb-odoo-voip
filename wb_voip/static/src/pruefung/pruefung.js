import { Component, onWillStart, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

/** Wartezeit auf die Annahme des Prüfanrufs. */
export const PRUEF_ANNAHME_MS = 10_000;
/** So lange wird der Pegel der Empfangsspur gemessen. */
export const PRUEF_TON_MS = 5000;
/** Takt der Pegelmessung. */
export const PRUEF_TAKT_MS = 100;
/** RMS-Schwelle (etwa -46 dBFS): darüber gilt die Empfangsspur als hörbar. */
export const PRUEF_TON_SCHWELLE = 0.005;
const MELDUNG_MAX = 500;
const BROWSER_MAX = 200;

function fehlerText(fehler) {
    return String(fehler?.data?.message || fehler?.message || fehler || "");
}

/** Wartet auf ``angenommen`` oder ``beendet`` der Sitzung, höchstens ``ms``. */
function aufAnnahmeWarten(sitzung, uhr, ms) {
    return new Promise((fertig) => {
        let erledigt = false;
        const ende = (ergebnis) => {
            if (!erledigt) {
                erledigt = true;
                uhr.clearTimeout(timer);
                fertig(ergebnis);
            }
        };
        const timer = uhr.setTimeout(() => ende({ art: "zeit" }), ms);
        sitzung.on("angenommen", () => ende({ art: "angenommen" }));
        sitzung.on("beendet", (info) => ende({ art: "beendet", grund: info?.grund || "" }));
    });
}

/**
 * Misst den Pegel der Empfangsspur über einen AnalyserNode, bis er über der Schwelle liegt,
 * ``ms`` vergangen sind oder ``vorbei()`` wahr wird. Schließt den AudioContext immer.
 */
async function pegelMessen(empfang, { uhr, audioKontext, ms, vorbei }) {
    let kontext;
    try {
        kontext = audioKontext();
        await kontext.resume?.();
        const quelle = kontext.createMediaStreamSource(empfang);
        const analyse = kontext.createAnalyser();
        analyse.fftSize = 2048;
        quelle.connect(analyse);
        const puffer = new Float32Array(analyse.fftSize);
        const start = uhr.jetzt();
        for (;;) {
            analyse.getFloatTimeDomainData(puffer);
            let summe = 0;
            for (const wert of puffer) {
                summe += wert * wert;
            }
            if (Math.sqrt(summe / puffer.length) > PRUEF_TON_SCHWELLE) {
                return true;
            }
            if (vorbei() || uhr.jetzt() - start >= ms) {
                return false;
            }
            await new Promise((weiter) => uhr.setTimeout(weiter, PRUEF_TAKT_MS));
        }
    } catch {
        return false;
    } finally {
        try {
            Promise.resolve(kontext?.close?.()).catch(() => {});
        } catch {
            // Kontext schon geschlossen
        }
    }
}

/**
 * Selbsttest „Anlage prüfen“ im laufenden Telefon-Dienst: registriert?, Anruf auf die
 * Prüfnummer (angenommen binnen 10 s?), Ton (Pegel binnen 5 s?), DTMF „1“; danach auflegen und
 * das Ergebnis an der Anlage speichern.
 *
 * Gibt ``{abbruch}`` zurück, wenn nichts geprüft wurde (keine Prüfnummer, keine Nebenstelle,
 * anderer Tab, laufendes Gespräch), sonst ``{ergebnis, meldung, gespeichert, fehler}``.
 */
export async function anlagePruefen({ dienst, orm, anlageId, browser = "", audioKontext }) {
    const [anlage] = await orm.call("wb.voip.anlage", "read", [
        [anlageId],
        ["pruef_nummer", "pruefen_moeglich"],
    ]);
    if (!anlage?.pruefen_moeglich) {
        return { abbruch: _t("You need an extension at this PBX to check it.") };
    }
    if (!anlage.pruef_nummer) {
        return { abbruch: _t("Please enter a test number at the PBX.") };
    }
    if (dienst.state.status === "anderer_tab") {
        return { abbruch: _t("The phone runs in another Odoo tab. Start the check there.") };
    }
    if (dienst.belegt()) {
        return { abbruch: _t("Please hang up first.") };
    }
    const uhr = dienst.uhr;
    const ergebnis = { registriert: false, anruf: false, ton: false, dtmf: false };
    const meldungen = [];
    // 1. registriert?
    ergebnis.registriert = dienst.state.halter && dienst.state.status === "verbunden";
    if (!ergebnis.registriert) {
        const grund = dienst.state.fehler ? `: ${dienst.state.fehler}` : ".";
        meldungen.push(_t("Not registered on the PBX") + grund);
    }
    let sitzung = null;
    let angenommen = false;
    let vorbei = false;
    try {
        if (ergebnis.registriert) {
            // 2. Anruf auf die Prüfnummer
            try {
                sitzung = dienst.pruefanrufStarten(anlage.pruef_nummer);
            } catch (fehler) {
                meldungen.push(fehlerText(fehler));
            }
        }
        if (sitzung) {
            sitzung.on("beendet", () => {
                vorbei = true;
            });
            const antwort = await aufAnnahmeWarten(sitzung, uhr, PRUEF_ANNAHME_MS);
            angenommen = antwort.art === "angenommen";
            ergebnis.anruf = angenommen;
            if (antwort.art === "zeit") {
                meldungen.push(_t("Test call not answered within 10 s."));
            } else if (antwort.art === "beendet") {
                meldungen.push(
                    antwort.grund
                        ? _t("Test call ended without answer (%s).", antwort.grund)
                        : _t("Test call ended without answer.")
                );
            }
        }
        if (angenommen && !vorbei) {
            // 3. Ton: Pegel der Empfangsspur
            const empfang = sitzung.konferenzMedien?.()?.empfang;
            if (empfang) {
                ergebnis.ton = await pegelMessen(empfang, {
                    uhr,
                    audioKontext,
                    ms: PRUEF_TON_MS,
                    vorbei: () => vorbei,
                });
            }
            if (!ergebnis.ton && !vorbei) {
                meldungen.push(_t("No audio received within 5 s."));
            }
        }
        if (angenommen && !vorbei) {
            // 4. DTMF „1“
            try {
                sitzung.dtmf("1");
                ergebnis.dtmf = true;
            } catch (fehler) {
                meldungen.push(_t("DTMF failed: %s", fehlerText(fehler)));
            }
        } else if (angenommen) {
            meldungen.push(_t("The test call ended early."));
        }
    } finally {
        // Prüfanruf immer beenden, auch bei Fehlern
        if (sitzung) {
            await dienst.pruefanrufBeenden(sitzung, angenommen);
        }
    }
    const meldung = meldungen.join(" ").slice(0, MELDUNG_MAX);
    let gespeichert = false;
    let fehler = null;
    try {
        gespeichert = await orm.call("wb.voip.anlage", "wb_voip_pruefung_speichern", [
            [anlageId],
            { ...ergebnis, meldung, browser: String(browser || "").slice(0, BROWSER_MAX) },
        ]);
    } catch (f) {
        fehler = fehlerText(f);
    }
    return { ergebnis, meldung, gespeichert, fehler };
}

/** Client-Action ``wb_voip_anlage_pruefen``: führt den Selbsttest aus und zeigt das Ergebnis. */
export class AnlagePruefen extends Component {
    static template = "wb_voip.AnlagePruefen";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.telefon = useService("wb_voip_telefon");
        this.action = useService("action");
        this.anlageId = this.props.action?.params?.anlage_id || false;
        this.state = useState({ laeuft: false, antwort: null });
        this.schritte = [
            { name: "registriert", text: _t("Registered on the PBX") },
            { name: "anruf", text: _t("Test call answered within 10 s") },
            { name: "ton", text: _t("Audio received within 5 s") },
            { name: "dtmf", text: _t("DTMF 1 sent") },
        ];
        onWillStart(() => {
            // Start ohne await: die Ansicht zeigt den Fortschritt
            this.pruefen();
        });
    }

    async pruefen() {
        if (this.state.laeuft || !Number.isInteger(this.anlageId)) {
            return;
        }
        this.state.laeuft = true;
        this.state.antwort = null;
        try {
            this.state.antwort = await anlagePruefen({
                dienst: this.telefon,
                orm: this.orm,
                anlageId: this.anlageId,
                browser: navigator.userAgent || "",
                audioKontext: () => new (window.AudioContext || window.webkitAudioContext)(),
            });
        } catch (fehler) {
            this.state.antwort = { abbruch: fehlerText(fehler) };
        } finally {
            this.state.laeuft = false;
        }
    }

    zurueck() {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "wb.voip.anlage",
            res_id: this.anlageId,
            views: [[false, "form"]],
            target: "current",
        });
    }
}

registry.category("actions").add("wb_voip_anlage_pruefen", AnlagePruefen);
