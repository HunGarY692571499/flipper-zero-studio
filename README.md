# Flipper Zero Studio

MCP-Server, animierte Delfin-TUI und Web-UI mit Flipper-VM-Sandbox. Damit lassen sich ein Flipper Zero und KI-Agenten (Grok Build, Claude Code, Cursor oder jeder andere MCP-Client) verbinden und Flipper-Apps im Vibecoding-Stil entwickeln, bauen und deployen.

## Zwei Modi

| Modus | Was passiert |
| --- | --- |
| **Echte Hardware (USB)** | Der Flipper wird über USB-Serial `/dev/ttyACM*` angesprochen (VID:PID `0483:5740`). Es werden echte Flipper-CLI-Befehle gesendet. |
| **Echte Hardware (Bluetooth)** | Der Flipper Zero funkt per **BLE**, nicht per Bluetooth Classic. Unter Linux gibt es daher normalerweise kein `/dev/rfcomm*`. Wenn eine serielle BLE-Brücke (z. B. `ble-serial`) einen Port bereitstellt, `FLIPPER_BT_PORT` auf diesen Port setzen. Vorhandene `/dev/rfcomm*` werden ebenfalls genutzt. |
| **VM-Sandbox** | Ein lokaler, zustandsbehafteter virtueller Flipper Zero: virtuelle SD-Karte, 128×64-OLED, Menüführung per D-Pad, simulierter Signal-Bus (IR, NFC, RFID, Sub-GHz, GPIO, ESP32-UART) und eine Mini-Runtime, die Canvas-Zeichenbefehle aus FAP-Quellcode ausführt. |

`auto` (Standard) nimmt einen per USB erkannten Flipper, sonst die VM-Sandbox. Jede Antwort enthält `mode` / `mode_label`, damit sichtbar ist, ob etwas real oder simuliert war.

Grenzen, ehrlich benannt:
- Die offizielle Flipper-CLI gibt den Displayinhalt nicht aus. Der OLED-Spiegel ist deshalb nur in der VM-Sandbox live. Auf echter Hardware werden Tasten per `input send` gesendet.
- Die VM-Runtime ist eine Vorschau der Canvas- und Tastenlogik, keine vollständige C-Kompilierung. Eine echte `.fap` entsteht nur mit `ufbt`.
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

Das Skript legt `.venv` an, installiert `pyserial`, `rich`, `textual`, `fastapi`, `uvicorn`, `pytest` und `httpx` und verlinkt `~/.local/bin/flipper-studio`. Optional `ufbt`: `INSTALL_UFBT=1 ./install-cachyos.sh`.

USB-Zugriff ohne root (optional):

```bash
sudo cp 42-flipperzero.rules /etc/udev/rules.d/42-flipperzero.rules
sudo udevadm control --reload-rules && sudo udevadm trigger
sudo usermod -aG uucp $USER   # danach ab- und wieder anmelden
```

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

## MCP einrichten

`flipper-studio config` gibt fertige Snippets aus. Vorlage in `mcp-config.json`. Den Pfad an den eigenen Installationsort anpassen.

Grok Build / Cursor (`mcpServers`):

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

### MCP-Tools (29)

`flipper_status`, `flipper_connect`, `flipper_cli`,
`flipper_storage_list`, `flipper_storage_read`, `flipper_storage_write`, `flipper_storage_delete`, `flipper_storage_mkdir`,
`flipper_ir_send`, `flipper_ir_receive`, `flipper_ir_install_preset`, `flipper_ir_list_signals`,
`flipper_nfc_read`, `flipper_nfc_write_file`, `flipper_nfc_emulate`, `flipper_rfid_read`,
`flipper_subghz_scan`, `flipper_subghz_tx`,
`flipper_badusb_deploy`, `flipper_gpio_control`, `flipper_esp32_flash_plan`, `flipper_esp32_uart`,
`flipper_app_scaffold`, `flipper_app_build`, `flipper_app_run_sandbox`, `flipper_app_deploy_and_run`,
`flipper_firmware_check`, `flipper_screen_and_input`, `flipper_event_log`.

Ein Skill für Agenten liegt in `SKILL.md`.

## TUI

Dunkle Konsole mit animiertem Delfin (schwimmen, freuen, Signalwellen, coden mit Brille) und Modus-Badge `USB` / `BT` / `VM-SANDBOX`. Daneben der 128×64-OLED-Spiegel in Braille, rechts Signal- und Ereignislog.

Slash-Befehle: `/connect`, `/status`, `/cli`, `/ls`, `/cat`, `/ir`, `/nfc`, `/subghz`, `/gpio`, `/esp32`, `/vibe <idee>`, `/build`, `/deploy`, `/run`, `/screen`, `/press`, `/firmware`, `/mcp`, `/help`, `/quit`.

Snapshot ohne Interaktion: `flipper-studio tui --headless-demo`.

## Web-UI

- **Sandbox**: Flipper-Gerät mit 128×64-OLED, D-Pad, OK, Back (auch Pfeiltasten, Enter, Esc), Moduswahl VM / USB / Bluetooth, Status, CLI, Ereignislog.
- **FAP Studio**: Vorlagen Custom GUI, IR Remote Blaster, NFC Inspector, ESP32 UART Tool, GPIO Tool. Erzeugt `main.c` und `application.fam`, startet die App in der VM, baut mit `ufbt` und deployt.
- **Module**: IR Blaster mit Blaupunkt-TV-Preset, NFC / RFID / Sub-GHz, ESP32-Flash-Plan und UART-Konsole, GPIO, SD-Karten-Explorer, Firmware-Check.
- **MCP & Skill**: Konfiguration kopieren und Tools live testen.

## Blaupunkt-TV-Preset

`/ext/infrared/Blaupunkt_TV.ir` ist in der Sandbox vorinstalliert. Quelle: [Flipper-IRDB](https://github.com/Lucaslhm/Flipper-IRDB), Datei `TVs/Blaupunkt/Blaupunkt.ir` (NECext, Adresse `00 7F 00 00`). Power sendet `ir tx NECext 7F00 F50A`. Ob ein bestimmter Fernseher darauf reagiert, hängt vom Modell ab.

## Tests

```bash
.venv/bin/python -m pytest -q
```

## Lizenz

MIT. Siehe `LICENSE`.


## KI-Anbieter, Abos und Fullstack-Vibecoding

Normaler Text in der TUI geht an den Vibecoder. Nur Eingaben mit `/` sind Studio- oder Gerätebefehle.

Anbieter: xAI, OpenAI, OpenRouter, Hugging Face, Google Gemini, Anthropic, Ollama, eigener OpenAI-kompatibler Endpunkt sowie die Abo-CLIs OpenCode, Claude Code, Codex und Grok, falls sie im PATH liegen.

Schlüssel liegen in `~/.config/flipper-zero-studio/providers.json` mit Rechten 0600, nie im Repository. Umgebungsvariablen: `XAI_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `HF_TOKEN`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`.

TUI: `/provider list`, `/provider use xai`, `/provider key xai …`, `/provider model xai grok-4`, `/provider test xai`. Web-UI: Tab **AI Providers & Abos**. Ohne Anbieter erzeugt der Vibecoder eine Offline-Vorlage und sagt, wie man einen Anbieter verbindet.

MCP-Tools: `flipper_ai_providers`, `flipper_ai_vibecode`.
