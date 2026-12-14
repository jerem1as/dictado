"""Transcripción local con faster-whisper y armado del Markdown.

El modelo se carga una vez y queda en memoria (GPU si hay), así el resultado llega en
uno o dos segundos después de terminar de hablar. Tener el modelo cargado NO usa el
micrófono. Si CUDA falla (sin VRAM, librerías), se prueba int8 y después CPU.
"""

from __future__ import annotations

import gc
import logging
import queue
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime

import numpy as np

from .config import Config

log = logging.getLogger(__name__)

# Alucinaciones típicas de Whisper con silencio o ruido.
HALLUCINATIONS = re.compile(
    r"amara\.org|subt[ií]tulos? (realizados|creados|hechos)? ?por|subtitulado por|"
    r"gracias por ver el v[ií]deo|^\W*(¡)?suscr[ií]bete\W*$|^\W*gracias\.?\W*$",
    re.IGNORECASE,
)


@dataclass
class Segment:
    start: float
    end: float
    text: str


def attempts(device: str) -> list[tuple[str, str]]:
    out = []
    if device in ("auto", "cuda"):
        out += [("cuda", "float16"), ("cuda", "int8_float16")]
    if device in ("auto", "cpu"):
        out += [("cpu", "int8")]
    return out


def load_model(name: str, device: str, compute: str):
    from faster_whisper import WhisperModel
    try:  # primero sin red, desde la caché local
        return WhisperModel(name, device=device, compute_type=compute, local_files_only=True)
    except Exception as e:
        if "out of memory" in str(e).lower() or "CUDA" in str(e):
            raise
        log.info("Modelo %s no está en caché local, descargando…", name)
        return WhisperModel(name, device=device, compute_type=compute)


def transcribe_audio(model, audio: np.ndarray, cfg: Config) -> list[Segment]:
    if audio.size < 0.3 * 16000 or float(np.abs(audio).max()) < 1e-4:
        return []
    segments, _info = model.transcribe(
        audio,
        language=cfg.language or None,
        task="transcribe",
        beam_size=cfg.beam_size,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500, "speech_pad_ms": 300},
        initial_prompt=cfg.initial_prompt or None,
    )
    out = []
    for s in segments:
        text = s.text.strip()
        if not text:
            continue
        if HALLUCINATIONS.search(text):
            log.info("Descarto posible alucinación: %r", text)
            continue
        out.append(Segment(s.start, s.end, text))
    return out


def to_paragraphs(segments: list[Segment], gap: float) -> list[str]:
    """Une los fragmentos en párrafos; una pausa larga al hablar = párrafo nuevo."""
    paras: list[list[str]] = []
    prev_end = None
    for s in segments:
        if prev_end is None or s.start - prev_end > gap:
            paras.append([])
        paras[-1].append(s.text)
        prev_end = s.end
    out = []
    for p in paras:
        text = re.sub(r"\s+", " ", " ".join(p)).strip()
        if text:
            out.append(text[0].upper() + text[1:])
    return out


def build_markdown(paragraphs: list[str], when: datetime, duration: float) -> tuple[str, str]:
    """Devuelve (cuerpo, documento completo con título)."""
    body = "\n\n".join(paragraphs) + "\n"
    full = f"# Nota de voz — {when:%Y-%m-%d %H:%M}\n\n{body}"
    return body, full


class Transcriber:
    """Hilo propio con el modelo cargado. Los resultados se entregan por callback
    (desde ese hilo: quien lo use con Qt debe pasar por una señal)."""

    def __init__(self, cfg: Config, on_state=None):
        self.cfg = cfg
        self.on_state = on_state or (lambda s: None)
        self.state = "unloaded"  # unloaded | loading | ready | error
        self.device: tuple[str, str] | None = None
        self._model = None
        self._q: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._run, name="whisper", daemon=True)
        self._thread.start()

    def preload(self) -> None:
        self._q.put(("load", None, None))

    def submit(self, audio: np.ndarray, callback) -> None:
        """callback(segments | None, error_str | None)"""
        self._q.put(("job", audio, callback))

    def _set_state(self, s: str) -> None:
        self.state = s
        self.on_state(s)

    def _unload(self) -> None:
        self._model = None
        self.device = None
        gc.collect()
        self._set_state("unloaded")

    def _ensure_model(self, skip: set) -> None:
        if self._model is not None:
            return
        errors = []
        self._set_state("loading")
        for dev in attempts(self.cfg.device):
            if dev in skip:
                continue
            try:
                t = time.monotonic()
                self._model = load_model(self.cfg.model, *dev)
                self.device = dev
                log.info("Modelo %s cargado en %s/%s (%.1f s)", self.cfg.model, *dev, time.monotonic() - t)
                self._set_state("ready")
                return
            except Exception as e:
                log.exception("No se pudo cargar en %s/%s", *dev)
                errors.append(f"{dev[0]}/{dev[1]}: {e}")
                gc.collect()
        self._set_state("error")
        raise RuntimeError("No se pudo cargar Whisper. " + " | ".join(errors))

    def _run(self) -> None:
        last_use = time.monotonic()
        while True:
            timeout = 30 if self._model is not None and self.cfg.unload_after_minutes > 0 else None
            try:
                kind, audio, callback = self._q.get(timeout=timeout)
            except queue.Empty:
                if time.monotonic() - last_use > self.cfg.unload_after_minutes * 60:
                    log.info("Sin uso: libero el modelo")
                    self._unload()
                continue
            last_use = time.monotonic()
            if kind == "load":
                try:
                    self._ensure_model(set())
                except Exception:
                    pass
                continue
            skip: set = set()
            while True:
                try:
                    self._ensure_model(skip)
                    t = time.monotonic()
                    segs = transcribe_audio(self._model, audio, self.cfg)
                    log.info("Transcripción de %.1f s de audio en %.1f s", audio.size / 16000, time.monotonic() - t)
                    callback(segs, None)
                    break
                except Exception as e:
                    log.exception("Falló la transcripción")
                    if self.device is None:  # no hay con qué reintentar
                        callback(None, str(e))
                        break
                    skip.add(self.device)  # p. ej. sin VRAM: probar la siguiente opción
                    self._unload()
            last_use = time.monotonic()
