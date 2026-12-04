import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";

import { IM_GESPRAECH } from "./listen_steuerung";

/**
 * Fragt vor dem Verlassen nach, solange ein Anruf läuft oder sein Ergebnis noch nicht gebucht ist
 * (``zustand`` der Listen-Steuerung). Liefert ``true`` oder ein Promise auf bool.
 */
export function verlassenErlaubt(dialog, zustand) {
    if (!IM_GESPRAECH.includes(zustand)) {
        return true;
    }
    return new Promise((resolve) => {
        dialog.add(
            ConfirmationDialog,
            {
                title: _t("Leave the call list?"),
                body: _t(
                    "A call is in progress or its result is not booked yet. If you leave, the result is not recorded."
                ),
                confirmLabel: _t("Leave"),
                confirm: () => resolve(true),
                cancel: () => resolve(false),
            },
            { onClose: () => resolve(false) }
        );
    });
}
