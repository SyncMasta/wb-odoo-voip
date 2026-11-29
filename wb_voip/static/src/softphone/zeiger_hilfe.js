/** Ab dieser Bewegung (px) gilt ein Zeigerdruck als Ziehen. */
export const ZIEH_SCHWELLE = 3;

/**
 * Verfolgt eine Zeigerbewegung über das ganze Dokument (Ziehen, Größe ändern).
 *
 * ``bewegt(dx, dy, ereignis)`` kommt erst ab ``ZIEH_SCHWELLE`` px Bewegung seit dem Start, ``ende(abgeschlossen,
 * bewegt, ereignis)`` beim Loslassen (``true``) oder Abbruch (``false``). ``stop()`` räumt die Zuhörer ohne
 * Rückruf auf; mehrfaches Aufrufen schadet nicht.
 *
 * @param {PointerEvent} start  Ereignis des Zeigerdrucks (Ausgangspunkt)
 * @param {{bewegt: Function, ende: Function}} rueckrufe
 * @returns {{stop: Function}}
 */
export function zeigerVorgang(start, { bewegt, ende }) {
    let aktiv = true;
    let hatBewegt = false;
    const bei = {
        pointermove: (ev) => {
            const dx = ev.clientX - start.clientX;
            const dy = ev.clientY - start.clientY;
            if (!hatBewegt && Math.hypot(dx, dy) < ZIEH_SCHWELLE) {
                return;
            }
            hatBewegt = true;
            bewegt(dx, dy, ev);
        },
        pointerup: (ev) => abschluss(true, ev),
        pointercancel: (ev) => abschluss(false, ev),
    };
    function stop() {
        if (!aktiv) {
            return;
        }
        aktiv = false;
        for (const [name, fn] of Object.entries(bei)) {
            document.removeEventListener(name, fn);
        }
    }
    function abschluss(abgeschlossen, ev) {
        stop();
        ende(abgeschlossen, hatBewegt, ev);
    }
    for (const [name, fn] of Object.entries(bei)) {
        document.addEventListener(name, fn);
    }
    return { stop };
}
