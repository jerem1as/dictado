"""Integración opcional con PhoneBox: publica el estado del dictado como un «pushed value».

PhoneBox (https://github.com/ersinkoc/phonebox) convierte un teléfono o una tablet en un panel de control de la PC.
Su agente local acepta datos con  POST http://127.0.0.1:<puerto>/api/push/<clave>  y se los pasa a los widgets.
Acá se publica, en la clave "dictado", un objeto como:

    {"estado": "escuchando", "segundos": 3.2, "max": 900, "sin_audio": false,
     "resultado": "copiado", "n": 4}

- estado: apagado* | cargando | listo | escuchando | transcribiendo | error
  (*"apagado" no se publica: al salir se borra la clave, y si la app muere el valor vence solo por su ttl)
- segundos: lo grabado hasta el momento del envío (el widget sigue contando por su cuenta)
- resultado / n: cómo terminó el último dictado (copiado | guardado | sin_voz | cancelado | error) y un contador
  que sube con cada uno, para que el widget sepa que hay un resultado nuevo

El envío corre en un hilo aparte (nunca frena la interfaz), manda solo el último estado si se acumulan varios y
falla en silencio: sin PhoneBox, dictado funciona igual.
"""

from __future__ import annotations

import http.client
import json
import logging
import os
import threading
from pathlib import Path

log = logging.getLogger(__name__)

KEY = "dictado"
TTL = 150          # s: si la app muere sin avisar, el valor vence solo
HEARTBEAT = 60     # s: reenvío periódico para renovar el ttl
DEFAULT_PORT = 8765
PORT_FILE = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "PhoneBox" / "running-port"


def enabled(setting) -> bool:
    """setting: "auto" (sólo si PhoneBox está instalado), true o false."""
    if setting == "auto":
        return PORT_FILE.exists()
    return bool(setting)


def agent_port() -> int:
    try:
        return int(PORT_FILE.read_text().strip())
    except (OSError, ValueError):
        return DEFAULT_PORT


class Publisher:
    def __init__(self):
        self._cv = threading.Condition()
        self._pending: tuple[str, dict | None] | None = None
        self._closed = False
        self._warned = False
        self._thread = threading.Thread(target=self._run, name="phonebox", daemon=True)
        self._thread.start()

    def publish(self, payload: dict) -> None:
        with self._cv:
            self._pending = ("POST", payload)
            self._cv.notify()

    def close(self, timeout: float = 1.5) -> None:
        """Borra la clave (el widget pasa a «apagado») y termina el hilo."""
        with self._cv:
            self._pending = ("DELETE", None)
            self._closed = True
            self._cv.notify()
        self._thread.join(timeout)

    def _run(self) -> None:
        while True:
            with self._cv:
                while self._pending is None:
                    if self._closed:
                        return
                    self._cv.wait()
                method, payload = self._pending
                self._pending = None
                last = self._closed and method == "DELETE"
            self._send(method, payload)
            if last:
                return

    def _send(self, method: str, payload: dict | None) -> None:
        path = f"/api/push/{KEY}" + (f"?ttl={TTL}" if method == "POST" else "")
        body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode()
        conn = http.client.HTTPConnection("127.0.0.1", agent_port(), timeout=1.5)
        try:
            conn.request(method, path, body=body, headers={"Content-Type": "application/json"})
            resp = conn.getresponse()
            resp.read()
            if resp.status >= 400:
                raise OSError(f"HTTP {resp.status}")
            self._warned = False
        except OSError as e:  # PhoneBox cerrado o reiniciándose: se reintenta con el próximo estado
            if not self._warned:
                log.info("PhoneBox no recibió el estado (%s); sigo sin él", e)
                self._warned = True
        finally:
            conn.close()
