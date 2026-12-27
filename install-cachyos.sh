#!/usr/bin/env bash
# Flipper Zero Studio – Installation für CachyOS / Arch Linux
set -euo pipefail
ROOT="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

echo "== Flipper Zero Studio Installation =="

if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 fehlt. Installiere mit: sudo pacman -S python"
  exit 1
fi
PYVER="$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
echo "Python $PYVER gefunden."

if [ ! -d .venv ]; then
  if command -v uv >/dev/null 2>&1; then
    uv venv .venv
  else
    python3 -m venv .venv || { echo "venv konnte nicht erstellt werden. Auf CachyOS: sudo pacman -S python"; exit 1; }
  fi
fi

if command -v uv >/dev/null 2>&1; then
  uv pip install --python .venv/bin/python -r requirements.txt
else
  .venv/bin/python -m pip install --upgrade pip >/dev/null
  .venv/bin/python -m pip install -r requirements.txt
fi

if [ "${INSTALL_UFBT:-0}" = "1" ]; then
  echo "Installiere ufbt (Flipper-Build-Tool) ..."
  .venv/bin/python -m pip install ufbt 2>/dev/null || uv pip install --python .venv/bin/python ufbt
else
  echo "ufbt optional: INSTALL_UFBT=1 ./install-cachyos.sh  (oder später: .venv/bin/pip install ufbt)"
fi

chmod +x "$ROOT/flipper-studio"
mkdir -p "$HOME/.local/bin"
ln -sf "$ROOT/flipper-studio" "$HOME/.local/bin/flipper-studio"
echo "Verknüpfung: $HOME/.local/bin/flipper-studio"
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) echo "Hinweis: ~/.local/bin ist nicht im PATH. In ~/.bashrc ergänzen: export PATH=\"\$HOME/.local/bin:\$PATH\"" ;;
esac

cat > "$ROOT/42-flipperzero.rules" <<'RULES'
# Flipper Zero (USB CDC, VID:PID 0483:5740) – Zugriff ohne root über Gruppe uucp
SUBSYSTEM=="tty", ATTRS{idVendor}=="0483", ATTRS{idProduct}=="5740", MODE="0660", GROUP="uucp", TAG+="uaccess", SYMLINK+="flipper"
RULES
echo
echo "USB-Zugriff auf den Flipper (optional, benötigt sudo):"
echo "  sudo cp $ROOT/42-flipperzero.rules /etc/udev/rules.d/42-flipperzero.rules"
echo "  sudo udevadm control --reload-rules && sudo udevadm trigger"
echo "  sudo usermod -aG uucp \$USER    # danach ab- und wieder anmelden"
echo
echo "Bluetooth: Der Flipper Zero nutzt BLE. Für die CLI über Bluetooth eine serielle"
echo "BLE-Brücke starten (z. B. 'pip install ble-serial') und FLIPPER_BT_PORT auf deren Port setzen."
echo
echo "Start:"
echo "  flipper-studio status     # Hardware / Sandbox prüfen"
echo "  flipper-studio tui        # Animierte Delfin-TUI"
echo "  flipper-studio ui         # Web-UI + VM-Sandbox: http://127.0.0.1:7337"
echo "  flipper-studio mcp        # MCP-Server (stdio) für Agenten"
echo "  flipper-studio config     # MCP-Konfiguration anzeigen"
