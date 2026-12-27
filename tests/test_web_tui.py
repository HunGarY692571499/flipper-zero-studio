import asyncio

from fastapi.testclient import TestClient

from flipper_studio import dolphin
from flipper_studio.tui import FlipperStudioTUI, headless_demo
from flipper_studio.web_ui import app

client = TestClient(app)


def test_index_and_static():
    r = client.get("/")
    assert r.status_code == 200 and "Flipper Zero Studio" in r.text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/style.css").status_code == 200


def test_api_status_screen_input():
    st = client.get("/api/status").json()
    assert st["active_mode"] == "sandbox"
    scr = client.get("/api/screen").json()
    assert scr["width"] == 128 and len(scr["pixels"]) == 64
    assert scr["screen"] == "desktop"
    scr = client.post("/api/input", json={"key": "ok"}).json()
    assert scr["screen"] == "menu"
    assert client.post("/api/input", json={"key": "nope"}).status_code == 400


def test_api_ir_and_storage():
    r = client.post("/api/ir/preset", json={"preset": "blaupunkt_tv"}).json()
    assert r["ok"]
    sigs = client.get("/api/ir/signals").json()["signals"]
    assert any(s["name"] == "Power" for s in sigs)
    r = client.post("/api/ir/send", json={"file": "/ext/infrared/Blaupunkt_TV.ir", "signal": "Power"}).json()
    assert r["command"] == "F50A"
    entries = client.get("/api/storage", params={"path": "/ext"}).json()["entries"]
    assert any(e["name"] == "infrared" for e in entries)
    client.post("/api/storage/write", json={"path": "/ext/subghz/x.sub", "content": "Filetype: Flipper SubGhz"})
    assert client.get("/api/storage/read", params={"path": "/ext/subghz/x.sub"}).json()["text"].startswith("Filetype")
    client.post("/api/storage/delete", json={"path": "/ext/subghz/x.sub"})


def test_api_fap_flow():
    sc = client.post("/api/fap/scaffold", json={"name": "Zaehler", "template": "gui"}).json()
    assert "main.c" in sc["files"]
    run = client.post("/api/fap/run", json={"appid": sc["appid"], "source": sc["files"]["main.c"]}).json()
    assert run["screen"]["running_app"] == sc["appid"]
    assert run["screen"]["runtime"]["draw_calls"] > 3
    b = client.post("/api/fap/build", json={"appid": sc["appid"]}).json()
    assert b["validation"]["ok"]
    d = client.post("/api/fap/deploy", json={"appid": sc["appid"]}).json()
    assert d["ok"]


def test_api_modules_and_mcp():
    assert client.post("/api/nfc/read", json={}).json()["uid"]
    assert client.post("/api/subghz/scan", json={}).json()["ok"]
    assert client.post("/api/gpio", json={"action": "read", "pin": "PC0"}).json()["ok"]
    assert "esptool.py" in client.post("/api/esp32/plan", json={}).text
    tools = client.get("/api/mcp/tools").json()
    assert tools["count"] >= 23
    r = client.post("/api/mcp/call", json={"name": "flipper_status", "arguments": {}}).json()
    assert r["isError"] is False
    cfg = client.get("/api/mcp/config").json()
    assert "flipper-zero" in cfg["grok_build"]["mcpServers"]
    r = client.post("/mcp", json={"jsonrpc": "2.0", "id": 7, "method": "tools/list"}).json()
    assert len(r["result"]["tools"]) >= 23


def test_dolphin_frames_and_headless():
    frames = dolphin.all_frames()
    assert set(frames) == {"swim", "happy", "waves", "coding"}
    assert len(frames["swim"]) >= 3
    for mood, fs in frames.items():
        for f in fs:
            assert len(f.split("\n")) == 8
    assert dolphin.dolphin_frame("swim", 0) != dolphin.dolphin_frame("swim", 1)
    assert "VM-SANDBOX" in dolphin.badge("sandbox")
    snap = headless_demo()
    assert "Delfin: coding" in snap and "OLED 128x64" in snap
    braille = snap.split("OLED 128x64 (Braille) ---")[1].strip().split("\n")
    assert len(braille) == 16


def test_tui_app_runs_headless():
    async def go():
        app_ = FlipperStudioTUI()
        async with app_.run_test(size=(160, 50)) as pilot:
            await pilot.pause()
            app_.dispatch("/status")
            await pilot.pause()
    asyncio.run(go())
