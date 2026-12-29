---
title: SONARIS – Flipper Zero Studio
emoji: 🐬
colorFrom: yellow
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
short_description: Flipper Zero Studio mit Grafik-, Musik- und Agent-Studios
---

# SONARIS – Flipper Zero Studio

<p align="center"><img src="flipper_studio/static/brand/sonaris-logo.svg" alt="SONARIS Logo" width="96" height="96"></p>

**SONARIS** ist ein Studio für den Flipper Zero: MCP-Server, animierte Delfin-TUI und Web-Oberfläche im Konsolen-HUD-Stil mit Flipper-VM-Sandbox. Damit lassen sich ein Flipper Zero und KI-Agenten (Grok Build, Claude Code, Cursor oder jeder andere MCP-Client) verbinden und Flipper-Apps im Vibecoding-Stil entwickeln, bauen und deployen. Dazu kommen ein Grafik- & Video-Studio, ein Musik-Studio für Flipper-Töne und ein Agent-Chat mit MCP-Zugriff.

**Online-Demo (Hugging Face Space):** https://huggingface.co/spaces/2Btainment/flipper-zero-studio
**Quellcode:** https://github.com/HunGarY692571499/flipper-zero-studio

In der Online-Demo läuft immer die VM-Sandbox. Eine echte USB- oder Bluetooth-Verbindung zum Flipper gibt es nur in der lokalen Installation. API-Schlüssel werden dort nur im eigenen Browser gespeichert und pro Anfrage mitgeschickt, nie auf dem Server abgelegt.

## Bereiche der Web-Oberfläche

| Tab | Inhalt |
| --- | --- |
| **Studio** | App per Beschreibung erzeugen (Vibecoding-Agent), Projektverwaltung, Live-Display auf dem fotorealistischen Flipper, Companion-Vorschau, ZIP-Export, `.fap` bauen, auf den Flipper laden. |
| **Grafik & Video** | 128×64-1-Bit-Bilder und Animationen aus Beschreibung oder Upload (PNG/JPG/WEBP/GIF, MP4/WebM mit `ffmpeg`), Dithering, Export als XBM/C-Header oder Animationspaket (`.bm` + `meta.txt`), auf den Flipper laden. |
| **Musik** | Lokales Kompositionsmodell für den Flipper-Piezo im Flipper Music Format (`.fmf`), Stile, Stimmungen, Presets, Browser-Vorschau, Speichern unter `/ext/music_player/`, Abspielen. |
| **Agent-Chat** | Chat mit dem Flipper-Agenten, der die MCP-Tools direkt aufruft. Ohne API-Schlüssel antwortet der lokale Befehlsrouter. |
| **Gerät & IR** | Verbindung (USB/Bluetooth/Sandbox), Telemetrie, Screenshot, IR senden/lernen/Bibliothek, SD-Karte, NFC/RFID, Sub-GHz, GPIO/ESP32, BadUSB, Firmware-Check. |
| **API & Anbieter** | xAI (Grok), OpenAI, OpenRouter, Hugging Face, Google Gemini, Anthropic, Ollama, eigener OpenAI-kompatibler Endpunkt und Abo-CLIs (OpenCode, Claude Code, Codex, Grok CLI). Key einfügen, Modell wählen, speichern, testen. |
| **Code & MCP** | Datei-Editor, MCP-Konfiguration und MCP-Tools live testen. |

## Zwei Modi

| Modus | Was passiert |
| --- | --- |
| **Echte Hardware (USB)** | Der Flipper wird über USB-Serial `/dev/ttyACM*` angesprochen (VID:PID `0483:5740`). Es werden echte Flipper-CLI-Befehle gesendet. |
| **Echte Hardware (Bluetooth)** | Der Flipper Zero funkt per **BLE**, nicht per Bluetooth Classic. Wenn eine serielle BLE-Brücke (z. B. `ble-serial`) einen Port bereitstellt, `FLIPPER_BT_PORT` auf diesen Port setzen. |
| **VM-Sandbox** | Ein lokaler, zustandsbehafteter virtueller Flipper Zero: virtuelle SD-Karte, 128×64-OLED, Menüführung per D-Pad, simulierter Signal-Bus (IR, NFC, RFID, Sub-GHz, GPIO, ESP32-UART) und eine Mini-Runtime für Canvas-Zeichenbefehle aus FAP-Quellcode. |

`auto` (Standard) nimmt einen per USB erkannten Flipper, sonst die VM-Sandbox. Jede Antwort enthält `mode` / `mode_label`, damit sichtbar ist, ob etwas real oder simuliert war.

Grenzen, ehrlich benannt:
- Auf echter Hardware zeigt der Live-Screen den per RPC gelesenen Displayinhalt; die VM-Runtime ist eine Vorschau der Canvas- und Tastenlogik, keine vollständige C-Kompilierung. Eine echte `.fap` entsteht nur mit `ufbt`.
- NFC-, RFID-, IR-Empfang und Sub-GHz-Empfang sind in der Sandbox simuliert und als `simulated: true` markiert.
- Sub-GHz-Senden ist gesperrt, bis `confirm_legal=true` gesetzt wird. Nur erlaubte Frequenzen und eigene Geräte.
- BadUSB-Skripte werden nur auf die SD-Karte geschrieben, nie automatisch ausgeführt.
- Firmware wird nur geprüft bzw. als SD-Paket heruntergeladen, nie automatisch installiert.

## Installation (CachyOS / Arch)

```bash
git clone https://github.com/HunGarY692571499/flipper-zero-studio.git
cd flipper-zero-studio
./install-cachyos.sh
```

Das Skript legt `.venv` an (mit `uv`, falls vorhanden), installiert `pyserial`, `rich`, `textual`, `fastapi`, `uvicorn`, `pillow`, `pytest` und `httpx` und verlinkt `~/.local/bin/flipper-studio`. Optional `ufbt`: `INSTALL_UFBT=1 ./install-cachyos.sh`. Für Video-Uploads im Grafik-Studio: `sudo pacman -S ffmpeg`.

Aktualisieren und neu starten:

```bash
cd ~/flipper-zero-studio && git pull && ./install-cachyos.sh && fuser -k 7337/tcp 2>/dev/null; (nohup flipper-studio ui >/tmp/flipper-studio-ui.log 2>&1 &) && sleep 2 && xdg-open http://127.0.0.1:7337
```

USB-Zugriff ohne root (optional):

```bash
sudo cp 42-flipperzero.rules /etc/udev/rules.d/42-flipperzero.rules
sudo udevadm control --reload-rules && sudo udevadm trigger
sudo usermod -aG uucp $USER   # danach ab- und wieder anmelden
```

Andere Linux-Distributionen, macOS: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/python -m flipper_studio ui`.

## Start

```bash
flipper-studio status     # Hardware / Bluetooth / Sandbox prüfen
flipper-studio tui        # Animierte Delfin-TUI
flipper-studio ui         # Web-UI + VM-Sandbox: http://127.0.0.1:7337
flipper-studio mcp        # MCP-Server (JSON-RPC 2.0 über stdio)
flipper-studio config     # MCP-Konfiguration ausgeben
flipper-studio tools      # MCP-Tools auflisten
flipper-studio call flipper_status
```

Ohne Installation im Projektordner: `./flipper-studio ui`.

Bedienung am Flipper-Bild: Die sechs Tasten auf dem Foto sind klickbar; mit Pfeiltasten, Enter und Backspace geht es per Tastatur. Ist ein echter Flipper verbunden, gehen die Tasten an das Gerät.

## MCP einrichten

`flipper-studio config` gibt fertige Snippets aus. Vorlage in `mcp-config.json`. Den Pfad an den eigenen Installationsort anpassen.

Grok Build / Cursor / Claude Desktop (`mcpServers`):

```json
{
  "mcpServers": {
    "flipper-zero": {
      "command": "/pfad/zu/flipper-zero-studio/.venv/bin/python",
      "args": ["-m", "flipper_studio", "mcp"],
      "env": { "FLIPPER_STUDIO_MODE": "auto" }
    }
  }
}
```

Claude Code:

```bash
claude mcp add flipper-zero -- /pfad/zu/flipper-zero-studio/.venv/bin/python -m flipper_studio mcp
```

Wenn die Web-UI läuft, gibt es denselben Server auch per HTTP: `POST http://127.0.0.1:7337/mcp`.

## KI-Anbieter und Schlüssel

Anbieter: xAI, OpenAI, OpenRouter, Hugging Face, Google Gemini, Anthropic, Ollama, eigener OpenAI-kompatibler Endpunkt sowie die Abo-CLIs OpenCode, Claude Code, Codex und Grok, falls sie im PATH liegen.

Lokal liegen Schlüssel in `~/.config/flipper-zero-studio/providers.json` mit Rechten 0600, nie im Repository. Umgebungsvariablen: `XAI_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `HF_TOKEN`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`.

TUI: `/provider list`, `/provider use xai`, `/provider key xai …`, `/provider model xai grok-4`, `/provider test xai`. Ohne Anbieter erzeugen Vibecoder und Studios lokale Ergebnisse bzw. Offline-Vorlagen.

## Hugging Face Space / Docker

```bash
docker build -t sonaris .
docker run --rm -p 7860:7860 sonaris
# http://127.0.0.1:7860
```

Das Image läuft als Benutzer mit UID 1000, lauscht auf `0.0.0.0:7860` und schreibt nur nach `/tmp/flipper-zero-studio`. `FLIPPER_STUDIO_HOSTED=1` aktiviert den Online-Modus: Sandbox statt Hardware-Suche, Hinweis in der Oberfläche, API-Schlüssel nur pro Browser (Header `X-FZS-Providers`), Chat-Verlauf und Projekte getrennt pro Browser-Sitzung (`X-FZS-Session`).

## Branding

Logo, Farben, Schriften und die 128×64-Bootgrafik: siehe [BRANDING.md](BRANDING.md).

## Tests

```bash
.venv/bin/python -m pytest -q
```

## Lizenz

MIT. Siehe `LICENSE`. Die eingebundenen Schriften Rajdhani, Orbitron und JetBrains Mono stehen unter der SIL Open Font License 1.1.
