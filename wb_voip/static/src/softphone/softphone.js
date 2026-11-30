import {
    Component,
    onWillUnmount,
    reactive,
    useEffect,
    useExternalListener,
    useRef,
    useState,
} from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";
import { session } from "@web/session";

import { FavoritenInhalt } from "../favoriten/favoriten_fenster";
import { Anrufansicht } from "./anrufansicht";
import {
    HOEHE_MIN,
    SCHMAL_BIS,
    SCHRITT,
    STANDARD_LAGE,
    einrasten,
    istStandard,
    lageBerechnen,
    seiteVon,
} from "./fenster_lage";
import { StatusAnzeige } from "./status";
import { zeigerVorgang } from "./zeiger_hilfe";

/**
 * Reiter des Softphones. Einträge: ``{ titel, Component, sequence }``. Spätere Module
 * (z. B. „Verpasst“) fügen hier eigene Reiter hinzu, ohne das Softphone zu patchen.
 */
export const reiterRegistry = registry.category("wb_voip_reiter");

/** Verzögerung zwischen Loslassen und Speichern der Fensterlage. */
export const SPEICHERN_NACH_MS = 500;
const ECKEN_MENUE = [
    ["oben_links", _t("Top left")],
    ["oben_rechts", _t("Top right")],
    ["unten_links", _t("Bottom left")],
    ["unten_rechts", _t("Bottom right")],
];

/** Oberflächenzustand des Softphones (offen, aktiver Reiter, Seite des Fensters), je Tab. */
export const softphoneDienst = {
    start() {
        // rect: Lage des Fensters im Bild (das Favoriten-Fenster dockt daran an), null = zu oder Sheet
        const state = reactive({
            offen: false,
            reiter: "waehlen",
            seite: "rechts",
            anruferSeite: "rechts",
            // Anrufer-Fenster offen und das Softphone rückt dafür zur Seite (Rechteck neu messen)
            anruferOffen: false,
            rect: null,
            schmal: false,
            // Befehl „Übergabe“: die Anrufansicht öffnet die Übergabe-Eingabe und setzt es zurück
            uebergabeAnfrage: false,
        });
        return {
            state,
            oeffnen(reiter = null) {
                state.offen = true;
                if (reiter) {
                    state.reiter = reiter;
                }
            },
            schliessen() {
                state.offen = false;
            },
            umschalten() {
                state.offen = !state.offen;
            },
            /** Öffnet das Softphone und darin die Übergabe-Eingabe des laufenden Gesprächs. */
            uebergabeOeffnen() {
                state.offen = true;
                state.uebergabeAnfrage = true;
            },
        };
    },
};
registry.category("services").add("wb_voip_softphone", softphoneDienst);

/** Inhalt des Softphone-Fensters: Zustand, Reiter oder Anrufansicht. */
export class Softphone extends Component {
    static template = "wb_voip.Softphone";
    static components = { Anrufansicht, StatusAnzeige };
    static props = {
        onClose: { type: Function, optional: true },
        // Steuerung für das Menü „Position“; nur das Fenster im Browser reicht sie weiter
        fensterSteuerung: { type: Object, optional: true },
        ecke: { type: String, optional: true },
        schmal: { type: Boolean, optional: true },
    };

    setup() {
        this.telefon = useService("wb_voip_telefon");
        this.softphone = useService("wb_voip_softphone");
        this.menue = useState({ offen: false });
        this.menueKnopf = useRef("menueKnopf");
        this.benachrichtigung = useService("wb_voip_benachrichtigung");
        this.favoriten = useService("wb_voip_favoriten");
        this.favoritenEinst = useState(this.favoriten.einst);
        this.verpasst = useService("wb_voip_verpasst");
        this.verpasstState = useState(this.verpasst.state);
        this.state = useState(this.telefon.state);
        this.ui = useState(this.softphone.state);
        this.lokal = useState({ erlaubnis: this.benachrichtigung?.erlaubnis || "unsupported" });
    }

    /**
     * Text für Screenreader zur Übergabe bei Annahme: Beginn des Wartens und Ausgang, nicht der
     * Countdown. Die Region liegt im Softphone und nicht in der Anrufansicht, weil diese bei einer
     * gelungenen Übergabe (beide Leitungen enden) verschwindet, der Ausgang aber gehört gesagt.
     */
    get uebergabeAnsage() {
        const warte = this.state.uebergabeWartet;
        if (warte) {
            return _t("Waiting for %s to answer.", warte.nummer);
        }
        return this.state.uebergabeHinweis || "";
    }

    get reiter() {
        const alle = reiterRegistry
            .getEntries()
            .map(([schluessel, eintrag]) => ({ schluessel, ...eintrag }));
        // Unter 576 px gibt es kein Favoriten-Fenster: die Favoriten sind dann ein Reiter
        if (this.props.schmal && this.favoritenEinst.offen) {
            alle.push({
                schluessel: "favoriten",
                titel: _t("Favourites"),
                Component: FavoritenInhalt,
                sequence: 15,
            });
        }
        return alle.sort((a, b) => (a.sequence ?? 50) - (b.sequence ?? 50));
    }

    favoritenUmschalten() {
        this.favoriten.umschalten();
        if (this.props.schmal && this.favoriten.einst.offen) {
            this.ui.reiter = "favoriten";
        }
    }

    get aktiverReiter() {
        const alle = this.reiter;
        return alle.find((r) => r.schluessel === this.ui.reiter) || alle[0];
    }

    /** Zahl an der Reiter-Plakette (bisher nur „Verpasst“); 0 blendet sie aus. */
    plakette(reiter) {
        return reiter.schluessel === "verpasst" ? this.verpasstState.zaehler : 0;
    }

    get eckenMenue() {
        return ECKEN_MENUE;
    }

    get menueSichtbar() {
        return Boolean(this.props.fensterSteuerung) && !this.props.schmal;
    }

    menueUmschalten() {
        this.menue.offen = !this.menue.offen;
    }

    eckeWaehlen(ecke) {
        this.menue.offen = false;
        this.props.fensterSteuerung.eckeWaehlen(ecke);
        this.menueKnopf.el?.focus();
    }

    zuruecksetzen() {
        this.menue.offen = false;
        this.props.fensterSteuerung.zuruecksetzen();
        this.menueKnopf.el?.focus();
    }

    onMenueTaste(ev) {
        if (ev.key === "Escape" && this.menue.offen) {
            ev.stopPropagation();
            this.menue.offen = false;
            this.menueKnopf.el?.focus();
        }
    }

    /** Fokus verlässt Knopf und Menü: Menü zu. */
    onMenueFokusAus(ev) {
        if (!ev.currentTarget.contains(ev.relatedTarget)) {
            this.menue.offen = false;
        }
    }

    waehleReiter(schluessel) {
        this.ui.reiter = schluessel;
    }

    async benachrichtigungErlauben() {
        this.lokal.erlaubnis = await this.benachrichtigung.erlaubnisAnfragen();
    }

    schliessen() {
        if (this.props.onClose) {
            this.props.onClose();
        } else {
            this.softphone.schliessen();
        }
    }
}

/**
 * Fenster des Softphones: standardmäßig unten rechts (380 px, Höhe nach Inhalt); öffnet sich bei
 * jedem Anruf von selbst. Der Benutzer verschiebt es am Kopf, rastet es in einer Ecke ein,
 * ändert die Größe an den unteren Anfassern und speichert das an seinem Benutzer
 * (``wb_voip_fenster_*``). Unter 576 px Breite gilt das bisherige Sheet.
 */
export class SoftphoneFenster extends Component {
    static template = "wb_voip.SoftphoneFenster";
    static components = { Softphone };
    static props = {};

    setup() {
        this.telefon = useService("wb_voip_telefon");
        this.softphone = useService("wb_voip_softphone");
        this.orm = useService("orm");
        this.state = useState(this.telefon.state);
        this.ui = useState(this.softphone.state);
        this.fensterRef = useRef("fenster");
        this.einst = useState({ ...STANDARD_LAGE, ...(session.wb_voip_fenster || {}) });
        this.vp = useState({ vw: browser.innerWidth, vh: browser.innerHeight, gemessen: 0 });
        this.live = useState({ aktiv: false, left: 0, top: 0, width: 0, height: 0, hoeheFest: false });
        this._vorgang = null;
        this._timer = null;
        this.steuerung = {
            eckeWaehlen: (ecke) => this.eckeWaehlen(ecke),
            zuruecksetzen: () => this.zuruecksetzen(),
        };
        useExternalListener(browser, "resize", () => {
            // nur neu klammern, nichts speichern
            this.vp.vw = browser.innerWidth;
            this.vp.vh = browser.innerHeight;
        });
        useEffect(
            (anruf) => {
                if (anruf) {
                    this.softphone.oeffnen();
                }
            },
            () => [this.state.anruf]
        );
        // gemessene Höhe (bei automatischer Höhe) für die Lage unten und für „frei“
        useEffect(() => {
            const hoehe = this.fensterRef.el?.offsetHeight || 0;
            if (hoehe !== this.vp.gemessen) {
                this.vp.gemessen = hoehe;
            }
        });
        // Lage des Fensters für das Favoriten-Fenster; nach jedem Rendern und bei jeder Größenänderung
        useEffect(() => this._rechteckMelden());
        // Das Verschieben durch das Anrufer-Fenster löst keinen ResizeObserver aus: neu messen
        // (über ``this.ui`` gelesen, damit die Änderung ein neues Rendern auslöst)
        useEffect(
            () => this._rechteckMelden(),
            () => [this.ui.anruferOffen]
        );
        useEffect(
            (sichtbar, schmal) => {
                const el = this.fensterRef.el;
                if (!sichtbar || !el || typeof ResizeObserver === "undefined") {
                    return;
                }
                const beobachter = new ResizeObserver(() => this._rechteckMelden());
                beobachter.observe(el);
                return () => beobachter.disconnect();
            },
            () => [this.sichtbar, this.schmal]
        );
        useEffect(
            (seite, anruferSeite) => {
                this.softphone.state.seite = seite;
                this.softphone.state.anruferSeite = anruferSeite;
            },
            () => [this.seite, this.anruferSeite]
        );
        onWillUnmount(() => {
            this._vorgangEnde(false);
            if (this._timer !== null) {
                browser.clearTimeout(this._timer);
                this._timer = null;
                this._speichern();
            }
        });
    }

    /** Meldet Lage (nur freie Fenster ab 576 px) und Schmal-Zustand an den Oberflächen-Dienst. */
    _rechteckMelden() {
        const ui = this.softphone.state;
        if (ui.schmal !== this.schmal) {
            ui.schmal = this.schmal;
        }
        const el = this.fensterRef.el;
        let rect = null;
        if (el && !this.schmal) {
            const r = el.getBoundingClientRect();
            rect = { left: r.left, top: r.top, width: r.width, height: r.height };
        }
        const alt = ui.rect;
        const gleich =
            (!rect && !alt) ||
            (rect &&
                alt &&
                ["left", "top", "width", "height"].every((k) => Math.abs(rect[k] - alt[k]) < 0.5));
        if (!gleich) {
            ui.rect = rect;
        }
    }

    get sichtbar() {
        return (
            Boolean(session.wb_voip_aktiv) &&
            Boolean(this.ui.offen || this.state.anruf || this.state.gehaltener)
        );
    }

    /** Unter 576 px: Sheet wie bisher, ohne Verschieben und Größe. */
    get schmal() {
        return this.vp.vw < SCHMAL_BIS;
    }

    get sichtbereich() {
        const navbar = document.querySelector(".o_main_navbar");
        return { vw: this.vp.vw, vh: this.vp.vh, kopf: navbar?.offsetHeight || 46 };
    }

    /** Aktuelle Lage in Pixeln (während des Ziehens die laufende). */
    get lage() {
        if (this.live.aktiv) {
            const { left, top, width, height, hoeheFest } = this.live;
            return { left, top, width, height: hoeheFest ? height : null };
        }
        return lageBerechnen(this.einst, this.sichtbereich, this.vp.gemessen);
    }

    get seite() {
        if (this.schmal) {
            return "rechts";
        }
        const lage = this.lage;
        const ecke = this.live.aktiv ? "frei" : this.einst.ecke;
        return seiteVon({ ecke, left: lage.left, width: lage.width }, this.sichtbereich);
    }

    /**
     * Seite des Anrufer-Fensters: auf der dem Softphone abgewandten Seite. In der Standardecke
     * (unten rechts, Standardbreite) bleibt es wie bisher rechts und das Softphone rückt daneben;
     * ein breiteres Softphone würde dabei aus dem Bild geschoben.
     */
    get anruferSeite() {
        // unter 576 px gilt das bisherige Sheet; während des Ziehens bleibt die Seite stehen
        // (nur gespeicherte Werte, damit das Panel nicht springt)
        if (this.schmal) {
            return "rechts";
        }
        const standard = this.einst.ecke === "unten_rechts" && !this.einst.breite;
        const lage = lageBerechnen(this.einst, this.sichtbereich, this.vp.gemessen);
        const seite = seiteVon({ ecke: this.einst.ecke, left: lage.left, width: lage.width }, this.sichtbereich);
        return seite === "rechts" && !standard ? "links" : "rechts";
    }

    get eckenKlasse() {
        if (this.schmal || this.live.aktiv) {
            return "";
        }
        return this.einst.ecke === "frei" ? "" : `o_wb_voip_ecke_${this.einst.ecke}`;
    }

    /** Eigene Maße des Fensters; ohne Einstellung bleibt es bei der Vorgabe aus dem Stylesheet. */
    get stil() {
        if (this.schmal) {
            return "";
        }
        const frei = this.live.aktiv || this.einst.ecke === "frei";
        if (!this.live.aktiv && istStandard(this.einst)) {
            return "";
        }
        const lage = this.lage;
        const teile = [];
        if (frei) {
            const { vh, kopf } = this.sichtbereich;
            teile.push(
                `left:${lage.left}px`,
                `top:${lage.top}px`,
                "right:auto",
                "bottom:auto",
                `max-height:${Math.max(vh - kopf - 32, 0)}px`
            );
        }
        if (this.live.aktiv || this.einst.breite > 0) {
            teile.push(`width:${lage.width}px`, "min-width:0");
        }
        if (lage.height !== null) {
            teile.push(`height:${lage.height}px`);
        }
        return teile.join(";");
    }

    // --- Ziehen und Größe ändern ------------------------------------------------------

    onZeigerAb(ev) {
        if (
            this.schmal ||
            ev.button !== 0 ||
            !ev.target.closest?.(".o_wb_voip_kopf") ||
            ev.target.closest("button, a, input, select, textarea, [role=menu]")
        ) {
            return;
        }
        this._vorgangStart("ziehen", ev);
    }

    onAnfasserAb(ev, seite) {
        if (this.schmal || ev.button !== 0) {
            return;
        }
        this._vorgangStart(seite, ev);
    }

    _vorgangStart(art, ev) {
        const el = this.fensterRef.el;
        if (!el) {
            return;
        }
        this._vorgangEnde(false);
        this._vorgang = { art, rect: el.getBoundingClientRect() };
        this._zeiger = zeigerVorgang(ev, {
            bewegt: (dx, dy) => this._vorgangBewegt(dx, dy),
            ende: (abgeschlossen) => this._vorgangEnde(abgeschlossen),
        });
    }

    _vorgangBewegt(dx, dy) {
        const v = this._vorgang;
        if (!v) {
            return;
        }
        const { rect } = v;
        const sicht = this.sichtbereich;
        if (v.art === "ziehen") {
            const hoeheFest = this.einst.hoehe > 0;
            const lage = lageBerechnen(
                {
                    ecke: "frei",
                    x: rect.left + dx,
                    y: rect.top + dy,
                    breite: rect.width,
                    hoehe: hoeheFest ? rect.height : 0,
                },
                sicht,
                rect.height
            );
            Object.assign(this.live, {
                aktiv: true,
                hoeheFest,
                left: lage.left,
                top: lage.top,
                width: rect.width,
                height: rect.height,
            });
            return;
        }
        // Anfasser: rechts wächst nach rechts, links nach links (rechte Kante bleibt)
        const breite = v.art === "rechts" ? rect.width + dx : rect.width - dx;
        const lage = lageBerechnen(
            { ecke: "frei", x: rect.left, y: rect.top, breite, hoehe: rect.height + dy },
            sicht
        );
        Object.assign(this.live, {
            aktiv: true,
            hoeheFest: true,
            left: v.art === "rechts" ? rect.left : rect.right - lage.width,
            top: rect.top,
            width: lage.width,
            height: lage.height,
        });
    }

    _vorgangEnde(abschliessen) {
        this._zeiger?.stop();
        this._zeiger = null;
        const v = this._vorgang;
        this._vorgang = null;
        if (!v || !this.live.aktiv) {
            return;
        }
        const { left, top, width, height, hoeheFest } = this.live;
        this.live.aktiv = false;
        if (!abschliessen) {
            return;
        }
        const messhoehe = hoeheFest ? height : v.rect.height;
        const ecke = einrasten({ left, top, width, height: messhoehe }, this.sichtbereich);
        const werte = { ecke, x: ecke === "frei" ? Math.round(left) : 0, y: ecke === "frei" ? Math.round(top) : 0 };
        if (v.art !== "ziehen") {
            werte.breite = Math.round(width);
            werte.hoehe = Math.round(height);
        }
        Object.assign(this.einst, werte);
        this._speichernPlanen();
    }

    onAnfasserTaste(ev, seite) {
        const delta = {
            ArrowRight: [seite === "rechts" ? SCHRITT : -SCHRITT, 0],
            ArrowLeft: [seite === "rechts" ? -SCHRITT : SCHRITT, 0],
            ArrowDown: [0, SCHRITT],
            ArrowUp: [0, -SCHRITT],
        }[ev.key];
        if (!delta || this.schmal) {
            return;
        }
        ev.preventDefault();
        const aktuell = lageBerechnen(this.einst, this.sichtbereich, this.vp.gemessen);
        const hoeheJetzt = aktuell.height ?? (this.fensterRef.el?.offsetHeight || HOEHE_MIN);
        const neu = lageBerechnen(
            {
                ...this.einst,
                breite: aktuell.width + delta[0],
                hoehe: delta[1] ? hoeheJetzt + delta[1] : this.einst.hoehe,
            },
            this.sichtbereich,
            this.vp.gemessen
        );
        this.einst.breite = delta[0] ? Math.round(neu.width) : this.einst.breite;
        if (delta[1]) {
            this.einst.hoehe = Math.round(neu.height);
        }
        this._speichernPlanen();
    }

    // --- Menü „Position“ ---------------------------------------------------------------

    eckeWaehlen(ecke) {
        Object.assign(this.einst, { ecke, x: 0, y: 0 });
        this._speichernPlanen();
    }

    zuruecksetzen() {
        Object.assign(this.einst, STANDARD_LAGE);
        this._speichernPlanen();
    }

    // --- Speichern ---------------------------------------------------------------------

    _speichernPlanen() {
        if (this._timer !== null) {
            browser.clearTimeout(this._timer);
        }
        this._timer = browser.setTimeout(() => {
            this._timer = null;
            this._speichern();
        }, SPEICHERN_NACH_MS);
    }

    _speichern() {
        const e = this.einst;
        const werte = {
            wb_voip_fenster_ecke: e.ecke,
            wb_voip_fenster_x: e.x,
            wb_voip_fenster_y: e.y,
            wb_voip_fenster_breite: e.breite,
            wb_voip_fenster_hoehe: e.hoehe,
        };
        return this.orm.write("res.users", [user.userId], werte).catch((fehler) => {
            // Lage bleibt in diesem Tab; ein Fehler beim Speichern stört den Anruf nicht
            console.warn("WB VoIP: Fensterlage nicht gespeichert", fehler);
        });
    }
}

registry.category("main_components").add("wb_voip.SoftphoneFenster", {
    Component: SoftphoneFenster,
});
