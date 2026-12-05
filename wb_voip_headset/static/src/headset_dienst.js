import { reactive } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { browser } from "@web/core/browser/browser";
import { registry } from "@web/core/registry";

import {
    ausgabeBauen,
    eingabeLesen,
    hatLed,
    istBekannterBericht,
    istTelefonie,
    profilFuer,
} from "./hid_profile";

/** Meldet das Gerät innerhalb dieser Zeit nach einer eigenen LED-Ausgabe, gilt es als Echo. */
export const ECHO_MS = 300;
/** Folgt auf eine 1 der Mute-Taste innerhalb dieser Zeit eine 0, ist die Taste ein Taster. */
export const MOMENT_MS = 600;
/** Bleibt die 1 der Mute-Taste mindestens so lange stehen, ist die Taste ein Schalter. */
export const HAELT_MS = 2000;
/** Einträge im Selbsttest. */
const SELBSTTEST_MAX = 20;
/** Kanal zwischen den Tabs: nur ein Anstoß „Geräte neu suchen“, ohne Gerätedaten. */
export const KANAL = "wb_voip_headset";
/** Kennung des gewählten Headsets im Browser-Speicher (bleibt im Browser, über Tabs und Neuladen). */
export const SPEICHER_BEVORZUGT = "wb_voip_headset.bevorzugt";

const hex = (wert) => "0x" + (Number(wert) || 0).toString(16).toUpperCase().padStart(4, "0");

/** Ein Headset meldet sich je Top-Level-Sammlung als eigenes HIDDevice; gleiche Kennung = ein Gerät. */
const schluessel = (device) => `${device.vendorId}:${device.productId}:${device.productName || ""}`;

/** Art eines Objekts: Seite/Usage seiner Top-Level-Sammlungen (je Art höchstens ein Objekt je Gruppe). */
const signatur = (device) =>
    (device.collections || [])
        .map((c) => `${c.usagePage}/${c.usage}`)
        .sort()
        .join(",");

/**
 * Headset-Tasten über WebHID. Aktiv nur im Telefon-Tab (``telefon.state.halter``), weil nur dort
 * der Zustand der Befehls-Schnittstelle berechnet wird: Tasten führen ``wb_voip_befehle`` aus,
 * der Zustand geht als LED-Ausgabe an das Gerät.
 *
 * Ein Headset kann aus mehreren HIDDevice-Objekten bestehen (Chrome teilt es je Top-Level-Sammlung
 * auf, z. B. Tasten in einem, LEDs im anderen). Alle Objekte mit gleicher Kennung bilden eine Gruppe,
 * jedes mit eigenem Profil; Eingaben werden mit dem Profil des meldenden Objekts gelesen, jeder
 * Ausgabe-Report geht an das Objekt, zu dem er gehört.
 *
 * Der Hook ist ein Zustand, keine Taste: Abheben beim Klingeln nimmt an, Auflegen bei belegter
 * Leitung (Gespräch, ausgehender Anruf, Rückfrage oder wartende Übergabe) legt auf bzw. bricht ab;
 * die Off-Hook-LED folgt der belegten Leitung, nicht nur dem laufenden Gespräch. Meldungen mit
 * unverändertem Hook-Zustand bewirken nichts. Ein Gerät wird nur per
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
     * @param {Storage} [deps.speicher]       localStorage für das gewählte Headset
     */
    constructor({
        hid,
        befehle,
        telefon,
        notification,
        kanalFabrik = null,
        jetzt = () => Date.now(),
        speicher = null,
    }) {
        this.speicher = speicher;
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
            // {name, vendorId, productId, profil, teile} nur zur Anzeige in diesem Browser
            geraet: null,
            ereignisse: [],
        });
        this._gruppe = new Map(); // offenes HIDDevice → Profil
        this._oeffnet = new Set(); // Objekte, deren open() gerade läuft
        this._sucht = null; // laufende Suche (Promise)
        this._nochmal = false; // während der Suche kam ein neuer Anlass
        this._nurAbgezogen = false; // Gruppe leer, weil abgezogen (Anzeige bleibt „getrennt“)
        this._bevorzugt = null; // Kennung des zuletzt per Klick gewählten Headsets
        this._generation = 0;
        this._zaehler = 0;
        this._zuruecksetzen();
        this._onEingabe = (ev) => this._eingabe(ev);
        this._onZustand = (ev) => this._ausgeben(ev.detail);
        this._onVerbunden = (ev) => this._eingesteckt(ev.device);
        this._onGetrennt = (ev) => this._abgezogen(ev.device);
    }

    /** Zustand der Tasten und LEDs für ein neu verbundenes Headset. */
    _zuruecksetzen() {
        this._hookGeraet = null; // letzter bekannter Hook-Zustand des Geräts (null = unbekannt)
        this._hookRoh = null; // Hook-Bit des letzten Reports seit der letzten Off-Hook-Ausgabe (null = keiner)
        this._roh = {}; // letzte Werte der Tasten-Felder (Flanken)
        this._ausgabe = null; // zuletzt gesendeter LED-Zustand
        this._ausgabeZeit = { belegt: -Infinity, stumm: -Infinity };
        this._stummHoch = -Infinity; // Zeit der letzten 1 der Mute-Taste
        this._stummArt = null; // "impuls" (Taster), "haelt" (Schalter) oder null (unbekannt)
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
                    this._nurAbgezogen = false;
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
        this._alleSchliessen();
    }

    /**
     * Erlaubte Geräte ohne Browser-Dialog suchen; im Telefon-Tab alle Objekte des Headsets öffnen.
     * Läuft nie doppelt: ein Anlass während der Suche führt danach zu einem weiteren Durchgang.
     */
    _suchen() {
        if (this._sucht) {
            this._nochmal = true;
            return this._sucht;
        }
        this._sucht = (async () => {
            do {
                this._nochmal = false;
                await this._suchenEinmal();
            } while (this._nochmal);
        })().finally(() => {
            this._sucht = null;
        });
        return this._sucht;
    }

    /**
     * Objekte desselben Headsets. Vorrang: zuletzt per Klick gewähltes Headset, dann das offene,
     * dann das erste Telefonie-Gerät. Je Art (Signatur der Sammlungen) höchstens ein Objekt, offene
     * zuerst: zwei Headsets desselben Modells verschmelzen so nicht.
     */
    _gruppeWaehlen(geraete) {
        const hatTelefonie = (kennung) =>
            kennung && geraete.some((d) => schluessel(d) === kennung && istTelefonie(d));
        const offen = this._gruppe.size ? schluessel(this._gruppe.keys().next().value) : null;
        let kennung = null;
        // per Klick gewählt: zuerst der Browser-Speicher (neueste Wahl, auch aus einem anderen Tab), ohne
        // Speicher (gesperrt) die Wahl in diesem Tab
        const bevorzugt = this._gemerktLesen() || this._bevorzugt;
        if (hatTelefonie(bevorzugt)) {
            kennung = bevorzugt;
        } else if (hatTelefonie(offen)) {
            kennung = offen;
        } else {
            const telefonie = geraete.find(istTelefonie);
            kennung = telefonie ? schluessel(telefonie) : null;
        }
        if (!kennung) {
            return [];
        }
        const kandidaten = geraete.filter((d) => schluessel(d) === kennung);
        kandidaten.sort((a, b) => Number(this._gruppe.has(b)) - Number(this._gruppe.has(a)));
        const arten = new Set();
        return kandidaten.filter((d) => {
            const art = signatur(d);
            if (arten.has(art)) {
                return false;
            }
            arten.add(art);
            return true;
        });
    }

    async _suchenEinmal() {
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
        const gruppe = this._gruppeWaehlen(geraete || []);
        // nicht mehr erlaubt (z. B. in einem anderen Tab getrennt) oder anderes Headset
        for (const device of [...this._gruppe.keys()]) {
            if (!gruppe.includes(device)) {
                this._teilSchliessen(device);
            }
        }
        if (!this.state.aktiv) {
            this.state.geraet = gruppe.length ? this._anzeige(gruppe) : null;
            return;
        }
        if (!gruppe.length) {
            this.state.verbunden = false;
            if (!this._nurAbgezogen) {
                this.state.geraet = null;
            }
            return;
        }
        const warLeer = this._gruppe.size === 0;
        let neu = 0;
        for (const device of gruppe) {
            if (!this._gruppe.has(device) && (await this._teilOeffnen(device, generation))) {
                neu++;
            }
        }
        if (generation !== this._generation || !neu) {
            return;
        }
        if (warLeer) {
            this._zuruecksetzen();
        }
        this._nurAbgezogen = false;
        this.state.verbunden = true;
        this.state.geraet = this._anzeige([...this._gruppe.keys()]);
        if (warLeer) {
            this._protokoll(
                this._gruppe.size > 1
                    ? _t("Headset connected (%s HID parts).", this._gruppe.size)
                    : _t("Headset connected.")
            );
            if (!this._hatLed("belegt")) {
                this._protokoll(
                    _t("No off-hook LED: the hook button hangs up only after the headset reported picking up.")
                );
            }
        } else {
            this._protokoll(_t("Headset part connected."));
        }
        // Auch ein später hinzugekommenes Objekt (z. B. LEDs) zeigt gleich den aktuellen Zustand
        await this._ausgeben(this.befehle.zustand, true);
    }

    async _teilOeffnen(device, generation) {
        if (this._oeffnet.has(device)) {
            return false;
        }
        this._oeffnet.add(device);
        try {
            if (!device.opened) {
                await device.open();
            }
        } catch {
            this._protokoll(_t("The headset could not be opened."));
            return false;
        } finally {
            this._oeffnet.delete(device);
        }
        if (generation !== this._generation || !this.state.aktiv) {
            // inzwischen nicht mehr Telefon-Tab
            Promise.resolve()
                .then(() => device.close())
                .catch(() => {});
            return false;
        }
        this._gruppe.set(device, profilFuer(device));
        device.addEventListener("inputreport", this._onEingabe);
        return true;
    }

    /** Für die Einstellungsseite (auch im Neben-Tab): erlaubtes Gerät anzeigen, ohne es zu öffnen. */
    async anzeigen() {
        if (!this.hid || this.state.aktiv) {
            return;
        }
        await this._suchen();
    }

    /** Anzeige aus den Objekten eines Headsets: Profil des Telefonie-Objekts, Zahl der Teile. */
    _anzeige(geraete) {
        const device = geraete.find(istTelefonie) || geraete[0];
        return {
            name: device.productName || _t("Unnamed headset"),
            vendorId: hex(device.vendorId),
            productId: hex(device.productId),
            profil: profilFuer(device).name,
            teile: geraete.length,
        };
    }

    _teilSchliessen(device, schliessen = true) {
        this._gruppe.delete(device);
        device.removeEventListener("inputreport", this._onEingabe);
        if (schliessen) {
            Promise.resolve()
                .then(() => device.close())
                .catch(() => {});
        }
        if (!this._gruppe.size) {
            this.state.verbunden = false;
        }
    }

    _alleSchliessen() {
        for (const device of [...this._gruppe.keys()]) {
            this._teilSchliessen(device);
        }
        this.state.verbunden = false;
    }

    _eingesteckt(device) {
        // Windows meldet ``connect`` je Sammlung; die Suche läuft nie doppelt
        if (this.state.aktiv && device) {
            this._suchen();
        }
    }

    _abgezogen(device) {
        if (!device || !this._gruppe.has(device)) {
            return;
        }
        this._teilSchliessen(device, false);
        if (!this._gruppe.size) {
            this._nurAbgezogen = true;
            this._protokoll(_t("Headset disconnected."));
            this.notification.add(_t("Headset disconnected."), { type: "info" });
        } else {
            this._protokoll(_t("Headset part disconnected."));
        }
        // übrige erlaubte Objekte (wieder) öffnen
        this._suchen();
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
            if (this._gruppe.size && !this._gruppe.has(device)) {
                // anderes Headset gewählt: das bisherige schließen
                this._alleSchliessen();
            }
            this._nurAbgezogen = false;
            this._merken(schluessel(device));
            // getDevices liefert alle Objekte des Headsets, auch die ohne Telephony-Sammlung
            await this._suchen();
        } else {
            this.state.geraet = this._anzeige([device]);
            this._merken(schluessel(device));
            this._anstossen();
        }
        return true;
    }

    /** Trennt das Headset und widerruft die Erlaubnis (kein automatisches Wiederverbinden). */
    async trennen() {
        if (!this.hid) {
            return;
        }
        const offen = [...this._gruppe.keys()];
        this._alleSchliessen();
        let geraete = [];
        try {
            geraete = await this.hid.getDevices();
        } catch {
            geraete = [];
        }
        // alle Objekte mit der Kennung des Headsets, auch Duplikate desselben Modells
        const kennungen = new Set(offen.map(schluessel));
        const gewaehlt = this._gruppeWaehlen(geraete)[0];
        if (gewaehlt) {
            kennungen.add(schluessel(gewaehlt));
        }
        const vergessen = new Set([...geraete.filter((d) => kennungen.has(schluessel(d))), ...offen]);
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
        this._nurAbgezogen = false;
        this._merken(null);
        this.state.geraet = null;
        this._protokoll(_t("Headset disconnected."));
        this._anstossen();
    }

    /** Merkt die Kennung des gewählten Headsets in diesem Tab und im Browser-Speicher (``null`` = löschen). */
    _merken(kennung) {
        this._bevorzugt = kennung;
        try {
            if (kennung) {
                this.speicher?.setItem(SPEICHER_BEVORZUGT, kennung);
            } else {
                this.speicher?.removeItem(SPEICHER_BEVORZUGT);
            }
        } catch {
            // Speicher gesperrt (privates Fenster): Vorrang gilt dann nur in diesem Tab
        }
    }

    _gemerktLesen() {
        try {
            return this.speicher?.getItem(SPEICHER_BEVORZUGT) || null;
        } catch {
            return null;
        }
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

    /** Hat irgendein Objekt des Headsets eine LED für ``feld``? */
    _hatLed(feld) {
        for (const profil of this._gruppe.values()) {
            if (hatLed(profil, feld)) {
                return true;
            }
        }
        return false;
    }

    async _ausgeben(zustand, immer = false) {
        if (!this._gruppe.size || !zustand) {
            return;
        }
        const neu = {
            klingelt: Boolean(zustand.klingelt),
            belegt: Boolean(zustand.belegt),
            stumm: Boolean(zustand.stumm),
        };
        const alt = this._ausgabe;
        if (
            !immer &&
            alt &&
            alt.klingelt === neu.klingelt &&
            alt.belegt === neu.belegt &&
            alt.stumm === neu.stumm
        ) {
            return;
        }
        const jetzt = this.jetzt();
        const geaendert = (feld) => !alt || alt[feld] !== neu[feld];
        for (const feld of ["belegt", "stumm"]) {
            if (this._hatLed(feld) && geaendert(feld)) {
                this._ausgabeZeit[feld] = jetzt;
            }
        }
        // Mit Off-Hook-LED übernimmt das Gerät den Hook-Zustand aus Odoo. Ein Hook-Bit aus der Zeit
        // davor sagt nichts mehr über den jetzigen Zustand: der nächste Report zählt ohne Vorwert.
        if (this._hatLed("belegt")) {
            this._hookGeraet = neu.belegt;
            if (geaendert("belegt")) {
                this._hookRoh = null;
            }
        }
        if (["klingelt", "belegt", "stumm"].some(geaendert)) {
            this._ledsProtokollieren(neu);
        }
        this._ausgabe = neu;
        // Jeder Ausgabe-Report geht an das Objekt, zu dem er gehört
        for (const [device, profil] of [...this._gruppe.entries()]) {
            for (const { reportId, daten } of ausgabeBauen(profil, neu)) {
                try {
                    await device.sendReport(reportId, daten);
                } catch {
                    // Objekt gerade abgezogen oder gesperrt: nächster Zustand versucht es erneut
                    if (this._gruppe.has(device)) {
                        this._ausgabe = null;
                    }
                    break;
                }
            }
        }
    }

    /** Selbsttest: welche LEDs Odoo setzt (nur die, die das Headset hat; ohne Gerätedaten). */
    _ledsProtokollieren(zustand) {
        const teile = [];
        if (this._hatLed("klingelt")) {
            teile.push(zustand.klingelt ? _t("ring on") : _t("ring off"));
        }
        if (this._hatLed("belegt")) {
            teile.push(zustand.belegt ? _t("off-hook on") : _t("off-hook off"));
        }
        if (this._hatLed("stumm")) {
            teile.push(zustand.stumm ? _t("mute on") : _t("mute off"));
        }
        if (teile.length) {
            this._protokoll(_t("LEDs: %s", teile.join(", ")));
        }
    }

    // --- Eingabe ----------------------------------------------------------------------

    _echo(feld, wert) {
        // Innerhalb der Frist nach einer eigenen LED-Ausgabe: gleicher Zustand ist das Echo,
        // beim Hook gilt auch ein veralteter Gegenwert nicht (kein Auflegen durch ein spätes Echo)
        if (this.jetzt() - this._ausgabeZeit[feld] >= ECHO_MS) {
            return false;
        }
        return feld === "belegt" || wert === this._ausgabe?.[feld];
    }

    _flanke(name, wert) {
        const vorher = Boolean(this._roh[name]);
        this._roh[name] = wert;
        return wert && !vorher;
    }

    /** Steht im Profil fest, dass die Mute-Taste ein Schalter ist? */
    _profilStummHaelt() {
        for (const profil of this._gruppe.values()) {
            if (profil.stummHaelt) {
                return true;
            }
        }
        return false;
    }

    /** Mute als Schalter: laut Profil, sonst nach der gelernten Art. */
    _stummHaelt() {
        return this._profilStummHaelt() || this._stummArt === "haelt";
    }

    _eingabe(ev) {
        const device = ev.device || ev.target;
        const profil = this._gruppe.get(device);
        if (!this.state.aktiv || !profil) {
            return;
        }
        const werte = eingabeLesen(profil, { reportId: ev.reportId, data: ev.data });
        if (!werte) {
            const angaben = { id: ev.reportId, bytes: ev.data?.byteLength ?? 0 };
            this._protokoll(
                istBekannterBericht(profil, ev.reportId)
                    ? _t("Report %(id)s: no telephony function (%(bytes)s bytes)", angaben)
                    : _t("Report %(id)s not recognised (%(bytes)s bytes)", angaben)
            );
            return;
        }
        const z = this.befehle.zustand;
        if ("hook" in werte) {
            // vor den übrigen Feldern, deren Rohwerte deren Auswertung gleich fortschreibt
            const andere = Object.keys(werte).some(
                (name) => name !== "hook" && Boolean(werte[name]) !== Boolean(this._roh[name])
            );
            this._hook(werte.hook, z, andere);
        }
        if ("hookImpuls" in werte && this._flanke("hookImpuls", werte.hookImpuls)) {
            const text = _t("Hook button");
            if (this._echo("belegt", true)) {
                this._protokoll(_t("%s (echo ignored)", text));
            } else if (z.klingelt) {
                this._befehl("annehmen", text);
            } else if (z.belegt) {
                this._befehl("auflegen", text);
            } else {
                this._protokoll(text);
            }
        }
        if ("stumm" in werte) {
            this._stumm(werte.stumm, z);
        }
        if ("flash" in werte && this._flanke("flash", werte.flash)) {
            this._befehl("halten", _t("Flash button"));
        }
    }

    /**
     * Hook-Bit eines Reports.
     *
     * Viele Headsets schicken bei jeder Taste den ganzen Report samt aktuellem Hook-Bit. Liegt ein
     * Headset mit Hook-Schalter aufgelegt da (Hook 0), während per Klick gewählt wird (Off-Hook-LED an,
     * Zustand gilt als abgehoben), würde sonst schon ein Druck auf Stumm auflegen. Deshalb wirkt ein
     * Hook-Wert nur, wenn sich das Hook-Bit gegenüber dem letzten Report geändert hat. Ohne Vorwert
     * (erster Report seit dem Verbinden oder seit Odoo die Off-Hook-LED umgeschaltet hat) wirkt er nur,
     * wenn sich im Report sonst nichts geändert hat: So legt auch ein Headset auf, das die Off-Hook-LED
     * nie mit Hook 1 bestätigt und beim Auflegen als ersten Report nur Hook 0 schickt. Ein nicht
     * zugeordneter Wert wird ohne Wirkung als Gerätezustand übernommen.
     *
     * @param {boolean} wert     Hook-Bit (true = abgehoben)
     * @param {object} z         Zustand der Befehls-Schnittstelle
     * @param {boolean} andere   im selben Report hat sich ein anderes bekanntes Feld geändert
     */
    _hook(wert, z, andere = false) {
        const echo = this._echo("belegt", wert);
        const eigen = this._hookRoh === null ? !andere : this._hookRoh !== wert;
        if (!echo) {
            // Ein Echo der eigenen Ausgabe ist kein Vorwert, sonst wirkte ein danach gemeldetes
            // Auflegen mit demselben Bit nicht
            this._hookRoh = wert;
        }
        const vorher = this._hookGeraet;
        if (vorher === wert) {
            return;
        }
        const text = wert ? _t("Hook: off-hook") : _t("Hook: on-hook");
        if (echo) {
            // Der Gerätezustand bleibt der von Odoo gespiegelte, nicht der veraltete Wert
            this._hookGeraet = this._ausgabe?.belegt ?? vorher;
            this._protokoll(_t("%s (echo ignored)", text));
            return;
        }
        this._hookGeraet = wert;
        if (!eigen) {
            this._protokoll(_t("%s (sent with another button, ignored)", text));
            return;
        }
        if (wert && z.klingelt) {
            this._befehl("annehmen", text);
        } else if (!wert && vorher === true && z.belegt) {
            // nur nach bekanntem Abheben: ein unbekannter Zustand legt nie auf
            this._befehl("auflegen", text);
        } else {
            this._protokoll(text);
        }
    }

    /**
     * Mute-Taste. Taster (1, kurz danach 0): jede steigende Flanke schaltet um. Schalter (1 bleibt
     * mindestens ``HAELT_MS`` stehen): der Wert ist der gewünschte Zustand, geschaltet wird nur bei
     * Abweichung von Odoo. Die Art wird gelernt (oder steht im Profil); ein erkannter Taster bleibt
     * Taster. Solange die Art unklar ist, bewirkt eine fallende Flanke nichts.
     */
    _stumm(wert, z) {
        const vorher = Boolean(this._roh.stumm);
        this._roh.stumm = wert;
        if (wert === vorher) {
            return;
        }
        const text = _t("Mute button");
        const jetzt = this.jetzt();
        if (wert) {
            this._stummHoch = jetzt;
            if (this._stummHaelt()) {
                if (z.stumm) {
                    this._protokoll(text);
                } else {
                    this._befehl("stumm", text);
                }
                return;
            }
            if (this._echo("stumm", true)) {
                this._protokoll(_t("%s (echo ignored)", text));
                return;
            }
            this._befehl("stumm", text);
            return;
        }
        // fallende Flanke
        if (this._echo("stumm", false)) {
            // gespiegelte LED, sagt nichts über die Art der Taste
            this._protokoll(_t("%s (echo ignored)", text));
            return;
        }
        if (!this._profilStummHaelt()) {
            if (jetzt - this._stummHoch < MOMENT_MS) {
                if (this._stummArt !== "impuls") {
                    this._stummArt = "impuls";
                    this._protokoll(_t("Mute button is momentary."));
                }
                return;
            }
            if (this._stummArt === "impuls") {
                // lange gehaltener Taster: Loslassen bewirkt nichts
                return;
            }
            if (this._stummArt !== "haelt") {
                if (jetzt - this._stummHoch < HAELT_MS) {
                    // Art noch unklar (Taster lange gedrückt oder Schalter kurz umgelegt): nichts tun
                    return;
                }
                // Erst eine lange stehende 1 macht die Taste zum Schalter; dieses Loslassen wirkt schon
                this._stummArt = "haelt";
                this._protokoll(_t("Mute button holds its state."));
            }
        }
        if (z.stumm) {
            this._befehl("stumm", text);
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
            speicher: browser.localStorage,
        });
        dienst.start();
        return dienst;
    },
};

registry.category("services").add("wb_voip_headset", headsetDienst);
