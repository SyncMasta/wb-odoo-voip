// Ergebnisansicht am Protokoll: Zustand der Transkript-Aufträge und Aufgabenvorschläge mit Häkchen.
// Zusammenfassung und Transkript stehen in der Beschreibung bzw. im Anhang, nicht hier; der Server
// liefert nur Zustand und Vorschläge. Angelegt wird erst nach Auswahl („Übernehmen“).
// Ausnahme Diktat: bis zur Bestätigung liefert der Server dem Diktierenden eine Vorschau (bereinigte
// Zusammenfassung, Anfang des Transkripts als Text); erst „Diktat übernehmen“ schreibt ins Protokoll.

import { Component, markup, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";

export const BUS_FERTIG = "wb_voip_transkript/fertig";

/** Fehlertext eines RPC oder einer Ausnahme. */
function fehlertext(fehler) {
    return fehler?.data?.message || fehler?.message || _t("Unknown error");
}

export class ErgebnisVorschlaege extends Component {
    static template = "wb_voip_transkript.ErgebnisVorschlaege";
    static props = {
        protokollId: Number,
        // nach dem Bus-Signal „fertig“ für dieses Protokoll (z. B. Formular neu laden)
        onFertig: { type: Function, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.bus = useService("bus_service");
        this.dialog = useService("dialog");
        // auswahl: "<auftrag>:<index>" → true
        this.state = useState({ ergebnisse: [], auswahl: {}, laeuft: false, fehler: false });
        this._beiFertig = (nutzlast) => {
            if (nutzlast?.protokoll_id === this.props.protokollId) {
                this.laden();
                this.props.onFertig?.();
            }
        };
        this.bus.subscribe(BUS_FERTIG, this._beiFertig);
        onWillUnmount(() => this.bus.unsubscribe(BUS_FERTIG, this._beiFertig));
        onWillStart(() => this.laden());
    }

    async laden() {
        try {
            const ergebnisse = await this.orm.call("wb.voip.protokoll", "wb_voip_transkript_ergebnisse", [
                [this.props.protokollId],
            ]);
            this.state.ergebnisse = Array.isArray(ergebnisse) ? ergebnisse : [];
        } catch {
            // ohne Lizenz oder Rolle bleibt die Ansicht leer; das Protokoll ist trotzdem benutzbar
            this.state.ergebnisse = [];
        }
    }

    _schluessel(ergebnis, aufgabe) {
        return `${ergebnis.id}:${aufgabe.index}`;
    }

    istGewaehlt(ergebnis, aufgabe) {
        return Boolean(this.state.auswahl[this._schluessel(ergebnis, aufgabe)]);
    }

    gewaehlt(ergebnis) {
        return ergebnis.aufgaben
            .filter((aufgabe) => !aufgabe.angelegt && this.istGewaehlt(ergebnis, aufgabe))
            .map((aufgabe) => aufgabe.index);
    }

    umschalten(ergebnis, aufgabe) {
        const schluessel = this._schluessel(ergebnis, aufgabe);
        this.state.auswahl[schluessel] = !this.state.auswahl[schluessel];
    }

    faellig(aufgabe) {
        const tage = aufgabe.faellig_in_tagen;
        if (!tage) {
            return _t("due on the day of the call");
        }
        return tage === 1 ? _t("due 1 day after the call") : _t("due %s days after the call", tage);
    }

    /** Zusammenfassung der Diktat-Vorschau: der Server hat sie mit html_sanitize bereinigt. */
    vorschauHtml(ergebnis) {
        return markup(ergebnis.vorschau?.zusammenfassung || "");
    }

    async diktatUebernehmen(ergebnis) {
        if (!ergebnis.darf_uebernehmen || this.state.laeuft) {
            return;
        }
        this.state.laeuft = true;
        this.state.fehler = false;
        try {
            await this.orm.call("wb.voip.transkript.auftrag", "wb_voip_transkript_diktat_uebernehmen", [
                [ergebnis.id],
            ]);
            await this.laden();
            this.props.onFertig?.();
        } catch (fehler) {
            this.state.fehler = fehlertext(fehler);
        } finally {
            this.state.laeuft = false;
        }
    }

    /** Fragt nach und verwirft das Diktat (Ton, Transkript, Zusammenfassung, Vorschläge). */
    diktatVerwerfen(ergebnis) {
        if (!ergebnis.darf_verwerfen || this.state.laeuft) {
            return;
        }
        this.dialog.add(ConfirmationDialog, {
            body: _t("Discard this dictation? Its transcript, summary and task suggestions are deleted."),
            confirmLabel: _t("Discard dictation"),
            confirm: () => this._verwerfen(ergebnis),
            cancel: () => {},
        });
    }

    async _verwerfen(ergebnis) {
        this.state.laeuft = true;
        this.state.fehler = false;
        try {
            await this.orm.call("wb.voip.transkript.auftrag", "wb_voip_transkript_diktat_verwerfen", [
                [ergebnis.id],
            ]);
            await this.laden();
        } catch (fehler) {
            this.state.fehler = fehlertext(fehler);
        } finally {
            this.state.laeuft = false;
        }
    }

    /**
     * Revokes the consent of a stopped call recording before its result is applied (decision
     * 06.12.2026): the server deletes audio and results, also at the provider.
     */
    widerrufen(ergebnis) {
        if (!ergebnis.darf_widerrufen || this.state.laeuft) {
            return;
        }
        this.dialog.add(ConfirmationDialog, {
            body: _t(
                "Revoke the consent for this recording? The audio, transcript and summary are deleted, also at the provider. The consent record is kept as proof."
            ),
            confirmLabel: _t("Revoke consent"),
            confirm: () => this._widerrufen(ergebnis),
            cancel: () => {},
        });
    }

    async _widerrufen(ergebnis) {
        this.state.laeuft = true;
        this.state.fehler = false;
        try {
            await this.orm.call("wb.voip.anruf", "wb_voip_transkript_widerruf", [ergebnis.id]);
            await this.laden();
        } catch (fehler) {
            this.state.fehler = fehlertext(fehler);
        } finally {
            this.state.laeuft = false;
        }
    }

    async uebernehmen(ergebnis) {
        const indizes = this.gewaehlt(ergebnis);
        if (!indizes.length || this.state.laeuft) {
            return;
        }
        this.state.laeuft = true;
        this.state.fehler = false;
        try {
            await this.orm.call("wb.voip.transkript.auftrag", "wb_voip_transkript_aufgaben_anlegen", [
                [ergebnis.id],
                indizes,
            ]);
            this.state.auswahl = {};
            await this.laden();
        } catch (fehler) {
            this.state.fehler = fehlertext(fehler);
        } finally {
            this.state.laeuft = false;
        }
    }
}
