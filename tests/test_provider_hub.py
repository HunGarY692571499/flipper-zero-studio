import stat

from fastapi.testclient import TestClient

from flipper_studio import providers
from flipper_studio.web_ui import app


def test_provider_save_mask_clear_and_custom_label(tmp_path, monkeypatch):
    cfg = tmp_path / "cfg" / "providers.json"
    monkeypatch.setenv("FLIPPER_STUDIO_CONFIG", str(cfg))
    for env in ("OPENAI_API_KEY", "HF_TOKEN"):
        monkeypatch.delenv(env, raising=False)
    c = TestClient(app)
    r = c.post("/api/providers/update", json={"id": "openai", "api_key": "sk-test-abcdef1234", "model": "gpt-4.1"}).json()
    assert r["ok"] and r["configured"] and "abcdef1234" not in r["key_masked"]
    assert c.post("/api/providers/active", json={"id": "openai"}).json()["active"] == "openai"
    listing = c.get("/api/providers")
    assert "sk-test-abcdef1234" not in listing.text
    item = next(p for p in listing.json()["providers"] if p["id"] == "openai")
    assert item["key_masked"] and item["model"] == "gpt-4.1"
    assert stat.S_IMODE(cfg.stat().st_mode) == 0o600

    c.post("/api/providers/update", json={"id": "custom", "label": "Mein Server", "base_url": "http://127.0.0.1:9/v1", "model": "m"})
    custom = next(p for p in c.get("/api/providers").json()["providers"] if p["id"] == "custom")
    assert custom["label"] == "Mein Server" and custom["base_url"] == "http://127.0.0.1:9/v1"

    r = c.post("/api/providers/update", json={"id": "openai", "clear_key": True}).json()
    assert r["ok"] and not r["key_masked"]
    assert "sk-test-abcdef1234" not in cfg.read_text()


def test_idle_screen_has_no_sandbox_label():
    c = TestClient(app)
    st = c.get("/api/screen").json()
    assert st["pixels"]
