#!/usr/bin/env bash
# Instala "dictado" para el usuario actual (sin sudo, sin tocar la configuración de audio).
#  - entorno Python en ./.venv
#  - comando global:   ~/.local/bin/dictado
#  - menú de apps:     ~/.local/share/applications/dictado.desktop
#  - arranque automático al iniciar sesión: ~/.config/autostart/dictado.desktop
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
DIR="$PWD"

for cmd in pw-record pw-play; do
  command -v "$cmd" >/dev/null || { echo "Falta $cmd (paquete pipewire-bin)"; exit 1; }
done
[ "${XDG_SESSION_TYPE:-x11}" = "wayland" ] && echo "Aviso: el atajo global usa X11; en Wayland asigná un atajo de KDE al comando «dictado toggle»."

if command -v uv >/dev/null; then
  [ -x .venv/bin/python ] || uv venv --python 3.12 .venv
  uv pip install --python .venv/bin/python -e .
else
  [ -x .venv/bin/python ] || python3 -m venv .venv
  .venv/bin/pip install -e .
fi

mkdir -p ~/.local/bin ~/.local/share/applications ~/.config/autostart
ln -sf "$DIR/.venv/bin/dictado" ~/.local/bin/dictado

desktop() {
cat <<EOF
[Desktop Entry]
Type=Application
Name=Dictado
GenericName=Dictado por voz a Markdown
Comment=Hablá con Meta+Alt+D y obtené el texto en Markdown en el portapapeles
Exec=$HOME/.local/bin/dictado
Icon=audio-input-microphone
Terminal=false
Categories=Utility;Audio;
Keywords=voz;dictado;transcribir;whisper;markdown;
StartupWMClass=dictado
EOF
}
desktop > ~/.local/share/applications/dictado.desktop
{ desktop; echo "X-GNOME-Autostart-enabled=true"; } > ~/.config/autostart/dictado.desktop

command -v update-desktop-database >/dev/null && update-desktop-database ~/.local/share/applications || true
command -v kbuildsycoca5 >/dev/null && kbuildsycoca5 >/dev/null 2>&1 || true

echo "Verificando modelo de Whisper (se descarga una sola vez si falta)…"
.venv/bin/python - <<'PY'
from dictado.config import Config
from huggingface_hub import snapshot_download
from faster_whisper.utils import _MODELS
cfg = Config.load()
repo = _MODELS.get(cfg.model, cfg.model)
try:
    snapshot_download(repo, local_files_only=True); print("Modelo ya disponible:", repo)
except Exception:
    print("Descargando", repo); snapshot_download(repo)
PY

# (Re)arrancar en segundo plano
~/.local/bin/dictado quit >/dev/null 2>&1 && sleep 1 || true
setsid -f ~/.local/bin/dictado >/dev/null 2>&1 < /dev/null

echo
echo "Listo. Dictado corre en segundo plano (ícono de micrófono en la bandeja) y arranca solo al iniciar sesión."
echo "Atajo: Meta+Alt+D para empezar, otra vez para terminar (o mantenelo apretado mientras hablás)."
