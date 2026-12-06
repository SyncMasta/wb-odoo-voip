import { Component, markup, onWillUnmount, useState } from "@odoo/owl";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { Dialog } from "@web/core/dialog/dialog";
import { deserializeDate, formatDate } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";

/** Nur http(s)-Adressen werden als Link angezeigt (kein javascript:, data: …). */
export function sichereUrl(wert) {
    // nur absolute Adressen (eine relative würde sonst gegen die Odoo-Adresse aufgelöst)
    if (typeof wert !== "string" || !/^https?:\/\//i.test(wert.trim())) {
        return "";
    }
    try {
        const url = new URL(wert.trim());
        return ["http:", "https:"].includes(url.protocol) ? url.href : "";
    } catch {
        return "";
    }
}

/**
 * Consent dialog before a call recording: announcement (played into the call or read out), then
 * "agrees" / "refuses" (optionally remembered at the contact), or with written consent
 * "Announcement done – start recording". A contact who refused gets no start button. After a refusal
 * for good it asks whether existing recordings of the contact are deleted too (decision 06.12.2026).
 */

/**
 * Asks whether the existing recordings of a contact who just refused for good are deleted too.
 * Transcript managers delete at once; other users ask the transcript managers (to-do at the contact).
 */
export function ablehnungLoeschenFragen({ dialog, notification, aufnahme, anrufId, manager }) {
    dialog.add(ConfirmationDialog, {
        title: _t("Delete existing recordings too?"),
        body: manager
            ? _t(
                  "Recordings and summaries of this contact already exist. Delete them too, also at the provider? The consent records are kept as proof."
              )
            : _t(
                  "Recordings and summaries of this contact already exist. Only transcript managers can delete them. Ask them to delete the recordings?"
              ),
        confirmLabel: manager ? _t("Delete recordings") : _t("Ask transcript managers"),
        cancelLabel: _t("Keep"),
        confirm: async () => {
            try {
                const antwort = await aufnahme.ablehnungLoeschen(anrufId);
                notification.add(
                    antwort?.gemeldet
                        ? _t("The transcript managers were asked to delete the recordings.")
                        : _t("The recordings of this contact were deleted."),
                    { type: "info" }
                );
            } catch (fehler) {
                notification.add(fehler?.data?.message || fehler?.message || _t("Unknown error"), {
                    type: "danger",
                    sticky: true,
                });
            }
        },
        cancel: () => {},
    });
}
export class EinwilligungDialog extends Component {
    static template = "wb_voip_transkript.EinwilligungDialog";
    static components = { Dialog };
    static props = {
        anrufId: Number,
        status: Object,
        close: Function,
    };

    setup() {
        this.aufnahme = useService("wb_voip_transkript.aufnahme");
        this.dialog = useService("dialog");
        this.notification = useService("notification");
        this.lokal = useState({
            spielt: false,
            gespielt: false,
            sendet: false,
            dauerhaft: false,
            fehler: null,
        });
        onWillUnmount(() => {
            if (this.lokal.spielt) {
                this.aufnahme.ansageAbbrechen();
            }
        });
    }

    get kontakt() {
        return this.props.status.kontakt || "nachfragen";
    }

    get abgelehnt() {
        return this.kontakt === "abgelehnt";
    }

    get schriftlich() {
        return this.kontakt === "schriftlich";
    }

    get schriftlichAm() {
        const wert = this.props.status.schriftlich_am;
        return wert ? formatDate(deserializeDate(wert)) : "";
    }

    get schriftlichText() {
        return _t(
            "Written consent on file since %s. Please still give the short announcement.",
            this.schriftlichAm
        );
    }

    /** Ansage als HTML: der Server setzt Firmenname und URL escaped ein (bewusst kein Klartext). */
    get ansageText() {
        return markup(this.props.status.ansage_text || "");
    }

    get datenschutzUrl() {
        return sichereUrl(this.props.status.datenschutz_url);
    }

    get beschaeftigt() {
        return this.lokal.spielt || this.lokal.sendet;
    }

    async ansageAbspielen() {
        if (this.beschaeftigt) {
            return;
        }
        this.lokal.fehler = null;
        this.lokal.spielt = true;
        try {
            await this.aufnahme.ansageAbspielen(this.props.anrufId, this.props.status.ansage_audio_url);
            this.lokal.gespielt = true;
        } catch (fehler) {
            this.lokal.fehler = fehler?.message || _t("The announcement could not be played.");
        } finally {
            this.lokal.spielt = false;
        }
    }

    zustimmen() {
        return this._starten("zugestimmt");
    }

    schriftlichStarten() {
        return this._starten("schriftlich");
    }

    ablehnen() {
        return this._starten("abgelehnt");
    }

    async _starten(art) {
        if (this.beschaeftigt) {
            return;
        }
        this.lokal.fehler = null;
        this.lokal.sendet = true;
        try {
            const antwort = await this.aufnahme.starten(this.props.anrufId, art, {
                dauerhaftAblehnen: art === "abgelehnt" && this.lokal.dauerhaft,
                // nur wenn die Ansage vollständig in das Gespräch eingespielt wurde
                ansageAutomatisch: this.lokal.gespielt,
            });
            this.props.close();
            if (antwort?.loeschenFragen) {
                ablehnungLoeschenFragen({
                    dialog: this.dialog,
                    notification: this.notification,
                    aufnahme: this.aufnahme,
                    anrufId: this.props.anrufId,
                    manager: antwort.manager,
                });
            }
        } catch (fehler) {
            this.lokal.fehler =
                fehler?.data?.message || fehler?.message || _t("The recording could not be started.");
        } finally {
            this.lokal.sendet = false;
        }
    }
}
