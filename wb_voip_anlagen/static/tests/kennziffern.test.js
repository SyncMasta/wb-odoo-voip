import { afterEach, beforeEach, describe, expect, test } from "@odoo/hoot";
import { translatedTerms, translationLoaded } from "@web/core/l10n/translation";

import { TelefonDienst } from "@wb_voip/dienste/telefon_dienst";
import {
    FakeAgentFabrik,
    FakeKanalNetz,
    FakeKlaenge,
    FakeOrm,
    FakeSperren,
    FakeUhr,
} from "@wb_voip/../tests/sip_fake";
import {
    auftragPruefen,
    BEFEHL_KENNZIFFERN,
    KENNZIFFER_MAX_MS,
    KennziffernDienst,
    kennzifferWaehlen,
    waehlauftragAusfuehren,
} from "@wb_voip_anlagen/kennziffern/kennziffern";

describe.current.tags("headless");

let uebersetzungVorher;
beforeEach(() => {
    uebersetzungVorher = translatedTerms[translationLoaded];
    translatedTerms[translationLoaded] = true;
});
afterEach(() => {
    translatedTerms[translationLoaded] = uebersetzungVorher;
});

const ZUSTAND = { verfuegbar: true, fehler: false, tasten: [], hinweis: "Not confirmed by the PBX" };
const AUFTRAG = { auftrag: "k1", nummern: ["*79", "*7200493023125100"] };

function umgebung() {
    const uhr = new FakeUhr();
    const welt = {
        uhr,
        sperren: new FakeSperren(),
        netz: new FakeKanalNetz(),
        fabrik: new FakeAgentFabrik(uhr),
        orm: new FakeOrm(),
        dienste: [],
    };
    welt.orm.antworten["res.users.wb_voip_waehlauftrag_ergebnis"] = () => ({ ...ZUSTAND });
    welt.dienst = (tabId) => {
        const dienst = new TelefonDienst({
            orm: welt.orm,
            sperren: welt.sperren,
            kanal: welt.netz.kanal(),
            uhr,
            tabId,
            agentFabrik: welt.fabrik.fabrik,
            klaenge: new FakeKlaenge(),
        });
        welt.dienste.push(dienst);
        return dienst;
    };
    welt.aufraeumen = () => welt.dienste.forEach((d) => d.stop());
    welt.ergebnisse = () =>
        welt.orm.aufrufe.filter((a) => a.methode === "wb_voip_waehlauftrag_ergebnis").map((a) => a.args);
    return welt;
}

async function verbunden(welt, tabId = "tab-1") {
    const dienst = welt.dienst(tabId);
    dienst.start();
    await welt.uhr.vorspulen(0);
    expect(dienst.state.status).toBe("verbunden");
    return dienst;
}

/** Nimmt den letzten Code-Anruf an und legt nach der Ansage auf (wie Asterisk bei *72/*79). */
async function codeAngenommen(welt) {
    const sitzung = welt.fabrik.letzterAgent.invites.at(-1);
    sitzung.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(2000);
    sitzung.gegenstelleLegtAuf("bye");
    await welt.uhr.vorspulen(0);
    return sitzung;
}

test("auftragPruefen: nur Codes mit * oder # am Anfang, höchstens vier", () => {
    expect(auftragPruefen(AUFTRAG)).toEqual(AUFTRAG);
    expect(auftragPruefen({ auftrag: "k", nummern: ["0900123456"] })).toBe(null);
    expect(auftragPruefen({ auftrag: "k", nummern: ["*72abc"] })).toBe(null);
    expect(auftragPruefen({ auftrag: "k", nummern: ["*1", "*2", "*3", "*4", "*5"] })).toBe(null);
    expect(auftragPruefen({ auftrag: "", nummern: ["*72"] })).toBe(null);
    expect(auftragPruefen({ auftrag: "k", nummern: [] })).toBe(null);
    expect(auftragPruefen(null)).toBe(null);
});

test("Telefon-Tab wählt die Codes nacheinander, legt auf und erzeugt kein Protokoll", async () => {
    const welt = umgebung();
    const telefon = await verbunden(welt);
    const laeuft = waehlauftragAusfuehren({ telefon, orm: welt.orm }, AUFTRAG);
    await welt.uhr.vorspulen(0);
    const agent = welt.fabrik.letzterAgent;
    expect(agent.invites.map((s) => s.ziel)).toEqual(["*79"]);
    // während des Code-Anrufs ist das Telefon belegt, aber ohne Anruf in der Anzeige
    expect(telefon.belegt()).toBe(true);
    expect(telefon.state.anruf).toBe(null);
    await codeAngenommen(welt);
    expect(agent.invites.map((s) => s.ziel)).toEqual(["*79", "*7200493023125100"]);
    await codeAngenommen(welt);
    const ergebnis = await laeuft;
    expect(ergebnis.zustand.hinweis).toBe("Not confirmed by the PBX");
    expect(welt.ergebnisse()).toEqual([["k1", 2]]);
    // kein Anrufdatensatz, kein Protokoll
    expect(welt.orm.zaehle("wb_voip_beginnen")).toBe(0);
    expect(welt.orm.zaehle("wb_voip_beendet")).toBe(0);
    expect(telefon.belegt()).toBe(false);
    welt.aufraeumen();
});

test("Anlage legt nicht auf: nach 10 s auflegen (BYE), Code zählt", async () => {
    const welt = umgebung();
    const telefon = await verbunden(welt);
    const laeuft = waehlauftragAusfuehren({ telefon, orm: welt.orm }, { auftrag: "k2", nummern: ["*78"] });
    await welt.uhr.vorspulen(0);
    const sitzung = welt.fabrik.letzterAgent.invites[0];
    sitzung.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(KENNZIFFER_MAX_MS - 1);
    expect(sitzung.hat("bye")).toHaveLength(0);
    await welt.uhr.vorspulen(1);
    expect(sitzung.hat("bye")).toHaveLength(1);
    await laeuft;
    expect(welt.ergebnisse()).toEqual([["k2", 1]]);
    welt.aufraeumen();
});

test("Code kommt nicht zustande: Fehler melden, folgende Codes nicht wählen", async () => {
    const welt = umgebung();
    const telefon = await verbunden(welt);
    const laeuft = waehlauftragAusfuehren({ telefon, orm: welt.orm }, AUFTRAG);
    await welt.uhr.vorspulen(0);
    const agent = welt.fabrik.letzterAgent;
    agent.invites[0].gegenstelleLegtAuf("404");
    await laeuft;
    expect(agent.invites).toHaveLength(1);
    expect(welt.ergebnisse()).toEqual([["k1", 0]]);
    welt.aufraeumen();
});

test("Code klingelt nur: nach 10 s abbrechen (CANCEL), zählt nicht", async () => {
    const welt = umgebung();
    const telefon = await verbunden(welt);
    const laeuft = waehlauftragAusfuehren({ telefon, orm: welt.orm }, AUFTRAG);
    await welt.uhr.vorspulen(0);
    const sitzung = welt.fabrik.letzterAgent.invites[0];
    sitzung.fortschritt(180);
    await welt.uhr.vorspulen(KENNZIFFER_MAX_MS);
    expect(sitzung.hat("cancel")).toHaveLength(1);
    await laeuft;
    expect(welt.ergebnisse()).toEqual([["k1", 0]]);
    welt.aufraeumen();
});

test("Leitung belegt: nichts wählen, Fehlschlag melden", async () => {
    const welt = umgebung();
    const telefon = await verbunden(welt);
    telefon.waehlen("+49 30 23125 200");
    await welt.uhr.vorspulen(0);
    const ergebnis = await waehlauftragAusfuehren({ telefon, orm: welt.orm }, AUFTRAG);
    expect(welt.fabrik.letzterAgent.invites).toHaveLength(1);
    expect(welt.ergebnisse()).toEqual([["k1", 0]]);
    expect(ergebnis.zustand).toEqual(ZUSTAND);
    welt.aufraeumen();
});

test("Neben-Tab reicht den Auftrag an den Telefon-Tab, der wählt und meldet", async () => {
    const welt = umgebung();
    const halter = await verbunden(welt, "tab-1");
    new KennziffernDienst({ telefon: halter, orm: welt.orm });
    const neben = welt.dienst("tab-2");
    neben.start();
    await welt.uhr.vorspulen(0);
    expect(neben.state.status).toBe("anderer_tab");
    const laeuft = waehlauftragAusfuehren({ telefon: neben, orm: welt.orm }, { auftrag: "k3", nummern: ["*73"] });
    await welt.uhr.vorspulen(0);
    // der Neben-Tab bekommt sofort „angenommen“, gewählt wird im Telefon-Tab
    expect(await laeuft).toEqual({});
    const agent = welt.fabrik.letzterAgent;
    expect(agent.invites.map((s) => s.ziel)).toEqual(["*73"]);
    await codeAngenommen(welt);
    await welt.uhr.vorspulen(0);
    expect(welt.ergebnisse()).toEqual([["k3", 1]]);
    expect(welt.orm.zaehle("wb_voip_beginnen")).toBe(0);
    welt.aufraeumen();
});

test("Telefon-Tab lehnt ungültige Aufträge ab und reicht andere Befehle weiter", async () => {
    const welt = umgebung();
    const halter = await verbunden(welt, "tab-1");
    const andere = [];
    halter.befehlsAusfuehrer = (befehl) => {
        andere.push(befehl);
        return { ok: true };
    };
    const dienst = new KennziffernDienst({ telefon: halter, orm: welt.orm });
    expect(halter.befehlsAusfuehrer(BEFEHL_KENNZIFFERN, { auftrag: "k", nummern: ["0900123"] }).ok).toBe(
        false
    );
    expect(halter.befehlsAusfuehrer("auflegen", {})).toEqual({ ok: true });
    expect(andere).toEqual(["auflegen"]);
    expect(dienst.annehmen(AUFTRAG).ok).toBe(true);
    // ein zweiter Auftrag, solange der erste wählt
    expect(dienst.annehmen(AUFTRAG).ok).toBe(false);
    await welt.uhr.vorspulen(KENNZIFFER_MAX_MS * 3);
    welt.aufraeumen();
});

test("Kein Telefon-Tab: Auftrag verwerfen, Hinweis zeigen", async () => {
    const welt = umgebung();
    const neben = welt.dienst("tab-2");
    // Neben-Tab ohne Halter: niemand antwortet auf „wer_haelt“
    neben._istHalter = false;
    const laeuft = waehlauftragAusfuehren({ telefon: neben, orm: welt.orm }, AUFTRAG);
    await welt.uhr.vorspulen(2000);
    const ergebnis = await laeuft;
    expect(ergebnis.hinweis).toBe("The phone is not running in any Odoo tab.");
    expect(welt.ergebnisse()).toEqual([["k1", 0]]);
    welt.aufraeumen();
});

test("Ungültiger Auftrag aus der Serverantwort: nichts wählen, beim Server verwerfen, Hinweis", async () => {
    const welt = umgebung();
    const telefon = await verbunden(welt);
    const ergebnis = await waehlauftragAusfuehren(
        { telefon, orm: welt.orm },
        { auftrag: "k9", nummern: ["0900123456"] }
    );
    expect(welt.fabrik.letzterAgent.invites).toHaveLength(0);
    expect(welt.ergebnisse()).toEqual([["k9", 0]]);
    expect(ergebnis.hinweis).toBe("Invalid feature code order.");
    expect(ergebnis.zustand).toEqual(ZUSTAND);
    // ohne brauchbare Kennung: nur der Hinweis, kein Serveraufruf
    const ohne = await waehlauftragAusfuehren({ telefon, orm: welt.orm }, { nummern: ["*78"] });
    expect(ohne).toEqual({ hinweis: "Invalid feature code order." });
    expect(welt.ergebnisse()).toHaveLength(1);
    welt.aufraeumen();
});

test("kennzifferWaehlen: ändert das Wählformat den Code, wird nicht gewählt", async () => {
    const welt = umgebung();
    const telefon = await verbunden(welt);
    let meldung = null;
    try {
        await kennzifferWaehlen(telefon, "*7 2");
    } catch (fehler) {
        meldung = fehler.message;
    }
    expect(meldung).toBe("The phone would change the feature code; it is not dialled.");
    expect(welt.fabrik.letzterAgent.invites).toHaveLength(0);
    // Wählformat „national“ lässt Codes mit * und # unverändert
    telefon._waehlOptionen = { format: "national", amtsholung: "0", landesvorwahl: "49" };
    const laeuft = kennzifferWaehlen(telefon, "*21*003023125150#");
    await welt.uhr.vorspulen(0);
    expect(welt.fabrik.letzterAgent.invites.map((s) => s.ziel)).toEqual(["*21*003023125150#"]);
    await codeAngenommen(welt);
    expect(await laeuft).toBe(true);
    welt.aufraeumen();
});
