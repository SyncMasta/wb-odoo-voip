import { afterEach, beforeEach, describe, expect, test } from "@odoo/hoot";
import { animationFrame, Deferred } from "@odoo/hoot-mock";
import { reactive } from "@odoo/owl";
import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import { mockService, mountWithCleanup, patchWithCleanup } from "@web/../tests/web_test_helpers";
import { translatedTerms, translationLoaded } from "@web/core/l10n/translation";
import { session } from "@web/session";

import { Softphone } from "@wb_voip/softphone/softphone";
import { TelefonDienst } from "@wb_voip/dienste/telefon_dienst";

import {
    FakeAgentFabrik,
    FakeKanalNetz,
    FakeKlaenge,
    FakeOrm,
    FakeSperren,
    FakeUhr,
} from "@wb_voip/../tests/sip_fake";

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

const NUR_VERBUNDEN = "Recording is only possible during a connected call.";

/**
 * Softphone mit echtem Telefon-Dienst; der Aufnahme-Status antwortet wie der Server:
 * vor ``wb_voip_angenommen`` steht der Anruf dort noch nicht auf „läuft“.
 */
async function softphoneMitAufnahme() {
    const uhr = new FakeUhr();
    const fabrik = new FakeAgentFabrik(uhr);
    const orm = new FakeOrm();
    orm.antworten["wb.voip.anruf.wb_voip_kontext"] = (args) => ({
        anruf: { id: args[0][0] },
        kontakt: false,
        protokolle: [],
        aufgaben: [],
        aktionen: [],
    });
    orm.antworten["wb.voip.anruf.wb_voip_aktionen"] = () => [];
    // Antwort auf „wb_voip_angenommen“ hält der Test zurück (wie ein langsamer Server)
    const angenommen = new Deferred();
    const serverLaeuft = new Set();
    orm.antworten["wb.voip.anruf.wb_voip_angenommen"] = async (args) => {
        await angenommen;
        serverLaeuft.add(args[0][0]);
        return { id: args[0][0], zustand: "laeuft" };
    };
    const dienst = new TelefonDienst({
        orm,
        sperren: new FakeSperren(),
        kanal: new FakeKanalNetz().kanal(),
        uhr,
        tabId: "tab-ui",
        agentFabrik: fabrik.fabrik,
        klaenge: new FakeKlaenge(),
    });
    dienst.start();
    await uhr.vorspulen(0);
    const aufnahme = {
        state: reactive({
            laeuft: false,
            pausiert: false,
            sekunden: 0,
            auftragId: null,
            anrufId: null,
            hinweis: null,
            fremd: null,
            widerrufLaeuft: false,
            beendet: null,
        }),
        abfragen: [],
        async status(id) {
            this.abfragen.push(id);
            return serverLaeuft.has(id)
                ? { moeglich: true, grund: false, kontakt: "nachfragen" }
                : { moeglich: false, grund: NUR_VERBUNDEN };
        },
        hindernis: () => null,
        stoppen: async () => {},
        widerrufen: async () => true,
        ansageAbbrechen() {},
    };
    patchWithCleanup(session, { wb_voip_transkript_benutzer: true });
    mockService("wb_voip_telefon", () => dienst);
    mockService("wb_voip_transkript.aufnahme", aufnahme);
    mockService("action", { doAction: (aktion) => Promise.resolve(aktion) });
    await mountWithCleanup(Softphone);
    return { dienst, uhr, fabrik, aufnahme, angenommen };
}

test("Aufnehmen-Knopf wird nach der Annahme beim Server aktiv", async () => {
    const { dienst, uhr, fabrik, aufnahme, angenommen } = await softphoneMitAufnahme();
    await dienst.waehlen("0170 1234567");
    await uhr.vorspulen(0);
    await animationFrame();
    fabrik.letzterAgent.invites[0].gegenstelleNimmtAn();
    await uhr.vorspulen(0);
    await animationFrame();
    await animationFrame();
    const knopf = ".o_wb_voip_anrufansicht .o_wb_voip_transkript_aufnehmen";
    expect(knopf).toHaveCount(1);
    // Client läuft schon, der Server noch nicht: grau mit Grund
    expect(knopf).toHaveAttribute("aria-disabled", "true");
    expect(knopf).toHaveAttribute("title", NUR_VERBUNDEN);
    angenommen.resolve();
    await uhr.vorspulen(0);
    await animationFrame();
    await animationFrame();
    // Status nach „wb_voip_angenommen“ erneut geholt: Knopf nicht mehr grau
    expect(aufnahme.abfragen.at(-1)).toBe(10);
    expect(knopf).toHaveAttribute("aria-disabled", "false");
    expect(knopf).toHaveAttribute("title", "Record call (with consent)");
    dienst.stop();
});
