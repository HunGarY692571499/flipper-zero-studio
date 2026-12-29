"""Hochrangige Flipper-Aktionen für MCP-Server, TUI, Web-UI und CLI.

Jede Funktion arbeitet über den FlipperManager und funktioniert sowohl mit echter
Hardware (USB / Bluetooth-Serial) als auch in der VM-Sandbox. Ergebnisse enthalten
immer das Feld "mode", damit klar ist, ob etwas real oder simuliert war.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from importlib import resources
from pathlib import Path

from .fap_templates import TEMPLATES, scaffold, slugify
from .manager import FlipperManager, get_manager
from .transport import TransportError
from .vm_sandbox import PROJECT_ROOT, SandboxError, parse_ir_file

WORKSPACE = Path(os.environ.get("FLIPPER_STUDIO_WORKSPACE", str(PROJECT_ROOT / "workspace_apps")))


def workspace_root() -> Path:
    """Projektordner. Im Hosted-Modus (öffentlicher Space) getrennt pro Browser-Sitzung."""
    from . import providers
    base = Path(WORKSPACE)
    sid = providers.current_session()
    if sid and providers.hosted_mode():
        return base / sid
    return base

IR_PRESETS = {
    "blaupunkt_tv": {"file": "Blaupunkt_TV.ir", "title": "Blaupunkt TV",
                     "source": "Flipper-IRDB (Lucaslhm/Flipper-IRDB), TVs/Blaupunkt/Blaupunkt.ir"},
}

SUBGHZ_NOTE = ("Sub-GHz-Senden ist regional reguliert (EU: u. a. 433,05–434,79 MHz und 868 MHz mit Einschränkungen). "
               "Nur auf erlaubten Frequenzen und nur für eigene Geräte senden.")


class ActionError(Exception):
    pass


def _mgr() -> FlipperManager:
    return get_manager()


def _mode(m: FlipperManager) -> dict:
    return {"mode": m.active.mode, "mode_label": m.active.mode_label, "simulated": m.is_sandbox}


def _safe_name(name: str, ext: str) -> str:
    n = re.sub(r"[^A-Za-z0-9._-]+", "_", name.strip()) or "datei"
    if not n.lower().endswith(ext):
        n += ext
    return n


# ---------------------------------------------------------------- Status
def status() -> dict:
    m = _mgr()
    st = m.status()
    st["ufbt_installed"] = shutil.which("ufbt") is not None
    st["studio_version"] = "1.0.0"
    from . import providers
    st["hosted"] = providers.hosted_mode()
    return st


def connect(mode: str = "auto", port: str | None = None) -> dict:
    return _mgr().connect(mode, port)


def cli(command: str, timeout: float = 5.0) -> dict:
    m = _mgr()
    if not command or not command.strip():
        raise ActionError("Leerer CLI-Befehl")
    if m.is_sandbox:
        out = m.sandbox.cli(command)
    else:
        out = m.hardware.cli(command, timeout=timeout)
    return {**_mode(m), "command": command, "output": out}


# ---------------------------------------------------------------- Storage
def storage_list(path: str = "/ext") -> dict:
    m = _mgr()
    return {**_mode(m), "path": path, "entries": m.active.storage_list(path)}


def storage_read(path: str, encoding: str = "auto") -> dict:
    m = _mgr()
    data = m.active.storage_read(path)
    res = {**_mode(m), "path": path, "size": len(data)}
    try:
        if encoding == "base64":
            raise UnicodeDecodeError("x", b"", 0, 1, "")
        res["text"] = data.decode("utf-8")
        res["encoding"] = "utf-8"
    except UnicodeDecodeError:
        res["base64"] = base64.b64encode(data).decode()
        res["encoding"] = "base64"
    return res


def storage_write(path: str, content: str = "", base64_content: str | None = None) -> dict:
    m = _mgr()
    data = base64.b64decode(base64_content) if base64_content else content
    n = m.active.storage_write(path, data)
    return {**_mode(m), "path": path, "written": n, "ok": True}


def storage_delete(path: str, recursive: bool = False) -> dict:
    m = _mgr()
    m.active.storage_remove(path, recursive=recursive)
    return {**_mode(m), "path": path, "deleted": True}


def storage_mkdir(path: str) -> dict:
    m = _mgr()
    m.active.storage_mkdir(path)
    return {**_mode(m), "path": path, "created": True}


# ---------------------------------------------------------------- IR
def _ensure_dir(m, path: str) -> None:
    try:
        m.active.storage_mkdir(path)
    except Exception:
        pass


def _bundled_blaupunkt() -> list[dict]:
    text = resources.files("flipper_studio").joinpath("data/Blaupunkt_TV.ir").read_text(encoding="utf-8")
    return parse_ir_file(text)


def _cli_hex(value: str) -> str:
    """'00 7F 00 00' (little endian) -> '7F00', wie es 'ir tx' erwartet."""
    return _le(value)


def blaupunkt_buttons() -> list[dict]:
    """Blaupunkt-Tasten mit direktem CLI-Code, unabhängig von der SD-Karte."""
    labels = {
        "Power": "Power", "Mute": "Mute", "Vol_up": "Vol +", "Vol_dn": "Vol −",
        "Ch_next": "Ch +", "Ch_prev": "Ch −", "Source": "Source", "Menu": "Menu",
        "Ok": "OK", "Up": "▲", "Down": "▼", "Left": "◀", "Right": "▶",
        "Exit": "Back", "Info": "Info", "Dtv": "DTV", "Radio": "Radio", "Usb": "USB",
        "Dvd": "DVD", "Tv_guide": "Guide",
    }
    out = []
    for sig in _bundled_blaupunkt():
        if sig.get("type") == "raw":
            continue
        name = sig.get("name", "")
        proto = sig.get("protocol", "NEC")
        addr = _cli_hex(sig.get("address", "00"))
        cmd = _cli_hex(sig.get("command", "00"))
        out.append({"name": name, "label": labels.get(name, name), "protocol": proto,
                    "address": addr, "command": cmd, "cli": f"ir tx {proto} {addr} {cmd}"})
    return out


def ir_blaupunkt_buttons() -> dict:
    m = _mgr()
    return {**_mode(m), "ok": True, "hardware_connected": not m.is_sandbox,
            "file": "/ext/infrared/Blaupunkt_TV.ir", "buttons": blaupunkt_buttons()}


def ir_send(protocol: str | None = None, address: str | None = None, command: str | None = None,
            file: str | None = None, signal: str | None = None) -> dict:
    m = _mgr()
    # Benannte Blaupunkt-Taste ohne Datei: direkt per CLI senden, keine SD-Datei nötig.
    if signal and not file and not protocol:
        btn = next((b for b in blaupunkt_buttons() if b["name"].lower() == str(signal).lower()), None)
        if btn:
            protocol, address, command = btn["protocol"], btn["address"], btn["command"]
    if file and signal:
        if not file.startswith("/"):
            file = "/ext/infrared/" + file
        if m.is_sandbox:
            r = m.sandbox.ir_send_named(file, signal)
        else:
            try:
                text = m.active.storage_read(file).decode("utf-8", "replace")
            except Exception:
                text = ""
            sig = next((s for s in parse_ir_file(text) if s.get("name", "").lower() == signal.lower()), None)
            if not sig and "blaupunkt" in file.lower():
                # Datei fehlt auf der SD-Karte: eingebauten Blaupunkt-Code direkt senden.
                btn = next((b for b in blaupunkt_buttons() if b["name"].lower() == signal.lower()), None)
                if btn:
                    r = ir_send(btn["protocol"], btn["address"], btn["command"])
                    return {**r, "name": signal, "file": file, "source": "eingebaut"}
            if not sig:
                raise ActionError(f"Signal '{signal}' nicht in {file}")
            if sig.get("type") == "raw":
                raise ActionError("RAW-Signale aus Dateien bitte über die Infrared-App auf dem Flipper senden.")
            protocol = sig.get("protocol", "NEC")
            address = _le(sig.get("address", "00"))
            command = _le(sig.get("command", "00"))
            out = m.hardware.cli(f"ir tx {protocol} {address} {command}")
            r = {"ok": True, "protocol": protocol, "address": address, "command": command, "output": out,
                 "name": signal, "file": file}
        return {**_mode(m), **r}
    if protocol and address is not None and command is not None:
        address = str(address).lower().removeprefix("0x").upper()
        command = str(command).lower().removeprefix("0x").upper()
        if m.is_sandbox:
            r = m.sandbox.ir_tx(protocol, address, command)
        else:
            out = m.hardware.cli(f"ir tx {protocol} {address} {command}")
            low = out.lower()
            ok = not any(w in low for w in ("error", "unknown", "wrong", "invalid", "usage"))
            r = {"ok": ok, "protocol": protocol, "address": address,
                 "command": command, "output": out, "sent": f"ir tx {protocol} {address} {command}",
                 "hardware": True}
            if not ok:
                r["error"] = out.strip() or "Flipper hat den IR-Befehl abgelehnt."
        r.setdefault("sent", f"ir tx {protocol} {address} {command}")
        r["hardware"] = not m.is_sandbox
        return {**_mode(m), **r}
    raise ActionError("Bitte protocol+address+command ODER file+signal angeben.")


def _le(value: str) -> str:
    parts = value.split()
    num = 0
    for i, p in enumerate(parts):
        num |= int(p, 16) << (8 * i)
    return f"{num:02X}"


BLAUPUNKT_POWER_CODES = [
    {"protocol": "NECext", "address": "7F00", "command": "F50A", "label": "Flipper IRDB Blaupunkt Standard"},
    {"protocol": "NEC", "address": "04", "command": "08", "label": "UMC / LG-OEM Blaupunkt"},
    {"protocol": "NECext", "address": "007F", "command": "0AF5", "label": "Blaupunkt Rev 2"},
    {"protocol": "RC5", "address": "00", "command": "0C", "label": "Blaupunkt / Vestel RC5"},
]


def ir_blaupunkt_scan(spacing: float = 0.6) -> dict:
    """Sendet die vier häufigsten Blaupunkt/UMC-Power-Codes nacheinander."""
    m = _mgr()
    if m.is_sandbox:
        return {**_mode(m), "ok": False, "hardware": False, "error_code": "NO_DEVICE",
                "error": "Kein Flipper verbunden — zuerst verbinden, damit echte IR-Signale gesendet werden.",
                "results": []}
    results = []
    for i, code in enumerate(BLAUPUNKT_POWER_CODES):
        r = ir_send(code["protocol"], code["address"], code["command"])
        results.append({"index": i + 1, **code, "ok": bool(r.get("ok")),
                        "sent": f"ir tx {code['protocol']} {code['address']} {code['command']}",
                        "output": r.get("output", "")})
        if i < len(BLAUPUNKT_POWER_CODES) - 1:
            time.sleep(max(0.0, min(float(spacing), 2.0)))
    return {**_mode(m), "ok": all(r["ok"] for r in results), "hardware": True, "results": results}


def ir_save_blaupunkt() -> dict:
    m = _mgr()
    if m.is_sandbox:
        return {**_mode(m), "ok": False, "error_code": "NO_DEVICE",
                "error": "Kein Flipper verbunden — zuerst verbinden, um die Datei auf die Flipper-SD zu speichern."}
    return ir_install_preset("blaupunkt_tv")



def ir_receive(seconds: float = 5.0) -> dict:
    m = _mgr()
    seconds = max(0.5, min(float(seconds), 30.0))
    if m.is_sandbox:
        return {**_mode(m), **m.sandbox.ir_rx(seconds)}
    out = m.hardware.cli_interactive("ir rx", duration=seconds)
    signals = []
    for line in out.splitlines():
        mm = re.match(r"\s*([A-Za-z0-9]+),\s*A:([0-9A-Fa-f ]+),\s*C:([0-9A-Fa-f ]+)", line)
        if mm:
            signals.append({"protocol": mm.group(1), "address": mm.group(2).strip(), "command": mm.group(3).strip()})
    return {**_mode(m), "ok": True, "seconds": seconds, "signals": signals, "raw_output": out}


def ir_install_preset(preset: str = "blaupunkt_tv", content: str | None = None, filename: str | None = None) -> dict:
    m = _mgr()
    if content:
        text = content
        fname = _safe_name(filename or preset or "custom", ".ir")
        source = "Benutzerdefiniert"
    else:
        key = (preset or "blaupunkt_tv").lower().replace(" ", "_").replace("-", "_")
        if key in ("blaupunkt", "blaupunkt_tv", "blaupunkt_fernseher"):
            key = "blaupunkt_tv"
        if key not in IR_PRESETS:
            raise ActionError(f"Unbekanntes Preset '{preset}'. Verfügbar: {', '.join(IR_PRESETS)} oder 'content' übergeben.")
        meta = IR_PRESETS[key]
        text = resources.files("flipper_studio").joinpath("data/" + meta["file"]).read_text(encoding="utf-8")
        fname = filename or meta["file"]
        source = meta["source"]
    if not text.lstrip().startswith("Filetype: IR signals file"):
        raise ActionError("Inhalt ist keine Flipper-.ir-Datei (Kopf 'Filetype: IR signals file' fehlt).")
    _ensure_dir(m, "/ext/infrared")
    path = f"/ext/infrared/{fname}"
    n = m.active.storage_write(path, text)
    sigs = parse_ir_file(text)
    return {**_mode(m), "ok": True, "path": path, "bytes": n, "source": source,
            "signals": [s.get("name") for s in sigs]}


def ir_list_signals(file: str = "/ext/infrared/Blaupunkt_TV.ir") -> dict:
    m = _mgr()
    if not file.startswith("/"):
        file = "/ext/infrared/" + file
    text = m.active.storage_read(file).decode("utf-8", "replace")
    return {**_mode(m), "file": file, "signals": parse_ir_file(text)}


# ---------------------------------------------------------------- NFC / RFID
def _nfc_shell(hw, commands: list[str], timeout: float = 8.0) -> str:
    hw.cli_until("nfc", ">", timeout=4.0)
    out = []
    try:
        for c in commands:
            out.append(hw.cli_until(c, ">", timeout=timeout))
    finally:
        try:
            hw.cli_until("exit", ">: ", timeout=3.0)
        except Exception:
            pass
    return "\n".join(out)


def nfc_read(save_as: str | None = None, timeout_ms: int = 5000) -> dict:
    m = _mgr()
    if m.is_sandbox:
        r = m.sandbox.nfc_read()
        if save_as:
            path = "/ext/nfc/" + _safe_name(save_as, ".nfc")
            content = ("Filetype: Flipper NFC device\nVersion: 4\nDevice type: MIFARE Classic\n"
                       f"UID: {r['uid']}\nATQA: {r['atqa']}\nSAK: {r['sak']}\n")
            m.sandbox.storage_write(path, content)
            r["saved"] = path
        return {**_mode(m), **r}
    if save_as:
        path = "/ext/nfc/" + _safe_name(save_as, ".nfc")
        out = _nfc_shell(m.hardware, [f"dump -f {path} -t {int(timeout_ms)}"], timeout=timeout_ms / 1000 + 5)
    else:
        out = _nfc_shell(m.hardware, [f"scanner -t"], timeout=timeout_ms / 1000 + 5)
    return {**_mode(m), "ok": True, "raw_output": out, "saved": ("/ext/nfc/" + _safe_name(save_as, ".nfc")) if save_as else None}


def nfc_write_file(filename: str, content: str) -> dict:
    m = _mgr()
    path = filename if filename.startswith("/ext/") else "/ext/nfc/" + _safe_name(filename, ".nfc")
    _ensure_dir(m, "/ext/nfc")
    n = m.active.storage_write(path, content)
    return {**_mode(m), "ok": True, "path": path, "bytes": n}


def nfc_emulate(file: str, seconds: float = 5.0) -> dict:
    m = _mgr()
    if not file.startswith("/"):
        file = "/ext/nfc/" + file
    if m.is_sandbox:
        return {**_mode(m), **m.sandbox.nfc_emulate(file)}
    m.active.storage_read(file)  # Existenz prüfen
    out = _nfc_shell(m.hardware, [f"emulate -f {file}"], timeout=1.0)
    time.sleep(max(0.0, min(seconds, 60.0)))
    stop = m.hardware.cli_interactive("", duration=0.1)
    return {**_mode(m), "ok": True, "file": file, "seconds": seconds, "raw_output": out + stop}


def rfid_read(seconds: float = 5.0) -> dict:
    m = _mgr()
    if m.is_sandbox:
        return {**_mode(m), **m.sandbox.rfid_read()}
    out = m.hardware.cli_interactive("rfid read", duration=seconds)
    return {**_mode(m), "ok": True, "raw_output": out}


# ---------------------------------------------------------------- Sub-GHz
def subghz_scan(frequency: int = 433920000, seconds: float = 5.0) -> dict:
    m = _mgr()
    frequency = int(frequency)
    if m.is_sandbox:
        return {**_mode(m), **m.sandbox.subghz_rx(frequency, seconds), "safety": SUBGHZ_NOTE}
    out = m.hardware.cli_interactive(f"subghz rx {frequency} 0", duration=seconds)
    return {**_mode(m), "ok": True, "frequency": frequency, "raw_output": out, "safety": SUBGHZ_NOTE}


def subghz_tx(key: str | None = None, frequency: int = 433920000, te: int = 403, repeat: int = 10,
              file: str | None = None, confirm_legal: bool = False) -> dict:
    m = _mgr()
    if not confirm_legal:
        return {**_mode(m), "ok": False, "blocked": True, "safety": SUBGHZ_NOTE,
                "hint": "Zum Senden confirm_legal=true setzen (bestätigt: erlaubte Frequenz, eigenes Gerät)."}
    if file:
        if m.is_sandbox:
            m.sandbox.storage_read(file)
            m.sandbox.signal("subghz", "TX file", {"file": file, "repeat": repeat})
            return {**_mode(m), "ok": True, "file": file, "safety": SUBGHZ_NOTE}
        out = m.hardware.cli(f"subghz tx_from_file {file} {int(repeat)} 0", timeout=15)
        return {**_mode(m), "ok": True, "file": file, "output": out, "safety": SUBGHZ_NOTE}
    if not key:
        raise ActionError("key (3 Byte hex) oder file angeben")
    key = key.replace(" ", "")
    if not re.fullmatch(r"[0-9A-Fa-f]{6}", key):
        raise ActionError("key muss 3 Byte hex sein, z. B. 1A2B3C")
    if m.is_sandbox:
        return {**_mode(m), **m.sandbox.subghz_tx(key, int(frequency), int(te), int(repeat))}
    out = m.hardware.cli(f"subghz tx {key} {int(frequency)} {int(te)} {int(repeat)} 0", timeout=15)
    return {**_mode(m), "ok": True, "output": out, "safety": SUBGHZ_NOTE}


# ---------------------------------------------------------------- BadUSB
def badusb_deploy(filename: str, script: str) -> dict:
    """Schreibt ein DuckyScript nach /ext/badusb/. Es wird NICHT automatisch ausgeführt."""
    m = _mgr()
    if not script.strip():
        raise ActionError("Leeres Skript")
    path = "/ext/badusb/" + _safe_name(filename, ".txt")
    _ensure_dir(m, "/ext/badusb")
    n = m.active.storage_write(path, script)
    return {**_mode(m), "ok": True, "path": path, "bytes": n,
            "note": "Skript liegt auf der SD-Karte. Ausführen nur manuell über Bad USB am Flipper und nur auf eigenen Geräten."}


# ---------------------------------------------------------------- GPIO / ESP32
def gpio_control(action: str, pin: str, value: int | None = None) -> dict:
    m = _mgr()
    action = action.lower()
    pin = pin.upper()
    sb = m.sandbox if m.is_sandbox else None
    if action == "mode":
        if sb:
            r = sb.gpio_mode(pin, int(value or 0))
        else:
            r = {"output": m.hardware.cli(f"gpio mode {pin} {int(value or 0)}")}
    elif action == "set":
        if sb:
            r = sb.gpio_set(pin, int(value or 0))
        else:
            r = {"output": m.hardware.cli(f"gpio set {pin} {int(value or 0)}")}
    elif action == "read":
        if sb:
            r = sb.gpio_read(pin)
        else:
            r = {"value": m.hardware.cli(f"gpio read {pin}")}
    elif action == "power5v":
        if sb:
            sb.power_5v = int(value or 0)
            r = {"power_5v": sb.power_5v}
        else:
            r = {"output": m.hardware.cli(f"power 5v {int(value or 0)}")}
    else:
        raise ActionError("action muss mode, set, read oder power5v sein")
    state = dict(m.sandbox.gpio) if m.is_sandbox else None
    return {**_mode(m), "ok": True, "action": action, "pin": pin, **r, "gpio": state}


ESP_FIRMWARES = {
    "marauder": {
        "name": "ESP32 Marauder (Flipper Zero Dev Board)",
        "releases": "https://api.github.com/repos/justcallmekoko/ESP32Marauder/releases/latest",
        "page": "https://github.com/justcallmekoko/ESP32Marauder/releases",
    },
    "blackmagic": {
        "name": "Blackmagic / FlipperHTTP (ESP32 WiFi Devboard)",
        "releases": "https://api.github.com/repos/flipperdevices/blackmagic/releases/latest",
        "page": "https://github.com/flipperdevices/blackmagic",
    },
}


def esp32_flash_plan(firmware: str = "marauder", port: str = "/dev/ttyUSB0", fetch_release: bool = False) -> dict:
    fw = ESP_FIRMWARES.get(firmware.lower())
    if not fw:
        raise ActionError(f"firmware muss eines von {', '.join(ESP_FIRMWARES)} sein")
    plan = {
        "firmware": fw["name"],
        "release_page": fw["page"],
        "steps": [
            "1. ESP32 Wi-Fi Devboard auf die GPIO-Leiste des Flipper Zero stecken.",
            "2. Devboard per USB-C direkt an den PC anschließen (nicht den Flipper).",
            f"3. Port prüfen: ls /dev/ttyUSB* /dev/ttyACM*  (erwartet z. B. {port}, CP2102/CH340).",
            "4. esptool installieren: pip install esptool  (oder 'ufbt' bringt es mit).",
            "5. Firmware-Dateien vom Release laden (Bootloader, Partitionstabelle, App; Offsets stehen im Release).",
        ],
        "commands": {
            "chip_info": f"esptool.py --port {port} chip_id",
            "erase": f"esptool.py --port {port} erase_flash",
            "flash_merged": f"esptool.py --port {port} --baud 921600 write_flash 0x0 <firmware_merged.bin>",
            "flash_split": (f"esptool.py --port {port} --baud 921600 write_flash -z "
                            "0x1000 bootloader.bin 0x8000 partitions.bin 0x10000 firmware.bin"),
        },
        "uart_bridge": {
            "cli": "uart 115200  (Flipper-CLI; leitet USB-Serial an die GPIO-UART 13/14 weiter, Ende mit Ctrl+C)",
            "app": "GPIO → USB-UART Bridge auf dem Flipper, Baudrate 115200",
            "note": "Die genaue 'uart'-Syntax hängt von der Firmware ab; vorher 'help uart' ausführen.",
        },
        "executed": False,
        "note": "Dies ist ein Plan. Es wird nichts geflasht, bis du die Befehle selbst ausführst.",
    }
    if fetch_release:
        try:
            data = _github_json(fw["releases"])
            plan["latest_release"] = {"tag": data.get("tag_name"), "name": data.get("name"),
                                      "assets": [{"name": a["name"], "url": a["browser_download_url"], "size": a["size"]}
                                                 for a in data.get("assets", [])]}
        except Exception as e:
            plan["latest_release_error"] = str(e)
    return plan


def esp32_uart(text: str = "") -> dict:
    m = _mgr()
    if m.is_sandbox:
        return {**_mode(m), **m.sandbox.esp32_uart(text)}
    return {**_mode(m), "ok": False,
            "note": "Auf echter Hardware ist die UART-Brücke ein interaktiver CLI-Modus ('uart'). "
                    "Bitte im Terminal öffnen; das Studio startet ihn nicht unbeaufsichtigt."}


# ---------------------------------------------------------------- Apps
def app_scaffold(name: str, template: str | None = None, prompt: str = "", save: bool = True) -> dict:
    sc = scaffold(name, template, prompt)
    m = _mgr()
    if save:
        d = workspace_root() / sc["appid"]
        d.mkdir(parents=True, exist_ok=True)
        for fn, content in sc["files"].items():
            (d / fn).write_text(content, encoding="utf-8")
        sc["project_dir"] = str(d)
        # Quellcode auch in der Sandbox ablegen, damit die VM ihn starten kann
        m.sandbox.storage_mkdir(f"/ext/apps_src/{sc['appid']}")
        m.sandbox.storage_write(f"/ext/apps_src/{sc['appid']}/main.c", sc["files"]["main.c"])
        m.sandbox.register_app_source(sc["appid"], sc["files"]["main.c"])
    sc["templates"] = TEMPLATES
    return sc


def _project_dir(appid: str) -> Path:
    return workspace_root() / slugify(appid)


def app_build(appid: str, source: str | None = None) -> dict:
    m = _mgr()
    appid = slugify(appid)
    d = _project_dir(appid)
    if source:
        d.mkdir(parents=True, exist_ok=True)
        (d / "main.c").write_text(source, encoding="utf-8")
        if not (d / "application.fam").exists():
            (d / "application.fam").write_text(scaffold(appid)["files"]["application.fam"], encoding="utf-8")
    if not (d / "main.c").exists():
        raise ActionError(f"Projekt {d} nicht gefunden. Erst flipper_app_scaffold ausführen.")
    src = (d / "main.c").read_text(encoding="utf-8")
    validation = validate_source(src, (d / "application.fam").read_text(encoding="utf-8") if (d / "application.fam").exists() else "")
    ufbt = shutil.which("ufbt")
    result = {"appid": appid, "project_dir": str(d), "validation": validation, "ufbt_installed": bool(ufbt)}
    if ufbt:
        proc = subprocess.run([ufbt], cwd=d, capture_output=True, text=True, timeout=600)
        result["build"] = "ufbt"
        result["returncode"] = proc.returncode
        result["output"] = (proc.stdout + proc.stderr)[-4000:]
        faps = list((d / "dist").glob("*.fap")) if (d / "dist").exists() else []
        result["fap"] = str(faps[0]) if faps else None
        result["ok"] = proc.returncode == 0 and bool(faps)
    else:
        result["build"] = "sandbox-validation"
        result["ok"] = validation["ok"]
        result["fap"] = None
        result["output"] = ("ufbt ist nicht installiert. Der Quellcode wurde geprüft; die App kann in der "
                            "VM-Sandbox ausgeführt werden. Für eine echte .fap: 'pip install ufbt' und erneut bauen.")
    m.sandbox.register_app_source(appid, src)
    m.sandbox.storage_mkdir(f"/ext/apps_src/{appid}")
    m.sandbox.storage_write(f"/ext/apps_src/{appid}/main.c", src)
    return {**_mode(m), **result}


def validate_source(src: str, fam: str = "") -> dict:
    issues = []
    if "#include <furi.h>" not in src:
        issues.append("furi.h wird nicht eingebunden")
    if "int32_t" not in src or "_app(void*" not in src.replace("void *", "void*"):
        issues.append("Kein Entry-Point 'int32_t <appid>_app(void* p)' gefunden")
    if src.count("{") != src.count("}"):
        issues.append("Geschweifte Klammern sind nicht ausgeglichen")
    if src.count("(") != src.count(")"):
        issues.append("Runde Klammern sind nicht ausgeglichen")
    if fam and "appid=" not in fam.replace(" ", ""):
        issues.append("application.fam enthält keine appid")
    return {"ok": not issues, "issues": issues, "lines": src.count("\n") + 1}


def app_run_sandbox(appid: str, source: str | None = None) -> dict:
    m = _mgr()
    appid = slugify(appid)
    if source is None:
        d = _project_dir(appid)
        if (d / "main.c").exists():
            source = (d / "main.c").read_text(encoding="utf-8")
    r = m.sandbox.launch(appid, source)
    if source:
        m.sandbox.register_app_source(appid, source)
    return {"mode": "sandbox", "mode_label": "VM-SANDBOX", "simulated": True, **r, "screen": m.sandbox.screen_state()}


def app_deploy_and_run(appid: str, category: str | None = None, run: bool = True) -> dict:
    m = _mgr()
    appid = slugify(appid)
    d = _project_dir(appid)
    faps = sorted((d / "dist").glob("*.fap")) if (d / "dist").exists() else []
    fam = (d / "application.fam").read_text(encoding="utf-8") if (d / "application.fam").exists() else ""
    cat = category
    if not cat:
        mm = re.search(r'fap_category\s*=\s*"([^"]+)"', fam)
        cat = mm.group(1) if mm else "Tools"
    if m.is_sandbox:
        src = (d / "main.c").read_text(encoding="utf-8") if (d / "main.c").exists() else None
        if src is None:
            raise ActionError(f"Kein Projekt für {appid}. Erst scaffold/build.")
        target = f"/ext/apps/{cat}/{appid}.fap"
        if faps:
            m.sandbox.storage_write(target, faps[0].read_bytes())
            kind = "echte .fap"
        else:
            # Kein kompiliertes FAP: Quellcode als Sandbox-App ablegen
            m.sandbox.storage_mkdir(f"/ext/apps_src/{appid}")
            m.sandbox.storage_write(f"/ext/apps_src/{appid}/main.c", src)
            target = f"/ext/apps_src/{appid}/main.c"
            kind = "Quellcode (Sandbox-Runtime, keine kompilierte .fap)"
        m.sandbox.register_app_source(appid, src)
        launched = m.sandbox.launch(appid, src) if run else None
        return {**_mode(m), "ok": True, "deployed": target, "deployed_kind": kind, "launched": launched,
                "screen": m.sandbox.screen_state()}
    if not faps:
        raise ActionError("Keine .fap in dist/. Erst mit ufbt bauen (flipper_app_build).")
    target = f"/ext/apps/{cat}/{faps[0].name}"
    _ensure_dir(m, f"/ext/apps/{cat}")
    n = m.hardware.storage_write(target, faps[0].read_bytes())
    out = ""
    if run:
        out = m.hardware.cli(f"loader open {target}")
    return {**_mode(m), "ok": True, "deployed": target, "bytes": n, "loader_output": out}


# ---------------------------------------------------------------- Firmware
FW_SOURCES = {
    "official": {"name": "Official (Flipper Devices)", "api": "https://api.github.com/repos/flipperdevices/flipperzero-firmware/releases/latest"},
    "momentum": {"name": "Momentum", "api": "https://api.github.com/repos/Next-Flip/Momentum-Firmware/releases/latest"},
    "unleashed": {"name": "Unleashed", "api": "https://api.github.com/repos/DarkFlippers/unleashed-firmware/releases/latest"},
}


def _github_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "flipper-zero-studio", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode())


def firmware_check(channel: str = "official", download: bool = False) -> dict:
    m = _mgr()
    channels = list(FW_SOURCES) if channel == "all" else [channel.lower()]
    current = None
    try:
        info = m.active.device_info()
        current = {"firmware": info.get("firmware"), "version": info.get("version")}
    except Exception:
        pass
    out = {**_mode(m), "current": current, "releases": {}}
    for ch in channels:
        src = FW_SOURCES.get(ch)
        if not src:
            out["releases"][ch] = {"error": f"Unbekannter Kanal. Verfügbar: {', '.join(FW_SOURCES)}, all"}
            continue
        try:
            data = _github_json(src["api"])
            assets = [{"name": a["name"], "url": a["browser_download_url"], "size": a["size"]} for a in data.get("assets", [])]
            entry = {"name": src["name"], "tag": data.get("tag_name"), "published": data.get("published_at"),
                     "page": data.get("html_url"), "assets": assets}
            sd = [a for a in assets if a["name"].endswith(".tgz") or a["name"].endswith(".zip")]
            entry["sd_package"] = sd[0] if sd else None
            if download and sd:
                dest_dir = PROJECT_ROOT / "firmware_downloads"
                dest_dir.mkdir(exist_ok=True)
                dest = dest_dir / sd[0]["name"]
                urllib.request.urlretrieve(sd[0]["url"], dest)
                entry["downloaded"] = str(dest)
                entry["install_hint"] = ("Archiv entpacken, den Ordner nach /ext/update/ kopieren und am Flipper "
                                         "im Dateibrowser die Datei update.fuf auswählen, "
                                         "oder per CLI: update install /ext/update/<paket>/update.fuf")
            out["releases"][ch] = entry
        except Exception as e:
            out["releases"][ch] = {"name": src["name"], "error": f"Release-Info nicht abrufbar: {e}"}
    out["note"] = "Es wird keine Firmware installiert. Installation nur nach deiner Bestätigung am Gerät."
    return out


# ---------------------------------------------------------------- Screen / Input
def screen_and_input(button: str | None = None, kind: str = "short", target: str = "active") -> dict:
    m = _mgr()
    pressed = None
    if button:
        if target == "sandbox" or m.is_sandbox:
            pressed = m.sandbox.press(button, kind)
        else:
            pressed = m.hardware.press(button, kind)
    if target == "sandbox" or m.is_sandbox:
        st = m.sandbox.screen_state()
    else:
        st = m.hardware.screen_state()
    st = dict(st)
    st.pop("pixels", None) if os.environ.get("FLIPPER_STUDIO_SCREEN_PIXELS") != "1" else None
    return {**_mode(m), "button": button, "screen_state": st}


def screen_pixels() -> dict:
    m = _mgr()
    return m.sandbox.screen_state()


def event_log(limit: int = 50) -> dict:
    m = _mgr()
    return {**_mode(m), "events": m.sandbox.events[-limit:], "signals": m.sandbox.signals[-limit:]}


# ---------------------------------------------------------------- Geräte-Telemetrie / Screenshot
def _no_device(m) -> dict:
    return {**_mode(m), "ok": False, "hardware": False, "error_code": "NO_DEVICE",
            "error": "Kein Flipper verbunden — zuerst verbinden."}


def _kv_lines(text: str) -> dict:
    out = {}
    for line in (text or "").splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            out[k.strip()] = v.strip()
    return out


def device_telemetry() -> dict:
    """Firmware, Akku und SD-Speicher des echten Flippers (CLI: device_info, power info, storage info /ext)."""
    m = _mgr()
    if m.is_sandbox:
        return {**_no_device(m), "connection_lost": m.connection_lost}
    hw = m.hardware
    info = hw.device_info()
    power_raw = hw.cli("power info")
    storage_raw = hw.cli("storage info /ext")
    power = _kv_lines(power_raw)
    battery = None
    for key in ("charge_level", "charge.level", "battery_level"):
        if key in power:
            try:
                battery = int(float(power[key].rstrip("%")))
            except ValueError:
                pass
            break
    total = free = None
    mt = re.search(r"(\d+)\s*([KMG]i?B)\s+total", storage_raw, re.I)
    mf = re.search(r"(\d+)\s*([KMG]i?B)\s+free", storage_raw, re.I)
    unit = {"kb": 1024, "kib": 1024, "mb": 1024 ** 2, "mib": 1024 ** 2, "gb": 1024 ** 3, "gib": 1024 ** 3}
    if mt:
        total = int(mt.group(1)) * unit.get(mt.group(2).lower(), 1)
    if mf:
        free = int(mf.group(1)) * unit.get(mf.group(2).lower(), 1)
    sd_ok = "error" not in storage_raw.lower() and (total is not None or "label" in storage_raw.lower())
    return {
        **_mode(m), "ok": True, "hardware": True,
        "name": info.get("hardware_name") or info.get("model"),
        "firmware": info.get("firmware_origin_fork") or info.get("firmware"),
        "version": info.get("firmware_version") or info.get("version"),
        "build_date": info.get("firmware_build_date"),
        "battery_percent": battery,
        "battery_state": power.get("charge_state") or power.get("charge.state"),
        "sd_present": sd_ok,
        "sd_total_bytes": total,
        "sd_free_bytes": free,
        "port": hw.port,
    }


def device_screenshot() -> dict:
    """Echter 128x64-Screenshot vom Flipper-Display über den RPC-Screen-Stream."""
    m = _mgr()
    if m.is_sandbox:
        return _no_device(m)
    from . import rpc
    try:
        shot = rpc.capture_screen(m.hardware)
    except Exception as e:
        return {**_mode(m), "ok": False, "hardware": True, "error": f"Screenshot fehlgeschlagen: {e}"}
    loader = ""
    try:
        loader = m.hardware.cli("loader info")
    except Exception:
        pass
    return {**_mode(m), "ok": True, "hardware": True, "source": "device", "width": 128, "height": 64,
            "pixels": shot["pixels"], "loader": loader}


def device_reboot(confirm: bool = False) -> dict:
    m = _mgr()
    if m.is_sandbox:
        return _no_device(m)
    if not confirm:
        return {**_mode(m), "ok": False, "error": "Neustart braucht confirm=true."}
    try:
        m.hardware.ser.write(b"power reboot\r")
    except Exception as e:
        return {**_mode(m), "ok": False, "error": str(e)}
    m.connection_lost = True
    m.auto_reconnect = True
    m.last_port = m.hardware.port
    m.last_hw_mode = m.hardware.mode
    try:
        m.hardware.close()
    except Exception:
        pass
    m.hardware = None
    m.active = m.sandbox
    return {"ok": True, "rebooting": True, "note": "Flipper startet neu. Auto-Reconnect verbindet ihn danach wieder."}


# ---------------------------------------------------------------- IR-Bibliothek (lernen, speichern, laden)
def _cli_to_le_bytes(value: str) -> str:
    """CLI-Hex '7F00' -> Dateiformat '00 7F 00 00' (little endian, 4 Byte)."""
    num = int(str(value).replace(" ", "") or "0", 16)
    return " ".join(f"{(num >> (8 * i)) & 0xFF:02X}" for i in range(4))


def ir_library() -> dict:
    """Alle .ir-Dateien unter /ext/infrared/ (eingebaute Blaupunkt-Fernbedienung immer verfügbar)."""
    m = _mgr()
    files = []
    if not m.is_sandbox:
        try:
            for e in m.active.storage_list("/ext/infrared"):
                name = e.get("name") if isinstance(e, dict) else str(e)
                if name and name.lower().endswith(".ir"):
                    files.append("/ext/infrared/" + name)
        except Exception:
            pass
    return {**_mode(m), "ok": True, "hardware": not m.is_sandbox,
            "presets": [{"id": k, "title": v["title"], "file": "/ext/infrared/" + v["file"]} for k, v in IR_PRESETS.items()],
            "files": sorted(files)}


def ir_file_buttons(file: str) -> dict:
    """Signale einer .ir-Datei als sendbare Tasten (CLI-Hex)."""
    m = _mgr()
    if m.is_sandbox:
        return _no_device(m)
    if not file.startswith("/"):
        file = "/ext/infrared/" + file
    text = m.active.storage_read(file).decode("utf-8", "replace")
    buttons = []
    for sig in parse_ir_file(text):
        if sig.get("type") == "raw":
            buttons.append({"name": sig.get("name"), "label": sig.get("name"), "raw": True})
            continue
        proto = sig.get("protocol", "NEC")
        addr = _cli_hex(sig.get("address", "00"))
        cmd = _cli_hex(sig.get("command", "00"))
        buttons.append({"name": sig.get("name"), "label": sig.get("name"), "protocol": proto,
                        "address": addr, "command": cmd, "cli": f"ir tx {proto} {addr} {cmd}"})
    return {**_mode(m), "ok": True, "file": file, "buttons": buttons}


def ir_build_file(signals: list[dict]) -> str:
    lines = ["Filetype: IR signals file", "Version: 1"]
    for i, s in enumerate(signals, 1):
        name = re.sub(r"[^A-Za-z0-9_+-]+", "_", str(s.get("name") or f"Signal_{i}")) or f"Signal_{i}"
        lines += ["#", f"name: {name}", "type: parsed", f"protocol: {s.get('protocol', 'NEC')}",
                  f"address: {_cli_to_le_bytes(s.get('address', '00'))}",
                  f"command: {_cli_to_le_bytes(s.get('command', '00'))}"]
    return "\n".join(lines) + "\n"


def ir_save_signals(filename: str, signals: list[dict], content: str | None = None) -> dict:
    """Speichert gelernte Signale (oder eine hochgeladene .ir-Datei) nach /ext/infrared/."""
    m = _mgr()
    if m.is_sandbox:
        return _no_device(m)
    if content is not None:
        if not content.lstrip().startswith("Filetype: IR signals file"):
            raise ActionError("Inhalt ist keine Flipper-.ir-Datei (Kopf 'Filetype: IR signals file' fehlt).")
        text = content
    else:
        if not signals:
            raise ActionError("Keine Signale zum Speichern.")
        text = ir_build_file(signals)
    fname = _safe_name(filename or "Gelernt", ".ir")
    _ensure_dir(m, "/ext/infrared")
    path = f"/ext/infrared/{fname}"
    n = m.active.storage_write(path, text)
    return {**_mode(m), "ok": True, "path": path, "bytes": n,
            "signals": [s.get("name") for s in parse_ir_file(text)]}
