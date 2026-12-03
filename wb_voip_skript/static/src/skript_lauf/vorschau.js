const FASSUNG = "wb.voip.skript.fassung";

/**
 * Testlauf im Editor („Testen“): gleiche Schnittstelle wie der echte Lauf, aber Pfad und Antworten
 * bleiben hier im Browser. Der Server rechnet jeden Schritt nur aus
 * (``wb.voip.skript.fassung.wb_voip_skript_vorschau``) und speichert nichts.
 */
export class VorschauServer {
    constructor(orm, fassungId) {
        this.orm = orm;
        this.fassungId = fassungId;
        this.pfad = [];
        this.antworten = {};
    }

    rufen(schrittId, antworten, knopfId = false, weiter = false) {
        return this.orm.call(FASSUNG, "wb_voip_skript_vorschau", [
            [this.fassungId],
            schrittId,
            antworten,
            knopfId,
            weiter,
        ]);
    }

    /** Antworten des Servers übernehmen, ``kann_zurueck`` aus dem Pfad im Browser. */
    zustand(ergebnis) {
        this.antworten = { ...(ergebnis.vorschau?.antworten || {}) };
        return { ...ergebnis, kann_zurueck: !ergebnis.beendet && this.pfad.length > 1 };
    }

    async starten() {
        const ergebnis = await this.rufen(false, {});
        this.pfad = [ergebnis.schritt.id];
        return this.zustand(ergebnis);
    }

    async weiter(lauf, antworten, knopfId) {
        const ergebnis = await this.rufen(
            lauf.schritt.id,
            { ...this.antworten, ...antworten },
            knopfId || false,
            true
        );
        if (!ergebnis.beendet) {
            this.pfad.push(ergebnis.schritt.id);
        }
        return this.zustand(ergebnis);
    }

    /** Wie beim echten Lauf: Antworten des verlassenen Schritts verfallen (nach Rückfrage). */
    async zurueck(lauf, bestaetigt) {
        if (this.pfad.length < 2) {
            return null;
        }
        const verlassen = this.pfad.at(-1);
        const nochImPfad = this.pfad.slice(0, -1).includes(verlassen);
        const keys = nochImPfad
            ? []
            : (lauf.schritt.fragen || []).map((f) => f.key).filter((key) => key in this.antworten);
        if (keys.length && !bestaetigt) {
            return { rueckfrage: keys };
        }
        const antworten = { ...this.antworten };
        for (const key of keys) {
            delete antworten[key];
        }
        const ergebnis = await this.rufen(this.pfad.at(-2), antworten);
        this.pfad.pop();
        return this.zustand(ergebnis);
    }

    async einwand(lauf, einwandId) {
        const einwand = (lauf.einwaende || []).find((e) => e.id === einwandId);
        if (!einwand?.sprung_id || einwand.sprung_id === lauf.schritt.id) {
            // Ohne Sprung bleibt alles, wie es ist
            return { ...lauf };
        }
        const ergebnis = await this.rufen(einwand.sprung_id, this.antworten);
        this.pfad.push(ergebnis.schritt.id);
        return this.zustand(ergebnis);
    }
}
