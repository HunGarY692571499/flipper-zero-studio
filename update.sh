#!/usr/bin/env bash
# SONARIS – Flipper Zero Studio: sicheres Update & Neustart (CachyOS / Arch / Linux)
set -euo pipefail
ROOT="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

echo "== SONARIS Update =="

if [ -n "$(git status --porcelain)" ]; then
  echo "Hinweis: Es gibt lokale ungespeicherte Änderungen in $ROOT."
  echo "Bitte zuerst sichern oder 'git stash' ausführen, danach ./update.sh erneut starten."
  git status --short
  exit 1
fi

git fetch origin
git pull --ff-only origin main

if [ ! -d .venv ]; then
  if command -v uv >/dev/null 2>&1; then
    uv venv .venv
  else
    python3 -m venv .venv
  fi
fi

if command -v uv >/dev/null 2>&1; then
  uv pip install -q --python .venv/bin/python -r requirements.txt
else
  .venv/bin/python -m pip install -q -r requirements.txt
fi

chmod +x "$ROOT/flipper-studio" "$ROOT/update.sh" "$ROOT/install-cachyos.sh"
mkdir -p "$HOME/.local/bin"
ln -sf "$ROOT/flipper-studio" "$HOME/.local/bin/flipper-studio"

PORT="${PORT:-7337}"
if command -v fuser >/dev/null 2>&1; then
  fuser -k "${PORT}/tcp" 2>/dev/null || true
fi
pkill -f "flipper_studio.*ui" 2>/dev/null || true
pkill -f "flipper-studio ui" 2>/dev/null || true
sleep 1

nohup "$ROOT/.venv/bin/python" -m flipper_studio ui --host 127.0.0.1 --port "$PORT" >/tmp/flipper-studio-ui.log 2>&1 &

for _ in $(seq 1 20); do
  if curl -sf "http://127.0.0.1:${PORT}/api/status" >/dev/null 2>&1; then
    break
  fi
  sleep 0.5
done

REV="$(git rev-parse --short HEAD)"
URL="http://127.0.0.1:${PORT}/?v=${REV}"
echo "SONARIS läuft (${REV}): ${URL}"
if command -v xdg-open >/dev/null 2>&1 && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
  xdg-open "$URL" >/dev/null 2>&1 &
fi
