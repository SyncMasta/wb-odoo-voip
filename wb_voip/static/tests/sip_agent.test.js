import { afterEach, beforeEach, describe, expect, test } from "@odoo/hoot";
import { translatedTerms, translationLoaded } from "@web/core/l10n/translation";

import { SipJsAgent, SipJsSitzung, TestAgent, iceServer, sipfragStatus } from "@wb_voip/dienste/sip_agent";

import { FakeUhr } from "./sip_fake";

describe.current.tags("desktop");

// Fehlermeldungen laufen über _t: dafür gelten die Übersetzungen im Test als geladen
let uebersetzungVorher;
beforeEach(() => {
    uebersetzungVorher = translatedTerms[translationLoaded];
    translatedTerms[translationLoaded] = true;
});
afterEach(() => {
    translatedTerms[translationLoaded] = uebersetzungVorher;
});

/** Minimale SIP.js-Sitzung: stateChange und Delegate wie in SIP.js 0.21.2. */
function fakeSitzung() {
    const hoerer = [];
    return {
        request: { callId: "abc" },
        remoteIdentity: { uri: { user: "+4917012345" } },
        stateChange: { addListener: (rueckruf) => hoerer.push(rueckruf) },
        delegate: {},
        beenden() {
            hoerer.forEach((rueckruf) => rueckruf("Terminated"));
        },
    };
}

const FAKE_AGENT = { SIP: { SessionState: { Established: "Established", Terminated: "Terminated" } } };

/** Legt eine eingehende Sitzung an, lässt den Anrufer abbrechen und liefert den Grund. */
async function grundNachCancel(nachricht) {
    const session = fakeSitzung();
    const sitzung = new SipJsSitzung(FAKE_AGENT, session, { ausgehend: false });
    const gemeldet = [];
    sitzung.on("beendet", (daten) => gemeldet.push(daten.grund));
    session.delegate.onCancel(nachricht);
    session.beenden();
    await Promise.resolve();
    await Promise.resolve();
    return gemeldet[0];
}

const mitReason = (wert) => ({ getHeader: (name) => (name === "Reason" ? wert : undefined) });

test("CANCEL mit Reason cause=200 ist „anderswo“", async () => {
    expect(await grundNachCancel(mitReason('SIP;cause=200;text="Call completed elsewhere"'))).toBe("anderswo");
});

test("CANCEL mit Text „Call completed elsewhere“ ohne cause ist „anderswo“", async () => {
    expect(await grundNachCancel(mitReason('SIP;text="call COMPLETED elsewhere"'))).toBe("anderswo");
});

test("CANCEL ohne Reason-Header ist 487", async () => {
    expect(await grundNachCancel(mitReason(undefined))).toBe("487");
});

test("CANCEL mit anderem Reason (cause=487) ist 487", async () => {
    expect(await grundNachCancel(mitReason('SIP;cause=487;text="Request Terminated"'))).toBe("487");
});

test("CANCEL ohne Nachricht oder ohne getHeader ist 487", async () => {
    expect(await grundNachCancel(undefined)).toBe("487");
    expect(await grundNachCancel({})).toBe("487");
});

const mitReasons = (werte) => ({ getHeaders: (name) => (name === "Reason" ? werte : []) });

test("Zwei Reason-Header: der SIP-Eintrag mit cause=200 zählt", async () => {
    expect(
        await grundNachCancel(mitReasons(["Q.850;cause=16", 'SIP;cause=200;text="Call completed elsewhere"']))
    ).toBe("anderswo");
});

test("Q.850;cause=200 allein ist 487 (nur Protokoll SIP zählt)", async () => {
    expect(await grundNachCancel(mitReasons(["Q.850;cause=200"]))).toBe("487");
    expect(await grundNachCancel(mitReasons(['Q.850;cause=16;text="Call completed elsewhere"']))).toBe("487");
});

// SIP.js 0.21.2 ruft delegate.onCancel mit einem Cancel-Objekt auf (Getter ``request`` liefert die
// IncomingRequestMessage), nicht mit der Nachricht selbst; so kam es im Labor gegen Asterisk 22
class FakeCancel {
    constructor(nachricht) {
        this._nachricht = nachricht;
    }
    get request() {
        return this._nachricht;
    }
}

test("CANCEL aus SIP.js (Cancel-Objekt mit request) mit Reason cause=200 ist „anderswo“", async () => {
    const nachricht = mitReasons(['SIP;cause=200;text="Call completed elsewhere"', "Q.850;cause=26"]);
    expect(await grundNachCancel(new FakeCancel(nachricht))).toBe("anderswo");
});

test("CANCEL aus SIP.js (Cancel-Objekt) ohne Reason ist 487", async () => {
    expect(await grundNachCancel(new FakeCancel(mitReasons([])))).toBe("487");
    expect(await grundNachCancel(new FakeCancel(undefined))).toBe("487");
});

test("Mehrere Einträge in einem Reason-Header, auch mit Komma im Text", async () => {
    expect(await grundNachCancel(mitReasons(['Q.850;cause=16;text="a, b", SIP;cause=200']))).toBe("anderswo");
    expect(await grundNachCancel(mitReasons(['SIP;cause=2000', 'SIP;cause=487']))).toBe("487");
});

test("Verbinden: REFER mit der anderen Sitzung, Abschluss über NOTIFY (sipfrag)", async () => {
    expect(sipfragStatus("SIP/2.0 200 OK\r\n")).toBe(200);
    expect(sipfragStatus("Unsinn")).toBe(0);
    const versuch = async (body) => {
        const gehalten = fakeSitzung();
        const andere = fakeSitzung();
        let referiert;
        gehalten.refer = (ziel, optionen) => {
            referiert = { ziel, optionen };
            return Promise.resolve();
        };
        const sitzung = new SipJsSitzung(FAKE_AGENT, gehalten, { ausgehend: false });
        const zweite = new SipJsSitzung(FAKE_AGENT, andere, { ausgehend: true });
        const ergebnis = sitzung.refer(zweite).then(
            () => "ok",
            (fehler) => fehler.message
        );
        await Promise.resolve();
        expect(referiert.ziel).toBe(andere);
        referiert.optionen.requestDelegate.onAccept();
        referiert.optionen.onNotify({ request: { body: "SIP/2.0 100 Trying" }, accept: () => Promise.resolve() });
        referiert.optionen.onNotify({ request: { body }, accept: () => Promise.resolve() });
        return ergebnis;
    };
    expect(await versuch("SIP/2.0 200 OK")).toBe("ok");
    expect(await versuch("SIP/2.0 503 Service Unavailable")).toMatch(/503/);
});

/** Verbinden mit steuerbarem REFER; liefert Ergebnis-Versprechen und Hilfen. */
function verbindenMitUhr() {
    const uhr = new FakeUhr();
    const agent = { ...FAKE_AGENT, _uhr: uhr };
    const gehalten = fakeSitzung();
    let referiert;
    gehalten.refer = (ziel, optionen) => {
        referiert = optionen;
        return Promise.resolve();
    };
    const sitzung = new SipJsSitzung(agent, gehalten, { ausgehend: false });
    const zweite = new SipJsSitzung(agent, fakeSitzung(), { ausgehend: true });
    const ergebnis = sitzung.refer(zweite).then(
        () => "ok",
        (fehler) => fehler.message
    );
    return { uhr, gehalten, ergebnis, angenommen: () => referiert.requestDelegate.onAccept() };
}

test("Verbinden: ohne NOTIFY nach 15 s gilt es als gescheitert", async () => {
    const { uhr, ergebnis, angenommen } = verbindenMitUhr();
    await Promise.resolve();
    angenommen();
    await uhr.vorspulen(14_000);
    let fertig = false;
    ergebnis.then(() => (fertig = true));
    await uhr.vorspulen(0);
    expect(fertig).toBe(false);
    await uhr.vorspulen(1000);
    expect(await ergebnis).toMatch(/PBX/);
});

// --- Halten und Stumm: Mikrofon-Spur (Fake-peerConnection) -----------------------------------

/** Sitzung mit Fake-peerConnection; Re-INVITEs werden gesammelt und von Hand beantwortet. */
function sitzungMitTon() {
    const session = fakeSitzung();
    const spur = { kind: "audio", enabled: true };
    const reInvites = [];
    session.sessionDescriptionHandler = {
        peerConnection: { getSenders: () => [{ track: spur }] },
    };
    session.invite = (optionen) => {
        reInvites.push({
            hold: session.sessionDescriptionHandlerOptionsReInvite.hold,
            spurBeimSenden: spur.enabled,
            annehmen: () => optionen.requestDelegate.onAccept(),
            ablehnen: (code = 491) => optionen.requestDelegate.onReject({ message: { statusCode: code } }),
        });
        return Promise.resolve();
    };
    const sitzung = new SipJsSitzung(FAKE_AGENT, session, { ausgehend: true });
    return { sitzung, spur, reInvites };
}

test("Halten: Mikrofon aus, schon bevor das Re-INVITE rausgeht", async () => {
    const { sitzung, spur, reInvites } = sitzungMitTon();
    const ergebnis = sitzung.hold();
    expect(reInvites.length).toBe(1);
    expect(reInvites[0].hold).toBe(true);
    expect(reInvites[0].spurBeimSenden).toBe(false);
    reInvites[0].annehmen();
    await ergebnis;
    expect(spur.enabled).toBe(false);
});

test("Halten: Stumm aus schaltet das Mikrofon einer gehaltenen Leitung nicht ein", async () => {
    const { sitzung, spur, reInvites } = sitzungMitTon();
    const ergebnis = sitzung.hold();
    reInvites[0].annehmen();
    await ergebnis;
    sitzung.mute(false);
    expect(spur.enabled).toBe(false);
    sitzung.mute(true);
    sitzung.mute(false);
    expect(spur.enabled).toBe(false);
});

test("Fortsetzen: Mikrofon erst nach angenommenem Re-INVITE und nur, wenn nicht stumm", async () => {
    const { sitzung, spur, reInvites } = sitzungMitTon();
    let ergebnis = sitzung.hold();
    reInvites[0].annehmen();
    await ergebnis;
    ergebnis = sitzung.unhold();
    expect(reInvites[1].hold).toBe(false);
    expect(spur.enabled).toBe(false); // noch nicht angenommen
    reInvites[1].annehmen();
    await ergebnis;
    expect(spur.enabled).toBe(true);
    // stumm gehalten: nach dem Fortsetzen weiter stumm
    sitzung.mute(true);
    ergebnis = sitzung.hold();
    reInvites[2].annehmen();
    await ergebnis;
    ergebnis = sitzung.unhold();
    reInvites[3].annehmen();
    await ergebnis;
    expect(spur.enabled).toBe(false);
    sitzung.mute(false);
    expect(spur.enabled).toBe(true);
});

test("Halten abgelehnt: Mikrofon wieder wie vorher; Fortsetzen abgelehnt: bleibt aus", async () => {
    const { sitzung, spur, reInvites } = sitzungMitTon();
    let ergebnis = sitzung.hold();
    expect(spur.enabled).toBe(false);
    reInvites[0].ablehnen(491);
    await expect(ergebnis).rejects.toThrow(/491/);
    expect(spur.enabled).toBe(true);
    // stumm bleibt stumm, auch nach abgelehntem Halten
    sitzung.mute(true);
    ergebnis = sitzung.hold();
    reInvites[1].ablehnen(500);
    await expect(ergebnis).rejects.toThrow(/500/);
    expect(spur.enabled).toBe(false);
    sitzung.mute(false);
    ergebnis = sitzung.hold();
    reInvites[2].annehmen();
    await ergebnis;
    ergebnis = sitzung.unhold();
    reInvites[3].ablehnen(488);
    await expect(ergebnis).rejects.toThrow(/488/);
    expect(spur.enabled).toBe(false);
});

test("Verbinden: ohne NOTIFY, aber Anlage hat die gehaltene Leitung beendet – erfolgreich", async () => {
    const { uhr, gehalten, ergebnis, angenommen } = verbindenMitUhr();
    await Promise.resolve();
    angenommen();
    gehalten.beenden();
    await uhr.vorspulen(15_000);
    expect(await ergebnis).toBe("ok");
});

// --- Einstellungen je Anlage: Reason-Header und DTMF-Reihenfolge ------------------------------

test("reason_anderswo aus: CANCEL mit Reason „Call completed elsewhere“ ist 487", async () => {
    const session = fakeSitzung();
    const agent = { ...FAKE_AGENT, _reasonAnderswo: false };
    const sitzung = new SipJsSitzung(agent, session, { ausgehend: false });
    const gemeldet = [];
    sitzung.on("beendet", (daten) => gemeldet.push(daten.grund));
    session.delegate.onCancel(mitReason('SIP;cause=200;text="Call completed elsewhere"'));
    session.beenden();
    await Promise.resolve();
    await Promise.resolve();
    expect(gemeldet).toEqual(["487"]);
});

/** Sitzung mit sendDtmf (RTP) und info (SIP INFO), beides protokolliert. */
function sitzungMitDtmf(agent, { rtp = true, infoAbgelehnt = false, infoAngenommen = false } = {}) {
    const session = fakeSitzung();
    const log = [];
    session.sessionDescriptionHandler = {
        sendDtmf: (ziffer) => {
            log.push(["rtp", ziffer]);
            return rtp;
        },
    };
    session.info = (optionen) => {
        log.push(["info", optionen.requestOptions.body.contentType]);
        // SIP.js meldet eine abgelehnte INFO nur über requestDelegate.onReject
        if (infoAbgelehnt) {
            optionen.requestDelegate.onReject({ message: { statusCode: 415 } });
        } else if (infoAngenommen) {
            optionen.requestDelegate.onAccept({ message: { statusCode: 200 } });
        }
        return Promise.resolve();
    };
    return { sitzung: new SipJsSitzung(agent, session, { ausgehend: true }), log };
}

test("DTMF: Standard sendet RTP zuerst, kein INFO bei Erfolg", async () => {
    const { sitzung, log } = sitzungMitDtmf(FAKE_AGENT);
    sitzung.dtmf("5");
    expect(log).toEqual([["rtp", "5"]]);
});

test("DTMF: Standard fällt ohne RTP auf INFO zurück", async () => {
    const { sitzung, log } = sitzungMitDtmf(FAKE_AGENT, { rtp: false });
    sitzung.dtmf("5");
    expect(log).toEqual([
        ["rtp", "5"],
        ["info", "application/dtmf-relay"],
    ]);
});

test("DTMF: Modus info sendet zuerst INFO application/dtmf-relay", async () => {
    const { sitzung, log } = sitzungMitDtmf({ ...FAKE_AGENT, _dtmfModus: "info" });
    sitzung.dtmf("5");
    await Promise.resolve();
    expect(log).toEqual([["info", "application/dtmf-relay"]]);
});

test("DTMF: Modus info sendet bei angenommenem INFO kein RTP dazu", async () => {
    const { sitzung, log } = sitzungMitDtmf({ ...FAKE_AGENT, _dtmfModus: "info" });
    sitzung.dtmf("5");
    await Promise.resolve();
    await Promise.resolve();
    expect(log).toEqual([["info", "application/dtmf-relay"]]);
});

test("DTMF: Modus info fällt bei abgelehntem INFO (onReject) auf RTP zurück", async () => {
    const { sitzung, log } = sitzungMitDtmf({ ...FAKE_AGENT, _dtmfModus: "info" }, { infoAbgelehnt: true });
    sitzung.dtmf("5");
    await Promise.resolve();
    await Promise.resolve();
    expect(log).toEqual([
        ["info", "application/dtmf-relay"],
        ["rtp", "5"],
    ]);
});

test("DTMF-Ergebnis: Modus info, INFO mit 2xx beantwortet → true", async () => {
    const { sitzung, log } = sitzungMitDtmf({ ...FAKE_AGENT, _dtmfModus: "info" }, { infoAngenommen: true });
    expect(await sitzung.dtmf("1")).toBe(true);
    expect(log).toEqual([["info", "application/dtmf-relay"]]);
});

test("DTMF-Ergebnis: Modus info, INFO abgelehnt und RTP ok → true", async () => {
    const { sitzung, log } = sitzungMitDtmf({ ...FAKE_AGENT, _dtmfModus: "info" }, { infoAbgelehnt: true });
    expect(await sitzung.dtmf("1")).toBe(true);
    expect(log).toEqual([
        ["info", "application/dtmf-relay"],
        ["rtp", "1"],
    ]);
});

test("DTMF-Ergebnis: Modus info, INFO abgelehnt und RTP false → false", async () => {
    const { sitzung } = sitzungMitDtmf(
        { ...FAKE_AGENT, _dtmfModus: "info" },
        { infoAbgelehnt: true, rtp: false }
    );
    expect(await sitzung.dtmf("1")).toBe(false);
});

test("DTMF-Ergebnis: Standard, RTP ok → true ohne INFO", async () => {
    const { sitzung, log } = sitzungMitDtmf(FAKE_AGENT);
    expect(await sitzung.dtmf("1")).toBe(true);
    expect(log).toEqual([["rtp", "1"]]);
});

test("DTMF-Ergebnis: Standard, RTP false und INFO abgelehnt → false", async () => {
    const { sitzung } = sitzungMitDtmf(FAKE_AGENT, { rtp: false, infoAbgelehnt: true });
    expect(await sitzung.dtmf("1")).toBe(false);
});

test("DTMF-Ergebnis: Sitzung nicht aufgebaut (keine Medien, INFO scheitert) → false", async () => {
    const session = fakeSitzung();
    session.sessionDescriptionHandler = undefined;
    session.info = () => Promise.reject(new Error("Session not established"));
    const sitzung = new SipJsSitzung(FAKE_AGENT, session, { ausgehend: true });
    expect(await sitzung.dtmf("1")).toBe(false);
    const info = new SipJsSitzung({ ...FAKE_AGENT, _dtmfModus: "info" }, session, { ausgehend: true });
    expect(await info.dtmf("1")).toBe(false);
});

test("DTMF-Ergebnis: TestAgent meldet gesendet", async () => {
    const agent = new TestAgent({}, { uhr: new FakeUhr() });
    expect(await agent.invite("600").dtmf("1")).toBe(true);
});

test("SipJsAgent liest reason_anderswo und dtmf_modus aus dem Zugang", () => {
    const SIP = { UserAgent: class { constructor() {} } };
    SIP.UserAgent.makeURI = () => ({});
    const zugang = { sip_domain: "a.test", sip_benutzer: "100", ws_url: "wss://a.test" };
    const standard = new SipJsAgent(zugang, SIP);
    expect(standard._reasonAnderswo).toBe(true);
    expect(standard._dtmfModus).toBe("rfc4733");
    const anders = new SipJsAgent({ ...zugang, reason_anderswo: false, dtmf_modus: "info" }, SIP);
    expect(anders._reasonAnderswo).toBe(false);
    expect(anders._dtmfModus).toBe("info");
});

test("SipJsAgent: # im Ziel geht als %23 in die URI (Kennziffern wie *21*…#)", () => {
    const uris = [];
    const SIP = { UserAgent: class { constructor() {} } };
    SIP.UserAgent.makeURI = (text) => {
        uris.push(text);
        return {};
    };
    const agent = new SipJsAgent({ sip_domain: "a.test", sip_benutzer: "100", ws_url: "wss://a.test" }, SIP);
    agent._uri("*21*004930231251#");
    agent._uri("*72");
    expect(uris.slice(-2)).toEqual(["sip:*21*004930231251%23@a.test", "sip:*72@a.test"]);
});

// --- ICE/TURN -------------------------------------------------------------------------

test("iceServer: ice_servers mit TURN wird unverändert übernommen", () => {
    const liste = [{ urls: ["turns:t.example:5349"], username: "u", credential: "c" }];
    expect(iceServer({ ice_servers: liste })).toEqual(liste);
    const mitStun = [
        { urls: ["stun:stun.example.org:3478"] },
        { urls: ["turn:turn.example.org:3478?transport=udp", "turns:turn.example.org:5349"], username: "1:2", credential: "x" },
    ];
    expect(iceServer({ ice_servers: mitStun, ice_server_urls: ["stun:stun.example.org:3478"] })).toEqual(mitStun);
});

test("iceServer: alte Form mit ice_server_urls funktioniert weiter", () => {
    expect(iceServer({ ice_server_urls: ["stun:stun.example.org:3478"] })).toEqual([
        { urls: ["stun:stun.example.org:3478"] },
    ]);
    expect(iceServer({ ice_server_urls: ["turn:turn.example.org"] })).toEqual([]);
    expect(iceServer({})).toEqual([]);
    expect(iceServer(null)).toEqual([]);
    // Frühere Aufrufform: direkt die URL-Liste
    expect(iceServer(["stun:stun.example.org"])).toEqual([{ urls: ["stun:stun.example.org"] }]);
});

test("iceServer: leere ice_servers-Liste heißt keine ICE-Server", () => {
    expect(iceServer({ ice_servers: [], ice_server_urls: ["stun:stun.example.org"] })).toEqual([]);
});

test("iceServer: fehlerhafte Einträge werden verworfen", () => {
    const gut = { urls: ["turn:turn.example.org"], username: "u", credential: "c" };
    expect(
        iceServer({
            ice_servers: [
                null,
                "stun:stun.example.org",
                { urls: "stun:stun.example.org" },
                { urls: [] },
                { urls: ["http://x"] },
                { urls: ["stun:ok.example.org", 5] },
                { urls: ["turn:turn.example.org"] },
                { urls: ["turn:turn.example.org"], username: 1, credential: "c" },
                { urls: ["turn:turn.example.org"], username: "u", credential: {} },
                gut,
            ],
        })
    ).toEqual([gut]);
});

test("iceServer: nur urls, username und credential werden weitergegeben", () => {
    expect(
        iceServer({
            ice_servers: [{ urls: ["turns:t.example:5349"], username: "u", credential: "c", credentialType: "oauth", extra: 1 }],
        })
    ).toEqual([{ urls: ["turns:t.example:5349"], username: "u", credential: "c" }]);
});

test("SipJsAgent übergibt ice_servers an die PeerConnection", () => {
    const merker = {};
    const SIP = {
        UserAgent: class {
            constructor(optionen) {
                merker.optionen = optionen;
            }
        },
    };
    SIP.UserAgent.makeURI = () => ({});
    const liste = [{ urls: ["turns:t.example:5349"], username: "u", credential: "c" }];
    new SipJsAgent({ sip_domain: "a.test", sip_benutzer: "100", ws_url: "wss://a.test", ice_servers: liste }, SIP);
    expect(merker.optionen.sessionDescriptionHandlerFactoryOptions.peerConnectionConfiguration.iceServers).toEqual(liste);
});

test("SipJsAgent.iceServerSetzen: neue Sitzungen bekommen die neue Liste", () => {
    const merker = {};
    const SIP = {
        UserAgent: class {
            constructor(optionen) {
                // wie SIP.js 0.21.2: Optionen nur eine Ebene tief kopiert
                merker.optionen = { ...optionen };
            }
        },
    };
    SIP.UserAgent.makeURI = () => ({});
    const alt = [{ urls: ["turns:t.example:5349"], username: "1:a", credential: "a" }];
    const neu = [{ urls: ["turns:t.example:5349"], username: "2:b", credential: "b" }];
    const agent = new SipJsAgent(
        { sip_domain: "a.test", sip_benutzer: "100", ws_url: "wss://a.test", ice_servers: alt },
        SIP
    );
    const konfig = merker.optionen.sessionDescriptionHandlerFactoryOptions.peerConnectionConfiguration;
    expect(konfig.iceServers).toEqual(alt);
    agent.iceServerSetzen(neu);
    // die SDH-Fabrik liest dieses Objekt für jede neue Sitzung
    expect(
        merker.optionen.sessionDescriptionHandlerFactoryOptions.peerConnectionConfiguration.iceServers
    ).toEqual(neu);
    agent.iceServerSetzen([{ urls: ["turn:x.example"] }]);
    expect(konfig.iceServers).toEqual([]);
});

test("Eingehendes REFER wird abgelehnt, kein neuer Anruf, Gespräch läuft weiter", async () => {
    for (const ausgehend of [true, false]) {
        const session = fakeSitzung();
        let neu = 0;
        session.invite = session.makeInviter = () => neu++;
        const sitzung = new SipJsSitzung(FAKE_AGENT, session, { ausgehend });
        const beendet = [];
        sitzung.on("beendet", () => beendet.push(1));
        let abgelehnt = 0;
        let angenommen = 0;
        session.delegate.onRefer({
            reject: () => Promise.resolve(abgelehnt++),
            accept: () => Promise.resolve(angenommen++),
            makeInviter: () => neu++,
        });
        await Promise.resolve();
        expect(abgelehnt).toBe(1);
        expect(angenommen).toBe(0);
        expect(neu).toBe(0);
        expect(beendet.length).toBe(0);
        // Delegate-Felder bleiben erhalten (onCancel nur bei eingehenden Sitzungen)
        expect(typeof session.delegate.onCancel).toBe(ausgehend ? "undefined" : "function");
        // ablehnen wirft: kein Absturz
        session.delegate.onRefer({ reject: () => { throw new Error("x"); } });
    }
});

test("Eigenes REFER (refer) funktioniert weiter trotz onRefer-Delegate", async () => {
    const gehalten = fakeSitzung();
    let ziel;
    gehalten.refer = (z) => {
        ziel = z;
        return Promise.resolve();
    };
    const agent = { ...FAKE_AGENT, _uri: (nummer) => ({ nummer }) };
    const sitzung = new SipJsSitzung(agent, gehalten, { ausgehend: false });
    expect(typeof gehalten.delegate.onRefer).toBe("function");
    sitzung.refer("+4917012345");
    await Promise.resolve();
    expect(ziel.nummer).toBe("+4917012345");
});
