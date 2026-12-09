import { EventBus, reactive } from "@odoo/owl";

/** Erweiterte HID-Usage (Seite << 16 | Nummer), wie WebHID sie in ``items`` liefert. */
export const EXT = (seite, nummer) => ((seite << 16) | nummer) >>> 0;

const FELD = (usages, werte = {}) => ({
    usages,
    isRange: false,
    usageMinimum: 0,
    usageMaximum: 0,
    reportSize: 1,
    reportCount: usages.length || 1,
    isAbsolute: true,
    isArray: false,
    isConstant: false,
    logicalMinimum: 0,
    logicalMaximum: 1,
    ...werte,
});
const FUELLUNG = (bits) => FELD([], { reportSize: bits, reportCount: 1, isConstant: true });

/**
 * Report-Deskriptoren eines Telefonie-Headsets.
 *
 * Eingabe-Report 1: Bit 0 Hook Switch, Bit 1 Phone Mute (Impuls), Bit 2 Flash, 5 Bit Füllung.
 * Mit ``versatz`` steht vor den Tasten ein Herstellerbyte (Hook dann in Bit 8).
 * Ausgabe-Report 2: Off-Hook, Mute, Ring (je 1 Bit), 5 Bit Füllung.
 */
export function telefonieSammlungen({
    hookAbsolut = true,
    mitLed = true,
    versatz = false,
    alsArray = false,
    stummAbsolut = false,
} = {}) {
    let tasten;
    if (alsArray) {
        // Tasten als Array-Feld: der Wert nennt die gedrückte Usage (1 = Hook, 2 = Mute, 3 = Flash)
        tasten = [
            FELD([EXT(0x0b, 0x20), EXT(0x0b, 0x2f), EXT(0x0b, 0x21)], {
                isArray: true,
                reportSize: 8,
                reportCount: 1,
                logicalMinimum: 1,
                logicalMaximum: 3,
            }),
        ];
    } else {
        tasten = [
            FELD([EXT(0x0b, 0x20)], { isAbsolute: hookAbsolut }),
            FELD([EXT(0x0b, 0x2f)], { isAbsolute: stummAbsolut }),
            FELD([EXT(0x0b, 0x21)], { isAbsolute: false }),
            FUELLUNG(5),
        ];
    }
    const eingabe = { reportId: 1, items: versatz ? [FELD([EXT(0xff00, 0x01)], { reportSize: 8 }), ...tasten] : tasten };
    const ausgabe = mitLed
        ? [
              {
                  reportId: 2,
                  items: [FELD([EXT(0x08, 0x17), EXT(0x08, 0x09), EXT(0x08, 0x18)]), FUELLUNG(5)],
              },
          ]
        : [];
    return [
        {
            usagePage: 0x0b,
            usage: 0x05,
            type: 1,
            children: [],
            inputReports: [eingabe],
            outputReports: ausgabe,
            featureReports: [],
        },
    ];
}

/** Nur die LEDs als eigene Top-Level-Sammlung (LED-Seite), Ausgabe-Report 2 wie oben. */
export function ledSammlungen() {
    return [
        {
            usagePage: 0x08,
            usage: 0x01,
            type: 1,
            children: [],
            inputReports: [],
            outputReports: [
                { reportId: 2, items: [FELD([EXT(0x08, 0x17), EXT(0x08, 0x09), EXT(0x08, 0x18)]), FUELLUNG(5)] },
            ],
            featureReports: [],
        },
    ];
}

/**
 * Funk-Headset mit USB-Dongle in einem HIDDevice-Objekt (Aufbau nach einem echten Gerät):
 * Consumer-Report 1 (Lauter, Leiser, Play/Pause … als Bits, 2 Byte), Hersteller-Report 155 (1 Byte),
 * Telephony-Report 2 (Hook absolut, Line Busy, Phone Mute, Flash, Redial, Speed Dial, eine Taste;
 * 2 Byte) und Ausgabe-Report 3 mit Off-Hook, Mute und Ring.
 */
export function dongleSammlungen() {
    return [
        {
            usagePage: 0x0c,
            usage: 0x01,
            type: 1,
            children: [],
            inputReports: [
                {
                    reportId: 1,
                    items: [
                        FELD([0xe9, 0xea, 0xe2, 0xcd, 0xb5, 0xb6, 0xb1, 0xb7].map((u) => EXT(0x0c, u))),
                        FUELLUNG(8),
                    ],
                },
            ],
            outputReports: [],
            featureReports: [],
        },
        {
            usagePage: 0xff99,
            usage: 0x01,
            type: 1,
            children: [],
            inputReports: [{ reportId: 155, items: [FELD([EXT(0xff99, 0x04)], { reportSize: 8 })] }],
            outputReports: [],
            featureReports: [],
        },
        {
            usagePage: 0x0b,
            usage: 0x05,
            type: 1,
            children: [],
            inputReports: [
                {
                    reportId: 2,
                    items: [
                        FELD([EXT(0x0b, 0x20)]),
                        FELD([EXT(0x0b, 0x97)]),
                        FELD([EXT(0x0b, 0x2f)], { isAbsolute: false }),
                        FELD([EXT(0x0b, 0x21)], { isAbsolute: false }),
                        FELD([EXT(0x0b, 0x24)], { isAbsolute: false }),
                        FELD([EXT(0x0b, 0x50)], { isAbsolute: false }),
                        FELD([EXT(0x09, 0x07)], { isAbsolute: false }),
                        FUELLUNG(9),
                    ],
                },
            ],
            outputReports: [
                { reportId: 3, items: [FELD([EXT(0x08, 0x17), EXT(0x08, 0x09), EXT(0x08, 0x18)]), FUELLUNG(5)] },
            ],
            featureReports: [],
        },
    ];
}

/**
 * Jabra-artiges Headset mit USB-Dongle (Aufbau nach Jabra Link 380, Selbsttest vom 07.12.2026) in einem
 * HIDDevice-Objekt: Consumer-Report 1, Hersteller-Report 155 (2 Byte), Telephony-Report 2 (Hook absolut,
 * Phone Mute, Flash, Redial; 1 Byte) und Ausgabe-Report 2 mit Off-Hook, Ring, Mute, Hold und Microphone.
 */
export function jabraSammlungen() {
    return [
        {
            usagePage: 0x0c,
            usage: 0x01,
            type: 1,
            children: [],
            inputReports: [{ reportId: 1, items: [FELD([0xe9, 0xea].map((u) => EXT(0x0c, u))), FUELLUNG(6)] }],
            outputReports: [],
            featureReports: [],
        },
        {
            usagePage: 0xff30,
            usage: 0x01,
            type: 1,
            children: [],
            inputReports: [{ reportId: 155, items: [FELD([EXT(0xff30, 0x20)], { reportSize: 16 })] }],
            outputReports: [],
            featureReports: [],
        },
        {
            usagePage: 0x0b,
            usage: 0x05,
            type: 1,
            children: [],
            inputReports: [
                {
                    reportId: 2,
                    items: [
                        FELD([EXT(0x0b, 0x20)]),
                        FELD([EXT(0x0b, 0x2f)], { isAbsolute: false }),
                        FELD([EXT(0x0b, 0x21)], { isAbsolute: false }),
                        FELD([EXT(0x0b, 0x24)], { isAbsolute: false }),
                        FUELLUNG(4),
                    ],
                },
            ],
            outputReports: [
                {
                    reportId: 2,
                    items: [
                        FELD([EXT(0x08, 0x17), EXT(0x08, 0x18), EXT(0x08, 0x09), EXT(0x08, 0x20), EXT(0x08, 0x21)]),
                        FUELLUNG(3),
                    ],
                },
            ],
            featureReports: [],
        },
    ];
}

/** Ein Headset, das Chrome in zwei HIDDevice-Objekte teilt: Tasten (Telephony) und LEDs. */
export function geteiltesHeadset(werte = {}) {
    return [
        new FakeGeraet({ collections: telefonieSammlungen({ mitLed: false }), ...werte }),
        new FakeGeraet({ collections: ledSammlungen(), ...werte }),
    ];
}

/** HIDDevice-Attrappe: merkt gesendete Reports, ``druecken`` schickt einen Eingabe-Report. */
export class FakeGeraet extends EventTarget {
    constructor({
        vendorId = 0x1234,
        productId = 0x00ab,
        productName = "Test Headset",
        collections = telefonieSammlungen(),
        sendenFehler = false,
    } = {}) {
        super();
        this.vendorId = vendorId;
        this.productId = productId;
        this.productName = productName;
        this.collections = collections;
        this.opened = false;
        this.gesendet = [];
        this.vergessen = false;
        this.sendenFehler = sendenFehler;
        this.oeffnungen = 0;
    }
    async open() {
        this.opened = true;
        this.oeffnungen++;
    }
    async close() {
        this.opened = false;
    }
    async forget() {
        this.opened = false;
        this.vergessen = true;
    }
    async sendReport(reportId, daten) {
        if (!this.opened) {
            throw new Error("Gerät ist geschlossen");
        }
        if (this.sendenFehler) {
            throw new Error("Senden fehlgeschlagen");
        }
        this.gesendet.push([reportId, Array.from(daten)]);
    }
    /** Eingabe-Report wie vom Gerät (ohne Report-ID-Byte in ``data``). */
    druecken(reportId, bytes) {
        const ev = new Event("inputreport");
        ev.reportId = reportId;
        ev.device = this;
        ev.data = new DataView(Uint8Array.from(bytes).buffer);
        this.dispatchEvent(ev);
    }
}

/** ``navigator.hid``-Attrappe mit erlaubten Geräten und Ein-/Ausstecken. */
export class FakeHid extends EventTarget {
    constructor({ erlaubt = [], angeboten = [] } = {}) {
        super();
        this.erlaubt = [...erlaubt];
        this.angeboten = [...angeboten];
        this.anfragen = [];
        this.abfragen = 0;
    }
    async requestDevice(optionen) {
        this.anfragen.push(optionen);
        for (const geraet of this.angeboten) {
            if (!this.erlaubt.includes(geraet)) {
                this.erlaubt.push(geraet);
            }
        }
        return [...this.angeboten];
    }
    async getDevices() {
        this.abfragen++;
        return this.erlaubt.filter((g) => !g.vergessen && !g.abgezogen);
    }
    abziehen(geraet) {
        geraet.abgezogen = true;
        geraet.opened = false;
        const ev = new Event("disconnect");
        ev.device = geraet;
        this.dispatchEvent(ev);
    }
    einstecken(geraet) {
        geraet.abgezogen = false;
        const ev = new Event("connect");
        ev.device = geraet;
        this.dispatchEvent(ev);
    }
}

/** Befehls-Attrappe wie ``wb_voip_befehle``: ``zustand``, ``bus`` und Protokoll der Befehle. */
export function befehleAttrappe(antwort = () => ({ ok: true })) {
    const b = {
        bus: new EventBus(),
        _z: { klingelt: false, imGespraech: false, belegt: false, stumm: false, gehalten: false },
        aufrufe: [],
        get zustand() {
            return { ...this._z };
        },
        async ausfuehren(befehl, daten) {
            this.aufrufe.push(befehl);
            return antwort(befehl, daten);
        },
        setzen(werte) {
            this._z = { ...this._z, ...werte };
            this.bus.trigger("zustand", { ...this._z });
        },
    };
    return b;
}

export function telefonAttrappe(halter = false) {
    return { state: reactive({ halter, status: halter ? "bereit" : "anderer_tab" }) };
}

export class FakeKanal {
    constructor() {
        this.gesendet = [];
        this.onmessage = null;
    }
    postMessage(nachricht) {
        this.gesendet.push(nachricht);
    }
    close() {}
    /** Nachricht aus einem anderen Tab. */
    empfangen(nachricht) {
        this.onmessage?.({ data: nachricht });
    }
}

export function uhr() {
    const u = { t: 1000, jetzt: () => u.t };
    return u;
}

/** Wartet, bis alle anstehenden Mikrotasks (Promise-Ketten der Attrappen) gelaufen sind. */
export async function ruhe() {
    for (let i = 0; i < 50; i++) {
        await Promise.resolve();
    }
}

/** localStorage-Attrappe (gemeinsam für mehrere Tabs). */
export class FakeSpeicher {
    constructor() {
        this.daten = new Map();
    }
    getItem(k) {
        return this.daten.has(k) ? this.daten.get(k) : null;
    }
    setItem(k, v) {
        this.daten.set(k, String(v));
    }
    removeItem(k) {
        this.daten.delete(k);
    }
}
