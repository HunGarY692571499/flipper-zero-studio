"""Hosted-Modus (Hugging Face Space): API-Schlüssel, Chat und Projekte bleiben pro Browser getrennt."""
import base64
import json

from fastapi.testclient import TestClient

from flipper_studio import providers
from flipper_studio.web_ui import app


def _hdr(session, cfg=None):
    h = {"X-FZS-Session": session}
    if cfg is not None:
        h["X-FZS-Providers"] = base64.b64encode(json.dumps(cfg).encode()).decode()
    return h


def test_hosted_keys_stay_in_browser(tmp_path, monkeypatch):
    monkeypatch.setenv("FLIPPER_STUDIO_HOSTED", "1")
    monkeypatch.setenv("FLIPPER_STUDIO_CONFIG", str(tmp_path / "providers.json"))
    monkeypatch.setenv("XAI_API_KEY", "server-secret-key-123")
    c = TestClient(app)
    a = "aaaaaaaaaaaa"
    b = "bbbbbbbbbbbb"
    r = c.post("/api/providers/update", json={"id": "openai", "api_key": "sk-browser-a-9876", "model": "gpt-5"}, headers=_hdr(a))
    assert r.status_code == 200 and r.json()["storage"] == "browser"
    assert not (tmp_path / "providers.json").exists()

    cfg_a = {"active": "openai", "providers": {"openai": {"api_key": "sk-browser-a-9876", "model": "gpt-5"}}}
    pa = c.get("/api/providers", headers=_hdr(a, cfg_a)).json()
    assert pa["storage"] == "browser" and pa["active"] == "openai"
    oa = next(p for p in pa["providers"] if p["id"] == "openai")
    assert oa["configured"] and "9876" in oa["key_masked"] and "sk-browser-a" not in json.dumps(pa)

    pb = c.get("/api/providers", headers=_hdr(b)).json()
    assert pb["active"] == ""
    assert not any(p.get("configured") for p in pb["providers"] if p["kind"] != "cli")
    assert "server-secret" not in json.dumps(pb)
    assert c.get("/api/status", headers=_hdr(b)).json()["hosted"] is True


def test_hosted_chat_history_isolated(monkeypatch):
    monkeypatch.setenv("FLIPPER_STUDIO_HOSTED", "1")
    c = TestClient(app)
    a, b = "cccccccccccc", "dddddddddddd"
    r = c.post("/api/chat/send", json={"message": "status", "force_local": True}, headers=_hdr(a))
    assert r.status_code == 200
    ha = c.get("/api/chat/history", headers=_hdr(a)).json()["messages"]
    hb = c.get("/api/chat/history", headers=_hdr(b)).json()["messages"]
    assert len(ha) >= 2 and hb == []
    # Session auch per Query (für Links/iframes)
    assert c.get("/api/chat/history?fzs_session=" + a).json()["messages"] == ha


def test_local_mode_unchanged(tmp_path, monkeypatch):
    monkeypatch.delenv("FLIPPER_STUDIO_HOSTED", raising=False)
    monkeypatch.delenv("SPACE_ID", raising=False)
    monkeypatch.setenv("FLIPPER_STUDIO_CONFIG", str(tmp_path / "providers.json"))
    c = TestClient(app)
    r = c.post("/api/providers/update", json={"id": "openai", "api_key": "sk-local-1234"}, headers=_hdr("eeeeeeeeeeee"))
    assert r.json()["storage"] == "server"
    assert "sk-local-1234" in (tmp_path / "providers.json").read_text()
    assert providers.hosted_mode() is False
