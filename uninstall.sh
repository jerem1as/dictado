#!/usr/bin/env bash
# Cierra la app y quita el lanzador, el menú y el autoarranque. NO borra notas ni ./.venv.
set -euo pipefail
~/.local/bin/dictado quit >/dev/null 2>&1 || true
rm -f ~/.local/bin/dictado ~/.local/share/applications/dictado.desktop ~/.config/autostart/dictado.desktop
command -v kbuildsycoca5 >/dev/null && kbuildsycoca5 >/dev/null 2>&1 || true
echo "Desinstalado. Las notas, la configuración (~/.config/dictado) y ./.venv quedan intactas."
