import os

import pytest
from fastapi.testclient import TestClient

import flipper_studio.transport as transport
from flipper_studio.manager import FlipperManager
from flipper_studio.transport import (SerialFlipperTransport, TransportError, diagnose_connection,
                                     flipper_name_from_by_id, list_serial_candidates)
from flipper_studio.web_ui import app

BANNER = b"\r\nWelcome to Flipper Zero Command Line Interface!\r\n\r\n>: "


class BannerSerial:
    """Flipper mit Startbanner; antwortet auf Ctrl+C + Zeilenende mit Prompt."""
    instances = []

    def __init__(self, port, baudrate=230400, timeout=0.1, **kw):
        self.port = port
        self.kw = {"baudrate": baudrate, "timeout": timeout, **kw}
        self.is_open = True
        self.buf = bytearray(BANNER)
        self.written = []
        BannerSerial.instances.append(self)

    @property
    def in_waiting(self):
        return len(self.buf)

    def read(self, n=1):
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def reset_input_buffer(self):
        self.buf.clear()

    def close(self):
        self.is_open = False

    def write(self, data):
        self.written.append(data)
        if data in (b"\x03\r\n", b"\r\n", b"\r"):
            self.buf += b"\r\n>: "
            return len(data)
        cmd = data.decode().strip()
        self.buf += cmd.encode() + b"\r\n"
        if cmd == "device_info":
            self.buf += (b"hardware_model                   : Flipper Zero\r\n"
                         b"hardware_name                    : H1p0k\r\n"
                         b"firmware_origin_fork             : Official\r\n"
                         b"firmware_version                 : 1.3.4\r\n>: ")
        elif cmd.startswith("storage"):
            self.buf += b"Storage error: file/dir not exist\r\n>: "
        else:
            self.buf += b">: "
        return len(data)


class RpcSerial(BannerSerial):
    """Flipper im Protobuf-RPC-Modus: antwortet nur mit Binärdaten."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.buf = bytearray()

    def write(self, data):
        self.written.append(data)
        self.buf += bytes([0x08, 0x01, 0x1A, 0x00, 0x80, 0x02])
        return len(data)


def _ports(monkeypatch, tmp_path, mode=0o660, busy=None, group_name="uucp"):
    dev = tmp_path / "ttyACM0"
    dev.write_bytes(b"")
    os.chmod(dev, mode)

    class G:
        @staticmethod
        def glob(p):
            if p == "/dev/ttyACM*":
                return [str(dev)]
            if p == "/dev/serial/by-id/*":
                return ["/dev/serial/by-id/usb-Flipper_Devices_Inc._Flipper_H1p0k_flip_H1p0k-if00"]
            return []
    monkeypatch.setattr(transport, "glob", G)
    real = os.path.realpath
    monkeypatch.setattr(transport.os.path, "realpath", lambda p, **kw: str(dev) if "by-id" in str(p) else real(p, **kw))
    monkeypatch.setattr(transport, "_usb_ids_for", lambda d: (0x0483, 0x5740))
    monkeypatch.setattr(transport, "port_group_name", lambda d: group_name)
    monkeypatch.setattr(transport, "port_holders", lambda d: list(busy or []))
    return str(dev)


def test_flipper_name_from_by_id():
    assert flipper_name_from_by_id("usb-Flipper_Devices_Inc._Flipper_H1p0k_flip_H1p0k-if00") == "H1p0k"


def test_candidates_report_permissions_group_and_name(monkeypatch, tmp_path):
    dev = _ports(monkeypatch, tmp_path)
    p = list_serial_candidates()["usb"][0]
    assert p["port"] == dev and p["is_flipper"]
    assert p["flipper_name"] == "H1p0k"
    assert p["group"] == "uucp"
    assert p["permissions_ok"] is True
    assert p["status"] == "Bereit"
    assert p["busy_by"] == []


def test_candidates_locked_group(monkeypatch, tmp_path):
    _ports(monkeypatch, tmp_path, mode=0o000)
    if os.geteuid() == 0:
        pytest.skip("root darf alles")
    p = list_serial_candidates()["usb"][0]
    assert p["permissions_ok"] is False
    assert p["status"] == "Gesperrt (uucp)"
    assert "usermod -aG uucp" in p["fix_command"]
    assert "dialout" not in p["fix_command"]


def test_candidates_busy(monkeypatch, tmp_path):
    _ports(monkeypatch, tmp_path, busy=["qFlipper (pid 4242)"])
    p = list_serial_candidates()["usb"][0]
    assert p["busy_by"] == ["qFlipper (pid 4242)"]
    assert p["status"] == "Belegt"


def test_diagnose_no_device(monkeypatch):
    monkeypatch.setattr(transport, "list_serial_candidates",
                        lambda: {"usb": [], "bluetooth": [], "default_group": "uucp"})
    d = diagnose_connection()
    assert d["ok"] is False and d["error_code"] == "NO_DEVICE"
    assert [s["key"] for s in d["steps"]] == ["usb_detected", "permissions_ok", "port_free", "cli_handshake"]
    assert d["steps"][0]["ok"] is False


def test_diagnose_permission_denied(monkeypatch, tmp_path):
    dev = _ports(monkeypatch, tmp_path, mode=0o000)
    if os.geteuid() == 0:
        pytest.skip("root darf alles")
    d = diagnose_connection(serial_factory=BannerSerial)
    assert d["error_code"] == "PERMISSION_DENIED"
    assert d["steps"][1]["ok"] is False
    assert d["fix_command"] == (f"sudo cp {transport.repo_root()}/42-flipperzero.rules /etc/udev/rules.d/ && "
                               "sudo udevadm control --reload-rules && sudo udevadm trigger && "
                               f"sudo usermod -aG uucp \"$USER\" && sudo chmod a+rw {dev}")


def test_diagnose_port_busy(monkeypatch, tmp_path):
    _ports(monkeypatch, tmp_path, busy=["ModemManager (pid 77)"])
    d = diagnose_connection(serial_factory=BannerSerial)
    assert d["error_code"] == "PORT_BUSY"
    assert d["steps"][2]["ok"] is False
    assert "ModemManager" in d["steps"][2]["detail"]


def test_diagnose_success_handshake(monkeypatch, tmp_path):
    dev = _ports(monkeypatch, tmp_path)
    BannerSerial.instances.clear()
    d = diagnose_connection(serial_factory=BannerSerial)
    assert d["ok"] is True
    assert all(s["ok"] for s in d["steps"])
    assert d["flipper_name"] == "H1p0k"
    assert d["device"]["firmware"] == "Official" and d["device"]["version"] == "1.3.4"
    ser = BannerSerial.instances[-1]
    assert ser.written[0] == b"\x03\r\n"
    assert ser.kw["baudrate"] == 230400 and ser.kw["timeout"] == 0.15
    assert ser.kw["write_timeout"] == 2.0 and ser.kw["dsrdtr"] is False and ser.kw["rtscts"] is False
    assert ser.is_open is False
    assert d["port"] == dev


def test_sync_banner_and_ctrl_c():
    t = SerialFlipperTransport("/dev/ttyACM0", serial_factory=BannerSerial)
    assert t.ser.written[0] == b"\x03\r\n"
    info = t.device_info()
    assert info["hardware_name"] == "H1p0k"
    out = t.cli("ir tx NECext 7F00 F50A")
    assert b"ir tx NECext 7F00 F50A\r" in t.ser.written
    assert "error" not in out.lower()


def test_sync_rpc_mode_detected():
    with pytest.raises(TransportError) as ei:
        SerialFlipperTransport("/dev/ttyACM0", serial_factory=RpcSerial)
    assert getattr(ei.value, "code", None) == "RPC_MODE"
    assert "RPC-Modus" in str(ei.value) and "qFlipper" in str(ei.value)


def _no_ports(monkeypatch):
    empty = lambda: {"usb": [], "bluetooth": [], "default_group": "uucp"}
    monkeypatch.setattr(transport, "list_serial_candidates", empty)
    import flipper_studio.manager as manager
    monkeypatch.setattr(manager, "list_serial_candidates", empty)


def test_api_diagnose_connect_disconnect(monkeypatch):
    _no_ports(monkeypatch)
    c = TestClient(app)
    d = c.get("/api/diagnose").json()
    assert len(d["steps"]) == 4 and d["error_code"] == "NO_DEVICE"
    r = c.post("/api/connect", json={"mode": "usb"})
    body = r.json()
    assert r.status_code == 200
    assert body["ok"] is False and body["error_code"] == "NO_DEVICE"
    assert body["error"] and len(body["diagnostics"]["steps"]) == 4
    r = c.post("/api/disconnect").json()
    assert r["ok"] is True and r["hardware_connected"] is False


def test_api_connect_success_with_mock(monkeypatch, tmp_path):
    dev = _ports(monkeypatch, tmp_path)
    import flipper_studio.manager as manager
    monkeypatch.setattr(manager, "list_serial_candidates", list_serial_candidates)
    m = FlipperManager("sandbox", sd_root=tmp_path / "sd2", serial_factory=BannerSerial)
    manager.set_manager(m)
    c = TestClient(app)
    body = c.post("/api/connect", json={"mode": "usb", "port": dev}).json()
    assert body["ok"] is True and body["hardware_connected"] is True
    d = c.get("/api/diagnose").json()
    assert d["ok"] is True and d["hardware_connected"] is True
    r = c.post("/api/ir/send", json={"protocol": "NECext", "address": "7F00", "command": "F50A"}).json()
    assert r["ok"] is True and r["hardware"] is True
    assert r["sent"] == "ir tx NECext 7F00 F50A"
    assert b"ir tx NECext 7F00 F50A\r" in m.hardware.ser.written
    r = c.post("/api/ir/send", json={"file": "/ext/infrared/Blaupunkt_TV.ir", "signal": "Vol_up"}).json()
    assert r["ok"] is True and r["command"] == "E11E"
    monkeypatch.setattr("flipper_studio.actions.time.sleep", lambda s: None)
    scan = c.post("/api/ir/blaupunkt-scan", json={}).json()
    assert scan["ok"] is True and len(scan["results"]) == 4
    assert [x["sent"] for x in scan["results"]] == [
        "ir tx NECext 7F00 F50A", "ir tx NEC 04 08", "ir tx NECext 007F 0AF5", "ir tx RC5 00 0C"]
    assert c.post("/api/disconnect").json()["hardware_connected"] is False


def test_ir_buttons_and_honest_guard_without_hardware():
    c = TestClient(app)
    b = c.get("/api/ir/blaupunkt").json()
    names = {x["name"]: x for x in b["buttons"]}
    assert names["Power"]["cli"] == "ir tx NECext 7F00 F50A"
    assert names["Down"]["address"] == "2F10"
    assert b["hardware_connected"] is False
    r = c.post("/api/ir/send", json={"signal": "Power"}).json()
    assert r["simulated"] is True and r["hardware"] is False
    scan = c.post("/api/ir/blaupunkt-scan", json={}).json()
    assert scan["ok"] is False and scan["error_code"] == "NO_DEVICE"
    save = c.post("/api/ir/blaupunkt-save").json()
    assert save["ok"] is False and save["error_code"] == "NO_DEVICE"
