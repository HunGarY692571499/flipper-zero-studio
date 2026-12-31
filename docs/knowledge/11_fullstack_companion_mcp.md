# 11 · Fullstack-Begleitapps, Web Serial, RPC-Clients, MCP & Community-Firmwares

**Stand:** 2026-12-31 (Flipper Firmware `1.5.1`, SONARIS Studio)  
**Quellen:** `flipperdevices/flipperzero-protobuf`, MDN Web Serial / WebUSB API, SONARIS `mcp_server.py` & `vibecoder.py`, GitHub-Dokumentationen zu qFlipper, Momentum Firmware & Unleashed Firmware.

---

## 1. Fullstack-Architekturmuster: Flipper ↔ Host ↔ Web-UI

Eine vollwertige Flipper-Fullstack-Lösung besteht aus drei sauber getrennten Schichten:
1. **Geräte-Schicht (FAP auf Flipper Zero):** C-App (`.fap`) misst Sensoren, steuert IR/NFC/GPIO/Sub-GHz und gibt strukturierte Daten (z. B. JSON-Zeilen oder CSV) über USB-Serial/CLI-Logs oder speichert Dateien unter `/ext/apps_data/<appid>/`.
2. **Bridge-/Backend-Schicht (Python / FastAPI / Node):**
   - Verbindet sich über `pyserial` (`/dev/ttyACM0`, **230400 Baud**) zur CLI oder per Protobuf-RPC (`start_rpc_session`).
   - Hält Ringpuffer/SQLite/CSV, bietet REST-API & SSE/WebSocket für das Frontend.
3. **Frontend-Schicht (Web-Dashboard / SONARIS / Web Serial):**
   - Visualisiert Live-Daten (Charts, 128×64-OLED-Spiegel, Buttons, Export).

---

## 2. Direkter Browser-Zugriff: Web Serial API & WebUSB

In Chromium-basierten Browsern (Chrome, Edge, Brave; erfordert HTTPS oder `localhost`):
- **Web Serial API (`navigator.serial.requestPort`):**
  ```javascript
  const port = await navigator.serial.requestPort({
    filters: [{ usbVendorId: 0x0483, usbProductId: 0x5740 }]
  });
  await port.open({ baudRate: 230400 });
  ```
  → Ideal für direkte CLI-Steuerung und Live-Telemetrie ohne lokale Bridge!
- **WebUSB (`navigator.usb`):** Low-Level-USB-Zugriff (z. B. für DFU-Recovery); für normale Flipper-CLI/RPC ist Web Serial deutlich einfacher und robuster.
- **Hinweis Firefox:** Firefox unterstützt Web Serial nativ nicht → dort immer Python-Bridge (`companion/bridge.py`) bereitstellen.

---

## 3. qFlipper & Protobuf-RPC-Clients

- **qFlipper:** Offizielle Desktop-App (C++/Qt) für Firmware-Updates, Backup/Restore, Dateimanager, Live-Screen-Streaming und DFU-Recovery via `flipperzero-protobuf`.
- **Python RPC-Client-Prinzip:**
  1. `serial.Serial(port, 230400)` öffnen, CLI-Prompt `>: ` abwarten.
  2. `start_rpc_session\r` senden, Antwortzeile abwarten.
  3. `PB.Main` mit `google.protobuf` serialisieren, Varint-Länge voranstellen, senden und Antworten anhand `command_id` + `has_next` einsammeln.
  4. Am Ende `StopSession` senden, damit die CLI wieder freigegeben wird.

---

## 4. MCP-Integration (Model Context Protocol in SONARIS)

- SONARIS stellt einen **JSON-RPC 2.0 MCP-Server** (`flipper_studio/mcp_server.py`) mit Werkzeugen für Gerät, Telemetrie, Storage, IR, NFC, RFID, Sub-GHz, GPIO, Grafik/Video, Musik, Vibecoding und Wissensdatenbank (`flipper_knowledge_search`) bereit.
- Ermöglicht KI-Agenten (z. B. Agent-Chat, Claude/Cursor/Codex), den Flipper strukturiert und sicher über definierte Tool-Schemas anzusteuern statt über fehleranfällige Freitext-Shellbefehle.

---

## 5. Community-Firmwares (Sachlicher Überblick)

Neben der **offiziellen Firmware** (`flipperdevices/flipperzero-firmware`) existieren populäre Open-Source-Forks:
- **Momentum Firmware (`Next-Flip/Momentum-Firmware`):** Fokus auf moderne UI-Anpassung (Asset Packs, animierte Menüs, Settings-App), umfangreiche App-Sammlung, regelmäßige Synchronisation mit offizieller Firmware.
- **Unleashed Firmware (`DarkFlippers/unleashed-firmware`):** Langjähriger Community-Fork mit erweiterten Protokoll-Decodern, Plugins und UI-Tweaks.
- **Wichtig für App-Entwickler:**
  - Apps sollten primär gegen das **offizielle Furi SDK (API 88.x)** entwickelt werden — dann laufen sie sowohl auf offizieller Firmware als auch (nach Rebuild gegen deren SDK-Index) auf Momentum/Unleashed.
  - Community-spezifische interne Header meiden, wenn maximale Portabilität gewünscht ist.
  - **[UNKLAR / VERSIONSABHÄNGIG]:** Die exakte API-Minor-Version von Momentum/Unleashed kann je nach Release leicht hinter oder vor der offiziellen `88.6` liegen; bei Bedarf `ufbt update --index-url=<firmware-index>` nutzen.
