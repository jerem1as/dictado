"""Punto de entrada.

  dictado                    arranca en segundo plano (bandeja + atajo global)
  dictado toggle|start|stop|cancel|show|status|quit
                             controla la instancia en ejecución
  dictado transcribe <wav>   transcribe un archivo e imprime el Markdown
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

COMMANDS = ("toggle", "start", "stop", "cancel", "show", "status", "quit")


def ensure_cuda_libs() -> None:
    """CTranslate2 necesita cuBLAS/cuDNN de CUDA 12, instalados como wheels en el venv.

    El linker sólo mira LD_LIBRARY_PATH al iniciar el proceso: si falta lo agregamos y
    nos re-ejecutamos. No toca nada del sistema.
    """
    try:
        import nvidia  # paquete namespace de las wheels nvidia-*
    except ImportError:
        return
    libs = []
    for base in nvidia.__path__:
        for sub in ("cublas", "cudnn", "cuda_nvrtc"):
            p = Path(base) / sub / "lib"
            if p.is_dir():
                libs.append(str(p))
    current = os.environ.get("LD_LIBRARY_PATH", "")
    if all(lib in current.split(":") for lib in libs):
        return
    os.environ["LD_LIBRARY_PATH"] = ":".join(libs + ([current] if current else []))
    os.execv(sys.executable, [sys.executable, "-m", "dictado", *sys.argv[1:]])


def main() -> None:
    parser = argparse.ArgumentParser(prog="dictado", description="Dictado por voz a Markdown (local)")
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("command", nargs="?", choices=COMMANDS + ("transcribe",))
    parser.add_argument("file", nargs="?", type=Path, help="WAV para 'transcribe'")
    args = parser.parse_args()

    if args.command in COMMANDS:
        from .app import send_command
        reply = send_command(args.command)
        if reply is None:
            print("Dictado no está corriendo. Arrancalo con:  dictado", file=sys.stderr)
            sys.exit(1)
        print(reply)
        return

    ensure_cuda_libs()
    from .config import Config, setup_logging
    setup_logging(args.verbose)
    cfg = Config.load()

    if args.command == "transcribe":
        if not args.file:
            parser.error("falta el archivo WAV")
        from .recorder import load_wav
        from .transcriber import attempts, build_markdown, load_model, to_paragraphs, transcribe_audio
        from datetime import datetime
        audio = load_wav(args.file)
        last = None
        for dev in attempts(cfg.device):
            try:
                model = load_model(cfg.model, *dev)
                segs = transcribe_audio(model, audio, cfg)
                break
            except Exception as e:  # siguiente opción (int8 / CPU)
                last = e
        else:
            print(f"Error: {last}", file=sys.stderr)
            sys.exit(1)
        paras = to_paragraphs(segs, cfg.paragraph_gap)
        when = datetime.fromtimestamp(args.file.stat().st_mtime)
        print(build_markdown(paras, when, audio.size / 16000)[1] if paras else "(no se detectó voz)")
        return

    from .app import run_app
    sys.exit(run_app(cfg))


if __name__ == "__main__":
    main()
