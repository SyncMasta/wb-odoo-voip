import { afterEach, beforeEach, describe, expect, test } from "@odoo/hoot";
import { click, queryFirst, waitFor } from "@odoo/hoot-dom";
import { animationFrame } from "@odoo/hoot-mock";
import { reactive } from "@odoo/owl";
import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import { getService, mockService, mountWithCleanup } from "@web/../tests/web_test_helpers";
import { translatedTerms, translationLoaded } from "@web/core/l10n/translation";
import { MainComponentsContainer } from "@web/core/main_components_container";

import { FakeSender, FakeSpur } from "@wb_voip/../tests/sip_fake";

import { AufnahmeDienst } from "@wb_voip_transkript/aufnahme_dienst";
import { EinwilligungDialog, sichereUrl } from "@wb_voip_transkript/einwilligung_dialog";

import { FakeAnsageKontext } from "./aufnahme_fake";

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

const STATUS = Object.freeze({
    moeglich: true,
    grund: false,
    kontakt: "nachfragen",
    schriftlich_am: false,
    ansage_text: "<p class=\"o_test_ansage\">Firma &lt;X&gt; nimmt auf</p>",
    ansage_audio_url: "/wb_voip_transkript/ansage/10",
    datenschutz_url: "https://firma.example/datenschutz",
    auftrag: false,
});

/** Aufnahme-Dienst mit Fake-Telefon (eine Leitung, Sender mit Mikrofon-Spur); starten wird mitgeschrieben. */
function dienstMitTelefon() {
    const mikro = new FakeSpur("mikro");
    const sender = new FakeSender(mikro);
    const ctx = new FakeAnsageKontext();
    const geladen = [];
    const starts = [];
    const dienst = new AufnahmeDienst({
        orm: { call: async () => ({}) },
        telefon: {
            state: reactive({ halter: true, anruf: null }),
            laufendeMedien: (id) => (id === 10 ? { sender, mikrofon: {}, empfang: {} } : null),
        },
        uhr: { setInterval() {}, clearInterval() {}, setTimeout() {}, clearTimeout() {} },
        audioKontext: () => ctx,
        laden: async (url) => {
            geladen.push(url);
            return new ArrayBuffer(4);
        },
    });
    dienst.starten = async (...args) => {
        starts.push(args);
        return dienst.startAntwort || {};
    };
    dienst.loeschungen = [];
    dienst.ablehnungLoeschen = async (anrufId) => {
        dienst.loeschungen.push(anrufId);
        return dienst.loeschAntwort || { geloescht: 1 };
    };
    return { dienst, sender, mikro, ctx, geladen, starts };
}

async function oeffnen(status, dienst = dienstMitTelefon().dienst) {
    mockService("wb_voip_transkript.aufnahme", dienst);
    await mountWithCleanup(MainComponentsContainer);
    getService("dialog").add(EinwilligungDialog, { anrufId: 10, status });
    await animationFrame();
}

test("kontakt abgelehnt zeigt keinen knopf", async () => {
    await oeffnen({ ...STATUS, moeglich: false, kontakt: "abgelehnt", grund: "refused" });
    expect(".o_wb_voip_transkript_abgelehnt").toHaveCount(1);
    expect(".o_wb_voip_transkript_zustimmen").toHaveCount(0);
    expect(".o_wb_voip_transkript_ablehnen").toHaveCount(0);
    expect(".o_wb_voip_transkript_start_schriftlich").toHaveCount(0);
    expect(".o_wb_voip_transkript_ansage_abspielen").toHaveCount(0);
});

test("schriftlich zeigt datum und startknopf", async () => {
    const t = dienstMitTelefon();
    await oeffnen({ ...STATUS, kontakt: "schriftlich", schriftlich_am: "2026-11-03" }, t.dienst);
    expect(".o_wb_voip_transkript_schriftlich").toHaveCount(1);
    expect(".o_wb_voip_transkript_schriftlich").toHaveText(/since 11\/03\/2026\./);
    expect(".o_wb_voip_transkript_zustimmen").toHaveCount(0);
    expect(".o_wb_voip_transkript_ablehnen").toHaveCount(0);
    await click(".o_wb_voip_transkript_start_schriftlich");
    await animationFrame();
    expect(t.starts).toEqual([[10, "schriftlich", { dauerhaftAblehnen: false, ansageAutomatisch: false }]]);
    // Dialog schließt nach dem Start
    expect(".o_wb_voip_transkript_dialog").toHaveCount(0);
});

test("nachfragen zeigt zustimmen und ablehnen", async () => {
    const t = dienstMitTelefon();
    await oeffnen(STATUS, t.dienst);
    expect(".o_wb_voip_transkript_zustimmen").toHaveCount(1);
    expect(".o_wb_voip_transkript_ablehnen").toHaveCount(1);
    // Ansage als HTML (vom Server escaped), kein Rohtext
    expect(".o_wb_voip_transkript_ansage p.o_test_ansage").toHaveText("Firma <X> nimmt auf");
    // Datenschutz-Link öffnet extern ohne Opener
    const link = queryFirst(".o_wb_voip_transkript_datenschutz");
    expect(link.getAttribute("href")).toBe("https://firma.example/datenschutz");
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
    // Ablehnen, dauerhaft merken
    await click(".o_wb_voip_transkript_dauerhaft");
    await click(".o_wb_voip_transkript_ablehnen");
    await animationFrame();
    expect(t.starts).toEqual([[10, "abgelehnt", { dauerhaftAblehnen: true, ansageAutomatisch: false }]]);
});

test("ansage abspielen nutzt replaceTrack und stellt mikro zurück", async () => {
    const t = dienstMitTelefon();
    await oeffnen(STATUS, t.dienst);
    await click(".o_wb_voip_transkript_ansage_abspielen");
    for (let i = 0; i < 20; i++) {
        await Promise.resolve();
    }
    await animationFrame();
    expect(t.geladen).toEqual(["/wb_voip_transkript/ansage/10"]);
    expect(t.sender.ersetzungen.length).toBe(1);
    expect(t.sender.track).not.toBe(t.mikro);
    expect(".o_wb_voip_transkript_ansage_laeuft").toHaveCount(1);
    // Knöpfe gesperrt, solange die Ansage läuft
    expect(".o_wb_voip_transkript_zustimmen").toHaveAttribute("disabled");
    t.ctx.ansage.fertig();
    // Rückgabe des Mikrofons und Kontext-Schließen laufen über mehrere Versprechen
    await waitFor(".o_wb_voip_transkript_ansage_gespielt");
    expect(t.sender.ersetzungen.length).toBe(2);
    expect(t.sender.track).toBe(t.mikro);
    expect(".o_wb_voip_transkript_ansage_gespielt").toHaveCount(1);
    await click(".o_wb_voip_transkript_zustimmen");
    await animationFrame();
    expect(t.starts).toEqual([[10, "zugestimmt", { dauerhaftAblehnen: false, ansageAutomatisch: true }]]);
});

test("ohne Ansage-Audio: vorlesen, Start meldet nicht automatisch", async () => {
    const t = dienstMitTelefon();
    await oeffnen({ ...STATUS, ansage_audio_url: false, datenschutz_url: "javascript:alert(1)" }, t.dienst);
    expect(".o_wb_voip_transkript_ansage_abspielen").toHaveCount(0);
    expect(".o_wb_voip_transkript_datenschutz").toHaveCount(0);
    await click(".o_wb_voip_transkript_zustimmen");
    await animationFrame();
    expect(t.starts).toEqual([[10, "zugestimmt", { dauerhaftAblehnen: false, ansageAutomatisch: false }]]);
});

test("Fehler beim Start bleibt im Dialog sichtbar", async () => {
    const t = dienstMitTelefon();
    t.dienst.starten = async () => {
        const fehler = new Error("x");
        fehler.data = { message: "No transcription provider configured." };
        throw fehler;
    };
    await oeffnen(STATUS, t.dienst);
    await click(".o_wb_voip_transkript_zustimmen");
    await animationFrame();
    expect(".o_wb_voip_transkript_fehler").toHaveText("No transcription provider configured.");
    expect(".o_wb_voip_transkript_dialog").toHaveCount(1);
});

test("sichereUrl lässt nur http(s) zu", () => {
    expect(sichereUrl("https://a.example/x")).toBe("https://a.example/x");
    expect(sichereUrl("http://a.example/")).toBe("http://a.example/");
    expect(sichereUrl("javascript:alert(1)")).toBe("");
    expect(sichereUrl("data:text/html,x")).toBe("");
    expect(sichereUrl("/relativ")).toBe("");
    expect(sichereUrl(false)).toBe("");
});

test("ablehnen mit vorhandenen aufnahmen: manager löscht nach rückfrage", async () => {
    const t = dienstMitTelefon();
    t.dienst.startAntwort = { abgelehnt: true, loeschenFragen: true, manager: true };
    await oeffnen(STATUS, t.dienst);
    await click(".o_wb_voip_transkript_dauerhaft");
    await click(".o_wb_voip_transkript_ablehnen");
    await animationFrame();
    // Einwilligungsdialog zu, Rückfrage offen
    expect(".o_wb_voip_transkript_ablehnen").toHaveCount(0);
    await waitFor(".modal-footer .btn-primary");
    expect(".modal-footer .btn-primary").toHaveText("Delete recordings");
    await click(".modal-footer .btn-primary");
    await animationFrame();
    expect(t.dienst.loeschungen).toEqual([10]);
});

test("ablehnen mit vorhandenen aufnahmen: ohne managerrecht nur bitte an die manager", async () => {
    const t = dienstMitTelefon();
    t.dienst.startAntwort = { abgelehnt: true, loeschenFragen: true, manager: false };
    t.dienst.loeschAntwort = { gemeldet: true };
    await oeffnen(STATUS, t.dienst);
    await click(".o_wb_voip_transkript_ablehnen");
    await animationFrame();
    await waitFor(".modal-footer .btn-primary");
    expect(".modal-footer .btn-primary").toHaveText("Ask transcript managers");
    await click(".modal-footer .btn-primary");
    await animationFrame();
    expect(t.dienst.loeschungen).toEqual([10]);
});

test("ablehnen ohne vorhandene aufnahmen fragt nicht", async () => {
    const t = dienstMitTelefon();
    t.dienst.startAntwort = { abgelehnt: true, loeschenFragen: false, manager: true };
    await oeffnen(STATUS, t.dienst);
    await click(".o_wb_voip_transkript_ablehnen");
    await animationFrame();
    expect(".modal").toHaveCount(0);
    expect(t.dienst.loeschungen).toEqual([]);
});
