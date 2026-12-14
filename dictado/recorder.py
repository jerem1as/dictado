"""Captura del micrófono con `pw-record`, sólo mientras se dicta.

El proceso se lanza al empezar y se termina al detener: fuera de eso la app no tiene
ningún stream abierto, así que el micrófono queda libre (y el indicador de "mic en uso"
del sistema apagado). Es un consumidor más de PipeWire: no cambia dispositivos ni volúmenes.
"""

from __future__ import annotations

import logging
import math
import os
import select
import signal
import subprocess
import threading
import time

import numpy as np

log = logging.getLogger(__name__)

RATE = 16000  # lo que usa Whisper
TAIL_SECONDS = 0.12  # sigue grabando un instante tras el atajo para no cortar la última sílaba


class RecorderError(RuntimeError):
    pass


class Recorder:
    def __init__(self, target: str | None = None):
        self.target = target
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._chunks: list[bytes] = []
        self._level = -120.0
        self._lock = threading.Lock()
        self.started_at = 0.0
        self.last_data = 0.0
        self.error = ""

    @property
    def active(self) -> bool:
        return self._proc is not None

    def elapsed(self) -> float:
        return time.monotonic() - self.started_at if self.active else 0.0

    def take_level(self) -> float:
        """Nivel RMS máximo (dBFS) desde la última llamada."""
        with self._lock:
            v, self._level = self._level, -120.0
        return v

    def start(self) -> None:
        assert self._proc is None
        props = (
            "{ node.name=dictado application.name=dictado "
            'node.description="Dictado por voz" media.role=Communication }'
        )
        cmd = ["pw-record", "--rate", str(RATE), "--channels", "1", "--format", "s16",
               "--latency", "30ms", "-P", props]
        if self.target:
            cmd += ["--target", self.target]
        cmd.append("-")
        try:
            self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                          start_new_session=True)
        except FileNotFoundError as e:
            raise RecorderError("pw-record no está instalado (paquete pipewire-bin)") from e
        self._chunks = []
        self.error = ""
        self.started_at = self.last_data = time.monotonic()
        self._thread = threading.Thread(target=self._read, args=(self._proc,), name="rec", daemon=True)
        self._thread.start()
        log.info("Escuchando (pid %s)", self._proc.pid)

    def _read(self, proc: subprocess.Popen) -> None:
        fd = proc.stdout.fileno()
        rest = b""
        while True:
            r, _, _ = select.select([fd], [], [], 0.25)
            if not r:
                if proc.poll() is not None:
                    break
                continue
            data = os.read(fd, 65536)
            if not data:
                break
            data = rest + data
            cut = len(data) - (len(data) % 2)
            rest = data[cut:]
            pcm = data[:cut]
            if not pcm:
                continue
            x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
            rms = math.sqrt(float(np.mean(x * x))) / 32768.0
            db = 20 * math.log10(rms) if rms > 1e-6 else -120.0
            with self._lock:
                self._chunks.append(pcm)
                self._level = max(self._level, db)
            self.last_data = time.monotonic()
        if proc.poll() not in (None, 0, -signal.SIGTERM, -signal.SIGINT):
            self.error = proc.stderr.read(2000).decode(errors="replace").strip() or "pw-record terminó"

    def stop(self) -> np.ndarray:
        """Detiene la captura y devuelve el audio (float32 mono 16 kHz)."""
        proc = self._proc
        if proc is None:
            return np.zeros(0, dtype=np.float32)
        time.sleep(TAIL_SECONDS)
        self._terminate(proc)
        with self._lock:
            raw = b"".join(self._chunks)
            self._chunks = []
        if self.error and not raw:
            raise RecorderError(self.error)
        return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0

    def cancel(self) -> None:
        if self._proc is not None:
            self._terminate(self._proc)
            self._chunks = []

    def _terminate(self, proc: subprocess.Popen) -> None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        if self._thread:
            self._thread.join(timeout=2)
        proc.stdout.close()
        proc.stderr.close()
        self._proc = None
        self._thread = None
        log.info("Micrófono liberado")


def save_wav(path, audio: np.ndarray) -> None:
    import wave
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)


def load_wav(path) -> np.ndarray:
    """Lee un WAV PCM16 a float32 mono 16 kHz."""
    import wave
    with wave.open(str(path), "rb") as w:
        rate, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width != 2:
        raise ValueError(f"{path}: se esperaba PCM de 16 bits")
    a = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    if rate != RATE and a.size:
        n = int(round(a.size * RATE / rate))
        a = np.interp(np.linspace(0, a.size - 1, n), np.arange(a.size), a).astype(np.float32)
    return a
