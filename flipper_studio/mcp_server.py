"""Model Context Protocol (MCP) Server für den Flipper Zero.

- Transport: JSON-RPC 2.0 über stdio (newline-delimited), ohne externe SDK-Abhängigkeit.
- Optional: HTTP-Endpunkt POST /mcp (im Web-UI-Server auf Port 7337).
- Falls das Paket 'mcp' installiert ist, funktioniert der stdio-Server trotzdem,
  weil er das Protokoll direkt spricht.
"""
from __future__ import annotations

import json
import sys
import traceback
from typing import Any, Callable

from . import actions
from . import __version__

PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18")


def _schema(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or []}


S = {"type": "string"}
I = {"type": "integer"}
N = {"type": "number"}
B = {"type": "boolean"}

TOOLS: list[dict] = [
    {"name": "flipper_status", "description": "Status: aktiver Modus (USB / BT / VM-SANDBOX), erkannte Ports /dev/ttyACM* und /dev/rfcomm*, Geräteinfo.",
     "inputSchema": _schema({})},
    {"name": "flipper_connect", "description": "Verbindungsmodus wählen: auto (echte Hardware bevorzugt, sonst VM-Sandbox), usb, bluetooth, sandbox.",
     "inputSchema": _schema({"mode": {"type": "string", "enum": ["auto", "usb", "bluetooth", "sandbox"]}, "port": {**S, "description": "Optionaler serieller Port"}}, [])},
    {"name": "flipper_cli", "description": "Führt einen rohen Flipper-CLI-Befehl aus (z. B. 'device_info', 'storage list /ext', 'loader list').",
     "inputSchema": _schema({"command": S, "timeout": N}, ["command"])},
    {"name": "flipper_storage_list", "description": "Listet Dateien/Ordner auf der SD-Karte (z. B. /ext).",
     "inputSchema": _schema({"path": S})},
    {"name": "flipper_storage_read", "description": "Liest eine Datei von der SD-Karte (Text oder Base64 bei Binärdaten).",
     "inputSchema": _schema({"path": S}, ["path"])},
    {"name": "flipper_storage_write", "description": "Schreibt eine Datei auf die SD-Karte (Text 'content' oder 'base64_content').",
     "inputSchema": _schema({"path": S, "content": S, "base64_content": S}, ["path"])},
    {"name": "flipper_storage_delete", "description": "Löscht eine Datei oder einen Ordner auf der SD-Karte.",
     "inputSchema": _schema({"path": S, "recursive": B}, ["path"])},
    {"name": "flipper_storage_mkdir", "description": "Legt einen Ordner auf der SD-Karte an.",
     "inputSchema": _schema({"path": S}, ["path"])},
    {"name": "flipper_ir_send", "description": "Sendet sofort ein IR-Signal: direkt per signal='Power'/'Vol+'/'Vol-'/'Mute' (Blaupunkt TV eingebaut, kein Preset-Install nötig), ODER protocol+address+command (hex), ODER file (.ir) + signal.",
     "inputSchema": _schema({"protocol": S, "address": S, "command": S, "file": S, "signal": S})},
    {"name": "flipper_ir_receive", "description": "Empfängt/lernt IR-Signale für einige Sekunden ('ir rx').",
     "inputSchema": _schema({"seconds": N})},
    {"name": "flipper_ir_install_preset", "description": "Speichert nur eine .ir-Datei auf die SD-Karte (/ext/infrared/). Sendet KEIN IR-Signal — zum Senden immer flipper_ir_send verwenden.",
     "inputSchema": _schema({"preset": S, "content": S, "filename": S})},
    {"name": "flipper_ir_list_signals", "description": "Listet die Signale einer .ir-Datei auf der SD-Karte.",
     "inputSchema": _schema({"file": S})},
    {"name": "flipper_nfc_read", "description": "Liest/scannt eine NFC-Karte. Optional unter /ext/nfc/<save_as>.nfc speichern.",
     "inputSchema": _schema({"save_as": S, "timeout_ms": I})},
    {"name": "flipper_nfc_write_file", "description": "Speichert eine .nfc-Datei auf der SD-Karte (/ext/nfc/).",
     "inputSchema": _schema({"filename": S, "content": S}, ["filename", "content"])},
    {"name": "flipper_nfc_emulate", "description": "Emuliert eine .nfc-Datei von der SD-Karte.",
     "inputSchema": _schema({"file": S, "seconds": N}, ["file"])},
    {"name": "flipper_rfid_read", "description": "Liest eine 125-kHz-RFID-Karte.",
     "inputSchema": _schema({"seconds": N})},
    {"name": "flipper_subghz_scan", "description": "Empfängt Sub-GHz-Signale auf einer Frequenz in Hz (Standard 433920000).",
     "inputSchema": _schema({"frequency": I, "seconds": N})},
    {"name": "flipper_subghz_tx", "description": "Sendet ein Sub-GHz-Signal (key = 3 Byte hex oder .sub-Datei). Nur mit confirm_legal=true; regionale Frequenzregeln beachten.",
     "inputSchema": _schema({"key": S, "frequency": I, "te": I, "repeat": I, "file": S, "confirm_legal": B})},
    {"name": "flipper_badusb_deploy", "description": "Schreibt ein DuckyScript nach /ext/badusb/. Wird nicht automatisch ausgeführt.",
     "inputSchema": _schema({"filename": S, "script": S}, ["filename", "script"])},
    {"name": "flipper_gpio_control", "description": "GPIO: action=mode|set|read|power5v, pin z. B. PA7, value 0/1.",
     "inputSchema": _schema({"action": {"type": "string", "enum": ["mode", "set", "read", "power5v"]}, "pin": S, "value": I}, ["action"])},
    {"name": "flipper_esp32_flash_plan", "description": "Erzeugt einen Flash-Plan (esptool-Befehle) für das ESP32 Wi-Fi Devboard (marauder|blackmagic) und Hinweise zur UART-Brücke. Flasht nichts.",
     "inputSchema": _schema({"firmware": S, "port": S, "fetch_release": B})},
    {"name": "flipper_esp32_uart", "description": "Sendet Text an das ESP32-Devboard über die UART-Konsole (in der VM-Sandbox simuliert).",
     "inputSchema": _schema({"text": S})},
    {"name": "flipper_app_scaffold", "description": "Erzeugt ein Flipper-Zero-FAP-Projekt (application.fam + main.c). template: gui|ir_remote|nfc|esp32_uart|gpio oder automatisch aus 'prompt'.",
     "inputSchema": _schema({"name": S, "template": S, "prompt": S}, ["name"])},
    {"name": "flipper_app_build", "description": "Baut ein FAP-Projekt mit ufbt (falls installiert), sonst Validierung + Vorbereitung für die VM-Sandbox.",
     "inputSchema": _schema({"appid": S, "source": {**S, "description": "Optional: geänderter main.c Inhalt"}}, ["appid"])},
    {"name": "flipper_app_run_sandbox", "description": "Startet eine App in der Flipper-VM-Sandbox und gibt den 128x64-Bildschirm zurück.",
     "inputSchema": _schema({"appid": S, "source": S}, ["appid"])},
    {"name": "flipper_app_deploy_and_run", "description": "Lädt die App auf die SD (/ext/apps/<Kategorie>/) und startet sie (Hardware: loader open; Sandbox: VM-Runtime).",
     "inputSchema": _schema({"appid": S, "category": S, "run": B}, ["appid"])},
    {"name": "flipper_firmware_check", "description": "Prüft aktuelle Firmware-Releases (official|momentum|unleashed|all). download=true lädt das SD-Update-Paket lokal herunter, installiert aber nichts.",
     "inputSchema": _schema({"channel": S, "download": B})},
    {"name": "flipper_screen_and_input", "description": "Liest den Bildschirm (Sandbox: 128x64 Braille-Spiegel) und sendet optional eine Taste: up, down, left, right, ok, back.",
     "inputSchema": _schema({"button": {"type": "string", "enum": ["up", "down", "left", "right", "ok", "back"]}, "kind": {"type": "string", "enum": ["short", "long"]}})},
    {"name": "flipper_event_log", "description": "Ereignis- und Signal-Log (IR, NFC, Sub-GHz, GPIO, ESP32, Apps).",
     "inputSchema": _schema({"limit": I})},
    {"name": "flipper_ai_providers", "description": "KI-Anbieter und Abo-CLIs: action=list|use|update|test. Schlüssel werden nur maskiert zurückgegeben.",
     "inputSchema": _schema({"action": S, "provider": S, "api_key": S, "model": S, "base_url": S})},
    {"name": "generate_flipper_media", "description": "Erzeugt 128x64 1-Bit Flipper-Grafik oder Animation aus einer Beschreibung (lokal, ohne API-Key). kind=image|video|auto, scene optional, frames 1-48.",
     "inputSchema": _schema({"prompt": S, "kind": S, "scene": S, "frames": I, "seed": I})},
    {"name": "compose_flipper_music", "description": "Komponiert lokal (ohne API-Key) eine monophone Melodie für den Flipper-Piezo im Flipper Music Format (.fmf). style, mood, bpm, bars 4-16, seed.",
     "inputSchema": _schema({"prompt": S, "style": S, "mood": S, "bpm": I, "bars": I, "seed": I, "preset": S})},
    {"name": "flipper_media_upload", "description": "Schreibt 128x64-Frames als Flipper-Animationspaket (frame_N.bm + meta.txt) nach /ext/dolphin/<name>/ (target=dolphin) oder /ext/apps_data/flipper_studio/<name>/ (target=assets).",
     "inputSchema": _schema({"frames": {"type": "array"}, "name": S, "fps": I, "target": S}, ["frames"])},
    {"name": "flipper_music_save", "description": "Speichert eine .fmf-Datei nach /ext/music_player/<name>.fmf. play=true öffnet zusätzlich den Music Player.",
     "inputSchema": _schema({"fmf": S, "name": S, "play": B}, ["fmf"])},
    {"name": "flipper_device_telemetry", "description": "Firmware, Akku und SD-Speicher des echten Flippers (nur mit Hardware).",
     "inputSchema": _schema({})},
    {"name": "flipper_knowledge_search",
     "description": "Durchsucht die lokale SONARIS Flipper-Zero-Wissensdatenbank (Hardware, FuriOS, FAP/uFBT, GUI, CLI/RPC, Dateiformate, IR, Sub-GHz, NFC/RFID/iButton, BLE/USB/GPIO/ESP32, Fullstack/MCP, Recht DE/EU) per BM25.",
     "inputSchema": {"type": "object", "properties": {
         "query": {"type": "string", "description": "Suchbegriff oder technische Frage"},
         "top_k": {"type": "integer", "description": "Anzahl Ergebnisse (1-10, Standard 5)"},
         "doc_id": {"type": "string", "description": "Optional: Dokument-ID zur Eingrenzung"}
     }, "required": ["query"]}},
    {"name": "flipper_ai_vibecode", "description": "Erzeugt oder verfeinert aus einer Beschreibung ein mehrteiliges Flipper-Projekt (application.fam, main.c, optional companion/) und startet die VM-Vorschau.",
     "inputSchema": _schema({"prompt": S, "appid": S, "provider": S}, ["prompt"])},
]

def _ai_providers(action: str = "list", provider: str = "", api_key: str = "", model: str = "", base_url: str = "") -> dict:
    from . import providers
    if action == "test":
        return providers.test_provider(provider or providers.active_provider())
    if action == "use":
        return providers.set_active(provider)
    if action == "update":
        return providers.update_provider(provider, api_key=api_key or None, model=model or None, base_url=base_url or None)
    return providers.list_providers()


def _knowledge_search(query: str, top_k: int = 5, doc_id: str | None = None) -> dict:
    from . import knowledge
    hits = knowledge.search(query, top_k=int(top_k or 5), doc_id=doc_id or None)
    return {"ok": True, "query": query, "count": len(hits), "results": hits, "stats": knowledge.stats()}


def _ai_vibecode(prompt: str, appid: str = "", provider: str = "") -> dict:
    from . import vibecoder
    return vibecoder.vibecode(prompt, appid=appid or None, provider=provider or None)

def _gen_media(prompt: str = "", kind: str = "auto", scene: str = "", frames: int | None = None,
               seed: int | None = None) -> dict:
    from . import media_studio
    return media_studio.generate(prompt, kind=kind, scene=scene, frames=frames, seed=seed)


def _compose_music(prompt: str = "", style: str = "", mood: str = "", bpm: int | None = None,
                  bars: int = 8, seed: int | None = None, preset: str = "") -> dict:
    from . import music_studio
    if preset and preset in music_studio.PRESETS:
        return music_studio.preset(preset)
    return music_studio.compose(prompt, style=style, mood=mood, bpm=bpm, bars=bars, seed=seed)


def _media_upload(frames: list, name: str = "studio_anim", fps: int = 8, target: str = "dolphin") -> dict:
    from . import media_studio
    return media_studio.upload_to_flipper(frames, name=name, fps=fps, target=target)


def _music_save(fmf: str, name: str = "flipper_track", play: bool = False) -> dict:
    from . import music_studio
    return music_studio.play_on_flipper(fmf, name) if play else music_studio.save_to_flipper(fmf, name)


def call_tool(name: str, arguments: dict | None) -> dict:
    if name not in HANDLERS:
        return {"content": [{"type": "text", "text": f"Unbekanntes Tool: {name}"}], "isError": True}
    try:
        result = HANDLERS[name](**(arguments or {}))
        return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}],
                "structuredContent": result if isinstance(result, dict) else {"result": result},
                "isError": False}
    except TypeError as e:
        return {"content": [{"type": "text", "text": f"Ungültige Argumente für {name}: {e}"}], "isError": True}
    except Exception as e:
        return {"content": [{"type": "text", "text": f"Fehler in {name}: {type(e).__name__}: {e}"}], "isError": True}


def handle_message(msg: dict) -> dict | None:
    """Verarbeitet eine JSON-RPC-Nachricht. Gibt None für Notifications zurück."""
    mid = msg.get("id")
    method = msg.get("method")
    params = msg.get("params") or {}
    if method is None:
        return None
    if mid is None and method.startswith("notifications/"):
        return None

    def ok(result):
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def err(code, message):
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}

    if method == "initialize":
        requested = params.get("protocolVersion")
        version = requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        return ok({
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "flipper-zero-studio", "version": __version__},
            "instructions": ("Flipper Zero Studio: Werkzeuge für echte Flipper-Hardware (USB/Bluetooth-Serial) "
                             "und die VM-Sandbox. Das Feld 'mode' in jeder Antwort zeigt, was aktiv war."),
        })
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name", "")
        if name not in HANDLERS:
            return err(-32602, f"Unknown tool: {name}")
        return ok(call_tool(name, params.get("arguments") or {}))
    if method in ("resources/list",):
        return ok({"resources": []})
    if method in ("prompts/list",):
        return ok({"prompts": []})
    if mid is None:
        return None
    return err(-32601, f"Method not found: {method}")


def serve_stdio() -> None:
    stdin = sys.stdin
    stdout = sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}) + "\n")
            stdout.flush()
            continue
        try:
            if isinstance(msg, list):
                responses = [r for r in (handle_message(m) for m in msg) if r is not None]
                if responses:
                    stdout.write(json.dumps(responses, ensure_ascii=False) + "\n")
                    stdout.flush()
                continue
            resp = handle_message(msg)
        except Exception:
            traceback.print_exc(file=sys.stderr)
            resp = {"jsonrpc": "2.0", "id": msg.get("id") if isinstance(msg, dict) else None,
                    "error": {"code": -32603, "message": "Internal error"}}
        if resp is not None:
            stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            stdout.flush()


HANDLERS: dict[str, Callable[..., Any]] = {
    "flipper_status": actions.status,
    "flipper_connect": actions.connect,
    "flipper_cli": actions.cli,
    "flipper_storage_list": actions.storage_list,
    "flipper_storage_read": actions.storage_read,
    "flipper_storage_write": actions.storage_write,
    "flipper_storage_delete": actions.storage_delete,
    "flipper_storage_mkdir": actions.storage_mkdir,
    "flipper_ir_send": actions.ir_send,
    "flipper_ir_receive": actions.ir_receive,
    "flipper_ir_install_preset": actions.ir_install_preset,
    "flipper_ir_list_signals": actions.ir_list_signals,
    "flipper_nfc_read": actions.nfc_read,
    "flipper_nfc_write_file": actions.nfc_write_file,
    "flipper_nfc_emulate": actions.nfc_emulate,
    "flipper_rfid_read": actions.rfid_read,
    "flipper_subghz_scan": actions.subghz_scan,
    "flipper_subghz_tx": actions.subghz_tx,
    "flipper_badusb_deploy": actions.badusb_deploy,
    "flipper_gpio_control": actions.gpio_control,
    "flipper_esp32_flash_plan": actions.esp32_flash_plan,
    "flipper_esp32_uart": actions.esp32_uart,
    "flipper_app_scaffold": actions.app_scaffold,
    "flipper_app_build": actions.app_build,
    "flipper_app_run_sandbox": actions.app_run_sandbox,
    "flipper_app_deploy_and_run": actions.app_deploy_and_run,
    "flipper_firmware_check": actions.firmware_check,
    "flipper_screen_and_input": actions.screen_and_input,
    "flipper_event_log": actions.event_log,
    "flipper_ai_providers": _ai_providers,
    "flipper_ai_vibecode": _ai_vibecode,
    "generate_flipper_media": _gen_media,
    "compose_flipper_music": _compose_music,
    "flipper_media_upload": _media_upload,
    "flipper_music_save": _music_save,
    "flipper_device_telemetry": actions.device_telemetry,
    "flipper_knowledge_search": _knowledge_search,
}
