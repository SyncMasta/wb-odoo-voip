import { reactive } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";

import { ausgabeBauen, eingabeLesen, hatLed, istTelefonie, profilFuer } from "./hid_profile";

/** Meldet das Gerät innerhalb dieser Zeit nach einer eigenen LED-Ausgabe, gilt es als Echo. */
export const ECHO_MS = 300;
/** Einträge im Selbsttest. */
const SELBSTTEST_MAX = 20;
/** Kanal zwischen den Tabs: nur ein Anstoß „Geräte neu suchen“, ohne Gerätedaten. */
export const KANAL = "wb_voip_headset";

const hex = (wert) => "0x" + (Number(wert) || 0).toString(16).toUpperCase().padStart(4, "0");

/**
 * Headset-Tasten über WebHID. Aktiv nur im Telefon-Tab (``telefon.state.halter``), weil nur dort
 * der Zustand der Befehls-Schnittstelle berechnet wird: Tasten führen ``wb_voip_befehle`` aus,
 * der Zustand geht als LED-Ausgabe an das Gerät.
 *
 * Der Hook ist ein Zustand, keine Taste: Abheben beim Klingeln nimmt an, Auflegen im Gespräch legt
 * auf; Meldungen mit unverändertem Hook-Zustand bewirken nichts. Ein Gerät wird nur per
 * ``verbinden`` (Klick) angefragt; danach öffnet der Telefon-Tab es über ``getDevices`` ohne
 * erneute Anfrage. Hersteller- und Produkt-ID bleiben im Browser.
 */
export class HeadsetDienst {
    /**
     * @param {object} deps
     * @param {object|null} deps.hid          ``navigator.hid`` (``null`` ohne WebHID)
     * @param {object} deps.befehle           Dienst ``wb_voip_befehle``
     * @param {object} deps.telefon           Dienst ``wb_voip_telefon``
     * @param {object} deps.notification      Benachrichtigungen
     * @param {function} [deps.kanalFabrik]   erzeugt einen BroadcastChannel zu den anderen Tabs
     * @param {function} [deps.jetzt]         Uhr in ms
     */
    constructor({ hid, befehle, telefon, notification, kanalFabrik = null, jetzt = () => Date.now() }) {
        this.hid = hid || null;
        this.befehle = befehle;
        this.telefon = telefon;
        this.notification = notification;
        this.kanalFabrik = kanalFabrik;
        this._kanal = null; // nur im Telefon-Tab offen
        this.jetzt = jetzt;
        this.state = reactive({
            unterstuetzt: Boolean(this.hid),
            aktiv: false, // dieser Tab ist der Telefon-Tab
            verbunden: false,
            // {name, vendorId, productId, profil} nur zur Anzeige in diesem Browser
            geraet: null,
            ereignisse: [],
        });
        this._device = null;
        this._profil = null;
        this._generation = 0;
        this._zaehler = 0;
        this._hookGeraet = null; // letzter bekannter Hook-Zustand des Geräts (null = unbekannt)
        this._roh = {}; // letzte Werte der Impuls-Felder (Flanken)
        this._ausgabe = null; // zuletzt gesendeter LED-Zustand
        this._ausgabeZeit = { imGespraech: -Infinity, stumm: -Infinity };
        this._onEingabe = (ev) => this._eingabe(ev);
        this._onZustand = (ev) => this._ausgeben(ev.detail);
        this._onVerbunden = (ev) => this._eingesteckt(ev.device);
        this._onGetrennt = (ev) => this._abgezogen(ev.device);
    }

    start() {
        if (!this.hid || !this.telefon?.state) {
            return;
        }
        // Telefon-Tab-Wechsel beobachten; nach jeder Meldung wird neu gelesen und beobachtet
        this._beobachtet = reactive(this.telefon.state, () => this._halterPruefen());
        this._halterPruefen();
    }

    stop() {
        this._beobachtet = null;
        this._deaktivieren();
    }

    _halterPruefen() {
        if (!this._beobachtet) {
            return;
        }
        const halter = Boolean(this._beobachtet.halter);
        if (halter && !this.state.aktiv) {
            this._aktivieren();
        } else if (!halter && this.state.aktiv) {
            this._deaktivieren();
        }
    }

    _aktivieren() {
        this.state.aktiv = true;
        this._generation++;
        this.befehle.bus?.addEventListener("zustand", this._onZustand);
        this.hid.addEventListener("connect", this._onVerbunden);
        this.hid.addEventListener("disconnect", this._onGetrennt);
        // Anstoß aus anderen Tabs (Gerät dort verbunden oder getrennt) nur hier empfangen
        this._kanal = this._kanalOeffnen();
        if (this._kanal) {
            this._kanal.onmessage = (ev) => {
                if (ev?.data?.art === "geaendert" && this.state.aktiv) {
                    this._suchen();
                }
            };
        }
        this._suchen();
    }

    _deaktivieren() {
        this._generation++;
        if (!this.state.aktiv) {
            return;
        }
        this.state.aktiv = false;
        this.befehle.bus?.removeEventListener("zustand", this._onZustand);
        this.hid?.removeEventListener("connect", this._onVerbunden);
        this.hid?.removeEventListener("disconnect", this._onGetrennt);
        this._kanal?.close?.();
        this._kanal = null;
        // Das Gerät bleibt erlaubt; der nächste Telefon-Tab öffnet es selbst
        this._schliessen();
    }

    /** Erlaubte Geräte ohne Browser-Dialog suchen; im Telefon-Tab das erste Telefonie-Gerät öffnen. */
    async _suchen() {
        const generation = this._generation;
        let geraete = [];
        try {
            geraete = await this.hid.getDevices();
        } catch {
            return;
        }
        if (generation !== this._generation) {
            return;
        }
        const passend = geraete.filter(istTelefonie);
        if (this._device && !passend.includes(this._device)) {
            // in einem anderen Tab getrennt
            this._schliessen();
            this.state.geraet = null;
        }
        if (!this.state.aktiv) {
            this.state.geraet = passend[0] ? this._anzeige(passend[0]) : null;
            return;
        }
        if (passend[0] && !this._device) {
            await this._oeffnen(passend[0]);
        }
    }

    /** Für die Einstellungsseite (auch im Neben-Tab): erlaubtes Gerät anzeigen, ohne es zu öffnen. */
    async anzeigen() {
        if (!this.hid || this.state.aktiv) {
            return;
        }
        await this._suchen();
    }

    _anzeige(device) {
        return {
            name: device.productName || _t("Unnamed headset"),
            vendorId: hex(device.vendorId),
            productId: hex(device.productId),
            profil: profilFuer(device).name,
        };
    }

    async _oeffnen(device) {
        const generation = this._generation;
        try {
            if (!device.opened) {
                await device.open();
            }
        } catch {
            this._protokoll(_t("The headset could not be opened."));
            return;
        }
        if (generation !== this._generation || !this.state.aktiv) {
            // inzwischen nicht mehr Telefon-Tab
            device.close?.().catch?.(() => {});
            return;
        }
        this._device = device;
        this._profil = profilFuer(device);
        this._hookGeraet = null;
        this._roh = {};
        this._ausgabe = null;
        device.addEventListener("inputreport", this._onEingabe);
        this.state.verbunden = true;
        this.state.geraet = this._anzeige(device);
        this._protokoll(_t("Headset connected."));
        await this._ausgeben(this.befehle.zustand, true);
    }

    _schliessen() {
        const device = this._device;
        this._device = null;
        this._profil = null;
        this.state.verbunden = false;
        if (device) {
            device.removeEventListener("inputreport", this._onEingabe);
            Promise.resolve()
                .then(() => device.close())
                .catch(() => {});
        }
    }

    _eingesteckt(device) {
        if (this.state.aktiv && !this._device && istTelefonie(device)) {
            this._oeffnen(device);
        }
    }

    _abgezogen(device) {
        if (device && device === this._device) {
            this._device.removeEventListener("inputreport", this._onEingabe);
            this._device = null;
            this._profil = null;
            this.state.verbunden = false;
            this._protokoll(_t("Headset disconnected."));
            this.notification.add(_t("Headset disconnected."), { type: "info" });
        }
    }

    /**
     * Fragt ein Headset an (nur aus einem Klick). Im Telefon-Tab wird es sofort geöffnet, sonst
     * erfährt der Telefon-Tab über den Tab-Kanal, dass er neu suchen soll.
     *
     * @returns {Promise<boolean>} ``true``, wenn ein Telefonie-Gerät gewählt wurde
     */
    async verbinden() {
        if (!this.hid) {
            return false;
        }
        let geraete;
        try {
            geraete = await this.hid.requestDevice({ filters: [{ usagePage: 0x0b }] });
        } catch {
            this.notification.add(_t("The headset could not be connected."), { type: "warning" });
            return false;
        }
        const device = (geraete || []).find(istTelefonie);
        if (!device) {
            return false;
        }
        if (this.state.aktiv) {
            if (this._device && this._device !== device) {
                this._schliessen();
            }
            if (!this._device) {
                await this._oeffnen(device);
            }
        } else {
            this.state.geraet = this._anzeige(device);
            this._anstossen();
        }
        return true;
    }

    /** Trennt das Headset und widerruft die Erlaubnis (kein automatisches Wiederverbinden). */
    async trennen() {
        if (!this.hid) {
            return;
        }
        const offen = this._device;
        this._schliessen();
        let geraete = [];
        try {
            geraete = await this.hid.getDevices();
        } catch {
            geraete = [];
        }
        const vergessen = new Set(geraete.filter(istTelefonie));
        if (offen) {
            vergessen.add(offen);
        }
        for (const device of vergessen) {
            try {
                if (device.forget) {
                    await device.forget();
                } else {
                    await device.close();
                }
            } catch {
                // schon getrennt
            }
        }
        this.state.geraet = null;
        this._protokoll(_t("Headset disconnected."));
        this._anstossen();
    }

    _kanalOeffnen() {
        try {
            return this.kanalFabrik ? this.kanalFabrik() : null;
        } catch {
            return null;
        }
    }

    /** Sagt dem Telefon-Tab, dass er die erlaubten Geräte neu suchen soll (ohne Gerätedaten). */
    _anstossen() {
        if (this.state.aktiv) {
            return;
        }
        const kanal = this._kanalOeffnen();
        if (kanal) {
            kanal.postMessage({ art: "geaendert" });
            kanal.close?.();
        }
    }

    // --- Ausgabe ----------------------------------------------------------------------

    async _ausgeben(zustand, immer = false) {
        const device = this._device;
        const profil = this._profil;
        if (!device || !profil || !zustand) {
            return;
        }
        const neu = {
            klingelt: Boolean(zustand.klingelt),
            imGespraech: Boolean(zustand.imGespraech),
            stumm: Boolean(zustand.stumm),
        };
        const alt = this._ausgabe;
        if (!immer && alt && alt.klingelt === neu.klingelt && alt.imGespraech === neu.imGespraech && alt.stumm === neu.stumm) {
            return;
        }
        const jetzt = this.jetzt();
        for (const feld of ["imGespraech", "stumm"]) {
            if (hatLed(profil, feld) && (!alt || alt[feld] !== neu[feld])) {
                this._ausgabeZeit[feld] = jetzt;
            }
        }
        // Mit Off-Hook-LED übernimmt das Gerät den Hook-Zustand aus Odoo
        if (hatLed(profil, "imGespraech")) {
            this._hookGeraet = neu.imGespraech;
        }
        this._ausgabe = neu;
        for (const { reportId, daten } of ausgabeBauen(profil, neu)) {
            try {
                await device.sendReport(reportId, daten);
            } catch {
                // Gerät gerade abgezogen oder gesperrt: nächster Zustand versucht es erneut
                if (this._device === device) {
                    this._ausgabe = null;
                }
                return;
            }
        }
    }

    // --- Eingabe ----------------------------------------------------------------------

    _echo(feld, wert) {
        // Innerhalb der Frist nach einer eigenen LED-Ausgabe: gleicher Zustand ist das Echo,
        // beim Hook gilt auch ein veralteter Gegenwert nicht (kein Auflegen durch ein spätes Echo)
        if (this.jetzt() - this._ausgabeZeit[feld] >= ECHO_MS) {
            return false;
        }
        return feld === "imGespraech" || wert === this._ausgabe?.[feld];
    }

    _flanke(name, wert) {
        const vorher = Boolean(this._roh[name]);
        this._roh[name] = wert;
        return wert && !vorher;
    }

    _eingabe(ev) {
        if (!this.state.aktiv || (ev.device && ev.device !== this._device)) {
            return;
        }
        const werte = eingabeLesen(this._profil, { reportId: ev.reportId, data: ev.data });
        if (!werte) {
            this._protokoll(
                _t("Report %(id)s not recognised (%(bytes)s bytes)", {
                    id: ev.reportId,
                    bytes: ev.data?.byteLength ?? 0,
                })
            );
            return;
        }
        const z = this.befehle.zustand;
        if ("hook" in werte) {
            const vorher = this._hookGeraet;
            this._hookGeraet = werte.hook;
            if (vorher !== werte.hook) {
                const text = werte.hook ? _t("Hook: off-hook") : _t("Hook: on-hook");
                if (this._echo("imGespraech", werte.hook)) {
                    this._protokoll(_t("%s (echo ignored)", text));
                } else if (werte.hook && z.klingelt) {
                    this._befehl("annehmen", text);
                } else if (!werte.hook && vorher === true && z.imGespraech) {
                    // nur nach bekanntem Abheben: ein unbekannter Zustand legt nie auf
                    this._befehl("auflegen", text);
                } else {
                    this._protokoll(text);
                }
            }
        }
        if ("hookImpuls" in werte && this._flanke("hookImpuls", werte.hookImpuls)) {
            const text = _t("Hook button");
            if (this._echo("imGespraech", true)) {
                this._protokoll(_t("%s (echo ignored)", text));
            } else if (z.klingelt) {
                this._befehl("annehmen", text);
            } else if (z.imGespraech) {
                this._befehl("auflegen", text);
            } else {
                this._protokoll(text);
            }
        }
        if ("stumm" in werte && this._flanke("stumm", werte.stumm)) {
            const text = _t("Mute button");
            if (this._echo("stumm", true)) {
                this._protokoll(_t("%s (echo ignored)", text));
            } else {
                this._befehl("stumm", text);
            }
        }
        if ("flash" in werte && this._flanke("flash", werte.flash)) {
            this._befehl("halten", _t("Flash button"));
        }
    }

    async _befehl(befehl, text) {
        this._protokoll(text);
        try {
            const ergebnis = await this.befehle.ausfuehren(befehl, {});
            if (ergebnis && !ergebnis.ok && ergebnis.hinweis) {
                this.notification.add(ergebnis.hinweis, { type: "warning" });
            }
        } catch (fehler) {
            console.error(fehler);
            this.notification.add(_t("The action could not be executed."), { type: "danger" });
        }
    }

    /** Selbsttest: nur lokal, neueste zuerst; gleiche Meldungen hintereinander werden gezählt. */
    _protokoll(text) {
        const liste = this.state.ereignisse;
        if (liste[0]?.text === text) {
            liste[0].anzahl++;
            return;
        }
        liste.unshift({ id: ++this._zaehler, text, anzahl: 1 });
        if (liste.length > SELBSTTEST_MAX) {
            liste.length = SELBSTTEST_MAX;
        }
    }

    /** Selbsttest leeren. */
    leeren() {
        this.state.ereignisse.splice(0);
    }
}

export const headsetDienst = {
    dependencies: ["wb_voip_telefon", "wb_voip_befehle", "notification"],
    start(env, { wb_voip_telefon, wb_voip_befehle, notification }) {
        const hid = globalThis.navigator?.hid || null;
        const kanalFabrik =
            typeof globalThis.BroadcastChannel === "function"
                ? () => new globalThis.BroadcastChannel(KANAL)
                : null;
        const dienst = new HeadsetDienst({
            hid,
            befehle: wb_voip_befehle,
            telefon: wb_voip_telefon,
            notification,
            kanalFabrik,
        });
        dienst.start();
        return dienst;
    },
};

registry.category("services").add("wb_voip_headset", headsetDienst);
