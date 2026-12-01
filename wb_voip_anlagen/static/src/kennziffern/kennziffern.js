import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";

import { waehlbar } from "@wb_voip/dienste/telefon_dienst";

/**
 * Wählweg für Anlagen ohne Schnittstelle (Adapter „Kennziffern“).
 *
 * Der Server prüft die Taste (Rechte, Zielprüfung, Gebührenschutz) und liefert in der Antwort von
 * ``wb_voip_taste_schalten`` den Auftrag ``waehlen = {auftrag, nummern}``. Das laufende Softphone
 * wählt jede Nummer als kurzen Anruf über den Prüfanruf des Telefon-Dienstes (kein Anrufdatensatz,
 * kein Protokoll, kein Popup), legt nach der Ansage bzw. spätestens nach ``KENNZIFFER_MAX_MS`` auf und
 * meldet dem Server, wie viele Codes zustande kamen (``wb_voip_waehlauftrag_ergebnis``). Der Server
 * speichert danach den Zustand und verteilt ihn per Bus an alle Tabs.
 *
 * Hinweis für Task 4: Die Tastenleiste liegt bis zu ihrem Umzug noch im ersten Adaptermodul und
 * ruft von dort ``waehlauftragAusfuehren``; danach wird der Import lokal.
 */

/** Höchstdauer eines Code-Anrufs (Ansage abwarten, dann auflegen). */
export const KENNZIFFER_MAX_MS = 10_000;
/** Befehl, mit dem ein Neben-Tab den Auftrag an den Telefon-Tab reicht. */
export const BEFEHL_KENNZIFFERN = "wb_voip_anlagen_kennziffern";
/** Ein Code ist nie eine Rufnummer: beginnt mit * oder #, nur Ziffern, * und #. */
const CODE = /^[*#][0-9*#]{0,63}$/;
const MAX_CODES = 4;
const MAX_AUFTRAG = 64;

/** Prüft einen Auftrag aus Serverantwort oder Tab-Kanal; liefert eine saubere Kopie oder ``null``. */
export function auftragPruefen(waehlen) {
    if (!waehlen || typeof waehlen !== "object") {
        return null;
    }
    const { auftrag, nummern } = waehlen;
    if (typeof auftrag !== "string" || !auftrag || auftrag.length > MAX_AUFTRAG) {
        return null;
    }
    if (!Array.isArray(nummern) || !nummern.length || nummern.length > MAX_CODES) {
        return null;
    }
    if (!nummern.every((nummer) => typeof nummer === "string" && CODE.test(nummer))) {
        return null;
    }
    return { auftrag, nummern: [...nummern] };
}

/**
 * Wählt einen Code als Prüfanruf. Erfolg = die Anlage hat angenommen. Aufgelegt wird, sobald die
 * Anlage nach der Ansage auflegt, sonst nach ``maxMs``. Wirft, wenn der Anruf nicht beginnen kann.
 *
 * @returns {Promise<boolean>}
 */
export async function kennzifferWaehlen(telefon, nummer, { maxMs = KENNZIFFER_MAX_MS } = {}) {
    // Das Telefon wählt die „wählbare“ Form; ändert sie den Code (z. B. eine Fassung, die * und #
    // entfernt), würde aus *72… ein echter Anruf: dann gar nicht wählen
    if (waehlbar(nummer, telefon._waehlOptionen || {}) !== nummer) {
        throw new Error(_t("The phone would change the feature code; it is not dialled."));
    }
    const sitzung = telefon.pruefanrufStarten(nummer);
    const uhr = telefon.uhr;
    let angenommen = false;
    await new Promise((fertig) => {
        const timer = uhr.setTimeout(fertig, maxMs);
        sitzung.on("angenommen", () => {
            angenommen = true;
        });
        sitzung.on("beendet", () => {
            uhr.clearTimeout(timer);
            fertig();
        });
    });
    await telefon.pruefanrufBeenden(sitzung, angenommen);
    return angenommen;
}

/**
 * Wählt alle Codes des Auftrags nacheinander (Abbruch beim ersten Fehlschlag) und meldet das
 * Ergebnis. Liefert den neuen Zustand des Servers.
 */
export async function auftragWaehlen(telefon, orm, auftrag) {
    let gewaehlt = 0;
    for (const nummer of auftrag.nummern) {
        let ok = false;
        try {
            ok = await kennzifferWaehlen(telefon, nummer);
        } catch {
            ok = false; // z. B. Telefon nicht verbunden oder Leitung belegt
        }
        if (!ok) {
            break;
        }
        gewaehlt++;
    }
    return orm.call("res.users", "wb_voip_waehlauftrag_ergebnis", [auftrag.auftrag, gewaehlt]);
}

/**
 * Führt den Auftrag einer Schaltantwort aus: im Telefon-Tab direkt, sonst über den Tab-Kanal im
 * Telefon-Tab. Liefert ``{zustand}`` (Antwort des Servers) oder ``{hinweis}``; ``null`` ohne Auftrag.
 * Läuft der Auftrag im Telefon-Tab, kommt der neue Zustand dort an und per Bus in jeden Tab.
 */
export async function waehlauftragAusfuehren({ telefon, orm }, waehlen) {
    if (!waehlen) {
        return null;
    }
    const auftrag = auftragPruefen(waehlen);
    if (!auftrag) {
        // Unbrauchbarer Auftrag: nichts wählen, beim Server verwerfen (sofern er eine Kennung hat)
        const hinweis = _t("Invalid feature code order.");
        const kennung = waehlen.auftrag;
        if (typeof kennung !== "string" || !kennung || kennung.length > MAX_AUFTRAG) {
            return { hinweis };
        }
        const zustand = await orm.call("res.users", "wb_voip_waehlauftrag_ergebnis", [kennung, 0]);
        return { zustand, hinweis };
    }
    if (telefon.state.halter) {
        return { zustand: await auftragWaehlen(telefon, orm, auftrag) };
    }
    const antwort = await telefon.befehlWeiterreichen(BEFEHL_KENNZIFFERN, auftrag);
    if (antwort?.ok) {
        return {};
    }
    // Kein Telefon-Tab: Auftrag beim Server verwerfen (nichts gewählt), Hinweis zeigen
    const zustand = await orm.call("res.users", "wb_voip_waehlauftrag_ergebnis", [auftrag.auftrag, 0]);
    return { zustand, hinweis: antwort?.hinweis || _t("The phone is not running in any Odoo tab.") };
}

/**
 * Nimmt im Telefon-Tab Aufträge aus Neben-Tabs an (Befehl ``BEFEHL_KENNZIFFERN``): antwortet sofort
 * (der Tab-Kanal wartet nur 5 s) und wählt dann; das Ergebnis meldet dieser Tab dem Server.
 */
export class KennziffernDienst {
    constructor({ telefon, orm }) {
        this.telefon = telefon;
        this.orm = orm;
        this._laeuft = false;
        const vorher = telefon.befehlsAusfuehrer;
        telefon.befehlsAusfuehrer = (befehl, daten) =>
            befehl === BEFEHL_KENNZIFFERN
                ? this.annehmen(daten)
                : vorher
                  ? vorher(befehl, daten)
                  : { ok: false };
    }

    annehmen(daten) {
        const auftrag = auftragPruefen(daten);
        if (!auftrag) {
            return { ok: false, hinweis: _t("Invalid feature code order.") };
        }
        if (this._laeuft || this.telefon.belegt()) {
            return { ok: false, hinweis: _t("Please hang up first.") };
        }
        this._laeuft = true;
        auftragWaehlen(this.telefon, this.orm, auftrag)
            .catch((fehler) => console.debug("wb_voip_anlagen: Kennziffern nicht gemeldet", fehler))
            .finally(() => {
                this._laeuft = false;
            });
        return { ok: true };
    }
}

export const kennziffernDienst = {
    // nach wb_voip_befehle: dessen Ausführer wird umhüllt, nicht ersetzt
    dependencies: ["orm", "wb_voip_telefon", "wb_voip_befehle"],
    start(env, { orm, wb_voip_telefon }) {
        return new KennziffernDienst({ telefon: wb_voip_telefon, orm });
    },
};

registry.category("services").add("wb_voip_anlagen_kennziffern", kennziffernDienst);
