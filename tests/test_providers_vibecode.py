import asyncio
import json
import os
import stat

from fastapi.testclient import TestClient

from flipper_studio import dolphin, providers, vibecoder
from flipper_studio.tui import FlipperStudioTUI, compact_braille
from flipper_studio.web_ui import app
from flipper_studio.mcp_server import TOOLS, call_tool

client = TestClient(app)


def _isolate(monkeypatch, tmp_path):
    monkeypatch.setenv("FLIPPER_STUDIO_CONFIG", str(tmp_path / "cfg" / "providers.json"))
    for key in ("XAI_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY", "HF_TOKEN",
                "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "FLIPPER_STUDIO_CUSTOM_API_KEY"):
        monkeypatch.delenv(key, raising=False)


def test_provider_config_permissions_mask_and_env(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    secret = "sk-test-secret-1234"
    providers.update_provider("xai", api_key=secret, model="grok-4")
    path = providers.config_path()
    assert path.exists()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    listed = providers.list_providers(check_ollama=False)
    blob = json.dumps(listed)
    assert secret not in blob
    xai = next(p for p in listed["providers"] if p["id"] == "xai")
    assert xai["key_masked"].endswith("1234")
    assert "..." in xai["key_masked"]
    assert xai["configured"] is True

    providers.update_provider("openai", clear_key=True)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env-openai-9876")
    listed = providers.list_providers(check_ollama=False)
    openai = next(p for p in listed["providers"] if p["id"] == "openai")
    assert openai["configured"] is True
    assert "sk-env-openai-9876" not in json.dumps(listed)
    assert openai["key_masked"].endswith("9876")


def test_request_formatting_openai_anthropic_and_cli(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    providers.update_provider("openai", api_key="sk-openai-abcd", model="gpt-4.1")
    url, headers, body = providers.build_request("openai", [{"role": "user", "content": "hi"}], "SYS")
    assert url == "https://api.openai.com/v1/chat/completions"
    assert headers["authorization"] == "Bearer sk-openai-abcd"
    payload = json.loads(body)
    assert payload["model"] == "gpt-4.1"
    assert payload["messages"][0] == {"role": "system", "content": "SYS"}

    providers.update_provider("anthropic", api_key="sk-ant-abcd", model="claude-sonnet-4-20250514")
    url, headers, body = providers.build_request("anthropic", [{"role": "user", "content": "hi"}], "SYS")
    assert url.endswith("/v1/messages")
    assert headers["x-api-key"] == "sk-ant-abcd"
    payload = json.loads(body)
    assert payload["system"] == "SYS"
    assert payload["messages"] == [{"role": "user", "content": "hi"}]

    assert providers.cli_command("opencode", "baue")[:2] == ["opencode", "run"]
    assert providers.cli_command("claude_cli", "baue")[:2] == ["claude", "-p"]
    assert providers.cli_command("codex_cli", "baue")[:2] == ["codex", "exec"]


def test_vibecoder_parser_iteration_and_preview(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    parsed = vibecoder.parse_model_output(json.dumps({
        "appid": "herz",
        "summary": "Misst.",
        "files": {
            "application.fam": "appid: herz\nname: Herz\n",
            "main.c": '#include <furi.h>\nint32_t herz_app(void* p) { UNUSED(p); return 0; }\n',
            "../evil": "nope",
        },
    }))
    assert "main.c" in parsed["files"]
    assert "../evil" not in parsed["files"]

    fenced = vibecoder.parse_model_output(
        "Kurz.\n\n**main.c**\n```c\nint32_t demo_app(void* p) { return 0; }\n```\n"
    )
    assert "main.c" in fenced["files"]

    calls = {"n": 0}

    def fake_chat(messages, system, provider):
        calls["n"] += 1
        if calls["n"] == 1:
            return {"text": json.dumps({
                "appid": "herzfrequenz",
                "summary": "Erste Version.",
                "files": {
                    "application.fam": "appid: herzfrequenz\nname: Herz\nentry_point: herzfrequenz_app\n",
                    "main.c": (
                        "#include <furi.h>\n#include <gui/gui.h>\n"
                        "static void draw_callback(Canvas* canvas, void* ctx) {\n"
                        "    canvas_draw_str(canvas, 2, 12, \"Herz 72\");\n"
                        "}\n"
                        "int32_t herzfrequenz_app(void* p) { UNUSED(p); return 0; }\n"
                    ),
                    "README.md": "# Herz\n",
                },
            })}
        joined = "\n".join(m["content"] for m in messages)
        assert "Aktuelles Projekt" in joined
        return {"text": json.dumps({
            "appid": "herzfrequenz",
            "summary": "Zweite Version mit Dashboard.",
            "files": {
                "application.fam": "App(\n    appid=\"herzfrequenz\",\n    name=\"Herz\",\n)\n",
                "main.c": (
                    "#include <furi.h>\n"
                    "static void draw_callback(Canvas* canvas, void* ctx) {\n"
                    "    canvas_draw_str(canvas, 2, 12, \"Puls 80\");\n"
                    "}\n"
                    "int32_t herzfrequenz_app(void* p) { UNUSED(p); return 0; }\n"
                ),
                "companion/dashboard.html": "<html><body>Puls</body></html>",
            },
        })}

    first = vibecoder.vibecode("Bau eine App zum Herzfrequenz messen", provider="openai", chat_fn=fake_chat)
    assert first["provider"] == "openai"
    assert first["appid"] == "herzfrequenz"
    fam = (vibecoder.project_dir("herzfrequenz") / "application.fam").read_text()
    assert "appid=" in fam and "App(" in fam
    assert first["preview"]["running_app"] == "herzfrequenz"
    second = vibecoder.vibecode(
        "Füge ein companion Web-Dashboard hinzu",
        appid="herzfrequenz",
        provider="openai",
        chat_fn=fake_chat,
    )
    assert second["iteration"] == 2
    assert second["fullstack"] is True
    assert any(f["path"] == "companion/dashboard.html" for f in second["files"])


def test_vibecoder_offline_without_provider(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    result = vibecoder.vibecode("Bau eine App zum Herzfrequenz messen mit Web-Dashboard")
    assert result["provider"] == "offline"
    assert "Kein KI-Anbieter" in result["note"]
    paths = {f["path"] for f in result["files"]}
    assert "main.c" in paths and "application.fam" in paths
    assert any(p.startswith("companion/") for p in paths)
    assert result["preview"]["running_app"]


def test_tui_natural_language_and_responsive_oled(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)

    async def go():
        app_ = FlipperStudioTUI()
        async with app_.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            route = app_.handle_input_text("Bau eine App zum Herzfrequenz messen")
            assert route == "vibe"
            assert app_.handle_input_text("/cli device_info") == "command"
            await app_.workers.wait_for_complete()
            await pilot.pause()
            text = "\n".join(str(line) for line in app_.chat.lines)
            assert "command not found" not in text
            assert "{\n" not in text
            oled = app_.query_one("#oled")
            rendered = str(oled.render())
            assert "OLED" in rendered
            for line in rendered.splitlines():
                assert len(line) <= 80
            assert app_.query_one("#cmd").display
        wide = FlipperStudioTUI()
        async with wide.run_test(size=(160, 45)) as pilot:
            await pilot.pause()
            assert wide.query_one("#side").display

    asyncio.run(go())
    frames = dolphin.all_frames()
    assert set(frames) == {"swim", "happy", "waves", "coding"}
    art = dolphin.dolphin_frame("swim", 0)
    assert any(ch in art for ch in "▀▄█")
    compact = compact_braille([[1] * 128 for _ in range(64)])
    assert max(len(line) for line in compact.splitlines()) <= 64


def test_web_provider_and_vibecode_endpoints(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    listed = client.get("/api/providers").json()
    ids = {p["id"] for p in listed["providers"]}
    assert {"xai", "openai", "openrouter", "huggingface", "google", "anthropic", "ollama", "custom",
            "opencode", "claude_cli", "codex_cli", "grok_cli"} <= ids
    saved = client.post("/api/providers/update", json={"id": "xai", "api_key": "sk-web-secret-5555", "model": "grok-3-mini"}).json()
    assert saved["ok"]
    assert "sk-web-secret-5555" not in json.dumps(saved)
    assert saved["key_masked"].endswith("5555")
    active = client.post("/api/providers/active", json={"id": "xai"}).json()
    assert active["active"] == "xai"
    tested = client.post("/api/providers/test", json={"id": "opencode"}).json()
    assert tested["id"] == "opencode"
    assert "ok" in tested and "detail" in tested

    vibe = client.post("/api/vibecode", json={"prompt": "Bau eine App zum Herzfrequenz messen"}).json()
    assert vibe["ok"]
    assert vibe["appid"]
    proj = client.get("/api/vibecode/project", params={"appid": vibe["appid"]}).json()
    assert "main.c" in proj["files"]
    names = {t["name"] for t in TOOLS}
    assert "flipper_ai_providers" in names and "flipper_ai_vibecode" in names
    tool = call_tool("flipper_ai_providers", {"action": "list"})
    assert tool["isError"] is False
    assert "sk-web-secret-5555" not in tool["content"][0]["text"]
