
import base64
import io
import zipfile

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from flipper_studio import agent_chat, mcp_server, media_studio, music_studio
from flipper_studio.web_ui import app

FENCE = chr(96) * 3


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("FLIPPER_STUDIO_CONFIG", str(tmp_path / "providers.json"))
    for env in ("HF_TOKEN", "HUGGINGFACE_API_KEY", "XAI_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY",
                "GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(env, raising=False)
    return TestClient(app)


def _png_bytes():
    img = Image.new("RGB", (320, 200), (255, 255, 255))
    for x in range(40, 280):
        for y in range(30, 170):
            img.putpixel((x, y), (0, 0, 0))
    b = io.BytesIO()
    img.save(b, "PNG")
    return b.getvalue()


def _gif_bytes():
    frames = []
    for i in range(6):
        img = Image.new("RGB", (128, 64), (255, 255, 255))
        for x in range(i * 15, i * 15 + 20):
            for y in range(20, 44):
                img.putpixel((x, y), (0, 0, 0))
        frames.append(img)
    b = io.BytesIO()
    frames[0].save(b, "GIF", save_all=True, append_images=frames[1:], duration=100, loop=0)
    return b.getvalue()


# ---------------------------------------------------------------- Grafik & Video
@pytest.mark.parametrize("scene", list(media_studio.SCENES))
def test_media_scenes_generate_animation(scene):
    r = media_studio.generate("", kind="video", scene=scene, frames=12, seed=7)
    assert r["scene"] == scene and r["frame_count"] == 12
    for fr in r["frames"]:
        assert len(fr) == 64 and all(len(row) == 128 for row in fr)
        assert set(v for row in fr for v in row) <= {0, 1}
    assert sum(sum(row) for row in r["frames"][0]) > 20
    assert media_studio.generate("", kind="video", scene=scene, frames=12, seed=7)["frames"] == r["frames"]


def test_media_prompt_detection_and_single_image():
    assert media_studio.detect_scene("Cyberpunk Delfin schwimmt durch Matrix-Regen") == "dolphin"
    assert media_studio.detect_scene("Pulsierendes Herz") == "heart"
    assert media_studio.detect_scene("Totenkopf glitcht") == "skull"
    r = media_studio.generate("Retro Raumschiff-Flug", kind="image")
    assert r["frame_count"] == 1 and r["scene"] == "spaceship"
    r = media_studio.generate("Logo mit Laufschrift \"2B\"", kind="video")
    assert r["scene"] == "banner" and 8 <= r["frame_count"] <= 24


@pytest.mark.parametrize("mode", ["floyd", "ordered", "threshold"])
def test_media_upload_image_conversion(mode):
    r = media_studio.convert_upload(_png_bytes(), "bild.png", dither_mode=mode)
    assert r["frame_count"] == 1 and r["source"] == "bild"
    fr = r["frames"][0]
    assert len(fr) == 64 and len(fr[0]) == 128
    assert fr[32][64] == 1
    assert fr[1][1] == 0
    inv = media_studio.convert_upload(_png_bytes(), "bild.png", dither_mode=mode, invert=True)
    assert inv["frames"][0][32][64] == 0


def test_media_upload_gif_and_video(tmp_path):
    r = media_studio.convert_upload(_gif_bytes(), "anim.gif", fps=8)
    assert r["source"] == "gif" and r["frame_count"] == 6
    import shutil
    import subprocess
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg fehlt")
    mp4 = tmp_path / "v.mp4"
    gif = tmp_path / "a.gif"
    gif.write_bytes(_gif_bytes())
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(gif), "-pix_fmt", "yuv420p", str(mp4)], check=True)
    v = media_studio.convert_upload(mp4.read_bytes(), "v.mp4", fps=5)
    assert v["source"] == "video" and v["frame_count"] >= 2
    with pytest.raises(media_studio.MediaError):
        media_studio.convert_upload(b"nicht ein bild", "x.png")


def test_media_bm_matches_flipper_format():
    px = [[1 if (x + y) % 3 == 0 else 0 for x in range(128)] for y in range(64)]
    bm = media_studio.to_bm(px)
    assert bm[0] == 0 and len(bm) == 1 + 16 * 64
    assert bm[1] & 1 == 1
    xbm = media_studio.to_xbm_bytes(px)
    buf = io.BytesIO()
    media_studio.pixels_to_image(px).save(buf, "XBM")
    text = buf.getvalue().decode()
    pil = bytes(int(h, 16) for h in text.split("{")[1].split("}")[0].replace("\n", "").split(",") if h.strip())
    # PIL-XBM: 1 = weiß; die Firmware invertiert beim Konvertieren -> unser XBM ist das Inverse
    assert bytes(b ^ 0xFF for b in pil) == xbm


def test_media_exports_and_upload_to_flipper(isolated_env):
    frames = media_studio.generate("herz", kind="video", frames=8)["frames"]
    header = media_studio.to_c_header(frames, "herz")
    assert "#define herz_frames 8" in header and "0x" in header
    z = zipfile.ZipFile(io.BytesIO(media_studio.animation_zip(frames, "herz", 8)))
    names = z.namelist()
    assert "dolphin/herz/meta.txt" in names and "dolphin/manifest.txt" in names
    assert sum(1 for n in names if n.endswith(".bm")) == 8
    meta = z.read("dolphin/herz/meta.txt").decode()
    assert meta.startswith("Filetype: Flipper Animation\nVersion: 1") and "Passive frames: 8" in meta
    r = media_studio.upload_to_flipper(frames, "herz", 8)
    assert r["ok"] and "/ext/dolphin/herz/frame_0.bm" in r["files"]
    listing = isolated_env.active.storage_list("/ext/dolphin/herz")
    entries = listing if isinstance(listing, list) else listing.get("entries", [])
    assert any("meta.txt" in str(e) for e in entries)
    r2 = media_studio.upload_to_flipper(frames[:1], "logo", 8, target="assets")
    assert "/ext/apps_data/flipper_studio/logo/frame_0.bm" in r2["files"]


def test_media_api(client):
    assert client.get("/api/media/scenes").json()["scenes"]
    r = client.post("/api/media/generate", json={"prompt": "Delfin Animation", "kind": "video", "frames": 10}).json()
    assert r["scene"] == "dolphin" and r["frame_count"] == 10
    c = client.post("/api/media/convert", json={"data_b64": base64.b64encode(_png_bytes()).decode(), "filename": "a.png"}).json()
    assert c["frame_count"] == 1
    bad = client.post("/api/media/convert", json={"data_b64": base64.b64encode(b"xx").decode(), "filename": "a.png"})
    assert bad.status_code == 400 and "Bild" in bad.json()["error"]
    z = client.post("/api/media/export", json={"frames": r["frames"], "format": "zip", "name": "delfin"})
    assert z.status_code == 200 and zipfile.is_zipfile(io.BytesIO(z.content))
    h = client.post("/api/media/export", json={"frames": r["frames"], "format": "xbm", "name": "delfin"})
    assert h.status_code == 200 and b"delfin_width 128" in h.content
    up = client.post("/api/media/upload_flipper", json={"frames": r["frames"], "name": "delfin"}).json()
    assert up["ok"] and len(up["files"]) == 12


# ---------------------------------------------------------------- Musik
@pytest.mark.parametrize("style", list(music_studio.STYLES))
def test_music_compose_all_styles(style):
    r = music_studio.compose("test", style=style, bars=8, seed=3)
    assert r["style"] == style
    v = music_studio.validate_fmf(r["fmf"])
    assert v["ok"], v["errors"]
    assert r["fmf"].startswith("Filetype: Flipper Music Format\nVersion: 0\nBPM: ")
    assert v["note_count"] > 8
    assert music_studio.compose("test", style=style, bars=8, seed=3)["fmf"] == r["fmf"]
    midis = [e["midi"] for e in v["events"] if e["midi"]]
    assert min(midis) >= 48 and max(midis) <= 96


def test_music_prompt_detection_bars_and_presets():
    assert music_studio.compose("komponiere cyberpunk track")["style"] == "synthwave"
    assert music_studio.compose("trauriges lofi lied")["mood"] == "melancholic"
    for bars in (4, 8, 16):
        r = music_studio.compose("retro", bars=bars)
        assert r["bars"] == bars
        beats = sum((4 / e["duration"]) * (1.5 if e["dotted"] else 1) for e in r["parsed"]["events"])
        assert abs(beats - bars * 4) <= 2.5
    for pid in music_studio.PRESETS:
        assert music_studio.preset(pid)["parsed"]["ok"]


def test_music_parser_validation():
    ok = music_studio.parse_fmf("Filetype: Flipper Music Format\nVersion: 0\nBPM: 120\nDuration: 4\nOctave: 5\nNotes: 4C5, 8E, 4.G, 4P, 8Bb5\n")
    assert ok["ok"] and ok["note_count"] == 5
    assert ok["events"][0]["freq"] == pytest.approx(523.25, abs=0.1)
    assert ok["events"][1]["note"] == "E5"
    assert ok["events"][2]["ms"] == pytest.approx(750.0)
    assert ok["events"][4]["note"] == "A#5"
    bad = music_studio.validate_fmf("Filetype: Something\nBPM: abc\nNotes: 4H5, 4C")
    assert not bad["ok"] and len(bad["errors"]) >= 2
    assert not music_studio.validate_fmf("BPM: 100")["ok"]


def test_music_api_and_save(client, isolated_env):
    opts = client.get("/api/music/options").json()
    assert len(opts["styles"]) == 8 and opts["presets"]
    r = client.post("/api/music/compose", json={"prompt": "cyberpunk", "bars": 8}).json()
    assert r["parsed"]["ok"]
    p = client.post("/api/music/compose", json={"preset": "tetris"}).json()
    assert p["parsed"]["ok"]
    assert client.post("/api/music/parse", json={"fmf": r["fmf"]}).json()["ok"]
    d = client.post("/api/music/download", json={"fmf": r["fmf"], "name": "cyber"})
    assert d.status_code == 200 and d.content.decode().startswith("Filetype: Flipper Music Format")
    assert client.post("/api/music/download", json={"fmf": "kaputt"}).status_code == 400
    s = client.post("/api/music/save", json={"fmf": r["fmf"], "name": "cyber"}).json()
    assert s["path"] == "/ext/music_player/cyber.fmf"
    pl = client.post("/api/music/save", json={"fmf": r["fmf"], "name": "cyber", "play": True}).json()
    assert pl["ok"] and "loader open" in pl["cli"] and "/ext/music_player/cyber.fmf" in pl["cli"]


# ---------------------------------------------------------------- Agent-Chat & MCP
def test_mcp_new_tools_registered():
    names = {t["name"] for t in mcp_server.TOOLS}
    assert {"generate_flipper_media", "compose_flipper_music", "flipper_media_upload", "flipper_music_save"} <= names
    assert names == set(mcp_server.HANDLERS)
    g = mcp_server.call_tool("generate_flipper_media", {"prompt": "delphin animation", "kind": "video"})
    assert not g["isError"] and g["structuredContent"]["scene"] == "dolphin"
    m = mcp_server.call_tool("compose_flipper_music", {"prompt": "cyberpunk track"})
    assert m["structuredContent"]["parsed"]["ok"]
    up = mcp_server.call_tool("flipper_media_upload", {"frames": g["structuredContent"]["frames"], "name": "mcp_anim"})
    assert up["structuredContent"]["ok"]
    sv = mcp_server.call_tool("flipper_music_save", {"fmf": m["structuredContent"]["fmf"], "name": "mcp_song"})
    assert sv["structuredContent"]["path"] == "/ext/music_player/mcp_song.fmf"


@pytest.mark.parametrize("msg,tool", [
    ("verbinde flipper", "flipper_connect"),
    ("status", "flipper_status"),
    ("akku", "flipper_device_telemetry"),
    ("blaupunkt power", "flipper_ir_send"),
    ("sd liste /ext", "flipper_storage_list"),
    ("komponiere cyberpunk track", "compose_flipper_music"),
    ("erzeuge delphin animation", "generate_flipper_media"),
])
def test_chat_local_router_executes_mcp_tools(client, msg, tool):
    agent_chat.clear()
    r = client.post("/api/chat/send", json={"message": msg, "force_local": True}).json()
    assert r["ok"] and r["engine"] == "lokaler Router"
    assert r["calls"] and r["calls"][0]["tool"] == tool and r["calls"][0]["ok"], r
    assert r["reply"]


def test_chat_list_tools_history_clear_and_save(client):
    agent_chat.clear()
    r = client.post("/api/chat/send", json={"message": "welche mcp tools gibt es", "force_local": True}).json()
    assert str(len(mcp_server.TOOLS)) + " MCP-Tools" in r["reply"]
    r = client.post("/api/chat/send", json={"message": "komponiere cyberpunk track und speichere auf flipper", "force_local": True}).json()
    assert [c["tool"] for c in r["calls"]] == ["compose_flipper_music", "flipper_music_save"]
    assert r["calls"][1]["ok"] and r["music"]
    r = client.post("/api/chat/send", json={"message": "erzeuge delfin animation und lade auf flipper", "force_local": True}).json()
    assert [c["tool"] for c in r["calls"]] == ["generate_flipper_media", "flipper_media_upload"]
    assert r["calls"][1]["ok"] and r["media"]["frame_count"] > 1
    h = client.get("/api/chat/history").json()["messages"]
    assert len(h) == 6
    assert client.post("/api/chat/clear", json={}).json()["messages"] == []
    st = client.get("/api/chat/status").json()
    assert st["tool_count"] == len(mcp_server.TOOLS)


def test_chat_ai_tool_calling(client, monkeypatch):
    from flipper_studio import providers
    agent_chat.clear()
    replies = iter([
        '{"tool": "flipper_storage_list", "arguments": {"path": "/ext"}}',
        FENCE + 'json\n{"reply": "Ich habe die SD-Karte gelesen."}\n' + FENCE,
    ])
    seen = []

    def fake_chat(messages, system="", provider=None, timeout=180.0):
        seen.append(messages[-1]["content"])
        return {"provider": "xai", "label": "xAI", "text": next(replies)}

    monkeypatch.setattr(providers, "active_provider", lambda cfg=None: "xai")
    monkeypatch.setattr(providers, "chat", fake_chat)
    r = client.post("/api/chat/send", json={"message": "Was ist auf der SD?"}).json()
    assert r["engine"] == "KI (xai)"
    assert r["calls"][0]["tool"] == "flipper_storage_list" and r["calls"][0]["ok"]
    assert r["reply"] == "Ich habe die SD-Karte gelesen."
    assert seen[1].startswith("Tool-Ergebnis flipper_storage_list")


def test_ui_contains_new_spaces(client):
    html = client.get("/").text
    for label in ("Grafik &amp; Video", "Musik", "Agent-Chat", 'id="view-media"', 'id="view-music"', 'id="view-chat"'):
        assert label in html
