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
import grp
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


RPC_HINT = ("Flipper ist im RPC-Modus oder von qFlipper belegt — qFlipper schließen "
            "oder Flipper kurz ab- und anstecken.")


class ConnectionError_(TransportError):
    """Verbindungsfehler mit maschinenlesbarem Code."""

    def __init__(self, message: str, code: str = "HANDSHAKE_TIMEOUT"):
        super().__init__(message)
        self.code = code


def default_serial_group() -> str:
    """Arch/CachyOS nutzt 'uucp', Debian/Ubuntu 'dialout'."""
    if os.path.exists("/etc/arch-release") or os.path.exists("/etc/cachyos-release"):
        return "uucp"
    if os.path.exists("/etc/debian_version"):
        return "dialout"
    return "uucp" if os.path.exists("/etc/arch-release") else "dialout"


def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def permission_fix_command(port: str, group: str) -> str:
    rules = repo_root() / "42-flipperzero.rules"
    return (f"sudo cp {rules} /etc/udev/rules.d/ && sudo udevadm control --reload-rules && "
            f"sudo udevadm trigger && sudo usermod -aG {group} \"$USER\" && sudo chmod a+rw {port}")


def flipper_name_from_by_id(by_id: str | None) -> str | None:
    """usb-Flipper_Devices_Inc._Flipper_H1p0k_flip_H1p0k-if00 -> H1p0k"""
    if not by_id:
        return None
    m = re.search(r"_Flipper_([A-Za-z0-9]+)_flip_", by_id)
    if m:
        return m.group(1)
    m = re.search(r"Flipper[_-]([A-Za-z0-9]+)", by_id)
    if m and m.group(1).lower() not in ("devices", "zero"):
        return m.group(1)
    return None


def port_group_name(dev: str) -> str:
    try:
        return grp.getgrgid(os.stat(dev).st_gid).gr_name
    except Exception:
        return default_serial_group()


def port_holders(dev: str) -> list[str]:
    """Prozesse, die den Port offen halten (ohne den eigenen Prozess). Sicher, wirft nie."""
    holders: list[str] = []
    try:
        real = os.path.realpath(dev)
    except Exception:
        return holders
    me = os.getpid()
    try:
        pids = os.listdir("/proc")
    except Exception:
        return holders
    for pid in pids:
        if not pid.isdigit() or int(pid) == me:
            continue
        fd_dir = f"/proc/{pid}/fd"
        try:
            fds = os.listdir(fd_dir)
        except Exception:
            continue
        for fd in fds:
            try:
                if os.path.realpath(os.path.join(fd_dir, fd)) == real:
                    try:
                        name = Path(f"/proc/{pid}/comm").read_text().strip()
                    except Exception:
                        name = "Prozess"
                    label = f"{name} (pid {pid})"
                    if label not in holders:
                        holders.append(label)
                    break
            except Exception:
                continue
    return holders


def inspect_port(dev: str, kind: str = "usb") -> dict:
    vid, pid = _usb_ids_for(dev) if kind == "usb" else (None, None)
    by_id = ""
    for link in glob.glob("/dev/serial/by-id/*"):
        try:
            if os.path.realpath(link) == os.path.realpath(dev):
                by_id = os.path.basename(link)
        except Exception:
            pass
    exists = os.path.exists(dev)
    is_flipper = (vid == FLIPPER_VID and pid == FLIPPER_PID) or "flipper" in by_id.lower()
    readable = exists and os.access(dev, os.R_OK)
    writable = exists and os.access(dev, os.W_OK)
    group = port_group_name(dev) if exists else default_serial_group()
    busy = port_holders(dev) if exists else []
    if not exists:
        status = "fehlt"
    elif busy:
        status = "Belegt"
    elif not (readable and writable):
        status = f"Gesperrt ({group})"
    else:
        status = "Bereit"
    return {
        "port": dev,
        "kind": kind,
        "vid": f"{vid:04x}" if vid is not None else None,
        "pid": f"{pid:04x}" if pid is not None else None,
        "by_id": by_id or None,
        "is_flipper": bool(is_flipper),
        "flipper_name": flipper_name_from_by_id(by_id),
        "exists": exists,
        "readable": bool(readable),
        "writable": bool(writable),
        "permissions_ok": bool(readable and writable),
        "group": group,
        "busy_by": busy,
        "status": status,
        "fix_command": permission_fix_command(dev, group),
    }


def list_serial_candidates() -> dict:
    """Listet mögliche Flipper-Ports mit Rechten, Gruppe, Belegung und Namen, ohne etwas zu öffnen."""
    usb = [inspect_port(dev, "usb") for dev in sorted(glob.glob("/dev/ttyACM*"))]
    bt = []
    env_bt = os.environ.get("FLIPPER_BT_PORT")
    if env_bt:
        item = inspect_port(env_bt, "bluetooth")
        item["source"] = "FLIPPER_BT_PORT"
        bt.append(item)
    for dev in sorted(glob.glob("/dev/rfcomm*")):
        item = inspect_port(dev, "bluetooth")
        item["source"] = "rfcomm"
        bt.append(item)
    for dev in ("/tmp/flipper-bt", "/tmp/ble-serial"):
        if os.path.exists(dev) and not any(b["port"] == dev for b in bt):
            item = inspect_port(dev, "bluetooth")
            item["source"] = "ble-bridge"
            bt.append(item)
    return {"usb": usb, "bluetooth": bt, "default_group": default_serial_group()}


def _step(key: str, title: str, ok: bool | None, detail: str, **extra) -> dict:
    state = "ok" if ok else ("pending" if ok is None else "fail")
    return {"key": key, "title": title, "ok": ok, "state": state, "detail": detail, **extra}


def diagnose_connection(port: str | None = None, serial_factory=None, existing=None) -> dict:
    """4-Schritt-Diagnose: USB erkannt, Rechte, Port frei, CLI-Handshake."""
    cands = list_serial_candidates()
    pool = cands["usb"] + [b for b in cands["bluetooth"] if b.get("exists")]
    chosen = None
    if port:
        chosen = next((c for c in pool if c["port"] == port), None)
        if chosen is None and os.path.exists(port):
            chosen = inspect_port(port, "usb" if "ttyACM" in port else "bluetooth")
    else:
        flips = [c for c in cands["usb"] if c["is_flipper"]]
        chosen = (flips or [c for c in cands["usb"]] or [b for b in cands["bluetooth"] if b.get("exists")] or [None])[0]
        if existing is not None and getattr(existing, "port", None):
            chosen = next((c for c in pool if c["port"] == existing.port), chosen)

    steps = []
    result = {
        "ok": False,
        "ports": cands,
        "port": chosen["port"] if chosen else None,
        "flipper_name": chosen.get("flipper_name") if chosen else None,
        "error": None,
        "error_code": None,
        "fix_command": None,
        "device": None,
    }
    if not chosen:
        steps.append(_step("usb_detected", "1. USB-Port", False,
                           "Kein Flipper an USB gefunden. USB-Kabel prüfen (Datenkabel, nicht nur Ladekabel)."))
        for key, title in (("permissions_ok", "2. Rechte"), ("port_free", "3. Port frei"), ("cli_handshake", "4. Flipper-Antwort")):
            steps.append(_step(key, title, None, "Nicht geprüft, weil kein Port gefunden wurde."))
        result.update(steps=steps, error="Kein Flipper gefunden.", error_code="NO_DEVICE")
        return result

    dev = chosen["port"]
    name = chosen.get("flipper_name")
    label = f"{dev}" + (f" · Flipper {name}" if name else (" · Flipper Zero" if chosen.get("is_flipper") else ""))
    steps.append(_step("usb_detected", "1. USB-Port", True, label))

    own = existing is not None and getattr(existing, "port", None) == dev and existing.is_open()
    perms_ok = bool(chosen.get("permissions_ok")) or own
    group = chosen.get("group") or default_serial_group()
    if perms_ok:
        steps.append(_step("permissions_ok", "2. Rechte", True, f"Lesen und Schreiben erlaubt (Gruppe {group})."))
    else:
        fix = permission_fix_command(dev, group)
        steps.append(_step("permissions_ok", "2. Rechte", False,
                           f"Kein Lese-/Schreibzugriff auf {dev}. Der Port gehört der Gruppe {group}.",
                           fix_command=fix, group=group))
        steps.append(_step("port_free", "3. Port frei", None, "Nicht geprüft."))
        steps.append(_step("cli_handshake", "4. Flipper-Antwort", None, "Nicht geprüft."))
        result.update(steps=steps, error=f"Zugriff auf {dev} verweigert (Gruppe {group}).",
                      error_code="PERMISSION_DENIED", fix_command=fix)
        return result

    busy = [] if own else list(chosen.get("busy_by") or [])
    if busy:
        steps.append(_step("port_free", "3. Port frei", False, "Port wird gehalten von: " + ", ".join(busy)))
        steps.append(_step("cli_handshake", "4. Flipper-Antwort", None, "Nicht geprüft."))
        result.update(steps=steps, error=f"{dev} ist belegt von " + ", ".join(busy) + ". Bitte dieses Programm schließen.",
                      error_code="PORT_BUSY")
        return result
    steps.append(_step("port_free", "3. Port frei", True, "Kein anderes Programm hält den Port."))

    transport = None
    opened_here = False
    try:
        if own:
            transport = existing
        else:
            mode = "bluetooth" if chosen.get("kind") == "bluetooth" else "usb"
            transport = SerialFlipperTransport(dev, mode=mode, serial_factory=serial_factory)
            opened_here = True
        info = {}
        out = transport.cli("device_info", timeout=5.0)
        for line in out.splitlines():
            if ":" in line:
                k, _, v = line.partition(":")
                info[k.strip()] = v.strip()
        fname = info.get("hardware_name") or name
        fork = info.get("firmware_origin_fork") or info.get("firmware_origin_git") or ""
        version = info.get("firmware_version") or ""
        detail = " · ".join(x for x in (f"Flipper {fname}" if fname else "Flipper Zero", fork, version) if x)
        steps.append(_step("cli_handshake", "4. Flipper-Antwort", True, detail))
        result.update(ok=True, steps=steps, flipper_name=fname, device={
            "name": fname, "firmware": fork, "version": version, "port": dev,
            "hardware_model": info.get("hardware_model", "Flipper Zero"),
        })
        return result
    except Exception as e:
        code = getattr(e, "code", None) or classify_error(e)
        steps.append(_step("cli_handshake", "4. Flipper-Antwort", False, str(e)))
        result.update(steps=steps, error=str(e), error_code=code)
        return result
    finally:
        if opened_here and transport is not None:
            transport.close()


def classify_error(e: Exception) -> str:
    code = getattr(e, "code", None)
    if code:
        return code
    msg = str(e).lower()
    if isinstance(e, PermissionError) or "permission" in msg or "errno 13" in msg or "zugriff verweigert" in msg or "access is denied" in msg:
        return "PERMISSION_DENIED"
    if "busy" in msg or "errno 16" in msg or "belegt" in msg or "resource temporarily unavailable" in msg or "exclusively lock" in msg:
        return "PORT_BUSY"
    if "rpc-modus" in msg:
        return "RPC_MODE"
    if "zeitüberschreitung" in msg or "timeout" in msg:
        return "HANDSHAKE_TIMEOUT"
    if "nicht gefunden" in msg or "no such file" in msg or "kein flipper" in msg:
        return "NO_DEVICE"
    return "HANDSHAKE_TIMEOUT"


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
            try:
                self.ser = self.serial_factory(self.port, self.baudrate, timeout=0.15, write_timeout=2.0,
                                               dsrdtr=False, rtscts=False)
            except TypeError:
                self.ser = self.serial_factory(self.port, self.baudrate, timeout=0.15)
        except Exception as e:
            code = classify_error(e)
            raise ConnectionError_(f"Port {self.port} kann nicht geöffnet werden: {e}", code) from e
        time.sleep(0.1)
        try:
            self._sync()
        except Exception:
            self.close()
            raise

    def _drain_startup(self) -> bytes:
        """Liest den Start-/Delfin-Banner ab, ohne zu blockieren."""
        got = b""
        try:
            if hasattr(self.ser, "reset_input_buffer"):
                # erst kurz warten, damit der Banner ankommen kann
                time.sleep(0.15)
                n = getattr(self.ser, "in_waiting", 0)
                if n:
                    got += self.ser.read(n)
                self.ser.reset_input_buffer()
        except Exception:
            pass
        return got

    def _wait_prompt(self, timeout: float) -> tuple[bytes, bool]:
        buf = b""
        deadline = time.time() + timeout
        while time.time() < deadline:
            n = getattr(self.ser, "in_waiting", 0) or 1
            chunk = self.ser.read(n)
            if chunk:
                buf += chunk
                if PROMPT in buf:
                    return buf, True
            else:
                time.sleep(0.01)
        return buf, False

    @staticmethod
    def _looks_binary(data: bytes) -> bool:
        if not data:
            return False
        weird = sum(1 for b in data if b not in (9, 10, 13) and (b < 32 or b > 126))
        return weird > 0

    def _sync(self) -> None:
        # 1. Startbanner abholen
        drained = self._drain_startup()
        # 2. Ctrl+C beendet eine laufende CLI-Unteranwendung, dann neue Zeile
        self.ser.write(b"\x03\r\n")
        buf, ok = self._wait_prompt(2.5)
        if ok:
            return
        # 3. Einmal erneut Zeilenumbruch senden
        self.ser.write(b"\r\n")
        buf2, ok = self._wait_prompt(2.5)
        if ok:
            return
        seen = drained + buf + buf2
        if self._looks_binary(seen):
            raise ConnectionError_(RPC_HINT, "RPC_MODE")
        raise ConnectionError_(
            f"Flipper antwortet nicht mit dem CLI-Prompt '>: ' auf {self.port}. "
            "Kabel prüfen, Flipper kurz ab- und wieder anstecken.",
            "HANDSHAKE_TIMEOUT")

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
