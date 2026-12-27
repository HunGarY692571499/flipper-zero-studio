import pytest

import flipper_studio.transport as transport
from flipper_studio.manager import FlipperManager
from flipper_studio.transport import SerialFlipperTransport, TransportError, list_serial_candidates


class FakeSerial:
    """Simuliert einen Flipper-CLI-Port mit Echo und Prompt '>: '."""

    def __init__(self, port, baudrate=230400, timeout=0.1):
        self.port = port
        self.baudrate = baudrate
        self.is_open = True
        self.buf = bytearray()
        self.written = []
        self.files = {"/ext/infrared/a.ir": b"Filetype: IR signals file\nVersion: 1\n"}
        self.pending_chunk = None

    @property
    def in_waiting(self):
        return len(self.buf)

    def read(self, n=1):
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def reset_input_buffer(self):
        pass

    def close(self):
        self.is_open = False

    def write(self, data: bytes):
        self.written.append(data)
        if self.pending_chunk is not None:
            path, size = self.pending_chunk
            self.files[path] = self.files.get(path, b"") + data[:size]
            self.pending_chunk = None
            self.buf += b"\r\n>: "
            return len(data)
        if data in (b"\r", b"\x03"):
            self.buf += b"\r\n>: "
            return len(data)
        cmd = data.decode().strip()
        self.buf += cmd.encode() + b"\r\n"
        if cmd == "device_info":
            self.buf += b"hardware_model                   : Flipper Zero\r\nfirmware_version                 : 1.0.0\r\n>: "
        elif cmd.startswith("storage list"):
            self.buf += b"\t[D] infrared\r\n\t[F] a.ir 31b\r\n>: "
        elif cmd.startswith("storage read_chunks"):
            path = cmd.split()[2]
            content = self.files[path]
            self.buf += f"Size: {len(content)}\r\n".encode() + content + b"\r\n>: "
        elif cmd.startswith("storage write_chunk"):
            _, _, path, size = cmd.split()
            self.pending_chunk = (path, int(size))
        elif cmd.startswith("storage remove"):
            self.files.pop(cmd.split()[2], None)
            self.buf += b">: "
        elif cmd == "loader info":
            self.buf += b"No application is running\r\n>: "
        else:
            self.buf += b">: "
        return len(data)


def test_cli_echo_and_prompt_parsing():
    t = SerialFlipperTransport("/dev/ttyACM0", serial_factory=FakeSerial)
    out = t.cli("device_info")
    assert "hardware_model" in out and "Flipper Zero" in out
    assert "device_info" not in out
    assert t.ser.written[-1] == b"device_info\r"


def test_storage_list_parsing():
    t = SerialFlipperTransport("/dev/ttyACM0", serial_factory=FakeSerial)
    items = t.storage_list("/ext")
    assert {"name": "infrared", "type": "dir", "size": 0} in items
    assert {"name": "a.ir", "type": "file", "size": 31} in items


def test_binary_read_and_chunk_write():
    t = SerialFlipperTransport("/dev/ttyACM0", serial_factory=FakeSerial)
    data = t.storage_read("/ext/infrared/a.ir")
    assert data.startswith(b"Filetype: IR signals file")
    payload = bytes(range(256)) * 3  # 768 Bytes -> 2 Chunks
    n = t.storage_write("/ext/apps/x.fap", payload)
    assert n == 768
    assert t.ser.files["/ext/apps/x.fap"] == payload
    chunks = [w for w in t.ser.written if w.startswith(b"storage write_chunk")]
    assert chunks == [b"storage write_chunk /ext/apps/x.fap 512\r", b"storage write_chunk /ext/apps/x.fap 256\r"]


def test_input_sequence():
    t = SerialFlipperTransport("/dev/ttyACM0", serial_factory=FakeSerial)
    t.press("ok")
    sent = [w for w in t.ser.written if w.startswith(b"input")]
    assert sent == [b"input send ok press\r", b"input send ok short\r", b"input send ok release\r"]
    st = t.screen_state()
    assert st["available"] is False and st["mode_label"] == "USB"


def _fake_glob(monkeypatch):
    class G:
        @staticmethod
        def glob(p):
            if "ttyACM" in p:
                return ["/dev/ttyACM0", "/dev/ttyACM1"]
            if "rfcomm" in p:
                return ["/dev/rfcomm0"]
            return []
    monkeypatch.setattr(transport, "glob", G)
    monkeypatch.setattr(transport, "_usb_ids_for", lambda dev: (0x0483, 0x5740) if dev.endswith("1") else (0x1234, 0x0001))


def test_autodetect(monkeypatch, tmp_path):
    _fake_glob(monkeypatch)
    c = list_serial_candidates()
    assert [u["is_flipper"] for u in c["usb"]] == [False, True]
    assert c["bluetooth"][0]["port"] == "/dev/rfcomm0"

    import flipper_studio.manager as manager
    monkeypatch.setattr(manager, "list_serial_candidates", lambda: c)
    m = FlipperManager("auto", sd_root=tmp_path / "sd", serial_factory=FakeSerial)
    assert m.active.mode == "usb"
    assert m.hardware.port == "/dev/ttyACM1"
    assert m.status()["hardware_connected"] is True
    m.connect("sandbox")
    assert m.is_sandbox


def test_auto_falls_back_to_sandbox(monkeypatch, tmp_path):
    import flipper_studio.manager as manager
    monkeypatch.setattr(manager, "list_serial_candidates", lambda: {"usb": [], "bluetooth": []})
    m = FlipperManager("auto", sd_root=tmp_path / "sd", serial_factory=FakeSerial)
    assert m.is_sandbox
    with pytest.raises(TransportError):
        m.connect("usb")
