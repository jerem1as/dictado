"""Proceso en segundo plano: ícono en la bandeja + atajo global + aviso flotante.

Estados: en reposo el micrófono está cerrado. Con el atajo se abre, al volver a tocarlo
(o al soltarlo si lo mantuviste apretado) se cierra, se transcribe y el Markdown queda
en el portapapeles y guardado en la carpeta de notas.
"""

from __future__ import annotations

import logging
import math
import signal
import subprocess
import sys
import time
import wave
from collections import deque
from datetime import datetime
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction, QColor, QCursor, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QIcon,
    QPainter, QPainterPath, QPen, QPixmap,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication, QComboBox, QHBoxLayout, QMenu, QPlainTextEdit, QPushButton, QSystemTrayIcon,
    QVBoxLayout, QWidget,
)

from . import phonebox
from .config import CONFIG_FILE, STATE_DIR, Config
from .recorder import Recorder, RecorderError, save_wav
from .transcriber import Transcriber, build_markdown, to_paragraphs

log = logging.getLogger(__name__)

APP_ID = "dictado"
RED, ORANGE, GREEN, GRAY, BLUE = "#e53935", "#fb8c00", "#43a047", "#9e9e9e", "#42a5f5"
NO_AUDIO_WARN = 2.0  # s sin datos del mic mientras se graba => aviso


def server_name() -> str:
    import os
    return f"dictado-{os.getuid()}"


# --- íconos y sonidos ------------------------------------------------------------------
def mic_icon(color: str, size: int = 64) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = size / 64
    c = QColor(color)
    p.setPen(Qt.NoPen)
    p.setBrush(c)
    p.drawRoundedRect(QRectF(22 * s, 4 * s, 20 * s, 34 * s), 10 * s, 10 * s)
    pen = QPen(c, 5 * s, Qt.SolidLine, Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(13 * s, 16 * s, 38 * s, 34 * s), 180 * 16, 180 * 16)
    p.drawLine(int(32 * s), int(50 * s), int(32 * s), int(58 * s))
    p.drawLine(int(22 * s), int(59 * s), int(42 * s), int(59 * s))
    p.end()
    return QIcon(pm)


def make_sounds() -> dict[str, Path]:
    """Genera pitidos cortos (una sola vez) para empezar/terminar/error."""
    out = {}
    specs = {"start": [(660, 0.06), (990, 0.08)], "stop": [(990, 0.06), (660, 0.08)],
             "error": [(330, 0.18)]}
    sound_dir = STATE_DIR / "sounds"
    sound_dir.mkdir(parents=True, exist_ok=True)
    for name, tones in specs.items():
        path = sound_dir / f"{name}.wav"
        if not path.exists():
            parts = []
            for f, d in tones:
                t = np.arange(int(48000 * d)) / 48000
                env = np.minimum(1, np.minimum(t, d - t) / 0.01)  # sin clics
                parts.append(0.35 * env * np.sin(2 * math.pi * f * t))
            pcm = (np.concatenate(parts) * 32767).astype(np.int16).tobytes()
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(48000)
                w.writeframes(pcm)
        out[name] = path
    return out


# --- aviso flotante --------------------------------------------------------------------
class Overlay(QWidget):
    """Píldora arriba de la pantalla. No toma el foco ni recibe clics."""

    W, H = 380, 46

    def __init__(self):
        super().__init__(None, Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFixedSize(self.W, self.H)
        self.mode = "rec"
        self.text = ""
        self.color = RED
        self.levels: deque[float] = deque([0.0] * 24, maxlen=24)
        self._hide = QTimer(self, singleShot=True, timeout=self.hide)

    def show_state(self, mode: str, text: str, color: str, timeout_ms: int = 0) -> None:
        self.mode, self.text, self.color = mode, text, color
        self._hide.stop()
        if timeout_ms:
            self._hide.start(timeout_ms)
        if not self.isVisible():
            scr = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
            g = scr.availableGeometry()
            self.move(g.x() + (g.width() - self.W) // 2, g.y() + 28)
            self.levels.extend([0.0] * 24)
            self.show()
        self.update()

    def push_level(self, db: float) -> None:
        self.levels.append(min(max((db + 60) / 50, 0.0), 1.0))
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(1, 1, self.W - 2, self.H - 2)
        path = QPainterPath()
        path.addRoundedRect(r, self.H / 2, self.H / 2)
        p.fillPath(path, QColor(28, 28, 30, 235))
        p.setPen(QPen(QColor(self.color), 1.5))
        p.drawPath(path)
        # indicador
        cx, cy = 24, self.H / 2
        c = QColor(self.color)
        if self.mode == "rec":
            c.setAlphaF(0.55 + 0.45 * abs(math.sin(time.monotonic() * 3)))
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawEllipse(QRectF(cx - 7, cy - 7, 14, 14))
        # texto
        p.setPen(QColor("#f2f2f2"))
        f = QFont()
        f.setPointSizeF(10.5)
        p.setFont(f)
        right = self.W - 18 - (24 * 4 + 6 if self.mode == "rec" else 0)
        text = QFontMetrics(f).elidedText(self.text, Qt.ElideRight, int(right - 44))
        p.drawText(QRectF(42, 0, right - 42, self.H), Qt.AlignVCenter | Qt.AlignLeft, text)
        # nivel del micrófono
        if self.mode == "rec":
            x0 = self.W - 18 - 24 * 4
            for i, v in enumerate(self.levels):
                h = max(2.0, v * (self.H - 20))
                p.fillRect(QRectF(x0 + i * 4, cy - h / 2, 2.5, h),
                           QColor("#66bb6a") if v > 0.15 else QColor("#616161"))


# --- ventana de notas ------------------------------------------------------------------
class NotesWindow(QWidget):
    def __init__(self, notes_dir: Path, icon: QIcon):
        super().__init__()
        self.notes_dir = notes_dir
        self.setWindowTitle("Dictado — notas")
        self.setWindowIcon(icon)
        self.resize(640, 420)
        self.combo = QComboBox()
        self.combo.currentIndexChanged.connect(self._load)
        self.edit = QPlainTextEdit()
        self.edit.setFont(QFont("monospace", 10))
        copy = QPushButton("Copiar")
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.edit.toPlainText()))
        folder = QPushButton("Abrir carpeta")
        folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.notes_dir))))
        lay = QVBoxLayout(self)
        lay.addWidget(self.combo)
        lay.addWidget(self.edit)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(folder)
        row.addWidget(copy)
        lay.addLayout(row)

    def refresh(self) -> None:
        files = sorted(self.notes_dir.glob("*.md"), reverse=True)[:30]
        self.combo.blockSignals(True)
        self.combo.clear()
        for f in files:
            self.combo.addItem(f.stem.replace("_", "  "), str(f))
        self.combo.blockSignals(False)
        self._load(0)

    def _load(self, idx: int) -> None:
        path = self.combo.itemData(idx)
        self.edit.setPlainText(Path(path).read_text(encoding="utf-8") if path else
                               "Todavía no hay notas.")

    def present(self) -> None:
        self.refresh()
        self.show()
        self.raise_()
        self.activateWindow()


# --- controlador -----------------------------------------------------------------------
class Bridge(QObject):
    """Lleva eventos de otros hilos (atajo, Whisper) al hilo de Qt."""
    pressed = Signal()
    released = Signal(float)
    hotkey_error = Signal(str)
    model_state = Signal(str)
    result = Signal(object, object, object)


class DictadoApp(QObject):
    def __init__(self, app: QApplication, cfg: Config):
        super().__init__()
        self.app, self.cfg = app, cfg
        cfg.notes_path.mkdir(parents=True, exist_ok=True)
        self.bridge = Bridge()
        self.recorder = Recorder(cfg.mic_target)
        self.transcriber = Transcriber(cfg, on_state=self.bridge.model_state.emit)
        self.sounds = make_sounds() if cfg.sounds else {}
        self.pending = 0
        self.started_by_press = False
        self.rec_when: datetime | None = None
        self.hotkey_ok = False
        # último resultado, para avisarle a PhoneBox (resultado, contador) y si falta audio del mic
        self.result_kind, self.result_n = "", 0
        self.no_audio = False
        self.phonebox = phonebox.Publisher() if phonebox.enabled(cfg.phonebox) else None
        self.heartbeat = QTimer(self, interval=phonebox.HEARTBEAT * 1000, timeout=self.publish_state)

        self.icons = {k: mic_icon(c) for k, c in
                      (("idle", GRAY), ("rec", RED), ("busy", ORANGE), ("ready", "#cfd8dc"))}
        self.overlay = Overlay()
        self.window = NotesWindow(cfg.notes_path, mic_icon(BLUE))

        self.tray = QSystemTrayIcon(self.icons["idle"])
        menu = QMenu()
        self.act_toggle = QAction(f"Dictar  ({cfg.hotkey})", menu, triggered=self.toggle)
        self.act_cancel = QAction("Cancelar dictado", menu, triggered=self.cancel, enabled=False)
        menu.addAction(self.act_toggle)
        menu.addAction(self.act_cancel)
        menu.addSeparator()
        menu.addAction(QAction("Ver notas…", menu, triggered=self.window.present))
        menu.addAction(QAction("Abrir carpeta de notas", menu, triggered=lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(cfg.notes_path)))))
        menu.addAction(QAction("Editar configuración", menu, triggered=lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(CONFIG_FILE)))))
        menu.addSeparator()
        menu.addAction(QAction("Salir", menu, triggered=self.quit))
        self.menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

        b = self.bridge
        b.pressed.connect(self.on_press)
        b.released.connect(self.on_release)
        b.hotkey_error.connect(self.on_hotkey_error)
        b.model_state.connect(lambda _s: self.refresh_tray())
        b.result.connect(self.on_result)

        self.tick = QTimer(self, interval=50, timeout=self._on_tick)
        self.server = QLocalServer(self)
        self.server.newConnection.connect(self._on_ipc)

        from .hotkey import HotkeyListener
        self.hotkey = HotkeyListener(cfg.hotkey, b.pressed.emit, b.released.emit, b.hotkey_error.emit)

    def start(self) -> bool:
        QLocalServer.removeServer(server_name())
        if not self.server.listen(server_name()):
            log.error("No se pudo abrir el canal de control: %s", self.server.errorString())
        self.hotkey_ok = True
        self.hotkey.start()
        if self.cfg.load_on_startup:
            self.transcriber.preload()
        self.refresh_tray()
        if self.phonebox:
            self.heartbeat.start()
        return True

    # --- estado visible ----------------------------------------------------------------
    def refresh_tray(self) -> None:
        st = self.transcriber.state
        if self.recorder.active:
            icon, tip = "rec", "Escuchando…"
        elif self.pending:
            icon, tip = "busy", "Transcribiendo…"
        elif st == "loading":
            icon, tip = "idle", "Cargando Whisper…"
        elif st == "error":
            icon, tip = "idle", "Whisper no disponible (ver log)"
        elif st == "unloaded":
            icon, tip = "ready", "Listo para dictar (Whisper sin cargar, GPU libre)"
        else:
            icon, tip = "ready", "Listo para dictar"
        dev = f" · {self.transcriber.device[0].upper()}" if self.transcriber.device else ""
        key = self.cfg.hotkey if self.hotkey_ok else "atajo no disponible"
        self.tray.setIcon(self.icons[icon])
        self.tray.setToolTip(f"Dictado — {tip}\n{key}{dev}")
        self.act_toggle.setText(("Terminar dictado" if self.recorder.active else "Dictar")
                                + f"  ({self.cfg.hotkey})")
        self.act_cancel.setEnabled(self.recorder.active)
        self.publish_state()

    def set_result(self, kind: str) -> None:
        self.result_kind, self.result_n = kind, self.result_n + 1

    def publish_state(self) -> None:
        """Avisa el estado a PhoneBox (si está activado). Ver dictado/phonebox.py."""
        if not self.phonebox:
            return
        st = self.transcriber.state
        if self.recorder.active:
            estado = "escuchando"
        elif self.pending:
            estado = "transcribiendo"
        elif st == "loading":
            estado = "cargando"
        elif st == "error":
            estado = "error"
        else:
            estado = "listo"
        self.phonebox.publish({
            "estado": estado,
            "segundos": round(self.recorder.elapsed(), 1) if self.recorder.active else 0,
            "max": self.cfg.max_seconds,
            "sin_audio": self.no_audio and self.recorder.active,
            "resultado": self.result_kind,
            "n": self.result_n,
        })

    def play(self, name: str) -> None:
        path = self.sounds.get(name)
        if path:
            try:
                subprocess.Popen(["pw-play", "--volume", "0.5", str(path)],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except FileNotFoundError:
                pass

    def _tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.Trigger:
            self.window.present()
        elif reason == QSystemTrayIcon.MiddleClick:
            self.toggle()

    # --- atajo -------------------------------------------------------------------------
    def on_press(self) -> None:
        if self.recorder.active:
            self.started_by_press = False
            self.stop()
        else:
            self.started_by_press = self.begin()

    def on_release(self, held: float) -> None:
        hold = self.cfg.hold_to_talk_seconds
        if self.started_by_press and self.recorder.active and hold > 0 and held >= hold:
            self.stop()  # modo "mantener para hablar"
        self.started_by_press = False

    def on_hotkey_error(self, msg: str) -> None:
        self.hotkey_ok = False
        self.refresh_tray()
        self.tray.showMessage("Dictado: atajo no disponible",
                              f"{msg}.\nCambiá \"hotkey\" en {CONFIG_FILE} y reiniciá la app. "
                              "Mientras tanto podés usar el menú o el comando «dictado toggle».",
                              QSystemTrayIcon.Warning, 10000)

    # --- grabación ---------------------------------------------------------------------
    def toggle(self) -> None:
        if self.recorder.active:
            self.stop()
        else:
            self.begin()

    def begin(self) -> bool:
        if self.recorder.active:
            return False
        try:
            self.recorder.start()
        except RecorderError as e:
            self.overlay.show_state("error", str(e), RED, 5000)
            self.play("error")
            self.set_result("error")
            self.publish_state()
            return False
        if self.cfg.load_on_record and self.transcriber.state == "unloaded":
            self.transcriber.preload()  # se carga mientras hablás, no después
        self.rec_when = datetime.now().astimezone()
        self.no_audio = False
        self.play("start")
        self.overlay.show_state("rec", "Escuchando…", RED)
        self.tick.start()
        self.refresh_tray()
        return True

    def stop(self) -> None:
        if not self.recorder.active:
            return
        duration = self.recorder.elapsed()
        self.tick.stop()
        try:
            audio = self.recorder.stop()
        except RecorderError as e:
            self.overlay.show_state("error", f"Micrófono: {e}", RED, 6000)
            self.play("error")
            self.set_result("error")
            self.refresh_tray()
            return
        self.play("stop")
        self.pending += 1
        loading = self.transcriber.state in ("loading", "unloaded")
        self.overlay.show_state("busy", "Cargando Whisper y transcribiendo…" if loading else "Transcribiendo…",
                                ORANGE)
        ctx = {"when": self.rec_when, "duration": duration, "audio": audio}
        self.transcriber.submit(audio, lambda segs, err: self.bridge.result.emit(ctx, segs, err))
        self.refresh_tray()

    def cancel(self) -> None:
        if self.recorder.active:
            self.tick.stop()
            self.recorder.cancel()
            self.overlay.show_state("warn", "Dictado cancelado", GRAY, 1500)
            self.set_result("cancelado")
            self.refresh_tray()

    def _on_tick(self) -> None:
        if not self.recorder.active:
            return
        el = self.recorder.elapsed()
        self.overlay.push_level(self.recorder.take_level())
        no_audio = time.monotonic() - self.recorder.last_data > NO_AUDIO_WARN
        if no_audio != self.no_audio:
            self.no_audio = no_audio
            self.publish_state()
        if no_audio:
            self.overlay.show_state("rec", "No llega audio del micrófono…", ORANGE)
        else:
            self.overlay.show_state("rec", f"Escuchando…  {int(el) // 60}:{int(el) % 60:02d}"
                                    f"   ({self.cfg.hotkey} para terminar)", RED)
        if el >= self.cfg.max_seconds:
            log.warning("Llegué al máximo de %s s: corto el dictado", self.cfg.max_seconds)
            self.stop()

    # --- resultado ---------------------------------------------------------------------
    def on_result(self, ctx: dict, segments, error) -> None:
        self.pending = max(0, self.pending - 1)
        when: datetime = ctx["when"]
        stem = self.cfg.notes_path / f"{when:%Y-%m-%d_%H-%M-%S}"
        audio: np.ndarray = ctx["audio"]
        if error is not None:
            save_wav(stem.with_suffix(".wav"), audio)  # que no se pierda lo dicho
            self.overlay.show_state("error", "Error al transcribir (audio guardado en notas)", RED, 6000)
            self.tray.showMessage("Dictado: error al transcribir", error[:300], QSystemTrayIcon.Critical, 8000)
            self.play("error")
            self.set_result("error")
            self.refresh_tray()
            return
        paragraphs = to_paragraphs(segments, self.cfg.paragraph_gap)
        if not paragraphs:
            self.overlay.show_state("warn", "No se detectó voz", GRAY, 2000)
            self.set_result("sin_voz")
            self.refresh_tray()
            return
        body, full = build_markdown(paragraphs, when, ctx["duration"])
        md_path = stem.with_suffix(".md")
        md_path.write_text(full, encoding="utf-8")
        if self.cfg.keep_audio:
            save_wav(stem.with_suffix(".wav"), audio)
        log.info("Nota guardada: %s (%d caracteres)", md_path, len(body))
        if self.cfg.copy_to_clipboard:
            QGuiApplication.clipboard().setText(full if self.cfg.copy_header else body)
            msg = "Copiado ✓  " + " ".join(paragraphs)
        else:
            msg = "Guardado ✓  " + " ".join(paragraphs)
        self.overlay.show_state("done", msg, GREEN, 3500 if not self.pending else 1500)
        self.set_result("copiado" if self.cfg.copy_to_clipboard else "guardado")
        if self.window.isVisible():
            self.window.refresh()
        self.refresh_tray()

    # --- control por línea de comandos -------------------------------------------------
    def _on_ipc(self) -> None:
        conn = self.server.nextPendingConnection()
        conn.readyRead.connect(lambda c=conn: self._ipc_read(c))

    def _ipc_read(self, conn: QLocalSocket) -> None:
        if not conn.canReadLine():
            return
        cmd = bytes(conn.readLine()).decode().strip()
        actions = {"toggle": self.toggle, "start": self.begin, "stop": self.stop,
                   "cancel": self.cancel, "show": self.window.present, "quit": self.quit}
        if cmd in actions:
            QTimer.singleShot(0, actions[cmd])
            reply = "ok"
        elif cmd == "status":
            reply = ("escuchando" if self.recorder.active else "transcribiendo" if self.pending
                     else f"en reposo (whisper: {self.transcriber.state})")
        else:
            reply = f"comando desconocido: {cmd}"
        conn.write((reply + "\n").encode())
        conn.flush()
        conn.disconnectFromServer()

    def quit(self) -> None:
        self.recorder.cancel()
        if self.phonebox:
            self.heartbeat.stop()
            self.phonebox.close()  # el widget pasa a «apagado»
        self.tray.hide()
        self.app.quit()


def send_command(cmd: str, timeout_ms: int = 2000) -> str | None:
    """Envía un comando a la instancia en ejecución. None si no hay ninguna."""
    s = QLocalSocket()
    s.connectToServer(server_name())
    if not s.waitForConnected(timeout_ms):
        return None
    s.write((cmd + "\n").encode())
    s.waitForBytesWritten(timeout_ms)
    reply = ""
    if s.waitForReadyRead(timeout_ms):
        reply = bytes(s.readAll()).decode().strip()
    s.disconnectFromServer()
    return reply


def run_app(cfg: Config) -> int:
    if send_command("status", 500) is not None:
        print("Dictado ya está corriendo en segundo plano.")
        return 0
    QGuiApplication.setDesktopFileName(APP_ID)
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName("Dictado")
    app.setQuitOnLastWindowClosed(False)
    if not QSystemTrayIcon.isSystemTrayAvailable():
        log.warning("No hay bandeja del sistema: la app sigue funcionando con el atajo")
    ctrl = DictadoApp(app, cfg)
    ctrl.start()
    signal.signal(signal.SIGTERM, lambda *_: ctrl.quit())
    signal.signal(signal.SIGINT, lambda *_: ctrl.quit())
    keepalive = QTimer(interval=300, timeout=lambda: None)  # deja que Python atienda señales
    keepalive.start()
    log.info("Dictado en segundo plano. Atajo: %s", cfg.hotkey)
    return app.exec()
