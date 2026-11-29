import { describe, expect, test } from "@odoo/hoot";
import { click } from "@odoo/hoot-dom";
import { animationFrame } from "@odoo/hoot-mock";
import { EventBus, reactive } from "@odoo/owl";
import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import { mockService, mountWithCleanup } from "@web/../tests/web_test_helpers";

import { AnlagePruefen } from "@wb_voip/pruefung/pruefung";

import { FakeAudioContext, FakeUhr } from "./sip_fake";

describe.current.tags("desktop");

defineMailModels();

/** Dienst-Attrappe: verbunden, Prüfanruf scheitert sofort (zählt nur die Versuche). */
function telefonAttrappe() {
    const versuche = [];
    return {
        versuche,
        state: reactive({ status: "verbunden", halter: true, fehler: null, anruf: null }),
        bus: new EventBus(),
        uhr: new FakeUhr(),
        belegt: () => false,
        pruefanrufStarten(nummer) {
            versuche.push(nummer);
            throw new Error("Testabbruch");
        },
        pruefanrufBeenden: async () => {},
    };
}

/** ORM nur für wb.voip.anlage ersetzen, sonst wie gehabt. */
function ormMit(aufrufe) {
    mockService("orm", {
        async call(model, method, args, kwargs) {
            if (model === "wb.voip.anlage") {
                aufrufe.push(method);
                if (method === "read") {
                    return [{ id: 1, pruef_nummer: "600", pruefen_moeglich: true }];
                }
                return 7;
            }
            return super.call(model, method, args, kwargs);
        },
    });
}

const PROPS = {
    action: { params: { anlage_id: 1 } },
    audioKontextFabrik: () => new FakeAudioContext(),
};

test("Anlage prüfen (Ansicht): startet erst per Knopf, erneutes Einhängen wählt nicht", async () => {
    const telefon = telefonAttrappe();
    mockService("wb_voip_telefon", () => telefon);
    const aufrufe = [];
    ormMit(aufrufe);
    await mountWithCleanup(AnlagePruefen, { props: PROPS });
    await animationFrame();
    expect(aufrufe).toEqual([]);
    expect(telefon.versuche).toEqual([]);
    expect(".o_wb_voip_pruefung_start").toHaveText("Start check");
    await click(".o_wb_voip_pruefung_start");
    await animationFrame();
    expect(telefon.versuche).toEqual(["600"]);
    expect(aufrufe).toEqual(["read", "wb_voip_pruefung_speichern"]);
    expect(".o_wb_voip_pruefung_start").toHaveText("Check again");
    // wie Breadcrumb/Verlauf: dieselbe Aktion erneut eingehängt
    await mountWithCleanup(AnlagePruefen, { props: PROPS });
    await animationFrame();
    expect(telefon.versuche).toEqual(["600"]);
    expect(aufrufe).toEqual(["read", "wb_voip_pruefung_speichern"]);
});

test("Anlage prüfen (Ansicht): ohne anlage_id Hinweis und kein Start-Knopf", async () => {
    const telefon = telefonAttrappe();
    mockService("wb_voip_telefon", () => telefon);
    await mountWithCleanup(AnlagePruefen, { props: { action: { params: {} } } });
    expect(".o_wb_voip_pruefung .alert-warning").toHaveText(
        "Please start the check from the PBX form."
    );
    expect(".o_wb_voip_pruefung_start").toHaveCount(0);
    expect(telefon.versuche).toEqual([]);
});

test("Anlage prüfen (Ansicht): Zurück stellt die vorige Ansicht wieder her", async () => {
    mockService("wb_voip_telefon", () => telefonAttrappe());
    const wiederhergestellt = [];
    mockService("action", {
        async restore(jsId) {
            wiederhergestellt.push(jsId ?? null);
        },
        async doAction() {
            throw new Error("Zurück darf keine neue Aktion öffnen");
        },
    });
    await mountWithCleanup(AnlagePruefen, { props: PROPS });
    await click(".o_wb_voip_pruefung_zurueck");
    await animationFrame();
    expect(wiederhergestellt).toEqual([null]);
});
