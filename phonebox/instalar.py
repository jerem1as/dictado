#!/usr/bin/env python3
"""Agrega a PhoneBox el botón de dictado: dos accesos directos y un widget Custom HTML de 1×1.

    python3 phonebox/instalar.py                     # primer lugar libre de 1×1 en la página de inicio
    python3 phonebox/instalar.py --pagina ID --x 4 --y 0
    python3 phonebox/instalar.py --listar            # muestra las páginas y sus ids
    python3 phonebox/instalar.py --quitar            # saca los accesos directos y el widget

Volver a correrlo actualiza el HTML del widget y los comandos sin moverlo (salvo que se pase --x/--y).
Usa la misma API que el panel de administración de PhoneBox (GET/PUT /api/settings con X-Config-Version) y antes de
la primera escritura deja una copia de la configuración en ~/.config/PhoneBox/config.json.antes-dictado.
Sólo usa la biblioteca estándar. Ver docs/PHONEBOX.md.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

AQUI = Path(__file__).resolve().parent
WIDGET_HTML = AQUI / "widget.html"
MARCA = "<!-- widget-dictado -->"
PB_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "PhoneBox"
COLS, ROWS = 12, 6  # grilla de cada página de PhoneBox


def agente() -> str:
    try:
        port = int((PB_DIR / "running-port").read_text().strip())
    except (OSError, ValueError):
        port = 8765
    return f"http://127.0.0.1:{port}"


def comando_dictado() -> str:
    for c in (shutil.which("dictado"), Path.home() / ".local/bin/dictado", AQUI.parent / ".venv/bin/dictado"):
        if c and Path(c).exists():
            return str(c)
    sys.exit("No encuentro el comando «dictado». Instalá dictado primero (./install.sh).")


def accesos(cmd: str) -> list[dict]:
    base = {"color": "#d32f2f", "cmd": cmd, "toggle": False}
    return [dict(base, id="dictado-iniciar", label="Empezar dictado", icon="🎙️", args="start"),
            dict(base, id="dictado-terminar", label="Terminar dictado", icon="⏹️", args="stop")]


def leer() -> tuple[dict, str]:
    with urllib.request.urlopen(agente() + "/api/settings", timeout=10) as r:
        return json.load(r), r.headers.get("X-Config-Version") or ""


def escribir(cfg: dict, version: str) -> int:
    req = urllib.request.Request(agente() + "/api/settings", data=json.dumps(cfg, ensure_ascii=False).encode(),
                                 method="PUT",
                                 headers={"Content-Type": "application/json", "X-Config-Version": version})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.status


def es_nuestro(w: dict) -> bool:
    return w.get("type") == "html" and MARCA in ((w.get("options") or {}).get("html") or "")


def ocupadas(pagina: dict, salvo: dict | None = None) -> set[tuple[int, int]]:
    celdas = set()
    for w in pagina.get("widgets", []):
        if w is salvo:
            continue
        for x in range(w["x"], w["x"] + w["w"]):
            for y in range(w["y"], w["y"] + w["h"]):
                celdas.add((x, y))
    return celdas


def id_libre(pagina: dict, base: str) -> str:
    usados = {w.get("id") for w in pagina.get("widgets", [])}
    if base not in usados:
        return base
    n = 2
    while f"{base}-{n}" in usados:
        n += 1
    return f"{base}-{n}"


def aplicar(cfg: dict, a: argparse.Namespace) -> str:
    """Modifica cfg en el lugar y devuelve un resumen de lo hecho."""
    paginas = cfg.get("pages", [])
    existentes = [(p, w) for p in paginas for w in p.get("widgets", []) if es_nuestro(w)]

    # accesos directos: se agregan o se actualizan
    atajos = cfg.setdefault("shortcuts", [])
    nuevos = [] if a.quitar else accesos(comando_dictado())
    ids = {s["id"] for s in accesos("")}
    resto = [s for s in atajos if s.get("id") not in ids]
    cfg["shortcuts"] = resto + nuevos

    if a.quitar:
        for p, w in existentes:
            p["widgets"].remove(w)
        return f"quitados: {len(existentes)} widget(s) y los accesos directos {', '.join(sorted(ids))}"

    html = WIDGET_HTML.read_text(encoding="utf-8")
    if existentes and a.x is None and a.pagina is None:
        for _, w in existentes:  # ya está: sólo se actualiza el HTML, donde lo haya dejado el usuario
            w.setdefault("options", {})["html"] = html
        return "actualizado en: " + ", ".join(f"{p.get('title')} › {w['id']} ({w['x']},{w['y']})"
                                               for p, w in existentes)

    pid = a.pagina or (cfg.get("display") or {}).get("homePage") or (paginas[0]["id"] if paginas else None)
    pagina = next((p for p in paginas if p.get("id") == pid), None)
    if pagina is None:
        sys.exit(f"No existe la página «{pid}». Probá --listar.")
    mover = next((w for p, w in existentes if p is pagina), None)
    libres = [(x, y) for y in range(ROWS) for x in range(COLS) if (x, y) not in ocupadas(pagina, salvo=mover)]
    if a.x is not None or a.y is not None:
        if a.x is None or a.y is None:
            sys.exit("Pasá --x y --y juntos.")
        if (a.x, a.y) not in libres:
            sys.exit(f"La celda ({a.x},{a.y}) de «{pagina.get('title')}» está ocupada o fuera de la grilla.")
        x, y = a.x, a.y
    elif libres:
        x, y = libres[0]
    else:
        sys.exit(f"La página «{pagina.get('title')}» no tiene ninguna celda libre: hacé lugar o elegí otra.")

    for p, w in existentes:  # si estaba en otra página, se saca de ahí: queda uno solo
        if w is not mover:
            p["widgets"].remove(w)
    if mover is None:
        mover = {"id": id_libre(pagina, "dictado"), "type": "html", "w": 1, "h": 1,
                 "options": {"url": "", "transparent": True, "swipe": False}}
        pagina.setdefault("widgets", []).append(mover)
    mover.update(x=x, y=y)
    mover.setdefault("options", {})["html"] = html
    return f"widget en: {pagina.get('title')} › {mover['id']} (x={x}, y={y}, {mover['w']}×{mover['h']})"


def main() -> None:
    ap = argparse.ArgumentParser(description="Agrega (o quita) el botón de dictado en PhoneBox.")
    ap.add_argument("--pagina", help="id de la página (ver --listar); por defecto, la de inicio")
    ap.add_argument("--x", type=int, help="columna (0-11)")
    ap.add_argument("--y", type=int, help="fila (0-5)")
    ap.add_argument("--listar", action="store_true", help="muestra las páginas, sus ids y las celdas libres")
    ap.add_argument("--quitar", action="store_true", help="saca el widget y los accesos directos")
    a = ap.parse_args()

    try:
        cfg, version = leer()
    except (urllib.error.URLError, OSError) as e:
        sys.exit(f"No pude hablar con el agente de PhoneBox en {agente()} ({e}). ¿Está abierto?")

    if a.listar:
        for p in cfg.get("pages", []):
            libres = [(x, y) for y in range(ROWS) for x in range(COLS) if (x, y) not in ocupadas(p)]
            print(f"{p.get('id')!s:28} {p.get('title')!s:28} libres: {len(libres):2}"
                  + (f"  primera: x={libres[0][0]} y={libres[0][1]}" if libres else ""))
        return

    copia = PB_DIR / "config.json.antes-dictado"
    if not copia.exists() and (PB_DIR / "config.json").exists():
        shutil.copy2(PB_DIR / "config.json", copia)

    for intento in range(3):  # otro programa puede guardar justo en el medio: se relee y se reintenta
        resumen = aplicar(cfg, a)
        try:
            print(f"PhoneBox {escribir(cfg, version)} · {resumen}")
            return
        except urllib.error.HTTPError as e:
            if e.code != 409 or intento == 2:
                sys.exit(f"PhoneBox rechazó la configuración: {e.code} {e.read()[:300]!r}")
            time.sleep(1)
            cfg, version = leer()


if __name__ == "__main__":
    main()
