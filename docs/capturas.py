"""Genera las imágenes de docs/img/ dibujando los widgets reales de la app con datos de ejemplo.

    .venv/bin/python docs/capturas.py

No graba audio, no carga Whisper y no lee tus notas: usa textos inventados.
Necesita ffmpeg para el GIF.
"""

from __future__ import annotations

import math
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import (  # noqa: E402
    QAction, QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QMenu, QWidget  # noqa: E402

import dictado.app as dapp  # noqa: E402

OUT = ROOT / "docs" / "img"
HOTKEY = "Meta+Alt+D"
DICHO = ["Che, ¿podés revisar el presupuesto antes del jueves? Yo mientras armo la presentación.",
         "Después de la reunión lo charlamos con el resto del equipo."]
RENDER = QWidget.RenderFlag.DrawChildren

# el pulso del punto rojo depende del reloj: lo controlamos para que cada cuadro sea fijo
_clock = [0.0]
dapp.time.monotonic = lambda: _clock[0]


# --- utilidades de dibujo --------------------------------------------------------------
def wallpaper(p: QPainter, w: int, h: int) -> None:
    g = QLinearGradient(0, 0, w, h)
    g.setColorAt(0, QColor("#1d2b53"))
    g.setColorAt(0.55, QColor("#3a2a5c"))
    g.setColorAt(1, QColor("#7a3b5e"))
    p.fillRect(0, 0, w, h, g)
    for cx, cy, r, c in ((0.15, 0.9, 0.55, "#2f6fb0"), (0.85, 0.15, 0.45, "#c0587e")):
        rg = QRadialGradient(QPointF(w * cx, h * cy), w * r)
        col = QColor(c)
        col.setAlpha(90)
        rg.setColorAt(0, col)
        col.setAlpha(0)
        rg.setColorAt(1, col)
        p.fillRect(0, 0, w, h, rg)


def shadow(p: QPainter, r: QRectF, radius: float, spread: int = 18, alpha: int = 70) -> None:
    p.setPen(Qt.NoPen)
    for i in range(spread, 0, -2):
        c = QColor(0, 0, 0, int(alpha * (1 - i / spread) ** 2 / 3))
        p.setBrush(c)
        p.drawRoundedRect(r.adjusted(-i, -i + 6, i, i + 6), radius + i, radius + i)


def window_frame(p: QPainter, r: QRectF, title: str, dark: bool = True) -> QRectF:
    """Dibuja una ventana genérica y devuelve el rectángulo del contenido."""
    shadow(p, r, 10)
    path = QPainterPath()
    path.addRoundedRect(r, 10, 10)
    p.fillPath(path, QColor("#1f2023" if dark else "#f4f4f5"))
    bar = QRectF(r.x(), r.y(), r.width(), 38)
    bp = QPainterPath()
    bp.addRoundedRect(bar, 10, 10)
    bp.addRect(QRectF(bar.x(), bar.y() + 20, bar.width(), 18))
    p.fillPath(bp.simplified(), QColor("#2b2d31" if dark else "#e4e4e7"))
    for i, c in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c))
        p.drawEllipse(QPointF(r.x() + 20 + i * 20, r.y() + 19), 6, 6)
    f = QFont()
    f.setPointSizeF(10)
    p.setFont(f)
    p.setPen(QColor("#c9cacc" if dark else "#3f3f46"))
    p.drawText(bar, Qt.AlignCenter, title)
    return QRectF(r.x(), r.y() + 38, r.width(), r.height() - 38)


def save(img: QImage, name: str) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    img.save(str(path))
    print("  ", path.relative_to(ROOT))
    return path


def speech_levels(n: int, seed: int = 3) -> list[float]:
    """dB inventados con forma de habla: sílabas y pausas cortas."""
    rnd = random.Random(seed)
    out = []
    for i in range(n):
        env = 0.5 + 0.5 * math.sin(i * 0.9) * math.sin(i * 0.23)
        db = -55 + 45 * max(0.0, env) + rnd.uniform(-6, 6)
        if (i // 9) % 5 == 4:  # pausita
            db = -58 + rnd.uniform(0, 4)
        out.append(db)
    return out


# --- 1) flujo animado: hero.gif + hero.png ---------------------------------------------
def hero(frames_dir: Path) -> None:
    W, H = 1100, 460
    ov = dapp.Overlay()
    levels = speech_levels(200)
    editor_text = []

    def frame(i: int, mode: str, text: str, color: str, pasted: bool, show_pill: bool = True) -> QImage:
        img = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        wallpaper(p, W, H)
        # ventana de un chat/editor cualquiera donde se va a pegar
        body = window_frame(p, QRectF(150, 110, 800, 320), "Mensaje nuevo")
        f = QFont()
        f.setPointSizeF(12)
        p.setFont(f)
        p.setPen(QColor("#8b8d93"))
        p.drawText(body.adjusted(28, 20, -28, 0), Qt.AlignLeft | Qt.AlignTop, "Para: equipo")
        p.setPen(QPen(QColor("#33353a"), 1))
        p.drawLine(QPointF(body.x() + 20, body.y() + 52), QPointF(body.right() - 20, body.y() + 52))
        area = body.adjusted(28, 70, -28, -20)
        p.setPen(QColor("#e8e8ea"))
        if pasted:
            p.drawText(area, Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, "\n\n".join(DICHO))
        elif (i // 8) % 2 == 0:  # cursor titilando
            p.fillRect(QRectF(area.x(), area.y() + 2, 2, 20), QColor("#e8e8ea"))
        # aviso flotante, centrado arriba, como en la app
        if show_pill:
            ov.mode, ov.text, ov.color = mode, text, color
            p.translate((W - ov.W) // 2, 28)
            p.setPen(Qt.NoPen)
            p.setBrush(Qt.NoBrush)
            ov.render(p, QPoint(0, 0), renderFlags=RENDER)
        p.end()
        return img

    seq: list[QImage] = []
    fps = 15
    # reposo
    for i in range(10):
        seq.append(frame(i, "idle", "", dapp.GRAY, False, show_pill=False))
    # escuchando ~4 s
    for i in range(int(fps * 4.2)):
        _clock[0] = i / fps
        ov.push_level(levels[i])
        ov.push_level(levels[i + 100])
        el = i / fps
        seq.append(frame(i, "rec", f"Escuchando…  0:{int(el):02d}   ({HOTKEY} para terminar)",
                         dapp.RED, False))
    # transcribiendo ~1 s
    for i in range(fps):
        seq.append(frame(i, "busy", "Transcribiendo…", dapp.ORANGE, False))
    # copiado
    msg = "Copiado ✓  " + " ".join(DICHO)
    for i in range(int(fps * 1.2)):
        seq.append(frame(i, "done", msg, dapp.GREEN, False))
    # Ctrl+V
    for i in range(int(fps * 3)):
        seq.append(frame(i, "done", msg, dapp.GREEN, True, show_pill=i < fps * 1.2))

    for n, img in enumerate(seq):
        img.save(str(frames_dir / f"f{n:04d}.png"))
    save(seq[30], "hero.png")
    gif = OUT / "hero.gif"
    pal = frames_dir / "pal.png"
    common = ["-v", "error", "-y", "-framerate", str(fps), "-i", str(frames_dir / "f%04d.png")]
    vf = "scale=880:-1:flags=lanczos"
    subprocess.run(["ffmpeg", *common, "-vf", f"{vf},palettegen=stats_mode=diff", str(pal)], check=True)
    subprocess.run(["ffmpeg", *common, "-i", str(pal), "-lavfi",
                    f"{vf}[x];[x][1:v]paletteuse=dither=sierra2_4a:diff_mode=rectangle", str(gif)],
                   check=True)
    print("  ", gif.relative_to(ROOT), f"({gif.stat().st_size // 1024} KB)")


# --- 2) los estados del aviso ----------------------------------------------------------
def estados() -> None:
    ov = dapp.Overlay()
    for db in speech_levels(24, seed=9):
        ov.push_level(db)
    _clock[0] = 0.5
    rows = [("rec", f"Escuchando…  0:07   ({HOTKEY} para terminar)", dapp.RED, "Escuchando"),
            ("busy", "Transcribiendo…", dapp.ORANGE, "Transcribiendo"),
            ("done", "Copiado ✓  " + DICHO[0], dapp.GREEN, "Listo para pegar")]
    W, pad, gap = 640, 34, 22
    H = pad * 2 + len(rows) * ov.H + (len(rows) - 1) * gap
    img = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    wallpaper(p, W, H)
    lf = QFont()
    lf.setPointSizeF(10)
    lf.setBold(True)
    for k, (mode, text, color, label) in enumerate(rows):
        y = pad + k * (ov.H + gap)
        p.setFont(lf)
        p.setPen(QColor(255, 255, 255, 200))
        p.drawText(QRectF(24, y, 180, ov.H), Qt.AlignVCenter | Qt.AlignLeft, label)
        ov.mode, ov.text, ov.color = mode, text, color
        p.save()
        p.translate(W - ov.W - 28, y)
        p.setPen(Qt.NoPen)
        p.setBrush(Qt.NoBrush)
        ov.render(p, QPoint(0, 0), renderFlags=RENDER)
        p.restore()
    p.end()
    save(img, "estados.png")


# --- 3) ventana de notas y 4) menú de la bandeja ---------------------------------------
def notas_y_menu() -> None:
    tmp = Path(tempfile.mkdtemp())
    ejemplos = {
        "2026-12-01_17-05-57": DICHO,
        "2026-12-01_11-36-35": ["Lista para el súper: yerba, pan, tomates y algo para el postre."],
        "2026-12-01_10-50-33": ["Idea para el blog: contar cómo armé un dictado local con Whisper."],
    }
    for stem, paras in ejemplos.items():
        when = f"{stem[:10]} {stem[11:13]}:{stem[14:16]}"
        (tmp / f"{stem}.md").write_text(f"# Nota de voz — {when}\n\n" + "\n\n".join(paras) + "\n")
    win = dapp.NotesWindow(tmp, dapp.mic_icon(dapp.BLUE))
    win.resize(640, 360)
    win.setAttribute(Qt.WA_DontShowOnScreen)
    win.refresh()
    win.show()
    QApplication.processEvents()
    content = win.grab()
    win.hide()

    menu = QMenu()
    menu.addAction(QAction(f"Dictar  ({HOTKEY})", menu))
    menu.addAction(QAction("Cancelar dictado", menu, enabled=False))
    menu.addSeparator()
    for t in ("Ver notas…", "Abrir carpeta de notas", "Editar configuración"):
        menu.addAction(QAction(t, menu))
    menu.addSeparator()
    menu.addAction(QAction("Salir", menu))
    menu.setAttribute(Qt.WA_DontShowOnScreen)
    menu.show()
    QApplication.processEvents()
    mp = menu.grab()
    menu.hide()

    # ventana de notas sola
    cs = content.deviceIndependentSize()
    W, H = int(cs.width()) + 120, int(cs.height()) + 38 + 110
    img = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    wallpaper(p, W, H)
    r = QRectF(60, 45, cs.width(), cs.height() + 38)
    body = window_frame(p, r, "Dictado — notas")
    clip = QPainterPath()
    clip.addRoundedRect(body, 10, 10)
    clip.addRect(QRectF(body.x(), body.y(), body.width(), 12))
    p.setClipPath(clip.simplified())
    p.drawPixmap(body.topLeft(), content)
    p.end()
    save(img, "notas.png")

    # bandeja: barra de tareas abajo, ícono y menú encima
    msz = mp.deviceIndependentSize()
    W, H = 460, int(msz.height()) + 90
    img = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    wallpaper(p, W, H)
    bar = QRectF(0, H - 44, W, 44)
    p.fillRect(bar, QColor(24, 25, 28, 235))
    icons = [dapp.mic_icon("#cfd8dc")]
    x = W - 150
    for ic in icons:
        p.drawPixmap(int(x), int(bar.y() + 10), ic.pixmap(24, 24))
    p.setPen(QColor("#d4d4d8"))
    f = QFont()
    f.setPointSizeF(10)
    p.setFont(f)
    p.drawText(QRectF(W - 110, bar.y(), 96, 44), Qt.AlignCenter, "17:06")
    mx, my = x - 40, bar.y() - 8 - msz.height()
    shadow(p, QRectF(mx, my, msz.width(), msz.height()), 6, spread=14, alpha=90)
    p.drawPixmap(int(mx), int(my), mp)
    p.end()
    save(img, "bandeja.png")
    shutil.rmtree(tmp, ignore_errors=True)


def main() -> None:
    app = QApplication(sys.argv[:1])
    app.setApplicationDisplayName("Dictado")
    print("Generando capturas en", OUT.relative_to(ROOT))
    estados()
    notas_y_menu()
    with tempfile.TemporaryDirectory() as d:
        hero(Path(d))


if __name__ == "__main__":
    main()
