import { afterEach, beforeEach, describe, expect, test } from "@odoo/hoot";
import { click, queryAllTexts, queryOne } from "@odoo/hoot-dom";
import { animationFrame } from "@odoo/hoot-mock";
import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import { mockService, mountWithCleanup } from "@web/../tests/web_test_helpers";
import { translatedTerms, translationLoaded } from "@web/core/l10n/translation";

import { HeadsetDienst } from "@wb_voip_headset/headset_dienst";
import { HeadsetEinstellung } from "@wb_voip_headset/headset_einstellung";

import { FakeGeraet, FakeHid, FakeKanal, befehleAttrappe, ruhe, telefonAttrappe, uhr } from "./headset_fake";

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

function dienst({ hid, halter = true } = {}) {
    const d = new HeadsetDienst({
        hid,
        befehle: befehleAttrappe(),
        telefon: telefonAttrappe(halter),
        notification: { add() {} },
        kanalFabrik: () => new FakeKanal(),
        jetzt: uhr().jetzt,
    });
    d.start();
    return d;
}

async function einbinden(d) {
    mockService("wb_voip_headset", () => d);
    await mountWithCleanup(HeadsetEinstellung, { props: { record: {} }, noMainContainer: true });
    await animationFrame();
}

test("ohne WebHID: Hinweis statt Verbinden-Knopf", async () => {
    await einbinden(dienst({ hid: null }));
    expect(".o_wb_voip_headset_verbinden").toHaveCount(0);
    expect(".o_wb_voip_headset_hinweis").toHaveText(/Chrome or Edge/);
});

test("Verbinden per Klick zeigt Gerät mit Hex-IDs, Selbsttest listet Tasten, Trennen", async () => {
    const geraet = new FakeGeraet({ productName: "Demo Headset", vendorId: 0x6993, productId: 0x0b0c });
    const hid = new FakeHid({ angeboten: [geraet] });
    const d = dienst({ hid });
    await einbinden(d);
    expect(".o_wb_voip_headset_geraet").toHaveCount(0);
    await click(".o_wb_voip_headset_verbinden");
    await ruhe();
    await animationFrame();
    expect(hid.anfragen.length).toBe(1);
    expect(".o_wb_voip_headset_geraet").toHaveText(/Demo Headset/);
    expect(".o_wb_voip_headset_geraet").toHaveText(/0x6993/);
    expect(".o_wb_voip_headset_geraet").toHaveText(/0x0B0C/);
    expect(".o_wb_voip_headset_geraet").toHaveText(/Yealink/);
    expect(".o_wb_voip_headset_status").toHaveText("Connected");
    geraet.druecken(1, [0b010]);
    await ruhe();
    await animationFrame();
    expect(queryAllTexts(".o_wb_voip_headset_selbsttest li").join(" ")).toMatch(/Mute/);
    await click(".o_wb_voip_headset_trennen");
    await ruhe();
    await animationFrame();
    expect(geraet.vergessen).toBe(true);
    expect(".o_wb_voip_headset_verbinden").toHaveCount(1);
});

test("Neben-Tab: Hinweis, dass der Selbsttest im Telefon-Tab läuft", async () => {
    const geraet = new FakeGeraet();
    const hid = new FakeHid({ erlaubt: [geraet] });
    const d = dienst({ hid, halter: false });
    await einbinden(d);
    await ruhe();
    await animationFrame();
    expect(".o_wb_voip_headset_geraet").toHaveText(/Test Headset/);
    expect(".o_wb_voip_headset_status").toHaveText(/another Odoo tab/);
    expect(queryOne(".o_wb_voip_headset_selbsttest_hinweis")).not.toBe(null);
});

test("Telefon läuft nirgends: Hinweis, dass das Headset mit dem Telefon startet", async () => {
    const geraet = new FakeGeraet();
    const hid = new FakeHid({ erlaubt: [geraet] });
    const d = dienst({ hid, halter: false });
    d.telefon.state.status = "aus";
    await einbinden(d);
    await ruhe();
    await animationFrame();
    expect(".o_wb_voip_headset_status").toHaveText(/as soon as the phone is running/);
    expect(geraet.opened).toBe(false);
});
