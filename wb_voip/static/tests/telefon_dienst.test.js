import { afterEach, beforeEach, describe, expect, test } from "@odoo/hoot";
import { registry } from "@web/core/registry";
import { translatedTerms, translationLoaded } from "@web/core/l10n/translation";

import { Klaenge } from "@wb_voip/dienste/klaenge";
import { erzeugeAgentFabrik, SipJsAgent, TestAgent } from "@wb_voip/dienste/sip_agent";
import { anruferKennung, nummerFuerProtokoll, TelefonDienst, waehlbar } from "@wb_voip/dienste/telefon_dienst";

import {
    ZUGANG_PROD,
    FakeAgentFabrik,
    FakeKanalNetz,
    FakeKlaenge,
    FakeOrm,
    FakeSperren,
    FakeUhr,
    lizenzFehler,
    userError,
} from "./sip_fake";

describe.current.tags("headless");

// Der Dienst übersetzt seine Texte mit _t; ohne Web-Umgebung gelten sie als geladen (Quelltext)
let uebersetzungVorher;
beforeEach(() => {
    uebersetzungVorher = translatedTerms[translationLoaded];
    translatedTerms[translationLoaded] = true;
});
afterEach(() => {
    translatedTerms[translationLoaded] = uebersetzungVorher;
});

/** Baut eine Testumgebung mit gemeinsamer Sperre, Kanal, Uhr und Agent-Fabrik. */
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
    welt.dienst = (tabId, extra = {}) => {
        const dienst = new TelefonDienst({
            orm: welt.orm,
            sperren: welt.sperren,
            kanal: welt.netz.kanal(),
            uhr,
            tabId,
            agentFabrik: welt.fabrik.fabrik,
            klaenge: new FakeKlaenge(),
            ...extra,
        });
        welt.dienste.push(dienst);
        return dienst;
    };
    welt.aufraeumen = () => welt.dienste.forEach((d) => d.stop());
    return welt;
}

/** Ein verbundener Halter-Dienst. */
async function verbundenerDienst(welt, tabId = "tab-1") {
    const dienst = welt.dienst(tabId);
    dienst.start();
    await welt.uhr.vorspulen(0);
    expect(dienst.state.status).toBe("verbunden");
    return dienst;
}

test("waehlbar: + wird 00, sonst nur Ziffern, * und #", () => {
    expect(waehlbar("+49 170 1234567")).toBe("00491701234567");
    expect(waehlbar("0170/123-45 67")).toBe("01701234567");
    expect(waehlbar(" *21# ")).toBe("*21#");
    expect(waehlbar("")).toBe("");
    expect(waehlbar(null)).toBe("");
});

test("waehlbar: Wählformat der Anlage", () => {
    const national = { format: "national", landesvorwahl: "49", amtsholung: "0" };
    expect(waehlbar("+49 30 23125 100")).toBe("00493023125100");
    expect(waehlbar("+49 30 23125 100", { format: "00" })).toBe("00493023125100");
    expect(waehlbar("+49 30 23125 100", { format: "e164" })).toBe("+493023125100");
    expect(waehlbar("0170/123-45 67", { format: "e164" })).toBe("01701234567");
    expect(waehlbar("+49 30 23125 100", national)).toBe("003023125100");
    expect(waehlbar("+33 1 23 45", national)).toBe("0003312345");
    expect(waehlbar("030 23125 100", { format: "national", amtsholung: "0" })).toBe("003023125100");
    expect(waehlbar("**1001", { format: "e164" })).toBe("**1001");
    expect(waehlbar("*21#", national)).toBe("*21#");
    expect(waehlbar("101", { format: "national", amtsholung: "0" })).toBe("101");
    expect(waehlbar("1002", national)).toBe("1002");
    expect(waehlbar("0049 30 1", national)).toBe("00049301");
    expect(waehlbar("", national)).toBe("");
    expect(waehlbar("+49 30 23125 100", { format: "national", landesvorwahl: "49" })).toBe("03023125100");
});

test("Dienst ist in der Registry", () => {
    expect(registry.category("services").contains("wb_voip_telefon")).toBe(true);
});

test("nur Halter registriert", async () => {
    const welt = umgebung();
    const eins = welt.dienst("tab-1");
    const zwei = welt.dienst("tab-2");
    eins.start();
    zwei.start();
    await welt.uhr.vorspulen(0);
    expect(welt.fabrik.anzahlRegister).toBe(1);
    expect(eins.state.status).toBe("verbunden");
    expect(zwei.state.status).toBe("anderer_tab");
    welt.aufraeumen();
});

test("state.halter zeigt, welcher Tab das Telefon hält (für Erweiterungen)", async () => {
    const welt = umgebung();
    const eins = welt.dienst("tab-1");
    const zwei = welt.dienst("tab-2");
    expect(eins.state.halter).toBe(false);
    eins.start();
    zwei.start();
    await welt.uhr.vorspulen(0);
    expect(eins.state.halter).toBe(true);
    expect(zwei.state.halter).toBe(false);
    eins.stop();
    expect(eins.state.halter).toBe(false);
    await welt.uhr.vorspulen(5000);
    expect(zwei.state.halter).toBe(true);
    welt.aufraeumen();
});

test("Übernahme nach Schließen", async () => {
    const welt = umgebung();
    const eins = welt.dienst("tab-1");
    const zwei = welt.dienst("tab-2");
    eins.start();
    zwei.start();
    await welt.uhr.vorspulen(0);
    expect(zwei.state.status).toBe("anderer_tab");
    eins.stop();
    await welt.uhr.vorspulen(5000);
    expect(welt.fabrik.anzahlRegister).toBe(2);
    expect(zwei.state.status).toBe("verbunden");
    welt.aufraeumen();
});

test("Wählen aus anderem Tab", async () => {
    const welt = umgebung();
    const eins = welt.dienst("tab-1");
    eins.start();
    await welt.uhr.vorspulen(0);
    const zwei = welt.dienst("tab-2");
    zwei.start();
    await welt.uhr.vorspulen(0);
    expect(zwei.state.status).toBe("anderer_tab");
    await zwei.waehlen("+49 170 1234567", { resModel: "res.partner", resId: 5 });
    await welt.uhr.vorspulen(0);
    const agent = welt.fabrik.agenten[0];
    expect(agent.invites.length).toBe(1);
    expect(agent.invites[0].ziel).toBe("00491701234567");
    // gespeichert wird die Nummer wie eingegeben, mit Datensatz
    const beginnen = welt.orm.letzter("wb_voip_beginnen");
    expect(beginnen.args).toEqual([
        "ausgehend",
        "+49 170 1234567",
        agent.invites[0].callId,
        "res.partner",
        5,
    ]);
    expect(eins.state.anruf.richtung).toBe("ausgehend");
    welt.aufraeumen();
});

test("veraltete Weiterleitung verworfen", async () => {
    const welt = umgebung();
    const eins = await verbundenerDienst(welt);
    const fremd = welt.netz.kanal();
    fremd.postMessage({
        art: "waehlen",
        ziel: "tab-1",
        nummer: "0170 1234567",
        resModel: false,
        resId: false,
        zeit: welt.uhr.jetzt() - 3000,
    });
    // fremdes Ziel
    fremd.postMessage({
        art: "waehlen",
        ziel: "tab-x",
        nummer: "0170 1234567",
        resModel: false,
        resId: false,
        zeit: welt.uhr.jetzt(),
    });
    await welt.uhr.vorspulen(0);
    expect(welt.fabrik.agenten[0].invites.length).toBe(0);
    // frische Nachricht an den Halter wird ausgeführt
    fremd.postMessage({
        art: "waehlen",
        ziel: "tab-1",
        nummer: "0170 1234567",
        resModel: false,
        resId: false,
        zeit: welt.uhr.jetzt() - 1000,
    });
    await welt.uhr.vorspulen(0);
    expect(welt.fabrik.agenten[0].invites.length).toBe(1);
    expect(eins.state.anruf).not.toBe(null);
    welt.aufraeumen();
});

test("Backoff", async () => {
    const welt = umgebung();
    welt.fabrik.registerFehler = true;
    const dienst = welt.dienst("tab-1");
    const start = welt.uhr.jetzt();
    dienst.start();
    await welt.uhr.vorspulen(0);
    expect(dienst.state.status).toBe("getrennt");
    expect(dienst.state.fehler).toInclude("403");
    await welt.uhr.vorspulen(170_000);
    const abstaende = [];
    const zeiten = welt.fabrik.registrierungen.map((t) => t - start);
    for (let i = 1; i < zeiten.length; i++) {
        abstaende.push(zeiten[i] - zeiten[i - 1]);
    }
    // Abstände zwischen den Versuchen: 3 s, 10 s, 30 s, dann jede Minute
    expect(zeiten[0]).toBe(0);
    expect(abstaende).toEqual([3000, 10_000, 30_000, 60_000, 60_000]);
    // alte Agenten werden vor dem nächsten Versuch beendet
    expect(welt.fabrik.agenten.slice(0, -1).every((a) => a.gestoppt)).toBe(true);
    // „Neu verbinden“ setzt den Zähler zurück
    const vorher = welt.fabrik.anzahlRegister;
    await dienst.neuVerbinden();
    await welt.uhr.vorspulen(0);
    expect(welt.fabrik.anzahlRegister).toBe(vorher + 1);
    await welt.uhr.vorspulen(3000);
    expect(welt.fabrik.anzahlRegister).toBe(vorher + 2);
    // Erfolg setzt den Zähler ebenfalls zurück
    welt.fabrik.registerFehler = false;
    await welt.uhr.vorspulen(10_000);
    expect(dienst.state.status).toBe("verbunden");
    expect(dienst.state.fehler).toBe(null);
    welt.fabrik.letzterAgent.netzWeg();
    await welt.uhr.vorspulen(0);
    expect(dienst.state.status).toBe("getrennt");
    const nachAbbruch = welt.fabrik.anzahlRegister;
    await welt.uhr.vorspulen(2999);
    expect(welt.fabrik.anzahlRegister).toBe(nachAbbruch);
    await welt.uhr.vorspulen(1);
    expect(welt.fabrik.anzahlRegister).toBe(nachAbbruch + 1);
    expect(dienst.state.status).toBe("verbunden");
    welt.aufraeumen();
});

test("Ablehnen sendet 603", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    const sitzung = welt.fabrik.agenten[0].eingehend("+49 30 1234");
    await welt.uhr.vorspulen(0);
    expect(dienst.state.anruf.richtung).toBe("eingehend");
    expect(dienst.state.anruf.zustand).toBe("klingelt");
    expect(dienst.klaenge.klingelnAn).toBe(true);
    await dienst.ablehnen();
    await welt.uhr.vorspulen(0);
    expect(sitzung.hat("reject")).toEqual([["reject", { statusCode: 603 }]]);
    expect(dienst.klaenge.klingelnAn).toBe(false);
    expect(dienst.state.anruf).toBe(null);
    const beendet = welt.orm.letzter("wb_voip_beendet");
    expect(beendet.args[2]).toBe("603");
    welt.aufraeumen();
});

test("abweisen_code 486: Ablehnen sendet 486, Grund 486", async () => {
    const welt = umgebung();
    welt.orm.antworten["res.users.wb_voip_zugang_lesen"] = () => ({ ...ZUGANG_PROD, abweisen_code: "486" });
    const dienst = await verbundenerDienst(welt);
    const sitzung = welt.fabrik.agenten[0].eingehend("+49 30 1234");
    await welt.uhr.vorspulen(0);
    await dienst.ablehnen();
    await welt.uhr.vorspulen(0);
    expect(sitzung.hat("reject")).toEqual([["reject", { statusCode: 486 }]]);
    expect(welt.orm.letzter("wb_voip_beendet").args[2]).toBe("486");
    welt.aufraeumen();
});

test("rueckfrageErlaubt: Standard an, uebergeben_rueckfrage false schaltet aus", async () => {
    const welt = umgebung();
    let dienst = await verbundenerDienst(welt);
    expect(dienst.rueckfrageErlaubt).toBe(true);
    welt.aufraeumen();
    const welt2 = umgebung();
    welt2.orm.antworten["res.users.wb_voip_zugang_lesen"] = () => ({
        ...ZUGANG_PROD,
        uebergeben_rueckfrage: false,
    });
    dienst = await verbundenerDienst(welt2);
    expect(dienst.rueckfrageErlaubt).toBe(false);
    welt2.aufraeumen();
});

test("Ohne Lizenz keine Registrierung", async () => {
    const welt = umgebung();
    welt.orm.antworten["res.users.wb_voip_status"] = () => ({
        aktiv: true,
        lizenz_gueltig: false,
        meldung: "Lizenz fehlt oder abgelaufen",
        eingerichtet: true,
        konfiguriert: true,
    });
    welt.orm.antworten["res.users.wb_voip_zugang_lesen"] = () => {
        throw lizenzFehler();
    };
    const dienst = welt.dienst("tab-1");
    dienst.start();
    await welt.uhr.vorspulen(0);
    expect(dienst.state.status).toBe("ohne_lizenz");
    expect(dienst.state.fehler).toBe("Lizenz fehlt oder abgelaufen");
    expect(welt.fabrik.anzahlRegister).toBe(0);
    const rpcVorher = welt.orm.aufrufe.length;
    await welt.uhr.vorspulen(120_000);
    expect(welt.fabrik.anzahlRegister).toBe(0);
    expect(welt.orm.aufrufe.length).toBe(rpcVorher);
    expect(welt.uhr.anzahlTimer).toBe(0);
    welt.aufraeumen();
});

test("Paket zu klein: wie ohne Lizenz, mit Kennzeichen und Meldung", async () => {
    const welt = umgebung();
    const meldung =
        "Your package “WB VoIP” allows 5 users, this database has 6 active users. Please upgrade your licence.";
    welt.orm.antworten["res.users.wb_voip_status"] = () => ({
        aktiv: true,
        lizenz_gueltig: false,
        paket_zu_klein: true,
        meldung,
        eingerichtet: true,
        konfiguriert: true,
    });
    const dienst = welt.dienst("tab-1");
    dienst.start();
    await welt.uhr.vorspulen(0);
    expect(dienst.state.status).toBe("ohne_lizenz");
    expect(dienst.state.paketZuKlein).toBe(true);
    expect(dienst.state.fehler).toBe(meldung);
    expect(welt.orm.zaehle("wb_voip_zugang_lesen")).toBe(0);
    expect(welt.fabrik.anzahlRegister).toBe(0);
    welt.aufraeumen();
});

test("Paket wird während der Registrierung zu klein: abmelden mit Kennzeichen", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    expect(dienst.state.paketZuKlein).toBe(false);
    welt.orm.antworten["wb.voip.anruf.wb_voip_beginnen"] = () => {
        throw lizenzFehler();
    };
    welt.orm.antworten["res.users.wb_voip_status"] = () => ({
        aktiv: true,
        lizenz_gueltig: false,
        paket_zu_klein: true,
        meldung: "Paket zu klein",
        eingerichtet: true,
        konfiguriert: true,
    });
    const agent = welt.fabrik.agenten[0];
    agent.eingehend("0170 1234567");
    await welt.uhr.vorspulen(0);
    expect(dienst.state.status).toBe("ohne_lizenz");
    expect(dienst.state.paketZuKlein).toBe(true);
    expect(dienst.state.fehler).toBe("Paket zu klein");
    expect(agent.abmeldungen).toBe(1);
    welt.aufraeumen();
});

test("Paket zu klein im Gespräch: Begonnenes läuft weiter, Neues gesperrt, danach abmelden", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    const agent = welt.fabrik.agenten[0];
    await dienst.waehlen("0170 1234567");
    const laufend = agent.invites[0];
    laufend.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(0);
    welt.orm.antworten["wb.voip.anruf.wb_voip_beginnen"] = () => {
        throw lizenzFehler();
    };
    welt.orm.antworten["res.users.wb_voip_status"] = () => ({
        aktiv: true,
        lizenz_gueltig: false,
        paket_zu_klein: true,
        meldung: "Paket zu klein",
        eingerichtet: true,
        konfiguriert: true,
    });
    // ein neuer Anruf klopft an: der Server lehnt ihn ab, er endet; das Gespräch bleibt
    const neu = agent.eingehend("0170 7654321");
    await welt.uhr.vorspulen(0);
    expect(neu.hat("reject").length).toBe(1);
    expect(laufend.hat("bye").length).toBe(0);
    expect(dienst.state.anruf.zustand).toBe("laeuft");
    expect(dienst.state.paketZuKlein).toBe(true);
    expect(dienst.state.fehler).toBe("Paket zu klein");
    expect(agent.abmeldungen).toBe(0);
    // der abgelehnte Anrufer gilt als verpasst
    expect(welt.orm.letzter("wb_voip_abgewiesen_melden").args).toEqual(["0170 7654321", neu.callId]);
    // Neu verbinden würde das Gespräch beenden: gesperrt
    await dienst.neuVerbinden();
    await welt.uhr.vorspulen(0);
    expect(laufend.hat("bye").length).toBe(0);
    expect(dienst.state.anruf.zustand).toBe("laeuft");
    expect(dienst.state.paketZuKlein).toBe(true);
    // Neues bleibt gesperrt: kein Wählen, weitere Anrufe gleich abgewiesen
    const zweiter = agent.eingehend("0170 1112223");
    await welt.uhr.vorspulen(0);
    expect(zweiter.hat("reject")).toEqual([["reject", { statusCode: 480 }]]);
    expect(welt.orm.letzter("wb_voip_abgewiesen_melden").args).toEqual(["0170 1112223", zweiter.callId]);
    // Ende des Gesprächs: jetzt abmelden
    laufend.gegenstelleLegtAuf("bye");
    await welt.uhr.vorspulen(0);
    expect(agent.abmeldungen).toBe(1);
    expect(dienst.state.status).toBe("ohne_lizenz");
    expect(dienst.state.paketZuKlein).toBe(true);
    expect(await dienst.waehlen("0170 5555555")).toBe(false);
    welt.aufraeumen();
});

test("Neu verbinden setzt „Paket zu klein“ zurück", async () => {
    const welt = umgebung();
    const zuKlein = () => ({
        aktiv: true,
        lizenz_gueltig: false,
        paket_zu_klein: true,
        meldung: "Paket zu klein",
        eingerichtet: true,
        konfiguriert: true,
    });
    const standardStatus = welt.orm.antworten["res.users.wb_voip_status"];
    welt.orm.antworten["res.users.wb_voip_status"] = zuKlein;
    const dienst = welt.dienst("tab-1");
    dienst.start();
    await welt.uhr.vorspulen(0);
    expect(dienst.state.paketZuKlein).toBe(true);
    welt.orm.antworten["res.users.wb_voip_status"] = standardStatus;
    await dienst.neuVerbinden();
    await welt.uhr.vorspulen(0);
    expect(dienst.state.status).toBe("verbunden");
    expect(dienst.state.paketZuKlein).toBe(false);
    welt.aufraeumen();
});

test("UserError beim Zugang lesen: getrennt mit Meldung und Wiederholung", async () => {
    const welt = umgebung();
    welt.orm.antworten["res.users.wb_voip_zugang_lesen"] = () => {
        throw userError("SIP-Passwort nicht lesbar, bitte neu eingeben.");
    };
    const dienst = welt.dienst("tab-1");
    dienst.start();
    await welt.uhr.vorspulen(0);
    // Lizenz und Konfiguration bestimmt nur wb_voip_status
    expect(dienst.state.status).toBe("getrennt");
    expect(dienst.state.fehler).toBe("SIP-Passwort nicht lesbar, bitte neu eingeben.");
    expect(welt.fabrik.anzahlRegister).toBe(0);
    expect(welt.orm.zaehle("wb_voip_zugang_lesen")).toBe(1);
    await welt.uhr.vorspulen(3000);
    expect(welt.orm.zaehle("wb_voip_zugang_lesen")).toBe(2);
    welt.orm.antworten["res.users.wb_voip_zugang_lesen"] = () => ({ ...ZUGANG_PROD });
    await welt.uhr.vorspulen(10_000);
    expect(dienst.state.status).toBe("verbunden");
    welt.aufraeumen();
});

test("Schlüssel fehlt: nicht konfiguriert statt ohne Lizenz, kein Takt", async () => {
    const welt = umgebung();
    welt.orm.antworten["res.users.wb_voip_status"] = () => ({
        aktiv: true,
        lizenz_gueltig: false,
        meldung: "WB VoIP: Schlüssel WB_VOIP_FERNET_KEY fehlt auf dem Server.",
        eingerichtet: true,
        konfiguriert: false,
    });
    const dienst = welt.dienst("tab-1");
    dienst.start();
    await welt.uhr.vorspulen(120_000);
    expect(dienst.state.status).toBe("nicht_konfiguriert");
    expect(dienst.state.fehler).toBe(
        "WB VoIP: Schlüssel WB_VOIP_FERNET_KEY fehlt auf dem Server."
    );
    expect(welt.orm.zaehle("wb_voip_status")).toBe(1);
    expect(welt.orm.zaehle("wb_voip_zugang_lesen")).toBe(0);
    expect(welt.uhr.anzahlTimer).toBe(0);
    welt.aufraeumen();
});

test("kein VoIP-Benutzer: aus, kein Zugang", async () => {
    const welt = umgebung();
    welt.orm.antworten["res.users.wb_voip_status"] = () => ({ aktiv: false });
    const dienst = welt.dienst("tab-1");
    dienst.start();
    await welt.uhr.vorspulen(120_000);
    expect(dienst.state.status).toBe("aus");
    expect(welt.orm.zaehle("wb_voip_zugang_lesen")).toBe(0);
    expect(welt.uhr.anzahlTimer).toBe(0);
    welt.aufraeumen();
});

test("nicht eingerichtet: kein Zugang, kein Takt", async () => {
    const welt = umgebung();
    welt.orm.antworten["res.users.wb_voip_status"] = () => ({
        aktiv: true,
        lizenz_gueltig: true,
        meldung: "",
        eingerichtet: false,
        konfiguriert: true,
    });
    const dienst = welt.dienst("tab-1");
    dienst.start();
    await welt.uhr.vorspulen(120_000);
    expect(dienst.state.status).toBe("aus");
    expect(welt.orm.zaehle("wb_voip_zugang_lesen")).toBe(0);
    expect(welt.fabrik.anzahlRegister).toBe(0);
    welt.aufraeumen();
});

test("Beenden meldet Server", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    const ereignisse = [];
    dienst.bus.addEventListener("anruf-beendet", (ev) => ereignisse.push(ev.detail));
    await dienst.waehlen("0170 1234567");
    await welt.uhr.vorspulen(0);
    const sitzung = welt.fabrik.agenten[0].invites[0];
    sitzung.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(0);
    expect(dienst.state.anruf.zustand).toBe("laeuft");
    expect(welt.orm.zaehle("wb_voip_angenommen")).toBe(1);
    const anrufId = dienst.state.anruf.id;
    expect(anrufId).toBe(10);
    await dienst.auflegen();
    await welt.uhr.vorspulen(0);
    expect(sitzung.hat("bye").length).toBe(1);
    expect(welt.orm.zaehle("wb_voip_beendet")).toBe(1);
    expect(welt.orm.letzter("wb_voip_beendet").args[0]).toEqual([10]);
    expect(ereignisse).toEqual([{ anrufId: 10, protokollId: 77, eigenerTab: true, popup: true }]);
    expect(dienst.state.anruf).toBe(null);
    welt.aufraeumen();
});

test("waehlen_ohne_popup_meldet_beendet_ohne_popup", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    const ereignisse = [];
    const popups = [];
    dienst.bus.addEventListener("anruf-beendet", (ev) => ereignisse.push(ev.detail));
    dienst.bus.addEventListener("protokoll-oeffnen", (ev) => popups.push(ev.detail));
    await dienst.waehlen("0170 1234567", { popup: false });
    await welt.uhr.vorspulen(0);
    const sitzung = welt.fabrik.agenten[0].invites[0];
    sitzung.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(0);
    await dienst.auflegen();
    await welt.uhr.vorspulen(0);
    expect(welt.orm.zaehle("wb_voip_beendet")).toBe(1);
    expect(ereignisse).toEqual([{ anrufId: 10, protokollId: 77, eigenerTab: true, popup: false }]);
    expect(popups).toEqual([]);
    expect(dienst._popupWarten).toEqual([]);
    welt.aufraeumen();
});

test("waehlen_ohne_popup: kein Popup, auch wenn beim Ende noch eine andere Leitung läuft", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    await dienst.waehlen("0170 1234567", { popup: false });
    await welt.uhr.vorspulen(0);
    welt.fabrik.agenten[0].invites[0].gegenstelleNimmtAn();
    await welt.uhr.vorspulen(0);
    await dienst.auflegen();
    await welt.uhr.vorspulen(0);
    expect(dienst._popupWarten).toEqual([]);
    welt.aufraeumen();
});

test("waehlen_ohne_popup_ueber_anderen_tab", async () => {
    const welt = umgebung();
    const eins = welt.dienst("tab-1");
    eins.start();
    await welt.uhr.vorspulen(0);
    const zwei = welt.dienst("tab-2");
    zwei.start();
    await welt.uhr.vorspulen(0);
    const ereignisse = [];
    eins.bus.addEventListener("anruf-beendet", (ev) => ereignisse.push(ev.detail));
    await zwei.waehlen("0170 1234567", { popup: false });
    await welt.uhr.vorspulen(0);
    const sitzung = welt.fabrik.agenten[0].invites[0];
    sitzung.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(0);
    await eins.auflegen();
    await welt.uhr.vorspulen(0);
    expect(ereignisse).toEqual([{ anrufId: 10, protokollId: 77, eigenerTab: true, popup: false }]);
    welt.aufraeumen();
});

test("weitergereichtes popup nur als Boolean angenommen, sonst Popup", async () => {
    const welt = umgebung();
    const eins = welt.dienst("tab-1");
    eins.start();
    await welt.uhr.vorspulen(0);
    const ereignisse = [];
    eins.bus.addEventListener("anruf-beendet", (ev) => ereignisse.push(ev.detail));
    eins._weitergereichtWaehlen({
        art: "waehlen",
        ziel: "tab-1",
        nummer: "0170 1234567",
        popup: "false",
        zeit: welt.uhr.jetzt(),
    });
    await welt.uhr.vorspulen(0);
    welt.fabrik.agenten[0].invites[0].gegenstelleNimmtAn();
    await welt.uhr.vorspulen(0);
    await eins.auflegen();
    await welt.uhr.vorspulen(0);
    expect(ereignisse).toEqual([{ anrufId: 10, protokollId: 77, eigenerTab: true, popup: true }]);
    welt.aufraeumen();
});

test("standard_bleibt_mit_popup", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    const ereignisse = [];
    dienst.bus.addEventListener("anruf-beendet", (ev) => ereignisse.push(ev.detail));
    await dienst.waehlen("0170 1234567", { resModel: "res.partner", resId: 5 });
    await welt.uhr.vorspulen(0);
    welt.fabrik.agenten[0].invites[0].gegenstelleNimmtAn();
    await welt.uhr.vorspulen(0);
    await dienst.auflegen();
    await welt.uhr.vorspulen(0);
    expect(ereignisse).toEqual([{ anrufId: 10, protokollId: 77, eigenerTab: true, popup: true }]);
    welt.aufraeumen();
});

test("Gegenstelle legt auf: genau einmal beendet", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    const ereignisse = [];
    dienst.bus.addEventListener("anruf-beendet", (ev) => ereignisse.push(ev.detail));
    await dienst.waehlen("0170 1234567");
    const sitzung = welt.fabrik.agenten[0].invites[0];
    sitzung.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(0);
    sitzung.gegenstelleLegtAuf("bye");
    sitzung.gegenstelleLegtAuf("bye");
    await welt.uhr.vorspulen(0);
    expect(welt.orm.zaehle("wb_voip_beendet")).toBe(1);
    expect(ereignisse.length).toBe(1);
    welt.aufraeumen();
});

test("Lebenszeichen alle 60 s während läuft", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    await dienst.waehlen("0170 1234567");
    const sitzung = welt.fabrik.agenten[0].invites[0];
    await welt.uhr.vorspulen(30_000);
    expect(welt.orm.zaehle("wb_voip_lebenszeichen")).toBe(0);
    sitzung.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(0);
    expect(welt.orm.zaehle("wb_voip_lebenszeichen")).toBe(1);
    await welt.uhr.vorspulen(60_000);
    expect(welt.orm.zaehle("wb_voip_lebenszeichen")).toBe(2);
    await welt.uhr.vorspulen(60_000);
    expect(welt.orm.zaehle("wb_voip_lebenszeichen")).toBe(3);
    await dienst.auflegen();
    await welt.uhr.vorspulen(180_000);
    expect(welt.orm.zaehle("wb_voip_lebenszeichen")).toBe(3);
    welt.aufraeumen();
});

test("Freizeichen erst bei 180, nicht bei Early Media", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    await dienst.waehlen("0170 1234567");
    const sitzung = welt.fabrik.agenten[0].invites[0];
    await welt.uhr.vorspulen(0);
    expect(dienst.klaenge.freizeichenAn).toBe(false);
    sitzung.fortschritt(100);
    expect(dienst.klaenge.freizeichenAn).toBe(false);
    sitzung.fortschritt(183, true);
    expect(dienst.klaenge.freizeichenAn).toBe(false);
    sitzung.fortschritt(180, false);
    expect(dienst.klaenge.freizeichenAn).toBe(true);
    expect(dienst.state.anruf.zustand).toBe("klingelt");
    sitzung.fortschritt(183, true);
    expect(dienst.klaenge.freizeichenAn).toBe(false);
    sitzung.fortschritt(180, false);
    expect(dienst.klaenge.freizeichenAn).toBe(true);
    sitzung.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(0);
    expect(dienst.klaenge.freizeichenAn).toBe(false);
    welt.aufraeumen();
});

test("Auflegen vor Annahme sendet CANCEL", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    await dienst.waehlen("0170 1234567");
    const sitzung = welt.fabrik.agenten[0].invites[0];
    sitzung.fortschritt(180);
    await welt.uhr.vorspulen(0);
    await dienst.auflegen();
    await welt.uhr.vorspulen(0);
    expect(sitzung.hat("cancel").length).toBe(1);
    expect(sitzung.hat("bye").length).toBe(0);
    expect(dienst.klaenge.freizeichenAn).toBe(false);
    expect(welt.orm.zaehle("wb_voip_beendet")).toBe(1);
    welt.aufraeumen();
});

test("Annehmen, Stumm, Halten, DTMF, Weiterleiten", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    const sitzung = welt.fabrik.agenten[0].eingehend("0170 1234567");
    await welt.uhr.vorspulen(0);
    await dienst.annehmen();
    await welt.uhr.vorspulen(0);
    expect(sitzung.hat("accept").length).toBe(1);
    expect(dienst.state.anruf.zustand).toBe("laeuft");
    expect(dienst.klaenge.klingelnAn).toBe(false);
    dienst.stumm(true);
    expect(sitzung.hat("mute")).toEqual([["mute", true]]);
    expect(dienst.state.anruf.stumm).toBe(true);
    await dienst.halten(true);
    expect(dienst.state.anruf.gehalten).toBe(true);
    await dienst.halten(false);
    expect(sitzung.hat("hold").length).toBe(1);
    expect(sitzung.hat("unhold").length).toBe(1);
    expect(dienst.state.anruf.gehalten).toBe(false);
    dienst.dtmf("5");
    dienst.dtmf("x");
    expect(sitzung.hat("dtmf")).toEqual([["dtmf", "5"]]);
    await dienst.weiterleiten("+49 170 999");
    expect(sitzung.hat("refer")).toEqual([["refer", "0049170999"]]);
    welt.aufraeumen();
});

test("zweiter eingehender Anruf, solange der erste noch klingelt: 480", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    welt.fabrik.agenten[0].eingehend("0170 1");
    await welt.uhr.vorspulen(0);
    const zweite = welt.fabrik.agenten[0].eingehend("0170 2");
    await welt.uhr.vorspulen(0);
    expect(zweite.hat("reject")).toEqual([["reject", { statusCode: 480 }]]);
    expect(dienst.state.klopfend).toBe(null);
    expect(dienst.state.anruf.nummer).toBe("0170 1");
    welt.aufraeumen();
});

test("Modus test: simulierter Agent ohne SIP.js", async () => {
    const welt = umgebung();
    welt.orm.antworten["res.users.wb_voip_zugang_lesen"] = () => ({
        anlage_id: 1,
        modus: "test",
        sip_domain: false,
        ws_url: false,
        sip_benutzer: "100",
        sip_passwort: false,
        land: "DE",
    });
    let geladen = 0;
    const fabrik = erzeugeAgentFabrik({
        bibliothekLaden: async () => {
            geladen++;
        },
    });
    const dienst = welt.dienst("tab-1", { agentFabrik: fabrik });
    dienst.start();
    await welt.uhr.vorspulen(0);
    expect(dienst.state.status).toBe("verbunden");
    expect(geladen).toBe(0);
    expect(dienst._agent instanceof TestAgent).toBe(true);
    await dienst.waehlen("0170 1234567");
    await welt.uhr.vorspulen(0);
    expect(dienst.state.anruf.zustand).toBe("klingelt");
    await welt.uhr.vorspulen(1000);
    expect(dienst.state.anruf.zustand).toBe("laeuft");
    await dienst.auflegen();
    await welt.uhr.vorspulen(0);
    expect(dienst.state.anruf).toBe(null);
    expect(welt.orm.zaehle("wb_voip_beendet")).toBe(1);
    welt.aufraeumen();
});

test("Modus prod lädt das SIP-Bündel", async () => {
    let geladen = 0;
    const fabrik = erzeugeAgentFabrik({
        bibliothekLaden: async () => {
            geladen++;
        },
        sipBibliothek: () => null,
    });
    // ohne SIP-Global schlägt die Anlage fehl, aber das Bündel wurde angefordert
    await expect(fabrik({ modus: "prod" }, { uhr: new FakeUhr() })).rejects.toThrow();
    expect(geladen).toBe(1);
});

test("pagehide: sofort abmelden und Sperre freigeben", async () => {
    const welt = umgebung();
    const fenster = new EventTarget();
    const eins = welt.dienst("tab-1", { fenster });
    const zwei = welt.dienst("tab-2");
    eins.start();
    zwei.start();
    await welt.uhr.vorspulen(0);
    const agent = welt.fabrik.agenten[0];
    expect(agent.abmeldungen).toBe(0);
    fenster.dispatchEvent(new Event("pagehide"));
    // synchron, bevor die Seite verschwindet
    expect(agent.abmeldungen).toBe(1);
    expect(agent.gestoppt).toBe(true);
    await welt.uhr.vorspulen(0);
    expect(zwei.state.status).toBe("verbunden");
    expect(welt.fabrik.anzahlRegister).toBe(2);
    welt.aufraeumen();
});

test("Weiterleitung mit NaN als Zeit verworfen", async () => {
    const welt = umgebung();
    const eins = await verbundenerDienst(welt);
    for (const zeit of [NaN, Infinity, -Infinity, "1"]) {
        eins._nachricht({
            art: "waehlen",
            ziel: "tab-1",
            nummer: "0170 1234567",
            resModel: false,
            resId: false,
            zeit,
        });
    }
    await welt.uhr.vorspulen(0);
    expect(welt.fabrik.agenten[0].invites.length).toBe(0);
    expect(eins.state.anruf).toBe(null);
    welt.aufraeumen();
});

test("Neu verbinden während eines Anrufs wird abgelehnt", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    await dienst.waehlen("0170 1234567");
    const sitzung = welt.fabrik.agenten[0].invites[0];
    sitzung.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(0);
    const anruf = dienst.state.anruf;
    await dienst.neuVerbinden();
    await welt.uhr.vorspulen(0);
    expect(dienst.state.fehler).toBe("Please hang up first.");
    expect(dienst.state.status).toBe("verbunden");
    expect(dienst.state.anruf).toBe(anruf);
    expect(dienst.state.anruf.zustand).toBe("laeuft");
    expect(welt.fabrik.anzahlRegister).toBe(1);
    expect(welt.fabrik.agenten[0].gestoppt).toBe(false);
    expect(sitzung.hat("bye").length).toBe(0);
    welt.aufraeumen();
});

test("wb_voip_beendet scheitert: drei neue Versuche nach 2, 5 und 10 s", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    const ereignisse = [];
    dienst.bus.addEventListener("anruf-beendet", (ev) => ereignisse.push(ev.detail));
    welt.orm.antworten["wb.voip.anruf.wb_voip_beendet"] = () => {
        throw new Error("Netz weg");
    };
    await dienst.waehlen("0170 1234567");
    await welt.uhr.vorspulen(0);
    await dienst.auflegen();
    await welt.uhr.vorspulen(0);
    expect(welt.orm.zaehle("wb_voip_beendet")).toBe(1);
    await welt.uhr.vorspulen(1999);
    expect(welt.orm.zaehle("wb_voip_beendet")).toBe(1);
    await welt.uhr.vorspulen(1);
    expect(welt.orm.zaehle("wb_voip_beendet")).toBe(2);
    await welt.uhr.vorspulen(5000);
    expect(welt.orm.zaehle("wb_voip_beendet")).toBe(3);
    await welt.uhr.vorspulen(10_000);
    expect(welt.orm.zaehle("wb_voip_beendet")).toBe(4);
    await welt.uhr.vorspulen(600_000);
    expect(welt.orm.zaehle("wb_voip_beendet")).toBe(4);
    expect(ereignisse.length).toBe(0);
    expect(dienst.state.fehler).toBe("Netz weg");
    welt.aufraeumen();
});

test("wb_voip_beendet klappt beim zweiten Versuch", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    const ereignisse = [];
    dienst.bus.addEventListener("anruf-beendet", (ev) => ereignisse.push(ev.detail));
    let fehlschlaege = 1;
    welt.orm.antworten["wb.voip.anruf.wb_voip_beendet"] = (args) => {
        if (fehlschlaege-- > 0) {
            throw new Error("Netz weg");
        }
        return { id: args[0][0], zustand: "beendet", protokoll_id: 77 };
    };
    await dienst.waehlen("0170 1234567");
    await welt.uhr.vorspulen(0);
    await dienst.auflegen();
    await welt.uhr.vorspulen(2000);
    expect(welt.orm.zaehle("wb_voip_beendet")).toBe(2);
    expect(ereignisse).toEqual([{ anrufId: 10, protokollId: 77, eigenerTab: true, popup: true }]);
    await welt.uhr.vorspulen(60_000);
    expect(welt.orm.zaehle("wb_voip_beendet")).toBe(2);
    welt.aufraeumen();
});

test("wb_voip_beendet mit UserError: kein neuer Versuch", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    welt.orm.antworten["wb.voip.anruf.wb_voip_beendet"] = () => {
        throw userError("Ungültige Angabe: Notiz.");
    };
    await dienst.waehlen("0170 1234567");
    await welt.uhr.vorspulen(0);
    await dienst.auflegen();
    await welt.uhr.vorspulen(60_000);
    expect(welt.orm.zaehle("wb_voip_beendet")).toBe(1);
    expect(dienst.state.fehler).toBe("Ungültige Angabe: Notiz.");
    welt.aufraeumen();
});

test("Notiz wird auf 10 000 Zeichen gekürzt", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    await dienst.waehlen("0170 1234567");
    await welt.uhr.vorspulen(0);
    dienst.state.anruf.notiz = "x".repeat(10_050);
    await dienst.auflegen();
    await welt.uhr.vorspulen(0);
    expect(welt.orm.letzter("wb_voip_beendet").args[1].length).toBe(10_000);
    welt.aufraeumen();
});

// --- Abschlussprüfung Phase 1 ---------------------------------------------------------

/** Minimales SIP.js-Double: merkt sich die Optionen des UserAgent. */
function sipAttrappe() {
    const sip = { optionen: null };
    sip.UserAgent = class {
        constructor(optionen) {
            sip.optionen = optionen;
        }
        static makeURI(text) {
            return { text };
        }
    };
    return sip;
}

test("ICE: ohne Eintrag an der Anlage kein STUN-Server", () => {
    const sip = sipAttrappe();
    new SipJsAgent({ ...ZUGANG_PROD }, sip);
    const konfig = sip.optionen.sessionDescriptionHandlerFactoryOptions.peerConnectionConfiguration;
    expect(konfig.iceServers).toEqual([]);
    new SipJsAgent({ ...ZUGANG_PROD, ice_server_urls: [] }, sip);
    expect(
        sip.optionen.sessionDescriptionHandlerFactoryOptions.peerConnectionConfiguration.iceServers
    ).toEqual([]);
});

test("ICE: Server aus der Anlage", () => {
    const sip = sipAttrappe();
    const urls = ["stun:stun.example.org:3478", "stun:stun2.example.org"];
    new SipJsAgent({ ...ZUGANG_PROD, ice_server_urls: urls }, sip);
    expect(
        sip.optionen.sessionDescriptionHandlerFactoryOptions.peerConnectionConfiguration.iceServers
    ).toEqual([{ urls }]);
});

test("ICE: TURN-Einträge werden nicht an iceServers übergeben", () => {
    const sip = sipAttrappe();
    const urls = ["turn:turn.example.org:3478", "stun:stun.example.org:3478", "turns:t.example.org"];
    new SipJsAgent({ ...ZUGANG_PROD, ice_server_urls: urls }, sip);
    expect(
        sip.optionen.sessionDescriptionHandlerFactoryOptions.peerConnectionConfiguration.iceServers
    ).toEqual([{ urls: ["stun:stun.example.org:3478"] }]);
    new SipJsAgent({ ...ZUGANG_PROD, ice_server_urls: ["turns:t.example.org"] }, sip);
    expect(
        sip.optionen.sessionDescriptionHandlerFactoryOptions.peerConnectionConfiguration.iceServers
    ).toEqual([]);
});

// --- TURN-Zugangsdaten erneuern (12 h gültig) -----------------------------------------

// Benutzernamen tragen die (absolute) Serverzeit, der Client nutzt nur die Restgültigkeit
const TURN_ALT = [{ urls: ["turns:turn.example.org:5349"], username: "1800043200:alt", credential: "a" }];
const TURN_NEU = [{ urls: ["turns:turn.example.org:5349"], username: "1800079200:neu", credential: "n" }];
// 12 h gültig, Erneuerung 2 h vor dem lokalen Ablauf
const GUELTIG_S = 43200;
const ERNEUERN_MS = (GUELTIG_S - 7200) * 1000;

function turnWelt({ zugangGueltig = GUELTIG_S, neuGueltig = GUELTIG_S } = {}) {
    const welt = umgebung();
    welt.orm.antworten["res.users.wb_voip_zugang_lesen"] = () => ({
        ...ZUGANG_PROD,
        ice_servers: TURN_ALT,
        ice_gueltig_s: zugangGueltig,
    });
    welt.orm.antworten["res.users.wb_voip_ice_servers_lesen"] = () => ({
        ice_servers: TURN_NEU,
        gueltig_s: neuGueltig,
    });
    return welt;
}

test("TURN: Zugangsdaten werden 2 h vor Ablauf erneuert", async () => {
    const welt = turnWelt();
    await verbundenerDienst(welt);
    const agent = welt.fabrik.letzterAgent;
    await welt.uhr.vorspulen(ERNEUERN_MS - 1);
    expect(welt.orm.zaehle("wb_voip_ice_servers_lesen")).toBe(0);
    await welt.uhr.vorspulen(1);
    expect(welt.orm.zaehle("wb_voip_ice_servers_lesen")).toBe(1);
    expect(agent.iceListen).toEqual([TURN_NEU]);
    // nächster Termin wieder 10 h nach dem Abruf, keine erneute Registrierung
    await welt.uhr.vorspulen(ERNEUERN_MS - 1);
    expect(welt.orm.zaehle("wb_voip_ice_servers_lesen")).toBe(1);
    await welt.uhr.vorspulen(1);
    expect(welt.orm.zaehle("wb_voip_ice_servers_lesen")).toBe(2);
    expect(welt.fabrik.anzahlRegister).toBe(1);
    welt.aufraeumen();
});

test("TURN: abweichende Browser-Uhr – Erneuerung 2 h vor dem lokalen Ablauf", async () => {
    for (const start of [5_000, 4_102_444_800_000]) {
        // Browser-Uhr weit vor bzw. weit hinter der Serverzeit in den Benutzernamen (2027)
        const welt = turnWelt();
        welt.uhr.t = start;
        await verbundenerDienst(welt);
        await welt.uhr.vorspulen(ERNEUERN_MS - 1);
        expect(welt.orm.zaehle("wb_voip_ice_servers_lesen")).toBe(0);
        await welt.uhr.vorspulen(1);
        expect(welt.orm.zaehle("wb_voip_ice_servers_lesen")).toBe(1);
        welt.aufraeumen();
    }
});

test("TURN: Fehler beim Erneuern behält die alte Liste und wiederholt nach 10 min", async () => {
    const welt = turnWelt();
    let fehler = true;
    const gut = welt.orm.antworten["res.users.wb_voip_ice_servers_lesen"];
    welt.orm.antworten["res.users.wb_voip_ice_servers_lesen"] = (...args) => {
        if (fehler) {
            throw new Error("Netz weg");
        }
        return gut(...args);
    };
    const dienst = await verbundenerDienst(welt);
    const agent = welt.fabrik.letzterAgent;
    await welt.uhr.vorspulen(ERNEUERN_MS);
    expect(welt.orm.zaehle("wb_voip_ice_servers_lesen")).toBe(1);
    expect(agent.iceListen).toEqual([]);
    expect(dienst.state.status).toBe("verbunden");
    fehler = false;
    await welt.uhr.vorspulen(600_000 - 1);
    expect(welt.orm.zaehle("wb_voip_ice_servers_lesen")).toBe(1);
    await welt.uhr.vorspulen(1);
    expect(welt.orm.zaehle("wb_voip_ice_servers_lesen")).toBe(2);
    expect(agent.iceListen).toEqual([TURN_NEU]);
    welt.aufraeumen();
});

test("TURN: kurze Restgültigkeit erneuert höchstens alle 10 min", async () => {
    const welt = turnWelt({ zugangGueltig: 1800, neuGueltig: 1800 });
    await verbundenerDienst(welt);
    await welt.uhr.vorspulen(600_000 - 1);
    expect(welt.orm.zaehle("wb_voip_ice_servers_lesen")).toBe(0);
    await welt.uhr.vorspulen(1);
    expect(welt.orm.zaehle("wb_voip_ice_servers_lesen")).toBe(1);
    await welt.uhr.vorspulen(3_600_000);
    expect(welt.orm.zaehle("wb_voip_ice_servers_lesen")).toBe(7);
    welt.aufraeumen();
});

test("TURN: ohne TURN kein Timer und kein Abruf", async () => {
    const welt = umgebung();
    welt.orm.antworten["res.users.wb_voip_zugang_lesen"] = () => ({ ...ZUGANG_PROD, ice_gueltig_s: false });
    welt.orm.antworten["res.users.wb_voip_ice_servers_lesen"] = () => ({ ice_servers: [], gueltig_s: false });
    await verbundenerDienst(welt);
    await welt.uhr.vorspulen(48 * 3600 * 1000);
    expect(welt.orm.zaehle("wb_voip_ice_servers_lesen")).toBe(0);
    welt.aufraeumen();
});

test("TURN: Sichtbarwerden mit weniger als 1 h Rest erneuert sofort", async () => {
    const welt = turnWelt();
    const fenster = new EventTarget();
    const dienst = welt.dienst("tab-1", { fenster });
    dienst.start();
    await welt.uhr.vorspulen(0);
    const agent = welt.fabrik.letzterAgent;
    fenster.dispatchEvent(new Event("visibilitychange"));
    await welt.uhr.vorspulen(0);
    expect(welt.orm.zaehle("wb_voip_ice_servers_lesen")).toBe(0);
    // Rechner im Standby: Zeit läuft, der Timer hat noch nicht ausgelöst
    welt.uhr.t += (GUELTIG_S - 1800) * 1000;
    fenster.dispatchEvent(new Event("visibilitychange"));
    await welt.uhr.vorspulen(0);
    expect(welt.orm.zaehle("wb_voip_ice_servers_lesen")).toBe(1);
    expect(agent.iceListen).toEqual([TURN_NEU]);
    welt.aufraeumen();
});

test("TURN: Sichtbarwerden hält die Wartezeit nach einem Fehler ein", async () => {
    const welt = turnWelt();
    let fehler = true;
    const gut = welt.orm.antworten["res.users.wb_voip_ice_servers_lesen"];
    welt.orm.antworten["res.users.wb_voip_ice_servers_lesen"] = (...args) => {
        if (fehler) {
            throw new Error("Netz weg");
        }
        return gut(...args);
    };
    const fenster = new EventTarget();
    const dienst = welt.dienst("tab-1", { fenster });
    dienst.start();
    await welt.uhr.vorspulen(0);
    await welt.uhr.vorspulen(ERNEUERN_MS);
    expect(welt.orm.zaehle("wb_voip_ice_servers_lesen")).toBe(1);
    // Standby: weniger als 1 h Rest, der neue Versuch ist geplant, aber noch nicht gelaufen.
    // Der Abruf beginnt synchron im Ereignis, deshalb direkt danach zählen.
    welt.uhr.t += 3700 * 1000;
    fenster.dispatchEvent(new Event("visibilitychange"));
    expect(welt.orm.zaehle("wb_voip_ice_servers_lesen")).toBe(1);
    fehler = false;
    // der geplante Versuch läuft (einmal)
    await welt.uhr.vorspulen(0);
    expect(welt.orm.zaehle("wb_voip_ice_servers_lesen")).toBe(2);
    welt.aufraeumen();
});

test("TURN: nach dem Trennen kein Erneuern mehr", async () => {
    const welt = turnWelt();
    const dienst = await verbundenerDienst(welt);
    dienst.stop();
    await welt.uhr.vorspulen(48 * 3600 * 1000);
    expect(welt.orm.zaehle("wb_voip_ice_servers_lesen")).toBe(0);
    welt.aufraeumen();
});

test("bfcache: pagehide setzt aus, pageshow mit persisted verbindet neu", async () => {
    const welt = umgebung();
    const fenster = new EventTarget();
    const dienst = welt.dienst("tab-1", { fenster, kanalFabrik: () => welt.netz.kanal() });
    dienst.start();
    await welt.uhr.vorspulen(0);
    expect(dienst.state.status).toBe("verbunden");
    fenster.dispatchEvent(new Event("pagehide"));
    expect(dienst.state.status).toBe("aus");
    expect(welt.fabrik.agenten[0].gestoppt).toBe(true);
    // pageshow ohne persisted (normales Laden) startet nichts
    fenster.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: false }));
    await welt.uhr.vorspulen(0);
    expect(welt.fabrik.anzahlRegister).toBe(1);
    fenster.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
    await welt.uhr.vorspulen(0);
    expect(dienst.state.status).toBe("verbunden");
    expect(welt.fabrik.anzahlRegister).toBe(2);
    // neuer Kanal: der zweite Tab erfährt den Halter
    const zwei = welt.dienst("tab-2");
    zwei.start();
    await welt.uhr.vorspulen(0);
    expect(zwei.state.status).toBe("anderer_tab");
    expect(await zwei._halterErfragen()).toBe("tab-1");
    welt.aufraeumen();
});

test("bfcache: wartender Neben-Tab übernimmt nach pageshow nur einmal", async () => {
    const welt = umgebung();
    const fenster = new EventTarget();
    const eins = welt.dienst("tab-1");
    const zwei = welt.dienst("tab-2", { fenster, kanalFabrik: () => welt.netz.kanal() });
    eins.start();
    zwei.start();
    await welt.uhr.vorspulen(0);
    expect(zwei.state.status).toBe("anderer_tab");
    fenster.dispatchEvent(new Event("pagehide"));
    fenster.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
    await welt.uhr.vorspulen(0);
    expect(zwei.state.status).toBe("anderer_tab");
    eins.stop();
    await welt.uhr.vorspulen(0);
    expect(zwei.state.status).toBe("verbunden");
    // eine Registrierung von Tab 1, genau eine von Tab 2
    expect(welt.fabrik.anzahlRegister).toBe(2);
    welt.aufraeumen();
});

test("pagehide während eines Anrufs meldet das Ende", async () => {
    const welt = umgebung();
    const fenster = new EventTarget();
    const dienst = welt.dienst("tab-1", { fenster, kanalFabrik: () => welt.netz.kanal() });
    dienst.start();
    await welt.uhr.vorspulen(0);
    await dienst.waehlen("0170 1234567");
    welt.fabrik.agenten[0].invites[0].gegenstelleNimmtAn();
    await welt.uhr.vorspulen(0);
    fenster.dispatchEvent(new Event("pagehide"));
    await welt.uhr.vorspulen(0);
    expect(dienst.state.anruf).toBe(null);
    expect(welt.orm.zaehle("wb_voip_beendet")).toBe(1);
    expect(welt.orm.letzter("wb_voip_beendet").args[3]).toBe(true);
    fenster.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
    await welt.uhr.vorspulen(0);
    expect(await dienst.waehlen("0170 7654321")).toBe(true);
    welt.aufraeumen();
});

test("beendet meldet angenommen mit (Wettlauf mit wb_voip_angenommen)", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    // wb_voip_angenommen kommt nie an
    welt.orm.antworten["wb.voip.anruf.wb_voip_angenommen"] = () => new Promise(() => {});
    await dienst.waehlen("0170 1234567");
    await welt.uhr.vorspulen(0);
    const sitzung = welt.fabrik.agenten[0].invites[0];
    sitzung.gegenstelleNimmtAn();
    await welt.uhr.vorspulen(0);
    sitzung.gegenstelleLegtAuf("bye");
    await welt.uhr.vorspulen(0);
    expect(welt.orm.letzter("wb_voip_beendet").args[3]).toBe(true);
    // nicht angenommen: false
    await dienst.waehlen("0170 1234567");
    await welt.uhr.vorspulen(0);
    await dienst.auflegen();
    await welt.uhr.vorspulen(0);
    expect(welt.orm.letzter("wb_voip_beendet").args[3]).toBe(false);
    welt.aufraeumen();
});

test("Anrufer-Kennung: höchstens 64 Zeichen, ohne Steuerzeichen", async () => {
    expect(anruferKennung("0170\u0000 12\u001b34\u007f5\u202e6")).toBe("0170 123456");
    expect(anruferKennung("1".repeat(100))).toBe("1".repeat(64));
    expect(anruferKennung("\u0001\u0002")).toBe("anonymous");
    expect(anruferKennung(null)).toBe("anonymous");
    // Wählzeichen und SIP-Benutzer: Schema, Host, Parameter und Markup fallen weg
    expect(anruferKennung("anonymous")).toBe("anonymous");
    expect(anruferKennung("sip:+49 30 23125 100;x")).toBe("+49 30 23125 100");
    expect(anruferKennung("sip:TelB@anlage.test")).toBe("TelB");
    expect(anruferKennung("tel20")).toBe("tel20");
    expect(anruferKennung('<script>"&;')).toBe("script");
    expect(anruferKennung("<>")).toBe("anonymous");
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    welt.fabrik.agenten[0].eingehend("\u0007" + "9".repeat(80) + "\n");
    await welt.uhr.vorspulen(0);
    const nummer = welt.orm.letzter("wb_voip_beginnen").args[1];
    expect(nummer).toBe("9".repeat(64));
    expect(dienst.state.anruf.nummer).toBe("9".repeat(64));
    welt.aufraeumen();
});

test("Lizenz läuft während der Registrierung ab: ohne_lizenz und abmelden", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    welt.orm.antworten["wb.voip.anruf.wb_voip_beginnen"] = () => {
        throw lizenzFehler();
    };
    welt.orm.antworten["res.users.wb_voip_status"] = () => ({
        aktiv: true,
        lizenz_gueltig: false,
        meldung: "Lizenz fehlt oder abgelaufen",
        eingerichtet: true,
        konfiguriert: true,
    });
    const agent = welt.fabrik.agenten[0];
    const sitzung = agent.eingehend("0170 1234567");
    await welt.uhr.vorspulen(0);
    expect(welt.orm.zaehle("wb_voip_status")).toBe(2);
    expect(dienst.state.status).toBe("ohne_lizenz");
    expect(dienst.state.fehler).toBe("Lizenz fehlt oder abgelaufen");
    expect(agent.gestoppt).toBe(true);
    expect(agent.abmeldungen).toBe(1);
    expect(dienst.state.anruf).toBe(null);
    expect(sitzung.hat("reject").length).toBe(1);
    await welt.uhr.vorspulen(120_000);
    expect(welt.fabrik.anzahlRegister).toBe(1);
    welt.aufraeumen();
});

test("Protokollnummer: Wählzeichen und SIP-Benutzer, auch bei tel:/sip: und Zusätzen", async () => {
    // Punkt und Buchstaben bleiben (Durchwahl verschmilzt nicht mit der Nummer)
    expect(nummerFuerProtokoll("030.123 ext 5", "0301235")).toBe("030.123 ext 5");
    expect(nummerFuerProtokoll("tel:+49 30 23125 001", "x")).toBe("+49 30 23125 001");
    expect(nummerFuerProtokoll("sip:1002@host", "x")).toBe("1002");
    expect(nummerFuerProtokoll("sip:TelB@host;transport=ws", "x")).toBe("TelB");
    expect(nummerFuerProtokoll("0800-FLOWERS", "0800")).toBe("0800-FLOWERS");
    expect(nummerFuerProtokoll("<>", "123")).toBe("123");
    expect(nummerFuerProtokoll("<b>1</b>", "123")).toBe("b1/b");
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    await dienst.waehlen("030.123 ext 5");
    await welt.uhr.vorspulen(0);
    expect(welt.orm.letzter("wb_voip_beginnen").args[1]).toBe("030.123 ext 5");
    expect(welt.fabrik.agenten[0].invites[0].ziel).toBe("0301235");
    welt.aufraeumen();
});

test("SIP-Benutzer mit Buchstaben: gewählt und protokolliert wie eingegeben", async () => {
    expect(waehlbar("TelB")).toBe("TelB");
    expect(waehlbar("tel20", { format: "national", amtsholung: "0" })).toBe("tel20");
    expect(waehlbar("tel.20_b~x-1", { format: "e164" })).toBe("tel.20_b~x-1");
    // Vanity-Nummer (Ziffer vorn) und Markup: nur Wählzeichen
    expect(waehlbar("0800-FLOWERS")).toBe("0800");
    expect(waehlbar("<abc>")).toBe("");
    expect(waehlbar("anonymous")).toBe("");
    expect(waehlbar("Anonymous")).toBe("");
    expect(waehlbar("a".repeat(65))).toBe("");
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    await dienst.waehlen("TelB");
    await welt.uhr.vorspulen(0);
    expect(welt.fabrik.agenten[0].invites[0].ziel).toBe("TelB");
    expect(welt.orm.letzter("wb_voip_beginnen").args[1]).toBe("TelB");
    welt.aufraeumen();
});

test("Eingehend von sip:TelB@host: Kennung TelB an den Server", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    welt.fabrik.agenten[0].eingehend("sip:TelB@anlage.test");
    await welt.uhr.vorspulen(0);
    expect(welt.orm.letzter("wb_voip_beginnen").args[1]).toBe("TelB");
    expect(dienst.state.anruf.nummer).toBe("TelB");
    welt.aufraeumen();
});

test("beginnen scheitert: Hinweis, dass der Anruf nicht protokolliert wird", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    welt.orm.antworten["wb.voip.anruf.wb_voip_beginnen"] = () => {
        throw userError("Zu viele Anrufe.");
    };
    await dienst.waehlen("+49 30 23125 102");
    await welt.uhr.vorspulen(0);
    expect(dienst.state.fehler).toMatch(/Zu viele Anrufe\./);
    expect(dienst.state.fehler).toMatch(/not logged|nicht protokolliert/);
    expect(dienst.state.status).toBe("verbunden");
    welt.aufraeumen();
});

test("beginnen scheitert, Lizenz aber gültig: verbunden bleiben", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    welt.orm.antworten["wb.voip.anruf.wb_voip_beginnen"] = () => {
        throw userError("Ungültige Angabe: Nummer.");
    };
    await dienst.waehlen("0170 1234567");
    await welt.uhr.vorspulen(0);
    expect(welt.orm.zaehle("wb_voip_status")).toBe(2);
    expect(dienst.state.status).toBe("verbunden");
    expect(welt.fabrik.agenten[0].gestoppt).toBe(false);
    welt.aufraeumen();
});

/** Gemeldete Werte von ``wb_voip_lebenszeichen_melden`` in Reihenfolge. */
function gemeldet(welt) {
    return welt.orm.aufrufe
        .filter((a) => a.methode === "wb_voip_lebenszeichen_melden")
        .map((a) => a.args[0]);
}

test("Team-Lebenszeichen: bei Registrierung, alle 60 s, beim Beenden abgemeldet", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    expect(gemeldet(welt)).toEqual([true]);
    await welt.uhr.vorspulen(59_000);
    expect(gemeldet(welt)).toEqual([true]);
    await welt.uhr.vorspulen(1000);
    expect(gemeldet(welt)).toEqual([true, true]);
    await welt.uhr.vorspulen(60_000);
    expect(gemeldet(welt)).toEqual([true, true, true]);
    dienst.stop();
    await welt.uhr.vorspulen(0);
    expect(gemeldet(welt)).toEqual([true, true, true, false]);
    // danach kein Takt mehr
    await welt.uhr.vorspulen(180_000);
    expect(gemeldet(welt)).toHaveLength(4);
    expect(welt.uhr.anzahlTimer).toBe(0);
    welt.aufraeumen();
});

test("Team-Lebenszeichen: Neben-Tab meldet nie, auch nicht beim Beenden", async () => {
    const welt = umgebung();
    await verbundenerDienst(welt, "tab-1");
    const neben = welt.dienst("tab-2");
    neben.start();
    await welt.uhr.vorspulen(0);
    expect(neben.state.status).toBe("anderer_tab");
    const vorher = gemeldet(welt).length;
    await welt.uhr.vorspulen(120_000);
    neben.stop();
    await welt.uhr.vorspulen(0);
    // nur der Halter meldet: zwei Takte in 120 s, der Neben-Tab nichts
    expect(gemeldet(welt)).toHaveLength(vorher + 2);
    expect(gemeldet(welt).every((wert) => wert === true)).toBe(true);
    welt.aufraeumen();
});

test("Team-Lebenszeichen: Verbindungsverlust meldet abgemeldet, Wiederverbinden angemeldet", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    expect(gemeldet(welt)).toEqual([true]);
    welt.fabrik.agenten[0].emit("getrennt", "Netz weg");
    await welt.uhr.vorspulen(0);
    expect(dienst.state.status).toBe("getrennt");
    expect(gemeldet(welt)).toEqual([true, false]);
    // kein Takt, solange getrennt
    await welt.uhr.vorspulen(2000);
    expect(gemeldet(welt)).toEqual([true, false]);
    await welt.uhr.vorspulen(5000);
    expect(dienst.state.status).toBe("verbunden");
    expect(gemeldet(welt)).toEqual([true, false, true]);
    welt.aufraeumen();
});

test("Team-Übersicht ausgeschaltet: keine Lebenszeichen, auch nicht beim Beenden", async () => {
    const welt = umgebung();
    const status = welt.orm.antworten["res.users.wb_voip_status"];
    welt.orm.antworten["res.users.wb_voip_status"] = () => ({ ...status(), team_aktiv: false });
    const dienst = await verbundenerDienst(welt);
    expect(dienst.state.teamAktiv).toBe(false);
    await welt.uhr.vorspulen(180_000);
    dienst.stop();
    await welt.uhr.vorspulen(0);
    expect(gemeldet(welt)).toEqual([]);
    welt.aufraeumen();
});

test("Team-Übersicht: Schalter kommt aus wb_voip_status (fehlt er, gilt aus)", async () => {
    const welt = umgebung();
    const dienst = await verbundenerDienst(welt);
    expect(dienst.state.teamAktiv).toBe(true);
    dienst.stop();
    const welt2 = umgebung();
    const status = welt2.orm.antworten["res.users.wb_voip_status"];
    welt2.orm.antworten["res.users.wb_voip_status"] = () => {
        const daten = status();
        delete daten.team_aktiv;
        return daten;
    };
    const ohne = await verbundenerDienst(welt2);
    expect(ohne.state.teamAktiv).toBe(false);
    expect(gemeldet(welt2)).toEqual([]);
    welt.aufraeumen();
    welt2.aufraeumen();
});

/** AudioContext-Ersatz für die Töne: merkt sich Oszillatoren und geplante Pegel. */
class TonKontext {
    constructor() {
        this.state = "running";
        this.currentTime = 0;
        this.destination = {};
        this.oszillatoren = [];
        this.pegel = [];
    }
    createGain() {
        const werte = [];
        this.pegel.push(werte);
        return {
            gain: { value: 0, setValueAtTime: (wert, zeit) => werte.push([wert, zeit]), cancelScheduledValues() {} },
            connect() {},
            disconnect() {},
        };
    }
    createOscillator() {
        const osz = { frequency: { value: 0 }, gestoppt: false, connect() {}, disconnect() {}, start() {} };
        osz.stop = () => (osz.gestoppt = true);
        this.oszillatoren.push(osz);
        return osz;
    }
    resume() {
        return Promise.resolve();
    }
}

test("Anklopfton: zwei kurze Töne alle 3 s, leiser Hinweis statt Klingelton", () => {
    const ctx = new TonKontext();
    const klaenge = new Klaenge({ kontextFabrik: () => ctx });
    klaenge.anklopfen(true);
    klaenge.anklopfen(true); // läuft schon: kein zweiter Ton
    expect(ctx.oszillatoren.map((o) => o.frequency.value)).toEqual([425]);
    const an = ctx.pegel[0].filter(([wert]) => wert > 0).map(([, zeit]) => zeit);
    expect(an.slice(0, 4).map((t) => Math.round(t * 10) / 10)).toEqual([0, 0.4, 3, 3.4]);
    const aus = ctx.pegel[0].filter(([wert]) => wert === 0).map(([, zeit]) => zeit);
    expect(aus.slice(0, 2).map((t) => Math.round(t * 10) / 10)).toEqual([0.2, 0.6]);
    klaenge.aus();
    expect(ctx.oszillatoren[0].gestoppt).toBe(true);
});
