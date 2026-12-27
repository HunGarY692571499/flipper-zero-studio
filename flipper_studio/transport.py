"""Transport-Schicht: echte Flipper-Zero-Hardware über USB-Serial oder Bluetooth-Serial.

Echte Hardware:
- USB: /dev/ttyACM* (Flipper Zero meldet sich als USB CDC, VID:PID 0483:5740)
- Bluetooth: Der Flipper Zero funkt per BLE (kein Bluetooth Classic). Unter Linux gibt es
  deshalb kein natives /dev/rfcomm*. Möglich ist eine serielle BLE-Brücke (z. B. ble-serial),
  die ein serielles Gerät bereitstellt. Dieses Studio nutzt jeden angegebenen seriellen Port
  (FLIPPER_BT_PORT, /dev/rfcomm*, /tmp/flipper-bt o. ä.) als Bluetooth-Verbindung.

Die Befehle entsprechen der offiziellen Flipper-CLI (Prompt ">: ").
"""
from __future__ import annotations

import glob
import os
import re
import threading
import time
from pathlib import Path

try:
    import serial  # pyserial
    from serial.tools import list_ports
except Exception:  # pragma: no cover
    serial = None
    list_ports = None

FLIPPER_VID = 0x0483
FLIPPER_PID = 0x5740
PROMPT = b">: "
CTRL_C = b"\x03"


class TransportError(Exception):
    pass


def _usb_ids_for(dev: str) -> tuple[int | None, int | None]:
    """Liest VID/PID aus sysfs für /dev/ttyACM*."""
    name = os.path.basename(dev)
    base = Path("/sys/class/tty") / name / "device"
    for cand in (base / "..", base / "../..", base):
        try:
            vid = (cand / "idVendor").resolve()
            pid = (cand / "idProduct").resolve()
            if vid.exists() and pid.exists():
                return int(vid.read_text().strip(), 16), int(pid.read_text().strip(), 16)
        except Exception:
            continue
    return None, None


def list_serial_candidates() -> dict:
    """Listet mögliche Flipper-Ports, ohne etwas zu öffnen."""
    usb = []
    for dev in sorted(glob.glob("/dev/ttyACM*")):
        vid, pid = _usb_ids_for(dev)
        by_id = ""
        for link in glob.glob("/dev/serial/by-id/*"):
            try:
                if os.path.realpath(link) == os.path.realpath(dev):
                    by_id = os.path.basename(link)
            except Exception:
                pass
        is_flipper = (vid == FLIPPER_VID and pid == FLIPPER_PID) or "flipper" in by_id.lower()
        usb.append({
            "port": dev,
            "vid": f"{vid:04x}" if vid is not None else None,
            "pid": f"{pid:04x}" if pid is not None else None,
            "by_id": by_id or None,
            "is_flipper": bool(is_flipper),
        })
    bt = []
    env_bt = os.environ.get("FLIPPER_BT_PORT")
    if env_bt:
        bt.append({"port": env_bt, "source": "FLIPPER_BT_PORT", "exists": os.path.exists(env_bt)})
    for dev in sorted(glob.glob("/dev/rfcomm*")):
        bt.append({"port": dev, "source": "rfcomm", "exists": True})
    for dev in ("/tmp/flipper-bt", "/tmp/ble-serial"):
        if os.path.exists(dev) and not any(b["port"] == dev for b in bt):
            bt.append({"port": dev, "source": "ble-bridge", "exists": True})
    return {"usb": usb, "bluetooth": bt}


class FlipperTransport:
    """Gemeinsame Schnittstelle für Hardware und Sandbox."""

    mode = "base"
    mode_label = "BASE"

    def cli(self, command: str) -> str:
        raise NotImplementedError

    def storage_list(self, path: str = "/ext") -> list[dict]:
        raise NotImplementedError

    def storage_read(self, path: str) -> bytes:
        raise NotImplementedError

    def storage_write(self, path: str, data: bytes | str) -> int:
        raise NotImplementedError

    def storage_mkdir(self, path: str) -> None:
        raise NotImplementedError

    def storage_remove(self, path: str, recursive: bool = False) -> None:
        raise NotImplementedError

    def screen_state(self) -> dict:
        raise NotImplementedError

    def press(self, key: str, kind: str = "short") -> dict:
        raise NotImplementedError

    def device_info(self) -> dict:
        raise NotImplementedError

    def close(self) -> None:
        pass


class SerialFlipperTransport(FlipperTransport):
    """Echte Verbindung über einen seriellen Port (USB CDC oder BT-Serial-Brücke)."""

    def __init__(self, port: str, mode: str = "usb", baudrate: int = 230400, timeout: float = 4.0,
                 serial_factory=None):
        self.port = port
        self.mode = mode
        self.mode_label = "USB" if mode == "usb" else "BT"
        self.baudrate = baudrate
        self.timeout = timeout
        self.serial_factory = serial_factory or (serial.Serial if serial else None)
        self.ser = None
        self.lock = threading.RLock()
        self.last_screen_note = ""
        self.open()

    # ---- Verbindung ----------------------------------------------------
    def open(self) -> None:
        if self.serial_factory is None:
            raise TransportError("pyserial ist nicht installiert")
        try:
            self.ser = self.serial_factory(self.port, self.baudrate, timeout=0.1)
        except Exception as e:
            raise TransportError(f"Port {self.port} kann nicht geöffnet werden: {e}") from e
        time.sleep(0.1)
        self._sync()

    def _sync(self) -> None:
        # Laufende Ausgaben abbrechen und Prompt holen
        self.ser.write(b"\r")
        self._read_until_prompt(self.timeout)

    def is_open(self) -> bool:
        return bool(self.ser) and bool(getattr(self.ser, "is_open", True))

    def reconnect(self) -> None:
        self.close()
        self.open()

    def close(self) -> None:
        try:
            if self.ser:
                self.ser.close()
        except Exception:
            pass
        self.ser = None

    def _read_until_prompt(self, timeout: float, stop_markers: tuple[bytes, ...] = ()) -> bytes:
        buf = b""
        deadline = time.time() + timeout
        while time.time() < deadline:
            n = getattr(self.ser, "in_waiting", 0) or 1
            chunk = self.ser.read(n)
            if chunk:
                buf += chunk
                if buf.endswith(PROMPT):
                    return buf
                for m in stop_markers:
                    if m in buf:
                        return buf
            else:
                time.sleep(0.01)
        raise TransportError(f"Zeitüberschreitung beim Warten auf Flipper-Prompt ({timeout:.1f}s). Empfangen: {buf[-120:]!r}")

    # ---- CLI -----------------------------------------------------------
    def cli(self, command: str, timeout: float | None = None) -> str:
        with self.lock:
            if not self.is_open():
                self.reconnect()
            try:
                return self._cli(command, timeout or self.timeout)
            except (OSError, TransportError) as e:
                if isinstance(e, TransportError) and "Zeitüberschreitung" in str(e):
                    raise
                # einmal neu verbinden
                self.reconnect()
                return self._cli(command, timeout or self.timeout)

    def _cli(self, command: str, timeout: float) -> str:
        cmd = command.strip()
        self.ser.reset_input_buffer() if hasattr(self.ser, "reset_input_buffer") else None
        self.ser.write(cmd.encode("utf-8") + b"\r")
        raw = self._read_until_prompt(timeout)
        text = raw.decode("utf-8", "replace").replace("\r", "")
        lines = text.split("\n")
        # Echo der Eingabe entfernen
        if lines and lines[0].strip() == cmd:
            lines = lines[1:]
        out = "\n".join(lines)
        if out.endswith(">: "):
            out = out[:-3]
        return out.strip("\n")

    def cli_interactive(self, command: str, duration: float = 3.0) -> str:
        """Startet einen Befehl, der bis Ctrl+C läuft (z. B. 'ir rx', 'subghz rx'), und bricht dann ab."""
        with self.lock:
            self.ser.write(command.strip().encode() + b"\r")
            buf = b""
            deadline = time.time() + duration
            while time.time() < deadline:
                n = getattr(self.ser, "in_waiting", 0) or 1
                chunk = self.ser.read(n)
                if chunk:
                    buf += chunk
                else:
                    time.sleep(0.02)
            self.ser.write(CTRL_C)
            try:
                buf += self._read_until_prompt(self.timeout)
            except TransportError:
                pass
            text = buf.decode("utf-8", "replace").replace("\r", "")
            if text.endswith(">: "):
                text = text[:-3]
            return text.strip("\n")

    def cli_until(self, command: str, marker: str, timeout: float = 8.0) -> str:
        """Sendet einen Befehl und liest bis zu einem Marker (z. B. NFC-Shell-Prompt '>')."""
        with self.lock:
            self.ser.write(command.strip().encode() + b"\r")
            buf = b""
            deadline = time.time() + timeout
            mb = marker.encode()
            while time.time() < deadline:
                n = getattr(self.ser, "in_waiting", 0) or 1
                chunk = self.ser.read(n)
                if chunk:
                    buf += chunk
                    if buf.rstrip().endswith(mb) or buf.endswith(PROMPT):
                        break
                else:
                    time.sleep(0.01)
            return buf.decode("utf-8", "replace").replace("\r", "")

    def write_raw(self, data: bytes) -> None:
        self.ser.write(data)

    # ---- Storage -------------------------------------------------------
    def storage_list(self, path: str = "/ext") -> list[dict]:
        out = self.cli(f"storage list {path}")
        if "Storage error" in out or "not exist" in out:
            raise TransportError(out.strip())
        items = []
        for line in out.splitlines():
            line = line.strip()
            m = re.match(r"\[D\]\s+(.*)$", line)
            if m:
                items.append({"name": m.group(1).strip(), "type": "dir", "size": 0})
                continue
            m = re.match(r"\[F\]\s+(.*?)\s+(\d+)b$", line)
            if m:
                items.append({"name": m.group(1).strip(), "type": "file", "size": int(m.group(2))})
        return items

    def storage_read(self, path: str) -> bytes:
        # Binärsicher über read_chunks: Antwort enthält Größenangabe, dann Rohdaten.
        with self.lock:
            self.ser.write(f"storage read_chunks {path} 512\r".encode())
            header = b""
            deadline = time.time() + self.timeout
            while b"\n" not in header and time.time() < deadline:
                c = self.ser.read(1)
                if c:
                    header += c
            line = header.decode("utf-8", "replace").strip()
            if not line or line.startswith("storage"):
                # Echo
                line = ""
                header = b""
                while b"\n" not in header and time.time() < deadline:
                    c = self.ser.read(1)
                    if c:
                        header += c
                line = header.decode("utf-8", "replace").strip()
            m = re.match(r"Size:\s*(\d+)", line)
            if not m:
                rest = b""
                try:
                    rest = self._read_until_prompt(2.0)
                except TransportError:
                    pass
                raise TransportError(f"Lesen fehlgeschlagen: {line} {rest.decode('utf-8', 'replace')}".strip())
            size = int(m.group(1))
            data = b""
            deadline = time.time() + max(self.timeout, size / 2000 + 2)
            while len(data) < size and time.time() < deadline:
                chunk = self.ser.read(size - len(data))
                if chunk:
                    data += chunk
                else:
                    time.sleep(0.005)
            try:
                self._read_until_prompt(self.timeout)
            except TransportError:
                pass
            return data

    def storage_write(self, path: str, data: bytes | str) -> int:
        raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
        with self.lock:
            # Vorhandene Datei entfernen, damit write_chunk nicht anhängt
            try:
                self.cli(f"storage remove {path}")
            except TransportError:
                pass
            if not raw:
                self.cli(f"storage write {path} ")
                return 0
            for off in range(0, len(raw), 512):
                chunk = raw[off:off + 512]
                self.ser.write(f"storage write_chunk {path} {len(chunk)}\r".encode())
                time.sleep(0.05)
                self.ser.write(chunk)
                try:
                    resp = self._read_until_prompt(self.timeout)
                except TransportError as e:
                    raise TransportError(f"Schreiben fehlgeschlagen: {e}") from e
                if b"error" in resp.lower():
                    raise TransportError(resp.decode("utf-8", "replace"))
            return len(raw)

    def storage_mkdir(self, path: str) -> None:
        out = self.cli(f"storage mkdir {path}")
        if "error" in out.lower():
            raise TransportError(out)

    def storage_remove(self, path: str, recursive: bool = False) -> None:
        out = self.cli(f"storage remove {path}")
        if "error" in out.lower():
            raise TransportError(out)

    # ---- Screen / Input ------------------------------------------------
    def press(self, key: str, kind: str = "short") -> dict:
        key = key.lower()
        if key not in ("up", "down", "left", "right", "ok", "back"):
            raise TransportError(f"Unbekannte Taste {key}")
        kind = kind if kind in ("short", "long") else "short"
        self.cli(f"input send {key} press")
        self.cli(f"input send {key} {kind}")
        self.cli(f"input send {key} release")
        return self.screen_state()

    def screen_state(self) -> dict:
        loader = ""
        try:
            loader = self.cli("loader info")
        except TransportError:
            pass
        return {
            "mode": self.mode,
            "mode_label": self.mode_label,
            "available": False,
            "width": 128,
            "height": 64,
            "loader": loader,
            "note": ("Die offizielle Flipper-CLI gibt den Displayinhalt nicht als Text aus. "
                     "Der 128x64-OLED-Spiegel ist in der VM-Sandbox verfügbar; auf echter Hardware "
                     "werden Tasten per 'input send' gesendet."),
        }

    def device_info(self) -> dict:
        out = self.cli("device_info")
        info = {"mode": self.mode, "connected": True, "hardware": True, "port": self.port}
        for line in out.splitlines():
            if ":" in line:
                k, _, v = line.partition(":")
                info[k.strip()] = v.strip()
        info["model"] = info.get("hardware_model", "Flipper Zero")
        info["firmware"] = info.get("firmware_origin_fork", "")
        info["version"] = info.get("firmware_version", "")
        return info
