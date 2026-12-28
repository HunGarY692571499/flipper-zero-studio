"""Finalisierung: Telemetrie, Screenshot (RPC), Auto-Reconnect, IR-Bibliothek, Projekte, Werkzeuge."""
import os
import time

import pytest
from fastapi.testclient import TestClient

import flipper_studio.transport as transport
from flipper_studio import actions, rpc
from flipper_studio.manager import FlipperManager, set_manager
from flipper_studio.web_ui import app
from test_connection_ir import BannerSerial, _ports


def _varint(n):
    return rpc.encode_varint(n)


def _screen_frame_message(data, orientation=0):
    frame = b"\x0a" + _varint(len(data)) + data
    if orientation:
        frame += b"\x10" + _varint(orientation)
    main = b"\x08\x01" + _varint((22 << 3) | 2) + _varint(len(frame)) + frame
    return _varint(len(main)) + main


class FlipperSerial(BannerSerial):
    """BannerSerial plus power/storage/ir rx und RPC-Screen-Stream."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.rpc = False
        self.files = {}

    def write(self, data):
        if self.rpc:
            self.written.append(data)
            msgs, _ = rpc.split_frames(data)
            for m in msgs:
                main = rpc.parse_main(m)
                if main["content_field"] == rpc.F_GUI_START_STREAM:
                    buf = bytearray(1024)
                    buf[0] = 0x01  # Pixel (0,0)
                    buf[7 * 128 + 127] = 0x80  # Pixel (127,63)
                    self.buf += _screen_frame_message(bytes(buf))
                elif main["content_field"] == rpc.F_STOP_SESSION:
                    self.rpc = False
                    self.buf += b"\r\n>: "
            return len(data)
        if data == b"start_rpc_session\r":
            self.written.append(data)
            self.rpc = True
            return len(data)
        cmd = data.decode(errors="ignore").strip()
        if cmd == "power info":
            self.written.append(data)
            self.buf += cmd.encode() + b"\r\ncharge_level                     : 87\r\ncharge_state                     : charging\r\n>: "
            return len(data)
        if cmd == "storage info /ext":
            self.written.append(data)
            self.buf += cmd.encode() + b"\r\nLabel: FLIPPER\r\nType: SD Card\r\n30536KiB total\r\n28001KiB free\r\n>: "
            return len(data)
        if cmd.startswith("storage list"):
            self.written.append(data)
            self.buf += cmd.encode() + b"\r\n\t[F] Gelernt.ir 120b\r\n\t[F] Blaupunkt_TV.ir 900b\r\n>: "
            return len(data)
        if cmd.startswith("storage read"):
            self.written.append(data)
            self.buf += (cmd.encode() + b"\r\nFiletype: IR signals file\r\nVersion: 1\r\n#\r\nname: Power\r\n"
                         b"type: parsed\r\nprotocol: NECext\r\naddress: 00 7F 00 00\r\ncommand: 0A F5 00 00\r\n>: ")
            return len(data)
        return super().write(data)

    def cli_interactive(self, command, duration=3.0):
        return "NEC, A:04 00 00 00, C:08 00 00 00\n"


@pytest.fixture(autouse=True)
def offline_provider(tmp_path, monkeypatch):
    """Kein echter KI-Anbieter in Tests (sonst Netzwerkaufrufe)."""
    monkeypatch.setenv("FLIPPER_STUDIO_CONFIG", str(tmp_path / "cfg" / "providers.json"))
    for env in ("HF_TOKEN", "XAI_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(env, raising=False)


def _hw(monkeypatch, tmp_path):
    dev = _ports(monkeypatch, tmp_path)
    import flipper_studio.manager as manager
    monkeypatch.setattr(manager, "list_serial_candidates", transport.list_serial_candidates)
    m = FlipperManager("sandbox", sd_root=tmp_path / "sd2", serial_factory=FlipperSerial)
    set_manager(m)
    c = TestClient(app)
    body = c.post("/api/connect", json={"mode": "usb", "port": dev}).json()
    assert body["hardware_connected"] is True
    return c, m, dev


def test_rpc_codec_roundtrip():
    msg = rpc.encode_main(rpc.F_GUI_START_STREAM, command_id=7)
    msgs, rest = rpc.split_frames(msg)
    assert rest == b"" and len(msgs) == 1
    parsed = rpc.parse_main(msgs[0])
    assert parsed["command_id"] == 7 and parsed["content_field"] == 20
    data = bytes([0x01] + [0] * 1022 + [0x80])
    frame_msgs, _ = rpc.split_frames(_screen_frame_message(data))
    content = rpc.parse_main(frame_msgs[0])
    raw, orient = rpc.parse_screen_frame(content["content"])
    px = rpc.frame_to_pixels(raw, orient)
    assert px[0][0] == 1 and px[63][127] == 1 and px[1][0] == 0
    assert sum(map(sum, px)) == 2


def test_rpc_split_incomplete():
    msg = rpc.encode_main(rpc.F_STOP_SESSION)
    msgs, rest = rpc.split_frames(msg[:-1])
    assert msgs == [] and rest == msg[:-1]


def test_telemetry_and_screenshot_without_device():
    c = TestClient(app)
    for path in ("/api/device/telemetry", "/api/device/screenshot"):
        r = c.get(path).json()
        assert r["ok"] is False and r["error_code"] == "NO_DEVICE"
    assert c.post("/api/device/reboot", json={"confirm": True}).json()["error_code"] == "NO_DEVICE"


def test_telemetry_screenshot_reboot_with_hardware(monkeypatch, tmp_path):
    c, m, dev = _hw(monkeypatch, tmp_path)
    t = c.get("/api/device/telemetry").json()
    assert t["ok"] and t["name"] == "H1p0k" and t["firmware"] == "Official" and t["version"] == "1.3.4"
    assert t["battery_percent"] == 87
    assert t["sd_present"] is True
    assert t["sd_total_bytes"] == 30536 * 1024 and t["sd_free_bytes"] == 28001 * 1024
    s = c.get("/api/device/screenshot").json()
    assert s["ok"] and s["source"] == "device"
    assert s["pixels"][0][0] == 1 and s["pixels"][63][127] == 1
    assert m.hardware.ser.rpc is False  # RPC-Sitzung wurde beendet
    # CLI funktioniert danach weiter
    assert c.post("/api/cli", json={"command": "device_info"}).json()["output"]
    assert c.post("/api/device/reboot", json={}).json()["ok"] is False
    r = c.post("/api/device/reboot", json={"confirm": True}).json()
    assert r["ok"] and r["rebooting"]
    st = c.get("/api/status").json()
    assert st["auto_reconnect"] is True  # Port ist noch da: Auto-Reconnect verbindet nach dem Neustart wieder


def test_ir_library_learn_save(monkeypatch, tmp_path):
    c = TestClient(app)
    lib = c.get("/api/ir/library").json()
    assert lib["presets"][0]["id"] == "blaupunkt_tv" and lib["files"] == []
    assert c.post("/api/ir/save", json={"filename": "x", "signals": [{"protocol": "NEC", "address": "04", "command": "08"}]}).json()["error_code"] == "NO_DEVICE"
    assert actions.ir_build_file([{"name": "Power", "protocol": "NECext", "address": "7F00", "command": "F50A"}]).splitlines()[5:8] == [
        "protocol: NECext", "address: 00 7F 00 00", "command: 0A F5 00 00"]

    c, m, dev = _hw(monkeypatch, tmp_path)
    lib = c.get("/api/ir/library").json()
    assert lib["hardware"] is True and "/ext/infrared/Gelernt.ir" in lib["files"]
    monkeypatch.setattr(m.hardware, "storage_read", lambda path: (
        "Filetype: IR signals file\nVersion: 1\n#\nname: Power\ntype: parsed\nprotocol: NECext\n"
        "address: 00 7F 00 00\ncommand: 0A F5 00 00\n").encode())
    f = c.get("/api/ir/file", params={"file": "/ext/infrared/Gelernt.ir"}).json()
    assert f["buttons"][0]["protocol"] == "NECext" and f["buttons"][0]["address"] == "7F00" and f["buttons"][0]["command"] == "F50A"
    written = {}
    monkeypatch.setattr(m.hardware, "storage_write", lambda path, data: written.__setitem__(path, data) or len(data))
    monkeypatch.setattr(m.hardware, "storage_mkdir", lambda path: None)
    saved = c.post("/api/ir/save", json={"filename": "Wohnzimmer", "signals": [{"name": "Power", "protocol": "NEC", "address": "04", "command": "08"}]}).json()
    assert saved["ok"] and saved["path"] == "/ext/infrared/Wohnzimmer.ir"
    assert "address: 04 00 00 00" in written["/ext/infrared/Wohnzimmer.ir"]
    bad = c.post("/api/ir/save", json={"filename": "kaputt", "content": "kein ir"})
    assert bad.status_code == 400
    up = c.post("/api/ir/save", json={"filename": "Upload.ir", "content": "Filetype: IR signals file\nVersion: 1\n#\nname: A\ntype: parsed\nprotocol: NEC\naddress: 04 00 00 00\ncommand: 08 00 00 00\n"}).json()
    assert up["ok"] and up["signals"] == ["A"]


def test_ir_receive_parses_hardware(monkeypatch, tmp_path):
    c, m, dev = _hw(monkeypatch, tmp_path)
    monkeypatch.setattr(m.hardware, "cli_interactive", lambda cmd, duration=3.0: "\nNEC, A:04 00 00 00, C:08 00 00 00\n")
    r = c.post("/api/ir/receive", json={"seconds": 1}).json()
    assert r["ok"] and r["simulated"] is False
    assert r["signals"] == [{"protocol": "NEC", "address": "04 00 00 00", "command": "08 00 00 00"}]


def test_auto_reconnect_after_unplug(monkeypatch, tmp_path):
    c, m, dev = _hw(monkeypatch, tmp_path)
    os.remove(dev)
    st = c.get("/api/status").json()
    assert st["auto_reconnect"] is True  # Port ist noch da: Auto-Reconnect verbindet nach dem Neustart wieder
    open(dev, "wb").close()
    os.chmod(dev, 0o660)
    m._last_reconnect_try = 0
    st = c.get("/api/status").json()
    assert st["hardware_connected"] is True and st["connection_lost"] is False
    # Bewusstes Trennen deaktiviert Auto-Reconnect
    c.post("/api/disconnect")
    st = c.get("/api/status").json()
    assert st["hardware_connected"] is False and st["auto_reconnect"] is False


def test_projects_rename_delete_and_export():
    c = TestClient(app)
    r = c.post("/api/agent/run", json={"prompt": "Timer App mit Countdown"}).json()
    appid = r["appid"]
    assert appid
    rn = c.post("/api/projects/rename", json={"appid": appid, "name": "Mein Timer"}).json()
    assert rn["ok"] and rn["appid"] == "mein_timer"
    projects = c.get("/api/vibecode/projects").json()["projects"]
    assert "mein_timer" in projects and appid not in projects
    proj = c.get("/api/vibecode/project", params={"appid": "mein_timer"}).json()
    assert 'appid="mein_timer"' in proj["files"]["application.fam"]
    z = c.get("/api/projects/mein_timer/export.zip")
    assert z.status_code == 200 and z.content[:2] == b"PK"
    d = c.post("/api/projects/delete", json={"appid": "mein_timer"}).json()
    assert d["ok"] and "mein_timer" not in d["projects"]
    assert c.post("/api/projects/delete", json={"appid": "mein_timer"}).status_code == 400


def test_editor_save_and_preview_reload():
    c = TestClient(app)
    appid = c.post("/api/agent/run", json={"prompt": "Herzfrequenz-App"}).json()["appid"]
    proj = c.get("/api/vibecode/project", params={"appid": appid}).json()
    src = proj["files"]["main.c"] + "\n// bearbeitet\n"
    saved = c.post("/api/vibecode/save", json={"appid": appid, "files": {"main.c": src}}).json()
    assert "// bearbeitet" in saved["files"]["main.c"]
    run = c.post("/api/fap/run", json={"appid": appid, "source": src}).json()
    assert len(run["screen"]["pixels"]) == 64


def test_build_reports_missing_ufbt():
    c = TestClient(app)
    appid = c.post("/api/agent/run", json={"prompt": "NFC Tag-Logger"}).json()["appid"]
    b = c.post("/api/fap/build", json={"appid": appid}).json()
    assert "ufbt" in b["output"]


def test_tools_endpoints_exist_and_sd_roundtrip():
    c = TestClient(app)
    assert c.post("/api/storage/mkdir", json={"path": "/ext/testordner"}).json()["created"]
    assert c.post("/api/storage/write", json={"path": "/ext/testordner/a.txt", "content": "hallo"}).json()["ok"]
    assert c.get("/api/storage/read", params={"path": "/ext/testordner/a.txt"}).json()["text"] == "hallo"
    names = [e["name"] for e in c.get("/api/storage", params={"path": "/ext/testordner"}).json()["entries"]]
    assert "a.txt" in names
    assert c.post("/api/storage/delete", json={"path": "/ext/testordner/a.txt"}).json()["deleted"]
    assert c.post("/api/nfc/write", json={"filename": "tag", "content": "Filetype: Flipper NFC device\n"}).json()["path"] == "/ext/nfc/tag.nfc"
    blocked = c.post("/api/subghz/tx", json={"key": "1A2B3C"}).json()
    assert blocked["ok"] is False and blocked["blocked"] is True
    plan = c.post("/api/esp32/plan", json={"firmware": "marauder"}).json()
    assert plan
    assert c.post("/api/gpio", json={"action": "read", "pin": "PA7"}).status_code == 200


def test_providers_save_mask_delete_custom(monkeypatch, tmp_path):
    monkeypatch.setenv("FLIPPER_STUDIO_CONFIG", str(tmp_path / "cfg"))
    c = TestClient(app)
    c.post("/api/providers/update", json={"id": "xai", "api_key": "xai-secret-123456", "model": "grok-3"})
    p = {x["id"]: x for x in c.get("/api/providers").json()["providers"]}
    assert p["xai"]["key_masked"] and "secret" not in p["xai"]["key_masked"]
    assert p["xai"]["model"] == "grok-3"
    c.post("/api/providers/update", json={"id": "xai", "clear_key": True})
    p = {x["id"]: x for x in c.get("/api/providers").json()["providers"]}
    assert not p["xai"]["key_masked"] or p["xai"]["key_source"] != "config"
    c.post("/api/providers/update", json={"id": "custom", "label": "Mein Server", "base_url": "http://127.0.0.1:9/v1", "model": "m"})
    act = c.post("/api/providers/active", json={"id": "custom"}).json()
    assert act
    t = c.post("/api/providers/test", json={"id": "openai"}).json()
    assert t["ok"] is False


def test_mcp_tools_and_config():
    c = TestClient(app)
    tools = c.get("/api/mcp/tools").json()
    assert tools["count"] >= 29
    init = c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}).json()
    assert init["result"]["serverInfo"]["name"] == "flipper-zero-studio"
    lst = c.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}).json()
    assert len(lst["result"]["tools"]) == tools["count"]
    call = c.post("/mcp", json={"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                "params": {"name": "flipper_status", "arguments": {}}}).json()
    assert "result" in call
    cfg = c.get("/api/mcp/config").json()
    assert {"grok_build", "claude_code", "cursor"} <= set(cfg)


def test_ui_contains_final_features():
    c = TestClient(app)
    html = c.get("/").text
    for marker in ("btnIrLearn", "remoteSelect", "tool-sd", "btnNfcRead", "btnSubRx", "btnEspPlan",
                   "btnScreenshot", "telemetryGrid", "btnProjectDelete", "displayMode", "autoReconnect"):
        assert marker in html, marker
    js = c.get("/static/masterclass.js").text
    assert "/api/device/screenshot" in js and "/api/projects/delete" in js


def test_offline_followup_keeps_existing_app():
    from flipper_studio import coding_agent
    r = coding_agent.run_agent("Herzfrequenz-App")
    before = coding_agent.read_files(r["appid"])["main.c"]
    coding_agent.run_agent("Mach die Schrift größer", appid=r["appid"])
    after = coding_agent.read_files(r["appid"])["main.c"]
    assert after == before
    assert "Fge" not in after


def test_snapshots_hidden_from_project_files():
    from flipper_studio import coding_agent, vibecoder
    appid = coding_agent.run_agent("Timer App mit Countdown")["appid"]
    files = vibecoder.read_project(appid)["files"]
    assert not any(name.startswith(".agent_snapshots") for name in files)
