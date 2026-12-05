import { Component, onMounted, onWillStart, onWillUnmount, useExternalListener, useState } from "@odoo/owl";
import { deserializeDateTime, formatDateTime } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useBus, useService } from "@web/core/utils/hooks";

// Registriert den Skript-Lauf (Registry ``wb_voip_skript``, Eintrag „lauf“)
import "@wb_voip_skript/skript_lauf/skript_lauf";

const MODELL = "wb.voip.kampagne.eintrag";
/** Sperre halten, solange eine Karte offen ist (Server-Sperre 10 min, Ruling K13). */
export const HALTEN_MS = 4 * 60 * 1000;
export const VARIANTEN = ["voll", "reiter", "leiste"];
/** Zustände der Steuerung (``data-zustand`` am Wurzelelement). */
export const ZUSTAENDE = ["leer", "karte", "waehlt", "gespraech", "ergebnis", "countdown", "pause"];

const EINWILLIGUNG = {
    ausdruecklich: _t("Express consent"),
    bestandskunde: _t("Existing customer"),
    b2b_mutmasslich: _t("B2B (presumed)"),
};

const ERGEBNIS = {
    erreicht: _t("Reached"),
    nicht_erreicht: _t("Not reached"),
    mailbox: _t("Voicemail"),
    besetzt: _t("Busy"),
    falsche_nummer: _t("Wrong number"),
};

const LEER_GRUND = {
    anrufzeit: _t("Outside the call time of this list."),
    keine: _t("No lead available right now."),
};

/** Zustände mit laufendem Anruf oder noch nicht gebuchtem Ergebnis: Verlassen nur nach Rückfrage. */
export const IM_GESPRAECH = ["waehlt", "gespraech", "ergebnis"];

/** Server-Fehlertext für die Anzeige. */
function fehlertext(fehler) {
    return fehler?.data?.message || fehler?.message || _t("Unknown error");
}

/**
 * Listen-Steuerung: holt Leads einer Anrufliste, zeigt Karte und Skript, wählt über das Softphone
 * (ohne Protokoll-Popup), bucht das Ergebnis mit Abschlusscode und führt im Power-Modus den Countdown
 * der Nachbearbeitung. Eingehängt im Vollbild-Arbeitsplatz (``voll``), im Softphone-Reiter
 * (``reiter``) und als Leiste am Vorgang (``leiste``).
 *
 * Holen erst, wenn der Agent frei ist: beim Öffnen wird nichts geholt. Solange eine Karte offen
 * ist, hält die Steuerung die Sperre alle 4 Minuten (``wb_voip_kampagne_halten``); ein Fehler dabei
 * zeigt einen Hinweis, legt aber nie auf und bucht nichts. Die Notiz geht nur in die Buchung, nie
 * in den Browser-Speicher.
 */
export class ListenSteuerung extends Component {
    static template = "wb_voip_kampagne.ListenSteuerung";
    static props = {
        listeId: { type: Number },
        variante: { type: String, validate: (v) => VARIANTEN.includes(v) },
        // Daten der Liste aus ``wb_voip_kampagne_listen`` (sonst lädt die Steuerung sie selbst)
        liste: { type: Object, optional: true },
        // nach Holen, Buchen und Freigeben (z. B. Vorschau und Tageszahlen neu laden)
        onAenderung: { type: Function, optional: true },
        // Leiste am Vorgang: Vorgang des Formulars; ein geholter Lead eines anderen Vorgangs geht an
        // ``onVorgang(leadId, {countdown})`` (das Formular öffnet ihn), die Steuerung zeigt ihn nicht
        leadId: { type: Number, optional: true },
        onVorgang: { type: Function, optional: true },
        // gleich nach dem Einhängen holen (eigene Sperre übernehmen, K11) und im Power-Modus mit
        // diesem Countdown weitermachen
        startHolen: { type: Boolean, optional: true },
        startCountdown: { type: Number, optional: true },
    };

    setup() {
        // Ungeschützter ORM-Dienst: Antworten (z. B. ein geholter Lead) kommen auch nach dem Aushängen an,
        // damit die Steuerung die Sperre dann freigeben kann; danach prüft jeder Schritt ``zerstoert``
        this.orm = this.env.services.orm;
        this.telefon = useService("wb_voip_telefon");
        this.state = useState({
            zustand: "pause",
            liste: this.props.liste || null,
            karte: null,
            grund: false,
            hinweis: "",
            laedt: false,
            notiz: "",
            termin: "",
            rest: 0,
            // nur, was die Steuerung braucht: Lauf-ID, offene Pflichtfragen, Endschritt mit Vorschlag
            lauf: null,
            anrufbar: true,
            protokollId: false,
            // ID des eigenen Anrufs zur Karte (unterscheidet ihn von eingehenden Anrufen)
            anrufId: false,
        });
        // Anruf-Objekt des Telefon-Dienstes nach dem eigenen Wählen; seine ID setzt der Dienst später
        this.eigenerAnruf = null;
        this.haltenTimer = null;
        this.countdownTimer = null;
        this.zerstoert = false;
        // Überspringen im Countdown wartet auf den Server: eine Pause in dieser Zeit gilt danach
        this.countdownFolgt = false;
        this.pauseGewuenscht = false;
        // Countdown, mit dem ein Holen nach Buchen/Überspringen weitergeht (für die Übergabe der Leiste)
        this.folgeSekunden = null;

        useBus(this.telefon.bus, "anruf-aktiv", ({ detail }) => this.anrufAktiv(detail));
        useBus(this.telefon.bus, "anruf-angenommen", ({ detail }) => this.anrufAngenommen(detail));
        useBus(this.telefon.bus, "anruf-beendet", ({ detail }) => this.anrufBeendet(detail));
        useExternalListener(window, "beforeunload", (ev) => this.vorUnload(ev));
        useExternalListener(document, "visibilitychange", () => {
            if (document.visibilityState === "hidden") {
                this.countdownUnterbrechen();
            }
        });
        onWillStart(() => (this.state.liste ? null : this.listeLaden()));
        onMounted(() => {
            if (this.props.startHolen) {
                this.starten();
            }
        });
        onWillUnmount(() => this.aushaengen());
    }

    /** Beim Aushängen: Timer aus, eine noch nicht angerufene Karte zurückgeben (K39). */
    aushaengen() {
        const karte = this.state.karte;
        const freigeben = karte && ["karte", "countdown", "pause"].includes(this.state.zustand);
        this.zerstoert = true;
        this.haltenStoppen();
        this.countdownAnhalten();
        if (freigeben) {
            this.freigebenSenden(karte);
        }
    }

    /** Gibt ``karte`` frei, ohne auf die Antwort zu warten (Aushängen, verspätet geholter Lead). */
    freigebenSenden(karte) {
        this.orm.call(MODELL, "wb_voip_kampagne_freigeben", [[karte.eintrag_id]]).catch(() => {
            // Sperre läuft nach 10 Minuten ab, der Cron gibt den Eintrag zurück
        });
    }

    /** Seite wird verlassen: Countdown stoppt; mitten im Gespräch fragt der Browser nach. */
    vorUnload(ev) {
        this.countdownUnterbrechen();
        if (IM_GESPRAECH.includes(this.state.zustand)) {
            ev.preventDefault();
            ev.returnValue = "";
        }
    }

    // --- Anzeige ------------------------------------------------------------------------------

    get modus() {
        return this.state.karte?.modus || this.state.liste?.modus || "preview";
    }

    get abschluesse() {
        return Array.isArray(this.state.liste?.abschluesse) ? this.state.liste.abschluesse : [];
    }

    get SkriptLauf() {
        return registry.category("wb_voip_skript").get("lauf", null);
    }

    get mitSkript() {
        return Boolean(this.SkriptLauf && Number.isInteger(this.state.karte?.skript_fassung_id));
    }

    get leerText() {
        return LEER_GRUND[this.state.grund] || LEER_GRUND.keine;
    }

    get einwilligungText() {
        const art = this.state.karte?.einwilligung?.art;
        return EINWILLIGUNG[art] || "";
    }

    get einwilligungDatum() {
        const datum = this.state.karte?.einwilligung?.datum;
        return typeof datum === "string" ? formatDateTime(deserializeDateTime(datum)) : "";
    }

    get letztesErgebnis() {
        return ERGEBNIS[this.state.karte?.letztes_ergebnis] || "";
    }

    get vorgangUrl() {
        const id = this.state.karte?.lead_id;
        return Number.isInteger(id) ? `/odoo/crm.lead/${id}` : false;
    }

    get kannAnrufen() {
        return (
            ["karte", "countdown"].includes(this.state.zustand) &&
            Boolean(this.state.karte?.nummer) &&
            this.state.anrufbar &&
            !this.state.laedt
        );
    }

    /** Termin-Knopf (Folge „weiter“ mit Pflichtfragen) erst, wenn das Skript keine offen hat. */
    abschlussGesperrt(abschluss) {
        if (this.state.laedt) {
            return true;
        }
        if (abschluss.folge !== "weiter" || !abschluss.braucht_pflichtfragen || !this.mitSkript) {
            return false;
        }
        return !this.state.lauf || this.state.lauf.pflichtOffen.length > 0;
    }

    /** Vorschlag des Skript-Endschritts: nur hervorheben, nie selbst buchen. */
    vorgeschlagen(abschluss) {
        const lauf = this.state.lauf;
        return Boolean(lauf?.istEnde && lauf.vorschlag && lauf.vorschlag === abschluss.code);
    }

    // --- Server -------------------------------------------------------------------------------

    async listeLaden() {
        try {
            const listen = await this.orm.call(MODELL, "wb_voip_kampagne_listen", []);
            this.state.liste = (listen || []).find((l) => l.id === this.props.listeId) || null;
            if (!this.state.liste) {
                this.state.hinweis = _t("You are not an agent of this call list.");
            }
        } catch (fehler) {
            this.state.hinweis = fehlertext(fehler);
        }
    }

    melden() {
        this.props.onAenderung?.({ zustand: this.state.zustand, karte: Boolean(this.state.karte) });
    }

    /** Holt die eigene Sperre beim Einhängen (Leiste); im Power-Modus mit übergebenem Countdown. */
    async starten() {
        if (!(await this.holen())) {
            return;
        }
        const sekunden = this.props.startCountdown;
        if (this.modus === "power" && Number.isInteger(sekunden)) {
            this.countdownStarten(sekunden);
        }
    }

    /** Holt den nächsten Lead; liefert true mit Karte. */
    async holen() {
        const folgeSekunden = this.folgeSekunden;
        this.folgeSekunden = null;
        if (this.state.laedt) {
            return false;
        }
        this.state.laedt = true;
        this.state.hinweis = "";
        try {
            const karte = await this.orm.call(MODELL, "wb_voip_kampagne_holen", [this.props.listeId]);
            if (this.zerstoert) {
                if (karte && !karte.leer) {
                    this.freigebenSenden(karte);
                }
                return false;
            }
            if (!karte || karte.leer) {
                this.karteWeg();
                this.state.grund = karte?.grund || "keine";
                this.state.zustand = "leer";
                return false;
            }
            if (this.props.onVorgang && karte.lead_id !== this.props.leadId) {
                // Leiste: der Lead gehört in sein eigenes Formular. Die Sperre bleibt; die Leiste dort
                // holt sie erneut (K11). Diese Steuerung zeigt die Karte nicht und gibt sie daher auch
                // beim Aushängen nie frei
                this.state.zustand = "pause";
                this.props.onVorgang(karte.lead_id, {
                    countdown: Number.isInteger(folgeSekunden) ? folgeSekunden : null,
                });
                return false;
            }
            this.karteZeigen(karte);
            return true;
        } catch (fehler) {
            this.state.hinweis = fehlertext(fehler);
            if (!this.state.karte) {
                this.state.zustand = "pause";
            }
            return false;
        } finally {
            this.state.laedt = false;
            if (!this.zerstoert) {
                this.melden();
            }
        }
    }

    karteZeigen(karte) {
        if (this.zerstoert) {
            return;
        }
        this.state.karte = karte;
        this.state.notiz = "";
        this.state.termin = "";
        this.state.lauf = null;
        this.state.protokollId = false;
        this.state.anrufbar = true;
        this.state.anrufId = false;
        this.eigenerAnruf = null;
        this.state.zustand = "karte";
        this.haltenStarten();
    }

    karteWeg() {
        this.haltenStoppen();
        this.state.karte = null;
        this.state.notiz = "";
        this.state.termin = "";
        this.state.lauf = null;
        this.state.protokollId = false;
        this.state.anrufId = false;
        this.eigenerAnruf = null;
    }

    /** „Next“/„Start“/„Resume“: holen, im Power-Modus sofort wählen. */
    async naechster() {
        if (await this.holen()) {
            if (this.modus === "power") {
                await this.anrufen();
            }
        }
    }

    /**
     * Wählt die Nummer der Karte (Preview-Klick, Ende des Power-Countdowns, „Jetzt“). Unmittelbar davor
     * prüft der Server Sperre und Anrufbarkeit (``halten``, K54): gewählt wird nur, wenn der Agent den
     * Eintrag noch hält und der Lead noch angerufen werden darf, nie bei laufendem Anruf.
     */
    async anrufen() {
        const karte = this.state.karte;
        if (this.zerstoert || !karte || !["karte", "countdown"].includes(this.state.zustand) || this.state.laedt) {
            return;
        }
        this.countdownAnhalten();
        if (!this.waehlbar(karte)) {
            return;
        }
        this.state.laedt = true;
        let frei = false;
        try {
            frei = await this.halten();
        } finally {
            this.state.laedt = false;
        }
        // Inzwischen pausiert, übersprungen oder ausgehängt: nichts mehr wählen
        if (this.zerstoert || this.state.karte !== karte || !["karte", "countdown"].includes(this.state.zustand)) {
            return;
        }
        if (!frei) {
            this.state.zustand = "karte";
            return;
        }
        // Während der Prüfung kann ein Anruf hereingekommen sein
        if (!this.waehlbar(karte)) {
            return;
        }
        this.state.hinweis = "";
        this.state.anrufId = false;
        this.eigenerAnruf = null;
        this.state.zustand = "waehlt";
        let ok = false;
        try {
            ok = await this.telefon.waehlen(karte.nummer, {
                resModel: "crm.lead",
                resId: karte.lead_id,
                popup: false,
            });
        } catch (fehler) {
            this.state.hinweis = fehlertext(fehler);
        }
        if (ok) {
            // Der Dienst legt das Anruf-Objekt beim Wählen an und trägt die Server-ID später ein
            this.eigenerAnruf = this.telefon.state.anruf || null;
        }
        if (!ok && this.state.zustand === "waehlt" && this.state.karte === karte) {
            this.state.zustand = "karte";
            this.state.hinweis =
                this.state.hinweis || this.telefon.state.fehler || _t("The call could not be started.");
        }
        this.melden();
    }

    /** Prüfungen im Browser vor dem Wählen; bei einem Hindernis Karte mit Hinweis, Rückgabe false. */
    waehlbar(karte) {
        let hinweis = "";
        if (this.telefon.state.anruf) {
            hinweis = _t("Another call is running. Please finish it first.");
        } else if (!this.state.anrufbar) {
            hinweis = _t("This lead may no longer be called.");
        } else if (this.telefon.state.status === "anderer_tab") {
            // Ereignisse des Anrufs kommen nur im Telefon-Tab an
            hinweis = _t("The phone runs in another Odoo tab. Please work on the call list in that tab.");
        } else if (!karte.nummer) {
            hinweis = _t("This lead has no phone number.");
        }
        if (hinweis) {
            this.state.zustand = "karte";
            this.state.hinweis = hinweis;
            return false;
        }
        return true;
    }

    /** Ohne Ende-Ereignis (Anruf kam nicht zustande): Ergebnis trotzdem erfassen, ohne Protokoll. */
    ergebnisOhneAnruf() {
        if (this.state.zustand === "waehlt") {
            this.state.zustand = "ergebnis";
            this.melden();
        }
    }

    // --- Ereignisse des Telefons --------------------------------------------------------------

    anrufAktiv(detail) {
        const anrufId = detail?.anrufId;
        if (!detail?.eigenerTab || !Number.isInteger(anrufId)) {
            return;
        }
        if (this.state.zustand === "waehlt" && !this.state.anrufId && this.istEigenerAnruf(anrufId)) {
            this.state.anrufId = anrufId;
            return;
        }
        if (anrufId !== this.state.anrufId && this.state.zustand === "countdown") {
            // Eingehender (fremder) Anruf: kein automatisches Wählen mehr
            this.countdownUnterbrechen();
        }
    }

    /** Ob ``anrufId`` der beim Wählen angelegte eigene Anruf ist. */
    istEigenerAnruf(anrufId) {
        if (this.eigenerAnruf?.id === anrufId) {
            return true;
        }
        const anruf = this.telefon.state.anruf;
        return Boolean(this.eigenerAnruf && anruf?.id === anrufId && anruf.richtung === "ausgehend");
    }

    anrufAngenommen(detail) {
        if (this.state.anrufId && detail?.anrufId === this.state.anrufId && this.state.zustand === "waehlt") {
            this.state.zustand = "gespraech";
            this.melden();
        }
    }

    anrufBeendet(detail) {
        if (!detail?.eigenerTab || !Number.isInteger(detail.anrufId)) {
            return;
        }
        if (!["waehlt", "gespraech"].includes(this.state.zustand)) {
            return;
        }
        // Endet der Anruf vor dem Klingeln (besetzt, abgelehnt), kam nie ``anruf-aktiv``
        if (this.state.anrufId ? detail.anrufId !== this.state.anrufId : !this.istEigenerAnruf(detail.anrufId)) {
            return;
        }
        this.state.anrufId = detail.anrufId;
        this.state.protokollId = Number.isInteger(detail.protokollId) ? detail.protokollId : false;
        this.state.zustand = "ergebnis";
        this.melden();
    }

    // --- Skript -------------------------------------------------------------------------------

    skriptZustand(zustand) {
        this.state.lauf = {
            laufId: Number.isInteger(zustand?.lauf_id) ? zustand.lauf_id : false,
            pflichtOffen: Array.isArray(zustand?.pflicht_offen) ? zustand.pflicht_offen : [],
            istEnde: Boolean(zustand?.schritt?.ist_ende),
            vorschlag:
                typeof zustand?.schritt?.abschluss_vorschlag === "string"
                    ? zustand.schritt.abschluss_vorschlag
                    : false,
        };
    }

    // --- Ergebnis -----------------------------------------------------------------------------

    terminWert() {
        if (!this.state.termin) {
            return false;
        }
        const datum = new Date(this.state.termin);
        return Number.isNaN(datum.getTime()) ? null : datum.toISOString();
    }

    async buchen(abschluss) {
        const karte = this.state.karte;
        if (!karte || this.state.zustand !== "ergebnis" || this.abschlussGesperrt(abschluss)) {
            return;
        }
        const termin = this.terminWert();
        if (termin === null) {
            this.state.hinweis = _t("Invalid callback date.");
            return;
        }
        if (abschluss.folge === "wiedervorlage" && !termin) {
            this.state.hinweis = _t("Please enter the callback date.");
            return;
        }
        this.state.laedt = true;
        this.state.hinweis = "";
        let antwort;
        try {
            antwort = await this.orm.call(MODELL, "wb_voip_kampagne_ergebnis", [
                [karte.eintrag_id],
                abschluss.id,
                this.state.protokollId || false,
                this.state.notiz,
                termin,
                this.state.lauf?.laufId || false,
            ]);
        } catch (fehler) {
            this.state.hinweis = fehlertext(fehler);
            return;
        } finally {
            this.state.laedt = false;
        }
        if (this.zerstoert) {
            return;
        }
        this.karteWeg();
        this.state.zustand = "pause";
        this.melden();
        const sekunden = antwort?.naechster_in_s;
        if (Number.isInteger(sekunden)) {
            this.countdownFolgt = true;
            this.pauseGewuenscht = false;
            this.folgeSekunden = sekunden;
            if (await this.holen()) {
                this.countdownStarten(sekunden);
            }
            this.countdownFolgt = false;
        }
    }

    // --- Countdown, Überspringen, Pause ---------------------------------------------------------

    countdownStarten(sekunden) {
        this.countdownAnhalten();
        if (this.zerstoert || !this.state.karte) {
            return;
        }
        this.state.rest = Math.max(0, sekunden);
        this.state.zustand = "countdown";
        // Spec 7.6: nicht bei laufendem Anruf (z. B. eingehend), verdecktem Tab oder gewünschter Pause
        const pause =
            this.pauseGewuenscht ||
            Boolean(this.telefon.state.anruf) ||
            document.visibilityState === "hidden";
        this.pauseGewuenscht = false;
        if (pause) {
            return this.countdownUnterbrechen();
        }
        if (sekunden <= 0) {
            return this.anrufen();
        }
        this.countdownTimer = setInterval(() => {
            this.state.rest -= 1;
            if (this.state.rest <= 0) {
                this.countdownAnhalten();
                this.anrufen();
            }
        }, 1000);
    }

    countdownAnhalten() {
        if (this.countdownTimer) {
            clearInterval(this.countdownTimer);
            this.countdownTimer = null;
        }
    }

    /** Pause (Knopf, eingehender Anruf, Tab versteckt, Seite verlassen): stoppt und gibt den Lead frei. */
    countdownUnterbrechen() {
        if (this.state.zustand !== "countdown") {
            if (this.countdownFolgt) {
                // gleich startet ein Countdown (Überspringen/Buchen wartet auf den Server)
                this.pauseGewuenscht = true;
            }
            return;
        }
        this.countdownAnhalten();
        this.state.zustand = "pause";
        this.freigeben();
    }

    /** Gibt die Karte zurück in den Topf (zählt nicht als Versuch). */
    async freigeben() {
        const karte = this.state.karte;
        if (!karte) {
            return true;
        }
        this.karteWeg();
        try {
            await this.orm.call(MODELL, "wb_voip_kampagne_freigeben", [[karte.eintrag_id]]);
            return true;
        } catch (fehler) {
            this.state.hinweis = fehlertext(fehler);
            return false;
        } finally {
            this.melden();
        }
    }

    async ueberspringen() {
        if (!["karte", "countdown"].includes(this.state.zustand) || this.state.laedt) {
            return;
        }
        this.countdownAnhalten();
        const power = this.modus === "power";
        const nachbearbeitung = this.state.karte?.nachbearbeitung_s;
        this.countdownFolgt = power;
        this.pauseGewuenscht = false;
        await this.freigeben();
        this.folgeSekunden = power && Number.isInteger(nachbearbeitung) ? nachbearbeitung : null;
        if ((await this.holen()) && power) {
            this.countdownStarten(this.state.karte.nachbearbeitung_s || 0);
        }
        this.countdownFolgt = false;
    }

    jetzt() {
        if (this.state.zustand === "countdown") {
            this.anrufen();
        }
    }

    // --- Sperre halten ------------------------------------------------------------------------

    haltenStarten() {
        this.haltenStoppen();
        if (this.zerstoert) {
            return;
        }
        this.haltenTimer = setInterval(() => this.halten(), HALTEN_MS);
    }

    haltenStoppen() {
        if (this.haltenTimer) {
            clearInterval(this.haltenTimer);
            this.haltenTimer = null;
        }
    }

    /** Verlängert die Sperre; true nur, wenn der Agent sie noch hält und der Lead anrufbar ist. */
    async halten() {
        const karte = this.state.karte;
        if (!karte) {
            return false;
        }
        try {
            const antwort = await this.orm.call(MODELL, "wb_voip_kampagne_halten", [[karte.eintrag_id]]);
            if (this.state.karte !== karte) {
                return false;
            }
            // Nur ein ausdrückliches „anrufbar: true“ erlaubt das Wählen
            this.state.anrufbar = antwort?.anrufbar === true;
            if (!this.state.anrufbar) {
                this.nichtMehrWaehlen(_t("This lead may no longer be called."));
            }
            return this.state.anrufbar;
        } catch (fehler) {
            // Nie auflegen und nie selbst buchen: der Agent entscheidet. Vor dem Wählen wird nicht mehr
            // gewählt (der Lead gehört nicht mehr dem Agenten)
            if (this.state.karte === karte && !this.zerstoert) {
                this.state.anrufbar = false;
                this.nichtMehrWaehlen(fehlertext(fehler));
            }
            return false;
        }
    }

    /** Hält den Countdown an und sperrt das Wählen; ein laufendes Gespräch bleibt unberührt. */
    nichtMehrWaehlen(text) {
        if (this.state.zustand === "countdown") {
            this.countdownAnhalten();
            this.state.zustand = "karte";
        }
        this.state.hinweis = text;
    }
}
