import json
import os
import subprocess
import sys
from pathlib import Path

from flipper_studio import actions
from flipper_studio.fap_templates import TEMPLATES
from flipper_studio.mcp_server import TOOLS, handle_message

ROOT = Path(__file__).resolve().parent.parent


def rpc(method, params=None, mid=1):
    return handle_message({"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}})


def call(name, args=None):
    res = rpc("tools/call", {"name": name, "arguments": args or {}})["result"]
    data = json.loads(res["content"][0]["text"]) if not res["isError"] else res
    return res, data


def test_initialize_and_list():
    r = rpc("initialize", {"protocolVersion": "2025-06-18"})
    assert r["result"]["protocolVersion"] == "2025-06-18"
    assert r["result"]["serverInfo"]["name"] == "flipper-zero-studio"
    assert handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    tools = rpc("tools/list")["result"]["tools"]
    names = {t["name"] for t in tools}
    required = {
        "flipper_status", "flipper_connect", "flipper_cli", "flipper_storage_list", "flipper_storage_read",
        "flipper_storage_write", "flipper_storage_delete", "flipper_ir_send", "flipper_ir_receive",
        "flipper_ir_install_preset", "flipper_nfc_read", "flipper_nfc_write_file", "flipper_nfc_emulate",
        "flipper_subghz_scan", "flipper_subghz_tx", "flipper_badusb_deploy", "flipper_gpio_control",
        "flipper_esp32_flash_plan", "flipper_app_scaffold", "flipper_app_build", "flipper_app_deploy_and_run",
        "flipper_firmware_check", "flipper_screen_and_input",
    }
    assert required <= names
    assert len(TOOLS) == len(names)
    for t in tools:
        assert t["inputSchema"]["type"] == "object"


def test_unknown_method_and_tool():
    assert rpc("nope")["error"]["code"] == -32601
    assert rpc("tools/call", {"name": "flipper_nope"})["error"]["code"] == -32602


def test_core_tools(isolated_env):
    _, st = call("flipper_status")
    assert st["active_mode"] == "sandbox"
    _, c = call("flipper_connect", {"mode": "sandbox"})
    assert c["mode_label"] == "VM-SANDBOX"
    _, cli = call("flipper_cli", {"command": "device_info"})
    assert "Flipper" in cli["output"]

    call("flipper_storage_write", {"path": "/ext/nfc/a.txt", "content": "abc"})
    _, rd = call("flipper_storage_read", {"path": "/ext/nfc/a.txt"})
    assert rd["text"] == "abc"
    _, ls = call("flipper_storage_list", {"path": "/ext/nfc"})
    assert any(e["name"] == "a.txt" for e in ls["entries"])
    call("flipper_storage_delete", {"path": "/ext/nfc/a.txt"})

    _, preset = call("flipper_ir_install_preset", {"preset": "blaupunkt_tv"})
    assert preset["path"] == "/ext/infrared/Blaupunkt_TV.ir" and "Power" in preset["signals"]
    _, ir = call("flipper_ir_send", {"file": "/ext/infrared/Blaupunkt_TV.ir", "signal": "Vol_up"})
    assert ir["ok"] and ir["name"] == "Vol_up"
    _, ir2 = call("flipper_ir_send", {"protocol": "NEC", "address": "04", "command": "08"})
    assert ir2["protocol"] == "NEC"
    _, rx = call("flipper_ir_receive", {"seconds": 1})
    assert rx["ok"]

    _, nfc = call("flipper_nfc_read", {"save_as": "tag1"})
    assert nfc["uid"]
    call("flipper_nfc_write_file", {"filename": "mine", "content": "Filetype: Flipper NFC device\n"})
    _, emu = call("flipper_nfc_emulate", {"file": "/ext/nfc/mine.nfc", "seconds": 1})
    assert emu["ok"]

    _, sub = call("flipper_subghz_scan", {"frequency": 433920000, "seconds": 1})
    assert sub["signals"] and "safety" in sub
    _, tx = call("flipper_subghz_tx", {"key": "AABBCC"})
    assert tx["blocked"] is True

    _, bad = call("flipper_badusb_deploy", {"filename": "demo", "script": "REM test\n"})
    assert bad["path"] == "/ext/badusb/demo.txt"

    _, g = call("flipper_gpio_control", {"action": "set", "pin": "PA6", "value": 1})
    assert g["gpio"]["PA6"]["value"] == 1
    _, esp = call("flipper_esp32_flash_plan", {"firmware": "marauder"})
    assert "esptool" in esp["commands"]["flash_merged"]
    assert esp["executed"] is False

    _, sc = call("flipper_app_scaffold", {"name": "Blaupunkt Fernbedienung", "template": "ir_remote"})
    assert "application.fam" in sc["files"] and "furi.h" in sc["files"]["main.c"]
    appid = sc["appid"]
    _, b = call("flipper_app_build", {"appid": appid})
    assert b["validation"]["ok"], b
    _, dep = call("flipper_app_deploy_and_run", {"appid": appid})
    assert dep["ok"] and dep["screen"]["running_app"] == appid
    _, scr = call("flipper_screen_and_input", {"button": "down"})
    assert scr["screen_state"]["available"] is True
    _, back = call("flipper_screen_and_input", {"button": "back"})
    assert back["screen_state"]["running_app"] is None


def test_all_templates_scaffold_and_validate():
    for t in TEMPLATES:
        sc = actions.app_scaffold("Test " + t, t)
        b = actions.app_build(sc["appid"])
        assert b["validation"]["ok"], (t, b["validation"])
        r = actions.app_run_sandbox(sc["appid"])
        assert r["screen"]["lit_pixels"] > 50


def test_stdio_process(tmp_path):
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "flipper_status", "arguments": {}}},
    ]
    env = dict(os.environ, FLIPPER_STUDIO_SD=str(tmp_path / "sd"), FLIPPER_STUDIO_MODE="sandbox")
    proc = subprocess.run([sys.executable, "-m", "flipper_studio", "mcp"],
                          input="\n".join(json.dumps(m) for m in msgs) + "\n",
                          capture_output=True, text=True, cwd=ROOT, env=env, timeout=30)
    lines = [json.loads(l) for l in proc.stdout.splitlines() if l.strip()]
    assert [l["id"] for l in lines] == [1, 2, 3], proc.stderr
    assert len(lines[1]["result"]["tools"]) >= 23
