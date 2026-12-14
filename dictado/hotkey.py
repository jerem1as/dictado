"""Atajo de teclado global en X11 (XGrabKey sobre la ventana raíz).

El atajo queda "tomado" por la app: la tecla no llega a la ventana activa. Si otro
programa ya lo tiene (KDE, otra app), X devuelve BadAccess y se informa el conflicto
en vez de pisarlo.
"""

from __future__ import annotations

import logging
import select
import threading
import time

from Xlib import X, XK, display, error

log = logging.getLogger(__name__)

MODIFIERS = {
    "meta": X.Mod4Mask, "super": X.Mod4Mask, "win": X.Mod4Mask,
    "alt": X.Mod1Mask,
    "ctrl": X.ControlMask, "control": X.ControlMask,
    "shift": X.ShiftMask,
}
# Variantes con BloqNum / BloqMayús activos, para que el atajo funcione igual.
LOCK_VARIANTS = (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask)


class HotkeyError(RuntimeError):
    pass


def parse(spec: str) -> tuple[int, int]:
    *mods, key = [p.strip() for p in spec.split("+")]
    mask = 0
    for m in mods:
        if m.lower() not in MODIFIERS:
            raise HotkeyError(f"Modificador desconocido: {m!r}")
        mask |= MODIFIERS[m.lower()]
    keysym = XK.string_to_keysym(key.lower() if len(key) == 1 else key)
    if not keysym:
        raise HotkeyError(f"Tecla desconocida: {key!r}")
    return mask, keysym


class HotkeyListener(threading.Thread):
    """Llama on_press() al apretar y on_release(segundos_apretado) al soltar.
    Ignora la autorrepetición del teclado. Los callbacks corren en este hilo."""

    def __init__(self, spec: str, on_press, on_release, on_error):
        super().__init__(name="hotkey", daemon=True)
        self.spec = spec
        self.on_press, self.on_release, self.on_error = on_press, on_release, on_error

    def run(self) -> None:
        try:
            d = display.Display()
            mask, keysym = parse(self.spec)
            keycode = d.keysym_to_keycode(keysym)
            if not keycode:
                raise HotkeyError(f"La tecla de {self.spec} no existe en este teclado")
            root = d.screen().root
            catcher = error.CatchError(error.BadAccess)
            for extra in LOCK_VARIANTS:
                root.grab_key(keycode, mask | extra, True, X.GrabModeAsync, X.GrabModeAsync,
                              onerror=catcher)
            d.sync()
            if catcher.get_error():
                for extra in LOCK_VARIANTS:
                    root.ungrab_key(keycode, mask | extra)
                d.sync()
                raise HotkeyError(f"El atajo {self.spec} ya lo usa otro programa")
        except Exception as e:
            log.error("Atajo no disponible: %s", e)
            self.on_error(str(e))
            return
        log.info("Atajo global %s activo", self.spec)

        pressed_at: float | None = None
        last_release_time = -1  # tiempo X (ms) de la última liberación
        while True:
            ev = d.next_event()
            if getattr(ev, "detail", None) != keycode:
                continue
            if ev.type == X.KeyPress:
                # La autorrepetición manda soltar+apretar con el mismo timestamp.
                if pressed_at is not None or ev.time - last_release_time <= 2:
                    continue
                pressed_at = time.monotonic()
                self.on_press()
            elif ev.type == X.KeyRelease:
                last_release_time = ev.time
                # Puede ser autorrepetición: confirmamos que no venga un KeyPress pegado.
                if not d.pending_events():
                    select.select([d], [], [], 0.04)
                if d.pending_events():
                    nxt = d.next_event()
                    if nxt.type == X.KeyPress and getattr(nxt, "detail", None) == keycode and nxt.time - ev.time <= 2:
                        continue
                    # no era repetición: procesamos la liberación y después ese evento no nos interesa
                if pressed_at is not None:
                    held = time.monotonic() - pressed_at
                    pressed_at = None
                    self.on_release(held)
