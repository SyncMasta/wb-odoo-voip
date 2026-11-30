import { reactive } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { session } from "@web/session";
import { user } from "@web/core/user";

import { waehlbar } from "../dienste/telefon_dienst";
import { waehlenMitHinweis } from "../softphone/waehlen_hilfe";
import { seite } from "../verpasst/verpasst_liste";

/** Verzögerung zwischen letzter Änderung und Speichern der Fenstereinstellungen. */
export const FAV_SPEICHERN_NACH_MS = 500;
/** Favoriten neu laden, solange das Fenster offen und der Tab sichtbar ist. */
export const FAV_NEULADEN_MS = 300_000;
/** Status der Kollegen: wie im Team-Reiter alle 60 s (zusätzlich bei Bus-Meldung). */
export const FAV_TEAM_NEULADEN_MS = 60_000;
const ZU_SCHLUESSEL = "wb_voip.favoriten.zu";

const STANDARD_EINST = Object.freeze({
    offen: false,
    andock: "rechts",
    x: 0,
    y: 0,
    breite: 0,
    hoehe: 0,
});

/** Schlüssel einer Gruppe für den gemerkten Zustand („Allgemein“ hat keine ID). */
export function gruppenSchluessel(gruppe) {
    return gruppe.id === false ? "allgemein" : String(gruppe.id);
}

function zuLesen() {
    try {
        const liste = JSON.parse(browser.localStorage.getItem(ZU_SCHLUESSEL));
        return Array.isArray(liste) ? liste.map(String) : [];
    } catch {
        // gesperrter oder kaputter Speicher: alle Gruppen bleiben offen
        return [];
    }
}

function zuSchreiben(liste) {
    try {
        browser.localStorage.setItem(ZU_SCHLUESSEL, JSON.stringify(liste));
    } catch {
        // der Zustand gilt dann nur bis zum Neuladen
    }
}

/** Gültige Übergabeart; alles Unbekannte gilt als direkt (blind). */
function uebergabeArt(art) {
    return art === "rueckfrage" || art === "bei_annahme" ? art : "blind";
}

/**
 * Favoriten des Benutzers: Daten (``wb_voip_favoriten``), Status der Kollegen aus dem Team,
 * Einstellungen des Fensters (offen, Andockseite, Lage, Größe) und die Klick-Logik.
 *
 * Der Dienst lädt nichts, solange kein Fenster oder Reiter ihn per ``anmelden()`` braucht. Den
 * Status der Kollegen gibt es nur, wenn die Team-Übersicht der Firma eingeschaltet ist; ohne
 * sie bleibt der Zustand neutral und es gibt kein Heranholen (Anrufen und Übergeben gehen).
 */
export class FavoritenDienst {
    constructor({ orm, notification, env }) {
        this.orm = orm;
        this.notification = notification;
        this.env = env;
        this.einst = reactive({ ...STANDARD_EINST, ...(session.wb_voip_favoriten || {}) });
        this.state = reactive({
            uebergabe: uebergabeArt(session.wb_voip_favorit_uebergabe),
            gruppen: [],
            geladen: false,
            fehler: false,
            zu: zuLesen(),
            team: { aktiv: false, praefix: false, kollegen: {} },
        });
        this._timer = null;
        this._nutzer = 0;
        this._laeuft = null;
        this._nochmal = false;
        this._intervalle = [];
        this._beiSichtbarkeit = () => this.aktualisieren();
    }

    get telefon() {
        return this.env.services.wb_voip_telefon;
    }

    // --- Einstellungen des Fensters ----------------------------------------------------

    umschalten() {
        this.setzen({ offen: !this.einst.offen });
    }

    setzen(werte) {
        Object.assign(this.einst, werte);
        this.speichernPlanen();
    }

    speichernPlanen() {
        if (this._timer !== null) {
            browser.clearTimeout(this._timer);
        }
        this._timer = browser.setTimeout(() => {
            this._timer = null;
            this.speichern();
        }, FAV_SPEICHERN_NACH_MS);
    }

    speichern() {
        const e = this.einst;
        return this._schreiben({
            wb_voip_favoriten_offen: Boolean(e.offen),
            wb_voip_favoriten_andock: e.andock,
            wb_voip_favoriten_x: e.x,
            wb_voip_favoriten_y: e.y,
            wb_voip_favoriten_breite: e.breite,
            wb_voip_favoriten_hoehe: e.hoehe,
        });
    }

    /** Übergabe beim Klick im Gespräch: direkt (blind), mit Rückfrage oder bei Annahme; eigene Einstellung. */
    uebergabeSetzen(art) {
        this.state.uebergabe = uebergabeArt(art);
        return this._schreiben({ wb_voip_favorit_uebergabe: this.state.uebergabe });
    }

    _schreiben(werte) {
        return this.orm.write("res.users", [user.userId], werte).catch((fehler) => {
            // Der Zustand bleibt in diesem Tab; ein Fehler beim Speichern stört das Telefonieren nicht
            console.warn("WB VoIP: Favoriten-Einstellung nicht gespeichert", fehler);
        });
    }

    // --- Daten ----------------------------------------------------------------------------

    /** Wer ein Fenster oder einen Reiter zeigt, meldet sich an: erst dann wird geladen. */
    anmelden() {
        this._nutzer++;
        if (this._nutzer === 1) {
            document.addEventListener("visibilitychange", this._beiSichtbarkeit);
            this._intervalle = [
                setInterval(() => this.aktualisieren(), FAV_NEULADEN_MS),
                setInterval(() => this.teamAktualisieren(), FAV_TEAM_NEULADEN_MS),
            ];
        }
        return this.laden();
    }

    abmelden() {
        this._nutzer = Math.max(0, this._nutzer - 1);
        if (this._nutzer === 0) {
            document.removeEventListener("visibilitychange", this._beiSichtbarkeit);
            this._intervalle.forEach((t) => clearInterval(t));
            this._intervalle = [];
        }
    }

    /**
     * Frische Daten für einen Befehl ohne offenes Fenster (Tastenkürzel): ohne Fenster oder Reiter
     * hält niemand die Liste aktuell, deshalb wird dann neu geladen; sonst nur, wenn sie fehlt.
     */
    bereitMachen() {
        return this._nutzer > 0 && this.state.geladen ? undefined : this.laden();
    }

    /** Nur im sichtbaren Tab neu laden. */
    aktualisieren() {
        return seite.sichtbar() ? this.laden() : undefined;
    }

    teamAktualisieren() {
        return seite.sichtbar() ? this.teamLaden() : undefined;
    }

    /** Lädt die Favoriten; ein laufender Abruf wird mitbenutzt. */
    laden() {
        if (this._laeuft) {
            // läuft schon ein Abruf, kann er älter sein als die Änderung: danach noch einmal
            this._nochmal = true;
            return this._laeuft;
        }
        this._laeuft = (async () => {
            try {
                do {
                    this._nochmal = false;
                    await this._laden();
                } while (this._nochmal);
            } finally {
                this._laeuft = null;
            }
        })();
        return this._laeuft;
    }

    async _laden() {
        try {
            const daten = await this.orm.call("res.users", "wb_voip_favoriten", []);
            this.state.gruppen = Array.isArray(daten?.gruppen) ? daten.gruppen : [];
            this.state.fehler = false;
        } catch (fehler) {
            this.state.fehler = fehler?.data?.message || _t("Favourites could not be loaded.");
        }
        this.state.geladen = true;
        if (this.hatKollegen) {
            await this.teamLaden();
        }
    }

    /** Status der Kollegen (wie die Team-Übersicht); nur nötig, wenn Kollegen darunter sind. */
    async teamLaden() {
        try {
            const daten = await this.orm.call("res.users", "wb_voip_team", []);
            const aktiv = daten?.aktiv !== false;
            const kollegen = {};
            for (const k of aktiv && Array.isArray(daten?.kollegen) ? daten.kollegen : []) {
                kollegen[k.user_id] = k;
            }
            this.state.team = {
                aktiv,
                praefix: typeof daten?.heranholen_praefix === "string" ? daten.heranholen_praefix : false,
                kollegen,
            };
        } catch {
            // ohne Team-Daten bleibt der Zustand neutral
            this.state.team = { aktiv: false, praefix: false, kollegen: {} };
        }
    }

    get eintraege() {
        return this.state.gruppen.flatMap((g) => g.eintraege || []);
    }

    get hatKollegen() {
        return this.eintraege.some((e) => e.art === "kollege" && e.kollege_user_id);
    }

    // --- Zustand je Gruppe -------------------------------------------------------------

    /** ``zu``: Zustand, aus dem gelesen wird (Komponenten reichen ihren ``useState`` durch). */
    istZu(gruppe, zu = this.state.zu) {
        return zu.includes(gruppenSchluessel(gruppe));
    }

    zuUmschalten(gruppe) {
        const schluessel = gruppenSchluessel(gruppe);
        this.state.zu = this.state.zu.includes(schluessel)
            ? this.state.zu.filter((s) => s !== schluessel)
            : [...this.state.zu, schluessel];
        zuSchreiben(this.state.zu);
    }

    // --- Status der Kollegen -----------------------------------------------------------------

    /** Team-Eintrag des Kollegen, nur mit Team-Freigabe; sonst ``null`` (neutral, kein „frei“). */
    statusVon(eintrag, team = this.state.team) {
        if (eintrag.art !== "kollege" || !eintrag.kollege_user_id || !team.aktiv) {
            return null;
        }
        return team.kollegen[eintrag.kollege_user_id] || null;
    }

    /**
     * Heranholen: nur mit Team-Freigabe (der Kollege klingelt nachweislich) und Präfix der Anlage.
     * ``team`` und ``telefonState`` lesen Komponenten über ihren eigenen ``useState``.
     */
    heranholbar(eintrag, team = this.state.team, telefonState = this.telefon?.state) {
        const kollege = this.statusVon(eintrag, team);
        const praefix = team.praefix;
        return Boolean(
            ["verbunden", "anderer_tab"].includes(telefonState?.status) &&
                kollege?.status === "klingelt" &&
                praefix &&
                eintrag.nebenstelle &&
                waehlbar(praefix + eintrag.nebenstelle)
        );
    }

    /** Ein abgemeldeter Kollege lässt sich wie im Team-Reiter nicht anrufen. */
    gesperrt(eintrag, team = this.state.team) {
        return !eintrag.gueltig || !eintrag.ziel || this.statusVon(eintrag, team)?.status === "abgemeldet";
    }

    // --- Klick ----------------------------------------------------------------------------

    /**
     * Klick auf einen Favoriten. Ohne Gespräch wird gewählt (ein klingelnder Kollege mit
     * Heranholen: herangeholt). Im Gespräch wird übergeben, mit Rückfrage, wenn eingestellt und
     * von der Anlage erlaubt, sonst direkt. Beim Verbinden und in der Konferenz gibt es nur einen Hinweis.
     *
     * @returns {Promise<string>} was geschah: ``ungueltig``, ``gesperrt``, ``waehlen``,
     *     ``heranholen``, ``uebergeben``, ``rueckfrage`` oder ``bei_annahme``
     */
    async klicken(eintrag) {
        const tel = this.telefon;
        if (!tel || this.gesperrt(eintrag)) {
            return "ungueltig";
        }
        const t = tel.state;
        if (t.verbindet || t.konferenz) {
            this.notification.add(_t("Not possible while connecting or in a conference."), { type: "info" });
            return "gesperrt";
        }
        const ziel = String(eintrag.ziel);
        if (t.anruf || t.gehaltener || t.klopfend) {
            return this._uebergeben(tel, ziel);
        }
        if (this.heranholbar(eintrag)) {
            await waehlenMitHinweis(this.env, this.state.team.praefix + eintrag.nebenstelle);
            return "heranholen";
        }
        const datensatz = eintrag.art === "kontakt" && eintrag.partner_id
            ? { resModel: "res.partner", resId: eintrag.partner_id }
            : {};
        await waehlenMitHinweis(this.env, ziel, datensatz);
        return "waehlen";
    }

    async _uebergeben(tel, ziel) {
        const t = tel.state;
        if (t.anruf?.zustand !== "laeuft") {
            this.notification.add(_t("Not possible during this call."), { type: "info" });
            return "gesperrt";
        }
        if (this.state.uebergabe === "bei_annahme") {
            return this._beiAnnahme(tel, ziel);
        }
        const rueckfrage =
            this.state.uebergabe === "rueckfrage" &&
            t.rueckfrageErlaubt !== false &&
            typeof tel.rueckfrage === "function";
        if (rueckfrage && (t.gehaltener || t.klopfend)) {
            this.notification.add(_t("Two lines are already in use."), { type: "info" });
            return "gesperrt";
        }
        const ok = rueckfrage ? await tel.rueckfrage(ziel) : await tel.weiterleiten(ziel);
        if (ok === false) {
            this.notification.add(t.fehler || _t("The action could not be executed."), { type: "danger" });
        }
        return rueckfrage ? "rueckfrage" : "uebergeben";
    }

    /**
     * Übergabe bei Annahme: Rückfrage, die bei Annahme selbst verbindet; nimmt niemand ab, kommt der
     * Anrufer zurück. Ohne Rückfrage der Anlage wird direkt (blind) übergeben, mit Hinweis. Der Klick
     * wartet nicht auf den Ausgang (bis zu 2 Minuten); der Hinweis kommt, sobald er feststeht.
     */
    async _beiAnnahme(tel, ziel) {
        const t = tel.state;
        if (t.rueckfrageErlaubt === false || typeof tel.uebergabeBeiAnnahme !== "function") {
            this.notification.add(
                _t("Transfer on answer is not available for this PBX, transferred directly."),
                { type: "info" }
            );
            const ok = await tel.weiterleiten(ziel);
            if (ok === false) {
                this.notification.add(t.fehler || _t("The action could not be executed."), { type: "danger" });
            }
            return "uebergeben";
        }
        if (t.gehaltener || t.klopfend) {
            this.notification.add(_t("Two lines are already in use."), { type: "info" });
            return "gesperrt";
        }
        tel.uebergabeBeiAnnahme(ziel).then(
            (ergebnis) => {
                if (ergebnis?.selbst) {
                    return;
                }
                this.notification.add(
                    ergebnis?.hinweis || (ergebnis?.ok ? _t("Transferred.") : _t("The action could not be executed.")),
                    { type: ergebnis?.ok ? "success" : "warning" }
                );
            },
            () => this.notification.add(t.fehler || _t("The action could not be executed."), { type: "danger" })
        );
        return "bei_annahme";
    }

    // --- Anlegen ---------------------------------------------------------------------------

    /** Gibt es diesen Kontakt, Kollegen oder diese Nummer schon als eigenen Favoriten? */
    istFavorit(werte) {
        const nummer = (n) => String(n || "").replace(/[^0-9*#+]/g, "");
        return this.eintraege.some(
            (e) =>
                e.id &&
                e.art === werte.art &&
                ((werte.art === "kontakt" && e.partner_id === werte.partner_id) ||
                    (werte.art === "kollege" && e.kollege_user_id === werte.kollege_user_id) ||
                    (werte.art === "nummer" && nummer(e.ziel) === nummer(werte.nummer)))
        );
    }

    /**
     * Legt einen eigenen Favoriten an (``art`` kontakt → ``partner_id``, kollege → ``kollege_user_id``,
     * nummer → ``nummer``); ein vorhandener wird nicht doppelt angelegt.
     *
     * @returns {Promise<boolean>}
     */
    async anlegen(werte, name = "") {
        if (!this.state.geladen) {
            await this.laden();
        }
        if (this.istFavorit(werte)) {
            this.notification.add(_t("%s is already one of your favourites.", name || _t("This entry")), {
                type: "info",
            });
            return false;
        }
        try {
            await this.orm.create("wb.voip.favorit", [werte]);
        } catch (fehler) {
            this.notification.add(fehler?.data?.message || _t("The favourite could not be saved."), {
                type: "danger",
            });
            return false;
        }
        this.notification.add(_t("Added to your favourites."), { type: "success" });
        await this.laden();
        return true;
    }

    /** Übernimmt einen Eintrag einer dynamischen Gruppe als eigenen Favoriten. */
    uebernehmen(eintrag) {
        const werte = { art: eintrag.art, farbe: eintrag.farbe || 0 };
        if (eintrag.art === "kontakt") {
            werte.partner_id = eintrag.partner_id;
        } else if (eintrag.art === "kollege") {
            werte.kollege_user_id = eintrag.kollege_user_id;
        } else {
            werte.nummer = eintrag.ziel;
            werte.name = eintrag.name;
        }
        return this.anlegen(werte, eintrag.name);
    }
}

export const favoritenDienst = {
    dependencies: ["orm", "notification", "wb_voip_telefon"],
    start(env, { orm, notification }) {
        return new FavoritenDienst({ orm, notification, env });
    },
};

registry.category("services").add("wb_voip_favoriten", favoritenDienst);
