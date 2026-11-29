import {
    Component,
    onMounted,
    onWillUnmount,
    useEffect,
    useExternalListener,
    useRef,
    useState,
} from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { deserializeDateTime } from "@web/core/l10n/dates";
import { registry } from "@web/core/registry";
import { useBus, useService } from "@web/core/utils/hooks";
import { session } from "@web/session";

import {
    ANDOCK_ABSTAND,
    FAV_BREITE_MIN,
    FAV_HOEHE_MIN,
    SCHMAL_BIS,
    SCHRITT,
    andockEinrasten,
    andockLage,
} from "../softphone/fenster_lage";
import { formatDauer } from "../softphone/waehlen_hilfe";
import { zeigerVorgang } from "../softphone/zeiger_hilfe";
import { gruppenSchluessel } from "./favoriten_dienst";

/** Punkt je Status; ``klingelt`` blinkt (nur ohne reduzierte Bewegung, siehe SCSS). */
const PUNKT = {
    frei: "text-success",
    telefoniert: "text-danger",
    klingelt: "text-warning o_wb_voip_team_blinkt",
    abgemeldet: "text-muted",
};

const SEITEN_MENUE = [
    ["rechts", _t("Dock right")],
    ["links", _t("Dock left")],
    ["oben", _t("Dock top")],
    ["unten", _t("Dock bottom")],
    ["frei", _t("Floating")],
];

/**
 * Favoriten in Gruppen: Suche, einklappbare Gruppen, Knöpfe mit Farbe und Status-Punkt bei
 * Kollegen (nur mit Team-Freigabe). Gleicher Inhalt im Fenster und als Reiter im Softphone.
 */
export class FavoritenInhalt extends Component {
    static template = "wb_voip.FavoritenInhalt";
    static props = ["*"];

    setup() {
        this.favoriten = useService("wb_voip_favoriten");
        this.team = useService("wb_voip_team");
        this.telefon = useService("wb_voip_telefon");
        this.action = useService("action");
        this.kontaktkarte = useService("wb_voip_kontaktkarte");
        this.state = useState(this.favoriten.state);
        // Zustand des Telefons mitverfolgen (Status der Knöpfe)
        this.telefonState = useState(this.telefon.state);
        this.lokal = useState({ suche: "", jetzt: Date.now() });
        useBus(this.team.bus, "aktualisieren", () => this.favoriten.teamAktualisieren());
        onMounted(() => this.favoriten.anmelden());
        onWillUnmount(() => this.favoriten.abmelden());
        // 1-s-Takt für die Dauer, nur solange jemand telefoniert und der Inhalt zu sehen ist
        useEffect(
            (zaehlen) => {
                if (!zaehlen) {
                    return;
                }
                this.lokal.jetzt = Date.now();
                const takt = setInterval(() => (this.lokal.jetzt = Date.now()), 1000);
                return () => clearInterval(takt);
            },
            () => [this.dauerZaehlt]
        );
    }

    get dauerZaehlt() {
        return Object.values(this.state.team.kollegen).some((k) => k.status === "telefoniert" && k.seit);
    }

    get sucht() {
        return Boolean(this.lokal.suche.trim());
    }

    /** Gruppen mit ihren Einträgen; bei einer Suche nur Treffer, leere Gruppen entfallen. */
    get gruppen() {
        const text = this.lokal.suche.trim().toLowerCase();
        if (!text) {
            return this.state.gruppen;
        }
        return this.state.gruppen
            .map((g) => ({
                ...g,
                eintraege: (g.eintraege || []).filter(
                    (e) =>
                        (e.name || "").toLowerCase().includes(text) ||
                        String(e.ziel || "").toLowerCase().includes(text)
                ),
            }))
            .filter((g) => g.eintraege.length);
    }

    gruppeZu(gruppe) {
        // eine Suche zeigt Treffer auch in eingeklappten Gruppen
        return !this.sucht && this.favoriten.istZu(gruppe, this.state.zu);
    }

    gruppeUmschalten(gruppe) {
        this.favoriten.zuUmschalten(gruppe);
    }

    schluessel(gruppe) {
        return gruppenSchluessel(gruppe);
    }

    // --- Darstellung ----------------------------------------------------------------

    farbKlasse(eintrag) {
        return `o_wb_voip_fav_farbe_${Number(eintrag.farbe) || 0}`;
    }

    status(eintrag) {
        return this.favoriten.statusVon(eintrag, this.state.team);
    }

    punkt(eintrag) {
        return PUNKT[this.status(eintrag)?.status] || PUNKT.abgemeldet;
    }

    /** Statustext; ohne Team-Freigabe (kein Status) leer, damit nichts Falsches steht. */
    statusText(eintrag) {
        const k = this.status(eintrag);
        if (!k) {
            return "";
        }
        switch (k.status) {
            case "frei":
                return _t("Free");
            case "klingelt":
                return _t("Ringing");
            case "telefoniert": {
                const dauer = this.dauer(k);
                return dauer ? _t("On a call %s", dauer) : _t("On a call");
            }
            default:
                return _t("Signed out");
        }
    }

    dauer(kollege) {
        if (!kollege.seit) {
            return "";
        }
        const beginn = deserializeDateTime(kollege.seit);
        if (!beginn.isValid) {
            return "";
        }
        return formatDauer((this.lokal.jetzt - beginn.toMillis()) / 1000);
    }

    ausgegraut(eintrag) {
        return this.favoriten.gesperrt(eintrag, this.state.team);
    }

    /** Zeile unter dem Namen: Hinweis zum Ziel, sonst Status des Kollegen. */
    unterzeile(eintrag) {
        if (!eintrag.gueltig) {
            return eintrag.hinweis || "";
        }
        return this.statusText(eintrag);
    }

    /** Beschriftung (Tooltip und Bildschirmleser) des Hauptknopfes. */
    beschriftung(eintrag) {
        const zusatz = this.unterzeile(eintrag);
        const name = zusatz ? `${eintrag.name}, ${zusatz}` : eintrag.name;
        if (this.favoriten.heranholbar(eintrag, this.state.team, this.telefonState)) {
            return _t("Pick up: %s", name);
        }
        return _t("Call: %s", name);
    }

    bearbeitenText(eintrag) {
        return _t("Edit favourite: %s", eintrag.name);
    }

    karteText(eintrag) {
        return _t("Contact card: %s", eintrag.name);
    }

    /** Nur Kontakte mit gültigem Ziel haben eine Karte, nie Kollegen oder Nummern. */
    hatKarte(eintrag) {
        return eintrag.art === "kontakt" && Number.isInteger(eintrag.partner_id) && eintrag.gueltig;
    }

    karte(eintrag) {
        return this.kontaktkarte.oeffnen(eintrag.partner_id);
    }

    uebernehmenText(eintrag) {
        return _t("Add to my favourites: %s", eintrag.name);
    }

    // --- Bearbeiten und Übernehmen ----------------------------------------------------

    /** Eigene Einträge (und globale für VoIP-Administratoren) lassen sich bearbeiten. */
    bearbeitbar(gruppe, eintrag) {
        return (
            Boolean(eintrag.id) &&
            !gruppe.dynamisch &&
            (!(eintrag.global_ || gruppe.global_) || Boolean(session.wb_voip_manager))
        );
    }

    bearbeiten(eintrag) {
        return this.action.doAction(
            {
                type: "ir.actions.act_window",
                res_model: "wb.voip.favorit",
                res_id: eintrag.id,
                views: [[false, "form"]],
                target: "new",
            },
            { onClose: () => this.favoriten.laden() }
        );
    }

    uebernehmen(eintrag) {
        return this.favoriten.uebernehmen(eintrag);
    }

    klicken(eintrag) {
        return this.favoriten.klicken(eintrag);
    }
}

/**
 * Fenster der Favoriten: hängt am Softphone (rechts, links, oben oder unten) und bewegt sich mit,
 * oder schwebt frei. Ziehen am Kopf löst es, Loslassen höchstens 32 px neben dem Softphone dockt
 * es dort an. Unter 576 px Breite gibt es das Fenster nicht; die Favoriten sind dann ein Reiter
 * im Softphone.
 */
export class FavoritenFenster extends Component {
    static template = "wb_voip.FavoritenFenster";
    static components = { FavoritenInhalt };
    static props = {};

    setup() {
        this.favoriten = useService("wb_voip_favoriten");
        this.softphone = useService("wb_voip_softphone");
        this.telefon = useService("wb_voip_telefon");
        this.einst = useState(this.favoriten.einst);
        this.fav = useState(this.favoriten.state);
        this.telefonState = useState(this.telefon.state);
        this.ui = useState(this.softphone.state);
        this.vp = useState({ vw: browser.innerWidth, vh: browser.innerHeight });
        this.live = useState({ aktiv: false, left: 0, top: 0, width: 0, height: 0 });
        this.menue = useState({ offen: false });
        this.fensterRef = useRef("fenster");
        this.menueKnopf = useRef("menueKnopf");
        this.menueRef = useRef("menue");
        this._vorgang = null;
        this._zeiger = null;
        useExternalListener(browser, "resize", () => {
            this.vp.vw = browser.innerWidth;
            this.vp.vh = browser.innerHeight;
        });
        // Menü auf: Fokus auf den ersten Eintrag (Tastaturbedienung)
        useEffect(
            (offen) => {
                if (offen) {
                    this.menueRef.el?.querySelector("[role^=menuitem]")?.focus();
                }
            },
            () => [this.menue.offen]
        );
        onWillUnmount(() => this._vorgangEnde(false));
    }

    get schmal() {
        return this.vp.vw < SCHMAL_BIS;
    }

    get sichtbereich() {
        const navbar = document.querySelector(".o_main_navbar");
        return { vw: this.vp.vw, vh: this.vp.vh, kopf: navbar?.offsetHeight || 46 };
    }

    /** Lage in Pixeln; ``null``, wenn angedockt und das Softphone zu ist. */
    get lage() {
        if (this.live.aktiv) {
            const { left, top, width, height } = this.live;
            return { left, top, width, height, andock: "frei" };
        }
        return andockLage(this.ui.rect, this.einst.andock, this.einst, this.sichtbereich);
    }

    get sichtbar() {
        return (
            Boolean(session.wb_voip_aktiv) &&
            Boolean(this.einst.offen) &&
            !this.schmal &&
            this.lage !== null
        );
    }

    get stil() {
        const { left, top, width, height } = this.lage;
        return `left:${left}px;top:${top}px;width:${width}px;height:${height}px`;
    }

    /** Wirksame Seite (kann von der gewählten abweichen, wenn der Platz fehlt). */
    get seite() {
        return this.live.aktiv ? "frei" : this.lage.andock;
    }

    /** Anfasser: angedockt nur an der äußeren Kante, schwebend unten links und rechts. */
    get anfasser() {
        switch (this.seite) {
            case "rechts":
                return ["rechts"];
            case "links":
                return ["links"];
            case "oben":
                return ["oben"];
            case "unten":
                return ["unten"];
            default:
                return ["links", "rechts"];
        }
    }

    anfasserBeschriftung(art) {
        return {
            rechts: _t("Resize window, right edge"),
            links: _t("Resize window, left edge"),
            oben: _t("Resize window, top edge"),
            unten: _t("Resize window, bottom edge"),
        }[art];
    }

    // --- Menü -----------------------------------------------------------------------

    get seitenMenue() {
        return SEITEN_MENUE;
    }

    /** Übergabe mit Rückfrage nur anbieten, wenn die Anlage sie erlaubt. */
    get rueckfrageAnbieten() {
        return this.telefonState.rueckfrageErlaubt !== false;
    }

    get rueckfrageGewaehlt() {
        return this.fav.uebergabe === "rueckfrage";
    }

    get beiAnnahmeGewaehlt() {
        return this.fav.uebergabe === "bei_annahme";
    }

    menueUmschalten() {
        this.menue.offen = !this.menue.offen;
    }

    menueSchliessen() {
        this.menue.offen = false;
        this.menueKnopf.el?.focus();
    }

    seiteWaehlen(seite) {
        this.favoriten.setzen({ andock: seite, x: 0, y: 0 });
        this.menueSchliessen();
    }

    beiAnnahmeUmschalten() {
        this.favoriten.uebergabeSetzen(this.beiAnnahmeGewaehlt ? "blind" : "bei_annahme");
        this.menueSchliessen();
    }

    uebergabeUmschalten() {
        this.favoriten.uebergabeSetzen(this.rueckfrageGewaehlt ? "blind" : "rueckfrage");
        this.menueSchliessen();
    }

    onMenueTaste(ev) {
        if (ev.key === "Escape" && this.menue.offen) {
            ev.stopPropagation();
            this.menueSchliessen();
            return;
        }
        const schritt = { ArrowDown: 1, ArrowUp: -1 }[ev.key];
        const eintraege = [...(this.menueRef.el?.querySelectorAll("[role^=menuitem]") || [])];
        if (!eintraege.length || (!schritt && ev.key !== "Home" && ev.key !== "End")) {
            return;
        }
        ev.preventDefault();
        const jetzt = eintraege.indexOf(document.activeElement);
        let ziel;
        if (ev.key === "Home") {
            ziel = 0;
        } else if (ev.key === "End") {
            ziel = eintraege.length - 1;
        } else {
            ziel = (jetzt + schritt + eintraege.length) % eintraege.length;
        }
        eintraege[ziel].focus();
    }

    /** Fokus verlässt Knopf und Menü: Menü zu. */
    onMenueFokusAus(ev) {
        if (!ev.currentTarget.contains(ev.relatedTarget)) {
            this.menue.offen = false;
        }
    }

    schliessen() {
        this.favoriten.setzen({ offen: false });
    }

    // --- Ziehen und Größe ändern --------------------------------------------------------

    onZeigerAb(ev) {
        if (
            this.schmal ||
            ev.button !== 0 ||
            !ev.target.closest?.(".o_wb_voip_fav_kopf") ||
            ev.target.closest("button, a, input, select, textarea, [role=menu]")
        ) {
            return;
        }
        this._vorgangStart("ziehen", ev);
    }

    onAnfasserAb(ev, art) {
        if (this.schmal || ev.button !== 0) {
            return;
        }
        this._vorgangStart(art, ev);
    }

    _vorgangStart(art, ev) {
        const el = this.fensterRef.el;
        if (!el) {
            return;
        }
        this._vorgangEnde(false);
        this._vorgang = { art, rect: el.getBoundingClientRect(), seite: this.seite };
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
            const lage = andockLage(
                null,
                "frei",
                { x: rect.left + dx, y: rect.top + dy, breite: rect.width, hoehe: rect.height },
                sicht
            );
            Object.assign(this.live, { aktiv: true, ...this._ohneAndock(lage) });
            return;
        }
        // Größe: rechts/unten wachsen mit der Bewegung, links/oben gegen sie (äußere Kante)
        const breite = v.art === "links" ? rect.width - dx : rect.width + dx;
        const hoehe = v.art === "oben" ? rect.height - dy : rect.height + dy;
        const waagerecht = ["rechts", "links"].includes(v.art);
        const lage = andockLage(
            null,
            "frei",
            {
                x: v.art === "links" ? rect.right - Math.max(breite, FAV_BREITE_MIN) : rect.left,
                y: v.art === "oben" ? rect.bottom - Math.max(hoehe, FAV_HOEHE_MIN) : rect.top,
                breite: v.seite === "frei" || waagerecht ? breite : rect.width,
                hoehe: v.seite === "frei" || !waagerecht ? hoehe : rect.height,
            },
            sicht
        );
        Object.assign(this.live, { aktiv: true, ...this._ohneAndock(lage) });
    }

    _ohneAndock({ left, top, width, height }) {
        return { left, top, width, height };
    }

    _vorgangEnde(abschliessen) {
        this._zeiger?.stop();
        this._zeiger = null;
        const v = this._vorgang;
        this._vorgang = null;
        if (!v || !this.live.aktiv) {
            return;
        }
        const { left, top, width, height } = this.live;
        this.live.aktiv = false;
        if (!abschliessen) {
            return;
        }
        if (v.art === "ziehen") {
            const seite = andockEinrasten({ left, top, width, height }, this.ui.rect, ANDOCK_ABSTAND);
            this.favoriten.setzen(
                seite === "frei"
                    ? {
                          andock: "frei",
                          x: Math.round(left),
                          y: Math.round(top),
                          breite: Math.round(width),
                          hoehe: Math.round(height),
                      }
                    : { andock: seite, x: 0, y: 0 }
            );
            return;
        }
        const werte = {};
        if (v.seite === "frei") {
            Object.assign(werte, {
                x: Math.round(left),
                y: Math.round(top),
                breite: Math.round(width),
                hoehe: Math.round(height),
            });
        } else if (["rechts", "links"].includes(v.art)) {
            werte.breite = Math.round(width);
        } else {
            werte.hoehe = Math.round(height);
        }
        // eine Seite, auf die das Fenster nur ausgewichen war, wird dabei nicht gespeichert
        this.favoriten.setzen(werte);
    }

    onAnfasserTaste(ev, art) {
        const waagerecht = ["rechts", "links"].includes(art);
        const wachsen = { rechts: "ArrowRight", links: "ArrowLeft", oben: "ArrowUp", unten: "ArrowDown" }[art];
        const schrumpfen = { rechts: "ArrowLeft", links: "ArrowRight", oben: "ArrowDown", unten: "ArrowUp" }[art];
        const frei = this.seite === "frei";
        let delta = ev.key === wachsen ? SCHRITT : ev.key === schrumpfen ? -SCHRITT : 0;
        let senkrecht = 0;
        // schwebend: die Pfeiltasten hoch/runter ändern zusätzlich die Höhe
        if (frei && (ev.key === "ArrowDown" || ev.key === "ArrowUp")) {
            senkrecht = ev.key === "ArrowDown" ? SCHRITT : -SCHRITT;
            delta = 0;
        }
        if ((!delta && !senkrecht) || this.schmal) {
            return;
        }
        ev.preventDefault();
        const lage = this.lage;
        const werte = {};
        if (frei) {
            if (delta) {
                const breite = Math.max(FAV_BREITE_MIN, lage.width + delta);
                werte.breite = Math.round(breite);
                // der linke Anfasser verschiebt die linke Kante
                if (art === "links") {
                    werte.x = Math.round(lage.left - (breite - lage.width));
                }
            }
            if (senkrecht) {
                werte.hoehe = Math.round(Math.max(FAV_HOEHE_MIN, lage.height + senkrecht));
            }
            werte.x ??= Math.round(lage.left);
            werte.y = Math.round(lage.top);
            // Größe schwebend: ohne gespeicherte Maße zuerst die jetzigen übernehmen
            werte.breite ??= Math.round(lage.width);
            werte.hoehe ??= Math.round(lage.height);
        } else if (waagerecht) {
            werte.breite = Math.round(Math.max(FAV_BREITE_MIN, lage.width + delta));
        } else {
            werte.hoehe = Math.round(Math.max(FAV_HOEHE_MIN, lage.height + delta));
        }
        this.favoriten.setzen(werte);
    }
}

registry.category("main_components").add("wb_voip.FavoritenFenster", {
    Component: FavoritenFenster,
});
