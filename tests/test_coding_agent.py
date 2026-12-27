import json
import zipfile
from io import BytesIO

from fastapi.testclient import TestClient

from flipper_studio import coding_agent
from flipper_studio.web_ui import app

client = TestClient(app)


def _offline(monkeypatch, tmp_path):
    monkeypatch.setenv("FLIPPER_STUDIO_CONFIG", str(tmp_path / "cfg" / "providers.json"))
    for key in ("XAI_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY", "HF_TOKEN",
                "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "FLIPPER_STUDIO_CUSTOM_API_KEY"):
        monkeypatch.delenv(key, raising=False)


def test_offline_heart_rate_is_tailored(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    result = coding_agent.run_agent("Bau eine App zum Herzfrequenz messen")
    assert result["appid"] == "heart_rate_bpm"
    assert result["offline"] is True
    assert "AI Provider verbinden" in result["banner"]
    files = coding_agent.read_files("heart_rate_bpm")
    assert "BPM" in files["main.c"]
    assert "canvas_draw_line" in files["main.c"]
    assert "companion/index.html" in files
    assert "Hello World" not in files["main.c"]
    assert result["preview"]["oled_active"] is True
    assert result["preview"]["button_changed"] is True
    types = [e["type"] for e in result["events"]]
    assert "plan" in types and "tool" in types and "check" in types and "snapshot" in types


def test_agent_tool_loop_autofix(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    broken = "#include <furi.h>\nvoid nope(void) {}\n"
    fixed = (
        "#include <furi.h>\n#include <gui/gui.h>\n"
        "static void demo_draw_callback(Canvas* canvas, void* ctx) {\n"
        "    canvas_draw_str(canvas, 2, 12, \"Agent OK\");\n"
        "}\n"
        "int32_t agent_demo_app(void* p) { UNUSED(p); return 0; }\n"
    )
    fam = 'App(\n    appid="agent_demo",\n    name="Agent",\n    entry_point="agent_demo_app",\n)\n'
    script = [
        json.dumps({"plan": "Kleine GUI-App mit Draw-Callback."}),
        "\n".join([
            json.dumps({"tool": "write_file", "path": "application.fam", "content": fam}),
            json.dumps({"tool": "write_file", "path": "main.c", "content": broken}),
            json.dumps({"tool": "validate_and_preview"}),
            json.dumps({"done": True, "summary": "Erste Fassung."}),
        ]),
        json.dumps({"tool": "write_file", "path": "main.c", "content": fixed}),
    ]
    calls = {"n": 0}

    def fake(messages, system, provider):
        i = calls["n"]
        calls["n"] += 1
        return {"text": script[min(i, len(script) - 1)]}

    result = coding_agent.run_agent("Baue agent demo", appid="agent_demo", provider="openai", chat_fn=fake)
    assert result["appid"] == "agent_demo"
    assert result["fixes"] >= 1
    assert result["preview"]["ok"] is True
    assert "Agent OK" in coding_agent.read_files("agent_demo")["main.c"]
    assert any(e["type"] == "fix" for e in result["events"])
    assert any(e["type"] == "plan" for e in result["events"])


def test_snapshots_and_rollback(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    coding_agent.run_agent("Bau eine App zum Herzfrequenz messen")
    first = coding_agent.read_files("heart_rate_bpm")["main.c"]
    ws = coding_agent.Workspace("heart_rate_bpm")
    ws.write_file("main.c", first + "\n// zweite version\n")
    coding_agent.snapshot("heart_rate_bpm", "v2")
    versions = [v["version"] for v in coding_agent.list_snapshots("heart_rate_bpm")]
    assert versions == ["v1", "v2"]
    coding_agent.rollback("heart_rate_bpm", "v1")
    assert "zweite version" not in coding_agent.read_files("heart_rate_bpm")["main.c"]
    coding_agent.rollback("heart_rate_bpm", "v2")
    assert "zweite version" in coding_agent.read_files("heart_rate_bpm")["main.c"]


def test_agent_endpoints_preview_and_zip(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    run = client.post("/api/agent/run", json={"prompt": "Bau eine App zum Herzfrequenz messen"}).json()
    assert run["appid"] == "heart_rate_bpm"
    assert run["companion_preview"].endswith("/preview/index.html")
    stream = client.get("/api/agent/stream", params={"prompt": "Blaupunkt IR Fernbedienung"})
    assert stream.status_code == 200
    assert "text/event-stream" in stream.headers["content-type"]
    assert "data:" in stream.text
    assert "plan" in stream.text
    preview = client.get("/api/projects/heart_rate_bpm/preview/index.html")
    assert preview.status_code == 200
    assert "Herzfrequenz" in preview.text
    z = client.get("/api/projects/heart_rate_bpm/export.zip")
    assert z.status_code == 200
    names = zipfile.ZipFile(BytesIO(z.content)).namelist()
    assert any(n.endswith("main.c") for n in names)
    assert any(n.endswith("companion/index.html") for n in names)
    home = client.get("/").text
    assert 'id="view-studio"' in home
    assert "masterclass.js" in home
