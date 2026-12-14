# 🎙️ dictado — hablale a la compu y pegá el texto

**Tocás <kbd>Win</kbd>+<kbd>Alt</kbd>+<kbd>D</kbd>, hablás, volvés a tocar el atajo y lo que dijiste queda en el
portapapeles, listo para pegar en cualquier lado.** 100 % local: Whisper corre en tu propia GPU, sin APIs ni
cuentas, y el audio nunca sale de tu máquina.

<p align="center">
  <img src="docs/img/hero.gif" width="760" alt="Dictado: se toca el atajo, aparece el aviso escuchando, transcribe y el texto se pega en una ventana">
</p>

## ✨ Características

- **Atajo global** (<kbd>Meta</kbd>+<kbd>Alt</kbd>+<kbd>D</kbd>, la tecla <kbd>Meta</kbd> es la de Windows) que funciona en cualquier app.
- **Dos formas de usarlo**: *tocar* para empezar y tocar de nuevo para terminar, o *mantener* apretado
  mientras hablás (push-to-talk) y soltar para terminar.
- **Rápido**: el modelo `large-v3-turbo` queda precargado en la GPU (~1,6 GB de VRAM) y el texto llega en ~1 s.
- **No ocupa el micrófono** en reposo: se abre sólo mientras dictás y se cierra al terminar.
- **Párrafos automáticos**: una pausa de más de 1,5 s arranca un párrafo nuevo.
- **Aviso flotante** arriba de la pantalla que no roba el foco, con nivel del micrófono en vivo.
- **Historial**: cada dictado se guarda también como `.md` en `notas/`.
- **Limpio**: filtra las alucinaciones típicas de Whisper con silencio ("Gracias por ver el video", "Subtítulos por…").
- **No pierde nada**: si la transcripción falla, el audio queda guardado.

## 📸 Capturas

El aviso flotante acompaña cada paso:

<p align="center"><img src="docs/img/estados.png" width="620" alt="Estados del aviso: escuchando, transcribiendo y copiado"></p>

| Ícono y menú en la bandeja | Notas anteriores |
|:---:|:---:|
| <img src="docs/img/bandeja.png" width="380" alt="Menú del ícono de la bandeja"> | <img src="docs/img/notas.png" width="420" alt="Ventana con las notas guardadas"> |

## 🚀 Instalación

Requisitos: Linux con **PipeWire** (`pw-record`, `pw-play`), sesión **X11** (KDE Plasma, Xfce, Cinnamon…),
Python ≥ 3.10 y, para que vuele, una GPU NVIDIA (sin GPU funciona en CPU, más lento).

```bash
git clone https://github.com/jerem1as/dictado.git
cd dictado
./install.sh
```

El instalador (sin `sudo`, sin tocar tu configuración de audio):

- crea un entorno en `.venv` (usa [`uv`](https://github.com/astral-sh/uv) si lo tenés),
- deja el comando `dictado` en `~/.local/bin`,
- agrega **Dictado** al menú de aplicaciones y al **inicio de sesión**,
- descarga el modelo de Whisper la primera vez (~1,6 GB),
- y lo arranca en segundo plano.

Para quitarlo: `./uninstall.sh` (no borra tus notas).

## 🗣️ Uso

| Acción | Cómo |
|---|---|
| Empezar / terminar | <kbd>Meta</kbd>+<kbd>Alt</kbd>+<kbd>D</kbd> (o clic del medio en el ícono de la bandeja) |
| Hablar mientras mantenés | dejá el atajo apretado y soltalo al terminar |
| Ver notas anteriores | clic en el ícono de la bandeja |
| Cancelar sin transcribir | menú de la bandeja → *Cancelar dictado* |

Desde la terminal (o para asignarlo a otro atajo del escritorio):

```
dictado                    arranca en segundo plano (si ya corre, no hace nada)
dictado toggle             empezar / terminar
dictado start | stop | cancel | show | status | quit
dictado transcribe a.wav   transcribe un archivo e imprime el Markdown
```

Cada dictado queda en `notas/AAAA-MM-DD_HH-MM-SS.md`:

```markdown
# Nota de voz — 2026-12-01 17:05

Che, ¿podés revisar el presupuesto antes del jueves? Yo mientras armo la presentación.

Después de la reunión lo charlamos con el resto del equipo.
```

Al portapapeles va sólo el cuerpo (sin el título), listo para pegar.

## ⚙️ Configuración

`~/.config/dictado/config.json` se crea solo. Después de editarlo: `dictado quit && dictado`.

| Clave | Por defecto | Qué hace |
|---|---|---|
| `hotkey` | `Meta+Alt+D` | Atajo global. Modificadores `Meta`, `Alt`, `Ctrl`, `Shift`; tecla con nombre X11 (`d`, `F9`, `Pause`…) |
| `hold_to_talk_seconds` | `0.6` | Mantener más que esto = termina al soltar. `0` = sólo tocar |
| `notes_dir` | `./notas` | Carpeta de notas |
| `copy_to_clipboard` / `copy_header` | `true` / `false` | Copiar al terminar; incluir el título con fecha |
| `keep_audio` | `false` | Guardar también el `.wav` de cada nota |
| `sounds` | `true` | Pitidos al empezar/terminar |
| `max_seconds` | `900` | Corte automático por si te olvidás |
| `mic_target` | `null` | Micrófono fijo (`node.name` de PipeWire); `null` = el predeterminado |
| `model` / `language` / `device` | `large-v3-turbo` / `es` / `auto` | Whisper. `language: null` autodetecta el idioma |
| `initial_prompt` | `null` | Palabras para orientar a Whisper (nombres propios, jerga) |
| `paragraph_gap` | `1.5` | Pausa (s) que separa párrafos |
| `unload_after_minutes` | `0` | Liberar la VRAM tras N minutos sin uso (`0` = nunca). Útil si usás la GPU para otras cosas |

Si el atajo ya lo usa otro programa, la app no lo pisa: avisa con una notificación y podés elegir otro.

Log: `~/.local/state/dictado/dictado.log`.

## 🔧 Cómo funciona

```
 atajo ──► hotkey.py ──► app.py ──► recorder.py ──► transcriber.py ──► portapapeles + notas/*.md
          (XGrabKey)    (Qt, bandeja,  (pw-record,      (faster-whisper,
                         aviso)         audio en RAM)    modelo precargado)
```

- `hotkey.py` — `XGrabKey` sobre la ventana raíz de X11 (python-xlib). Detecta conflictos (`BadAccess`) y la autorrepetición del teclado.
- `recorder.py` — un `pw-record` que vive sólo mientras dictás (nodo `dictado` en PipeWire); el audio queda en memoria.
- `transcriber.py` — [faster-whisper](https://github.com/SYSTRAN/faster-whisper) en un hilo propio con el modelo precargado; fallback CUDA fp16 → int8 → CPU.
- `app.py` — ícono de bandeja (PySide6), aviso flotante, ventana de notas y control por socket local (`dictado toggle`…).

**Wayland**: `XGrabKey` no funciona ahí. Asigná en las preferencias de atajos de tu escritorio un atajo
personalizado al comando `dictado toggle`.

Las capturas de este README se generan con `.venv/bin/python docs/capturas.py`, que dibuja los widgets
reales de la app con textos de ejemplo.

## 🔗 Proyecto hermano

[**meetrec**](https://github.com/jerem1as/meetrec): graba reuniones (tu mic + el audio del sistema) y las
transcribe a Markdown distinguiendo quién habló, también 100 % local.

## 📄 Licencia

[0BSD](LICENSE): hacé lo que quieras con el código (usarlo, copiarlo, modificarlo, venderlo, usarlo en el
trabajo) sin pedir permiso ni tener que citar a nadie.

---

Hecho por **Jeremías Goñi** ([@jerem1as](https://github.com/jerem1as)).
