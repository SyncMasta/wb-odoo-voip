import { afterEach, beforeEach, describe, expect, test } from "@odoo/hoot";
import { click } from "@odoo/hoot-dom";
import { animationFrame } from "@odoo/hoot-mock";
import { mockService, mountWithCleanup, onRpc, patchWithCleanup } from "@web/../tests/web_test_helpers";
import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import { translatedTerms, translationLoaded } from "@web/core/l10n/translation";
import { session } from "@web/session";

import { TelefonDienst } from "@wb_voip/dienste/telefon_dienst";
import { Softphone } from "@wb_voip/softphone/softphone";

import {
    FakeAgentFabrik,
    FakeKanalNetz,
    FakeKlaenge,
    FakeOrm,
    FakeSperren,
    FakeUhr,
} from "./sip_fake";

describe.current.tags("desktop");

defineMailModels();

let uebersetzungVorher;
beforeEach(() => {
    uebersetzungVorher = translatedTerms[translationLoaded];
    translatedTerms[translationLoaded] = true;
});
afterEach(() => {
    translatedTerms[translationLoaded] = uebersetzungVorher;
});

/** Verbundener Telefon-Dienst mit Fakes (wie in zweite_leitung.test.js). */
async function verbunden() {
    const uhr = new FakeUhr();
    const fabrik = new FakeAgentFabrik(uhr);
    const orm = new FakeOrm();
    orm.antworten["wb.voip.anruf.wb_voip_beendet"] = (args) => ({
        id: args[0][0],
        zustand: "beendet",
        protokoll_id: false,
    });
    const dienst = new TelefonDienst({
        orm,
        sperren: new FakeSperren(),
        kanal: new FakeKanalNetz().kanal(),
        uhr,
        tabId: "tab-uebergabe",
        agentFabrik: fabrik.fabrik,
        klaenge: new FakeKlaenge(),
    });
    dienst.start();
    await uhr.vorspulen(0);
    expect(dienst.state.status).toBe("verbunden");
    return { dienst, uhr, fabrik, orm, agent: fabrik.letzterAgent };
}

/** Laufendes Gespräch (ausgehend, angenommen) mit der fiktiven Nummer des Anrufers. */
async function imGespraech(welt, nummer = "+49 30 23125 100") {
    await welt.dienst.waehlen(nummer);
    const sitzung = welt.agent.invites.at(-1);
    sitzung.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(0);
    expect(welt.dienst.state.anruf.zustand).toBe("laeuft");
    return sitzung;
}

/** Startet die Übergabe bei Annahme; ``ergebnis`` wird erfüllt, sobald sie entschieden ist. */
async function uebergabeStarten(welt, nummer = "+49 30 23125 101", optionen) {
    const erste = await imGespraech(welt);
    const holder = { ergebnis: null };
    const versprechen = welt.dienst.uebergabeBeiAnnahme(nummer, optionen).then((e) => (holder.ergebnis = e));
    await welt.uhr.vorspulen(0);
    const zweite = welt.agent.invites.at(-1);
    return { erste, zweite, holder, versprechen };
}

test("Person 2 nimmt an: sofort verbunden, Anrufer und Rückfrage enden", async () => {
    const welt = await verbunden();
    const { erste, zweite, holder, versprechen } = await uebergabeStarten(welt);
    // während des Wartens: Gespräch gehalten, Rückfrage klingelt, Wartezustand sichtbar
    expect(erste.hat("hold")).toHaveLength(1);
    expect(welt.dienst.state.uebergabeWartet.nummer).toBe("+49 30 23125 101");
    expect(welt.dienst.state.uebergabeWartet.bis).toBe(welt.uhr.jetzt() + 20_000);
    expect(erste.hat("refer")).toHaveLength(0);
    zweite.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(0);
    await versprechen;
    expect(holder.ergebnis.ok).toBe(true);
    expect(holder.ergebnis.hinweis).toBe("Transferred.");
    expect(erste.hat("refer")).toHaveLength(1);
    expect(erste.hat("refer")[0][1]).toBe(zweite);
    expect(welt.dienst.state.uebergabeWartet).toBe(null);
    expect(welt.dienst.state.anruf).toBe(null);
    expect(welt.dienst.state.gehaltener).toBe(null);
    welt.dienst.stop();
});

test("Zeitablauf: Rückfrage beendet, Anrufer kommt zurück", async () => {
    const welt = await verbunden();
    const { erste, zweite, holder, versprechen } = await uebergabeStarten(welt);
    await welt.uhr.vorspulen(19_000);
    expect(holder.ergebnis).toBe(null);
    await welt.uhr.vorspulen(1000);
    await versprechen;
    expect(holder.ergebnis.ok).toBe(false);
    expect(holder.ergebnis.hinweis).toBe("+49 30 23125 101 did not answer, the call is back with you.");
    expect(zweite.hat("cancel")).toHaveLength(1);
    expect(erste.hat("unhold")).toHaveLength(1);
    expect(welt.dienst.state.anruf.nummer).toBe("+49 30 23125 100");
    expect(welt.dienst.state.anruf.gehalten).toBe(false);
    expect(welt.dienst.state.gehaltener).toBe(null);
    expect(welt.dienst.state.uebergabeWartet).toBe(null);
    expect(erste.hat("refer")).toHaveLength(0);
    welt.dienst.stop();
});

test("Wartezeit kommt aus der Einstellung des Benutzers (5 bis 120 s, sonst 20 s)", async () => {
    patchWithCleanup(session, { wb_voip_uebergabe_wartezeit: 7 });
    const welt = await verbunden();
    expect(welt.dienst.uebergabeWartezeitMs).toBe(7000);
    session.wb_voip_uebergabe_wartezeit = 1;
    expect(welt.dienst.uebergabeWartezeitMs).toBe(5000);
    session.wb_voip_uebergabe_wartezeit = 999;
    expect(welt.dienst.uebergabeWartezeitMs).toBe(120_000);
    session.wb_voip_uebergabe_wartezeit = undefined;
    expect(welt.dienst.uebergabeWartezeitMs).toBe(20_000);
    session.wb_voip_uebergabe_wartezeit = 7;
    const { holder, versprechen } = await uebergabeStarten(welt);
    await welt.uhr.vorspulen(6900);
    expect(holder.ergebnis).toBe(null);
    await welt.uhr.vorspulen(100);
    await versprechen;
    expect(holder.ergebnis.ok).toBe(false);
    welt.dienst.stop();
});

for (const [name, grund] of [
    ["besetzt", "486"],
    ["abgelehnt", "603"],
    ["Fehler", "503"],
]) {
    test(`Person 2 ${name}: Anrufer kommt zurück, ohne die Wartezeit abzuwarten`, async () => {
        const welt = await verbunden();
        const { erste, zweite, holder, versprechen } = await uebergabeStarten(welt);
        zweite.gegenstelleLegtAuf(grund);
        await welt.uhr.vorspulen(0);
        await versprechen;
        expect(holder.ergebnis.ok).toBe(false);
        expect(holder.ergebnis.hinweis).toMatch(/did not answer, the call is back with you/);
        expect(erste.hat("unhold")).toHaveLength(1);
        expect(welt.dienst.state.anruf.nummer).toBe("+49 30 23125 100");
        expect(welt.dienst.state.uebergabeWartet).toBe(null);
        // der Zeitgeber ist weg: nichts passiert nach Ablauf der Wartezeit
        await welt.uhr.vorspulen(30_000);
        expect(erste.hat("unhold")).toHaveLength(1);
        expect(zweite.hat("cancel")).toHaveLength(0);
        welt.dienst.stop();
    });
}

test("Verbinden scheitert: Rückfrage beendet, Anrufer kommt zurück", async () => {
    const welt = await verbunden();
    const erste = await imGespraech(welt);
    erste.refer = () => Promise.reject(new Error("REFER abgelehnt"));
    const holder = { ergebnis: null };
    const versprechen = welt.dienst
        .uebergabeBeiAnnahme("+49 30 23125 101")
        .then((e) => (holder.ergebnis = e));
    await welt.uhr.vorspulen(0);
    const zweite = welt.agent.invites.at(-1);
    zweite.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(0);
    await versprechen;
    expect(holder.ergebnis.ok).toBe(false);
    expect(holder.ergebnis.hinweis).toBe("Transfer to +49 30 23125 101 failed, the call is back with you.");
    expect(zweite.hat("bye")).toHaveLength(1);
    expect(erste.hat("unhold")).toHaveLength(1);
    expect(welt.dienst.state.anruf.nummer).toBe("+49 30 23125 100");
    expect(welt.dienst.state.verbindet).toBe(false);
    expect(welt.dienst.state.uebergabeWartet).toBe(null);
    welt.dienst.stop();
});

test("Abbrechen durch den Benutzer holt den Anrufer zurück", async () => {
    const welt = await verbunden();
    const { erste, zweite, holder, versprechen } = await uebergabeStarten(welt);
    expect(await welt.dienst.uebergabeAbbrechen()).toBe(true);
    await versprechen;
    expect(holder.ergebnis.ok).toBe(false);
    expect(holder.ergebnis.hinweis).toBe("Transfer cancelled, the call is back with you.");
    expect(zweite.hat("cancel")).toHaveLength(1);
    expect(erste.hat("unhold")).toHaveLength(1);
    expect(welt.dienst.state.anruf.nummer).toBe("+49 30 23125 100");
    // ohne Übergabe gibt es nichts mehr abzubrechen
    expect(await welt.dienst.uebergabeAbbrechen()).toBe(false);
    welt.dienst.stop();
});

test("Auflegen während des Wartens wirkt wie Abbrechen", async () => {
    const welt = await verbunden();
    const { erste, zweite, holder, versprechen } = await uebergabeStarten(welt);
    await welt.dienst.auflegen();
    await versprechen;
    expect(holder.ergebnis.ok).toBe(false);
    expect(holder.ergebnis.hinweis).toBe("Transfer cancelled, the call is back with you.");
    expect(zweite.hat("cancel")).toHaveLength(1);
    expect(erste.hat("unhold")).toHaveLength(1);
    expect(welt.dienst.state.anruf.nummer).toBe("+49 30 23125 100");
    expect(welt.dienst.state.uebergabeWartet).toBe(null);
    welt.dienst.stop();
});

test("Person 2 lehnt mit 487 ab: „did not answer“, nicht „cancelled“", async () => {
    const welt = await verbunden();
    const { erste, zweite, holder, versprechen } = await uebergabeStarten(welt);
    zweite.gegenstelleLegtAuf("487");
    await welt.uhr.vorspulen(0);
    await versprechen;
    expect(holder.ergebnis.hinweis).toBe("+49 30 23125 101 did not answer, the call is back with you.");
    expect(erste.hat("unhold")).toHaveLength(1);
    welt.dienst.stop();
});

test("Person 2 nimmt ab, während das CANCEL unterwegs ist: zusätzlich BYE, nichts bleibt verbunden", async () => {
    const welt = await verbunden();
    const { erste, zweite, holder, versprechen } = await uebergabeStarten(welt);
    zweite.cancel = function () {
        this._merke("cancel");
        this.gegenstelleNimmtAn(); // 200 OK kreuzt sich mit dem CANCEL
        return Promise.resolve();
    };
    await welt.uhr.vorspulen(20_000); // Zeitablauf
    await versprechen;
    expect(holder.ergebnis.ok).toBe(false);
    expect(zweite.hat("cancel")).toHaveLength(1);
    expect(zweite.hat("bye")).toHaveLength(1);
    expect(erste.hat("refer")).toHaveLength(0);
    expect(erste.hat("unhold")).toHaveLength(1);
    expect(welt.dienst.state.anruf.nummer).toBe("+49 30 23125 100");
    welt.dienst.stop();
});

test("Anrufer legt auf und Person 2 nimmt im selben Zug ab: die Rückfrage wird mit BYE beendet", async () => {
    const welt = await verbunden();
    const { erste, zweite, holder, versprechen } = await uebergabeStarten(welt);
    erste.gegenstelleLegtAuf();
    zweite.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(0);
    await versprechen;
    expect(holder.ergebnis.hinweis).toMatch(/caller has hung up/);
    expect(zweite.hat("bye")).toHaveLength(1);
    expect(zweite.hat("cancel")).toHaveLength(0);
    expect(erste.hat("refer")).toHaveLength(0);
    expect(welt.dienst.state.anruf).toBe(null);
    welt.dienst.stop();
});

test("Anrufer legt während des Wartens auf: Rückfrage wird beendet, nichts hängt", async () => {
    const welt = await verbunden();
    const { erste, zweite, holder, versprechen } = await uebergabeStarten(welt);
    erste.gegenstelleLegtAuf();
    await welt.uhr.vorspulen(0);
    await versprechen;
    expect(holder.ergebnis.ok).toBe(false);
    expect(holder.ergebnis.hinweis).toMatch(/caller has hung up/);
    expect(zweite.hat("cancel")).toHaveLength(1);
    expect(welt.dienst.state.anruf).toBe(null);
    expect(welt.dienst.state.gehaltener).toBe(null);
    expect(erste.hat("unhold")).toHaveLength(0);
    welt.dienst.stop();
});

test("„Erst selbst sprechen“: normale Rückfrage, nichts wird automatisch verbunden", async () => {
    const welt = await verbunden();
    const { erste, zweite, holder, versprechen } = await uebergabeStarten(welt);
    expect(welt.dienst.uebergabeSelbstSprechen()).toBe(true);
    await versprechen;
    expect(holder.ergebnis).toEqual({ ok: false, selbst: true });
    expect(welt.dienst.state.uebergabeWartet).toBe(null);
    // nach der Annahme und nach der Wartezeit bleibt die Rückfrage stehen
    zweite.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(60_000);
    expect(erste.hat("refer")).toHaveLength(0);
    expect(zweite.hat("cancel")).toHaveLength(0);
    expect(welt.dienst.state.anruf.nummer).toBe("+49 30 23125 101");
    expect(welt.dienst.state.gehaltener.nummer).toBe("+49 30 23125 100");
    // der Benutzer verbindet selbst
    expect(await welt.dienst.verbinden()).toBe(true);
    expect(erste.hat("refer")).toHaveLength(1);
    welt.dienst.stop();
});

test("Ohne Rückfrage der Anlage geschieht nichts und der Hinweis kommt zurück", async () => {
    const welt = await verbunden();
    const erste = await imGespraech(welt);
    welt.dienst.rueckfrageErlaubt = false;
    const ergebnis = await welt.dienst.uebergabeBeiAnnahme("+49 30 23125 101");
    expect(ergebnis.ok).toBe(false);
    expect(ergebnis.hinweis).toBe("Transfer on answer is not available for this PBX.");
    expect(welt.agent.invites).toHaveLength(1);
    expect(erste.hat("hold")).toHaveLength(0);
    expect(welt.dienst.state.uebergabeWartet).toBe(null);
    expect(welt.dienst.state.anruf.gehalten).toBe(false);
    welt.dienst.stop();
});

test("Zweite Übergabe während des Wartens wird abgewiesen", async () => {
    const welt = await verbunden();
    const { holder, versprechen } = await uebergabeStarten(welt);
    const zweiter = await welt.dienst.uebergabeBeiAnnahme("+49 30 23125 102");
    expect(zweiter.ok).toBe(false);
    expect(welt.agent.invites).toHaveLength(2);
    await welt.dienst.uebergabeAbbrechen();
    await versprechen;
    expect(holder.ergebnis.ok).toBe(false);
    welt.dienst.stop();
});

test("Dritter Anruf während des Wartens wird abgewiesen (480) und stört das Zurückholen nicht", async () => {
    const welt = await verbunden();
    const { erste, holder, versprechen } = await uebergabeStarten(welt);
    // zwei Leitungen belegt: es gibt keinen Anklopfplatz, der Anruf wird wie sonst mit 480 abgewiesen
    const dritte = welt.agent.eingehend("+49 30 23125 199");
    await welt.uhr.vorspulen(0);
    expect(dritte.hat("reject")).toHaveLength(1);
    expect(dritte.hat("reject")[0][1]).toEqual({ statusCode: 480 });
    expect(welt.dienst.state.klopfend).toBe(null);
    await welt.uhr.vorspulen(20_000);
    await versprechen;
    expect(holder.ergebnis.ok).toBe(false);
    expect(erste.hat("unhold")).toHaveLength(1);
    expect(welt.dienst.state.anruf.nummer).toBe("+49 30 23125 100");
    expect(welt.dienst.state.klopfend).toBe(null);
    welt.dienst.stop();
});

test("Dienst hält an: wartende Übergabe wird verworfen, nichts bleibt hängen", async () => {
    const welt = await verbunden();
    const { holder, versprechen } = await uebergabeStarten(welt);
    welt.dienst.stop();
    await welt.uhr.vorspulen(0);
    await versprechen;
    expect(holder.ergebnis.ok).toBe(false);
    expect(welt.dienst.state.uebergabeWartet).toBe(null);
    await welt.uhr.vorspulen(60_000);
});

test("Der Ausgang bleibt kurz als Hinweis stehen und verfällt dann", async () => {
    const welt = await verbunden();
    const { versprechen } = await uebergabeStarten(welt);
    await welt.dienst.uebergabeAbbrechen();
    await versprechen;
    expect(welt.dienst.state.uebergabeHinweis).toMatch(/call is back with you/);
    await welt.uhr.vorspulen(8000);
    expect(welt.dienst.state.uebergabeHinweis).toBe(null);
    welt.dienst.stop();
});

// --- Anrufansicht -------------------------------------------------------------------------

async function ansicht() {
    const welt = await verbunden();
    onRpc("res.users", "wb_voip_team", () => ({ heranholen_praefix: false, kollegen: [] }));
    onRpc("wb.voip.anruf", "wb_voip_aktionen", () => []);
    mockService("wb_voip_telefon", () => welt.dienst);
    await mountWithCleanup(Softphone);
    return welt;
}

test("Anrufansicht: Warten zeigt Knöpfe mit Beschriftung und eine ruhige Ansage", async () => {
    const welt = await ansicht();
    const { versprechen } = await uebergabeStarten(welt);
    await animationFrame();
    expect(".o_wb_voip_uebergabe_wartet").toHaveCount(1);
    expect("button.o_wb_voip_uebergabe_selbst").toHaveAttribute("aria-label", "Talk first");
    expect("button.o_wb_voip_uebergabe_abbrechen").toHaveAttribute("aria-label", "Cancel transfer");
    // die Ansage ist eine Live-Region, die nur Beginn und Ausgang trägt, nicht den Countdown
    expect(".o_wb_voip_uebergabe_ansage").toHaveAttribute("aria-live", "polite");
    expect(".o_wb_voip_uebergabe_ansage").toHaveText("Waiting for +49 30 23125 101 to answer.");
    expect(".o_wb_voip_uebergabe_text").toHaveAttribute("aria-hidden", "true");
    expect(".o_wb_voip_uebergabe_rest").toHaveText("20 s");
    await welt.uhr.vorspulen(5000);
    await animationFrame();
    expect(".o_wb_voip_uebergabe_ansage").toHaveText("Waiting for +49 30 23125 101 to answer.");
    await click(".o_wb_voip_uebergabe_abbrechen");
    await animationFrame();
    await versprechen;
    expect(".o_wb_voip_uebergabe_wartet").toHaveCount(0);
    expect(".o_wb_voip_uebergabe_ansage").toHaveText("Transfer cancelled, the call is back with you.");
    welt.dienst.stop();
});

test("Gelungene Übergabe: Ausgang bleibt sicht- und hörbar, obwohl die Anrufansicht verschwindet", async () => {
    const welt = await ansicht();
    const { zweite, versprechen } = await uebergabeStarten(welt);
    await animationFrame();
    zweite.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(0);
    await versprechen;
    await animationFrame();
    expect(".o_wb_voip_anrufansicht").toHaveCount(0);
    expect(".o_wb_voip_uebergabe_ansage").toHaveText("Transferred.");
    expect(".o_wb_voip_uebergabe_ansage").toHaveAttribute("aria-live", "polite");
    expect(".o_wb_voip_uebergabe_hinweis").toHaveText("Transferred.");
    await welt.uhr.vorspulen(8000);
    await animationFrame();
    expect(".o_wb_voip_uebergabe_hinweis").toHaveCount(0);
    expect(".o_wb_voip_uebergabe_ansage").toHaveText("");
    welt.dienst.stop();
});

test("Anrufansicht: „Talk first“ beendet das Warten und lässt die Rückfrage stehen", async () => {
    const welt = await ansicht();
    const { erste, zweite, versprechen } = await uebergabeStarten(welt);
    await animationFrame();
    await click(".o_wb_voip_uebergabe_selbst");
    await animationFrame();
    await versprechen;
    expect(".o_wb_voip_uebergabe_wartet").toHaveCount(0);
    zweite.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(30_000);
    expect(erste.hat("refer")).toHaveLength(0);
    welt.dienst.stop();
});
