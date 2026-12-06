import { useEffect, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useBus, useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";
import { session } from "@web/session";

import { Anrufansicht } from "@wb_voip/softphone/anrufansicht";

import { AufnahmeAnzeige } from "./aufnahme_anzeige";
import { EinwilligungDialog } from "./einwilligung_dialog";

patch(Anrufansicht, {
    components: { ...Anrufansicht.components, AufnahmeAnzeige },
});

// Knopf „Aufnehmen“ in der Anrufansicht: grau mit Grund, solange der Server oder der Tab nein sagt
patch(Anrufansicht.prototype, {
    setup() {
        super.setup(...arguments);
        this.aufnahme = useService("wb_voip_transkript.aufnahme");
        this.dialog = useService("dialog");
        this.aufnahmeZustand = useState(this.aufnahme.state);
        // nur für die Transkript-Benutzergruppe (ir.http.session_info); der Server prüft beim Start
        this.aufnahmeLokal = useState({ status: null, sichtbar: Boolean(session.wb_voip_transkript_benutzer) });
        this._aufnahmeNr = 0;
        // Status je laufendem Gespräch neu holen (auch nach Halten, zweiter Leitung, Konferenz)
        useEffect(
            (id, zustand) => {
                this._aufnahmeStatusLaden(zustand === "laeuft" ? id : null);
            },
            () => [
                this.state.anruf?.id,
                this.state.anruf?.zustand,
                Boolean(this.state.gehaltener),
                Boolean(this.state.konferenz),
            ]
        );
        // Der Client setzt „läuft“ vor der Meldung an den Server; erst danach erlaubt der Server die
        // Aufnahme. Deshalb nach „wb_voip_angenommen“ den Status noch einmal holen.
        useBus(this.telefon.bus, "anruf-angenommen", ({ detail }) => {
            if (detail?.anrufId === this.state.anruf?.id && this.state.anruf?.zustand === "laeuft") {
                this._aufnahmeStatusLaden(detail.anrufId);
            }
        });
    },

    async _aufnahmeStatusLaden(id) {
        const nr = ++this._aufnahmeNr;
        if (!this.aufnahmeLokal.sichtbar || !Number.isInteger(id)) {
            this.aufnahmeLokal.status = null;
            return null;
        }
        let status;
        try {
            status = await this.aufnahme.status(id);
        } catch (fehler) {
            status = { moeglich: false, grund: fehler?.data?.message || _t("Status not available.") };
        }
        if (nr === this._aufnahmeNr) {
            this.aufnahmeLokal.status = status;
        }
        return status;
    },

    /** Anruf dieser Ansicht für die Anzeige (0 ohne Anruf oder vor der ID vom Server). */
    get aufnahmeAnrufId() {
        // Vor der Antwort des Servers hat der Anruf noch keine ID (null): 0 passt zu keiner Aufnahme
        return this.state.anruf?.id || 0;
    },

    get aufnahmeKnopfSichtbar() {
        return this.aufnahmeLokal.sichtbar && this.laeuft && !this.aufnahmeZustand.laeuft;
    },

    /** Grund, warum der Knopf grau ist, sonst leer. */
    get aufnahmeGrund() {
        const status = this.aufnahmeLokal.status;
        if (!status) {
            return _t("Checking whether the call can be recorded …");
        }
        if (!status.moeglich) {
            return status.grund || _t("Recording is not possible.");
        }
        return this.aufnahme.hindernis(this.state.anruf?.id) || "";
    },

    get aufnahmeTitel() {
        return this.aufnahmeGrund || _t("Record call (with consent)");
    },

    async aufnahmeStarten() {
        const id = this.state.anruf?.id;
        const status = await this._aufnahmeStatusLaden(id);
        if (!status) {
            return;
        }
        // ein abgelehnter Kontakt bekommt den Dialog nur als Hinweis (ohne Startknopf)
        const grund = status.moeglich ? this.aufnahme.hindernis(id) : status.grund;
        if (grund && status.kontakt !== "abgelehnt") {
            this.notification.add(grund, { type: "warning" });
            return;
        }
        this.dialog.add(EinwilligungDialog, { anrufId: id, status });
    },
});
