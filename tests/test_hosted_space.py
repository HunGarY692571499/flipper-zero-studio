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


def test_hosted_sandbox_sd_isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("FLIPPER_STUDIO_HOSTED", "1")
    monkeypatch.setenv("FLIPPER_STUDIO_SD", str(tmp_path / "hosted_sd"))
    c = TestClient(app)
    a, b = "session_alpha_01", "session_beta_002"
    r = c.post("/api/storage/write", json={"path": "/ext/only_a.txt", "content": "secret-a"}, headers=_hdr(a))
    assert r.status_code == 200
    la = [e["name"] for e in c.get("/api/storage?path=/ext", headers=_hdr(a)).json()["entries"]]
    lb = [e["name"] for e in c.get("/api/storage?path=/ext", headers=_hdr(b)).json()["entries"]]
    assert "only_a.txt" in la and "only_a.txt" not in lb


def test_dolphin_manifest_merge_preserves_existing():
    from flipper_studio import media_studio
    from flipper_studio.manager import get_manager
    m = get_manager()
    m.active.storage_mkdir("/ext/dolphin")
    existing = (
        "Filetype: Flipper Animation Manifest\nVersion: 1\n\nName: L1_Existing_128x64\nMin butthurt: 0\nMax butthurt: 14\nMin level: 1\nMax level: 30\nWeight: 8\n"
    )
    m.active.storage_write("/ext/dolphin/manifest.txt", existing)
    fr = [[[0] * 128 for _ in range(64)]]
    r = media_studio.upload_to_flipper(fr, name="sonaris_test", fps=6, target="dolphin")
    assert r["ok"]
    merged = m.active.storage_read("/ext/dolphin/manifest.txt").decode("utf-8")
    assert "Name: L1_Existing_128x64" in merged
    assert "Name: sonaris_test" in merged
    media_studio.upload_to_flipper(fr, name="sonaris_test", fps=6, target="dolphin")
    merged2 = m.active.storage_read("/ext/dolphin/manifest.txt").decode("utf-8")
    assert merged2.count("Name: sonaris_test") == 1


def test_media_and_music_libraries_and_cache_busting():
    c = TestClient(app)
    idx = c.get("/")
    assert idx.status_code == 200 and "no-cache" in idx.headers.get("cache-control", "")
    assert "static/sonaris.css?v=" in idx.text and "static/console.js?v=" in idx.text
    g = c.post("/api/media/generate", json={"prompt": "delphin", "kind": "image"}).json()
    up = c.post("/api/media/upload_flipper", json={"frames": g["frames"], "name": "lib_demo", "fps": 1, "target": "dolphin"}).json()
    assert up["ok"]
    mlib = c.get("/api/media/library").json()
    assert any(it["name"] == "lib_demo" for it in mlib["items"])
    mload = c.get("/api/media/load?path=/ext/dolphin/lib_demo").json()
    assert mload["ok"] and mload["frame_count"] == 1
    m = c.post("/api/music/compose", json={"preset": "startup"}).json()
    sv = c.post("/api/music/save", json={"fmf": m["fmf"], "name": "lib_song"}).json()
    assert sv["ok"]
    flib = c.get("/api/music/library").json()
    assert any(it["name"] == "lib_song" for it in flib["items"])
    fload = c.get("/api/music/load?path=/ext/music_player/lib_song.fmf").json()
    assert fload["ok"] and fload["parsed"]["ok"]


def test_local_server_rejects_foreign_origin_and_host(monkeypatch):
    monkeypatch.delenv("FLIPPER_STUDIO_HOSTED", raising=False)
    monkeypatch.delenv("SPACE_ID", raising=False)
    c = TestClient(app)
    assert c.get("/api/status", headers={"Origin": "https://evil.example"}).status_code == 403
    assert c.get("/api/status", headers={"Host": "evil.example:7337"}).status_code == 403
    assert c.get("/api/status", headers={"Origin": "http://127.0.0.1:7337"}).status_code == 200
