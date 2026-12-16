"""Configuración del usuario (~/.config/dictado/config.json) y rutas estándar."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, fields
from logging.handlers import RotatingFileHandler
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "dictado"
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "dictado"
CONFIG_FILE = CONFIG_DIR / "config.json"


@dataclass
class Config:
    # Atajo global (X11). Modificadores: Meta/Super, Alt, Ctrl, Shift. Tecla: nombre X11 (d, F9, Pause...).
    hotkey: str = "Meta+Alt+D"
    # Tocar el atajo = empezar/terminar. Mantenerlo apretado más de esto (s) = "push-to-talk":
    # al soltarlo termina. 0 desactiva el modo mantener.
    hold_to_talk_seconds: float = 0.6
    # Dónde se guardan las notas (.md). Una por dictado.
    notes_dir: str = str(PROJECT_DIR / "notas")
    # Copiar el Markdown al portapapeles al terminar; con o sin el título con fecha.
    copy_to_clipboard: bool = True
    copy_header: bool = False
    # Guardar también el audio (.wav) junto a cada nota.
    keep_audio: bool = False
    # Pitidos al empezar/terminar de escuchar.
    sounds: bool = True
    # Corte automático por seguridad (si te olvidaste de detener).
    max_seconds: int = 900
    # Micrófono fijo (node.name de PipeWire) o null = el predeterminado del sistema.
    mic_target: str | None = None
    # Transcripción
    model: str = "large-v3-turbo"
    language: str | None = "es"  # null = autodetectar
    device: str = "auto"  # auto | cuda | cpu
    beam_size: int = 5
    # Texto para orientar a Whisper (nombres propios, jerga técnica...).
    initial_prompt: str | None = None
    # Pausa (s) que separa párrafos en el Markdown.
    paragraph_gap: float = 1.5
    # Liberar la GPU si no se usa durante N minutos (0 = mantener el modelo siempre cargado).
    unload_after_minutes: int = 0
    # Cuándo cargar Whisper en la GPU si todavía no está cargado. Con los dos en false se
    # carga recién al terminar de hablar (la espera se suma a la transcripción).
    load_on_startup: bool = True  # al abrir la app
    load_on_record: bool = True  # al empezar a grabar: la carga (~4 s) ocurre mientras hablás
    # Publicar el estado en PhoneBox (panel en el teléfono/tablet; ver docs/PHONEBOX.md):
    # "auto" = sólo si PhoneBox está instalado, true = siempre, false = nunca.
    phonebox: bool | str = "auto"

    @classmethod
    def load(cls) -> "Config":
        cfg = cls()
        if CONFIG_FILE.exists():
            try:
                data = json.loads(CONFIG_FILE.read_text())
                names = {f.name for f in fields(cls)}
                for k, v in data.items():
                    if k in names:
                        setattr(cfg, k, v)
            except Exception:
                logging.exception("No se pudo leer %s; uso valores por defecto", CONFIG_FILE)
        else:
            cfg.save()  # deja el archivo con todas las opciones a mano para editarlo
        return cfg

    def save(self) -> None:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False) + "\n")
        tmp.replace(CONFIG_FILE)

    @property
    def notes_path(self) -> Path:
        return Path(os.path.expanduser(self.notes_dir))


def setup_logging(verbose: bool = False) -> Path:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    log_file = STATE_DIR / "dictado.log"
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=2, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )
    return log_file
