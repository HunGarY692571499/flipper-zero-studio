"""Lokaler Web-UI-Server (FastAPI) mit Stratum-inspiriertem Design und Flipper-VM-Sandbox."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles

from . import actions
from .manager import get_manager
from .mcp_server import TOOLS, call_tool, handle_message

STATIC = Path(__file__).resolve().parent / "static"

app = FastAPI(title="Flipper Zero Studio", version="1.0.0")


class BrowserSessionMiddleware:
    """Liest Browser-Sitzung (X-FZS-Session oder ?fzs_session=) und im Hosted-Modus
    die Anbieter-Einstellungen des Browsers (X-FZS-Providers) pro Request."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        from urllib.parse import parse_qs, urlparse
        from . import providers
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        if not providers.hosted_mode():
            allowed = {"127.0.0.1", "localhost", "::1", "testserver"}
            host_hdr = headers.get("host", "")
            host_name = host_hdr.split(":")[0].strip("[]").lower() if host_hdr else ""
            origin_hdr = headers.get("origin", "")
            origin_host = (urlparse(origin_hdr).hostname or "").lower() if origin_hdr else ""
            if (host_name and host_name not in allowed) or (origin_host and origin_host not in allowed):
                resp = JSONResponse({"ok": False, "error": "Zugriff nur lokal über 127.0.0.1 / localhost erlaubt."}, status_code=403)
                await resp(scope, receive, send)
                return
        session = headers.get("x-fzs-session", "")
        if not session:
            session = (parse_qs(scope.get("query_string", b"").decode("latin-1")).get("fzs_session") or [""])[0]
        token = providers.bind_request(session, headers.get("x-fzs-providers", ""))
        try:
            await self.app(scope, receive, send)
        finally:
            providers.reset_request(token)


app.add_middleware(BrowserSessionMiddleware)


def _chat_session(requested: str = "default") -> str:
    from . import providers
    sid = providers.current_session()
    if sid and providers.hosted_mode() and (not requested or requested == "default"):
        return "browser-" + sid
    return requested or "default"


def _err(e: Exception) -> JSONResponse:
    return JSONResponse({"ok": False, "error": f"{type(e).__name__}: {e}"}, status_code=400)


async def _body(request: Request) -> dict:
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


@app.get("/favicon.ico")
def favicon():
    from fastapi.responses import Response
    return Response(status_code=204)


def _asset_version() -> str:
    mtimes = [int(fp.stat().st_mtime) for fp in STATIC.glob("*") if fp.is_file()]
    return str(max(mtimes) if mtimes else 1)


@app.get("/")
def index():
    from fastapi.responses import HTMLResponse
    import re as _re
    v = _asset_version()
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    html = _re.sub(r'(href|src)="(static/[^"?]+\.(?:css|js|svg))"', rf'\1="\2?v={v}"', html)
    return HTMLResponse(html, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})


@app.get("/api/status")
def api_status():
    return actions.status()


@app.post("/api/connect")
async def api_connect(request: Request):
    b = await _body(request)
    mode = b.get("mode", "auto")
    try:
        if str(mode).lower() in ("sandbox", "vm", "vm-sandbox"):
            return actions.connect(mode, b.get("port"))
        return await run_in_threadpool(get_manager().connect_checked, mode, b.get("port"))
    except Exception as e:
        return _err(e)


@app.post("/api/disconnect")
def api_disconnect():
    try:
        return get_manager().disconnect()
    except Exception as e:
        return _err(e)


@app.get("/api/diagnose")
def api_diagnose(port: str | None = None):
    try:
        return get_manager().diagnose(port)
    except Exception as e:
        return _err(e)


@app.get("/api/ports")
def api_ports():
    from .transport import list_serial_candidates
    return list_serial_candidates()


@app.get("/api/screen")
def api_screen():
    st = get_manager().sandbox.screen_state()
    st["active_mode"] = get_manager().active.mode
    return st


@app.post("/api/input")
async def api_input(request: Request):
    b = await _body(request)
    try:
        get_manager().sandbox.press(b.get("key", "ok"), b.get("kind", "short"))
        return get_manager().sandbox.screen_state()
    except Exception as e:
        return _err(e)


@app.post("/api/cli")
async def api_cli(request: Request):
    b = await _body(request)
    try:
        return actions.cli(b.get("command", ""))
    except Exception as e:
        return _err(e)


@app.get("/api/log")
def api_log(limit: int = 60):
    return actions.event_log(limit)


# ---- Storage
@app.get("/api/storage")
def api_storage(path: str = "/ext"):
    try:
        return actions.storage_list(path)
    except Exception as e:
        return _err(e)


@app.get("/api/storage/read")
def api_storage_read(path: str):
    try:
        return actions.storage_read(path)
    except Exception as e:
        return _err(e)


@app.post("/api/storage/write")
async def api_storage_write(request: Request):
    b = await _body(request)
    try:
        return actions.storage_write(b["path"], b.get("content", ""), b.get("base64_content"))
    except Exception as e:
        return _err(e)


@app.post("/api/storage/delete")
async def api_storage_delete(request: Request):
    b = await _body(request)
    try:
        return actions.storage_delete(b["path"], bool(b.get("recursive", True)))
    except Exception as e:
        return _err(e)


@app.post("/api/storage/mkdir")
async def api_storage_mkdir(request: Request):
    b = await _body(request)
    try:
        return actions.storage_mkdir(b["path"])
    except Exception as e:
        return _err(e)


# ---- IR
@app.get("/api/ir/signals")
def api_ir_signals(file: str = "/ext/infrared/Blaupunkt_TV.ir"):
    try:
        return actions.ir_list_signals(file)
    except Exception as e:
        return _err(e)


@app.post("/api/ir/send")
async def api_ir_send(request: Request):
    b = await _body(request)
    try:
        return actions.ir_send(b.get("protocol"), b.get("address"), b.get("command"), b.get("file"), b.get("signal"))
    except Exception as e:
        return _err(e)


@app.get("/api/ir/blaupunkt")
def api_ir_blaupunkt():
    try:
        return actions.ir_blaupunkt_buttons()
    except Exception as e:
        return _err(e)


@app.post("/api/ir/blaupunkt-scan")
async def api_ir_blaupunkt_scan(request: Request):
    b = await _body(request)
    try:
        return await run_in_threadpool(actions.ir_blaupunkt_scan, float(b.get("spacing", 0.6)))
    except Exception as e:
        return _err(e)


@app.post("/api/ir/blaupunkt-save")
def api_ir_blaupunkt_save():
    try:
        return actions.ir_save_blaupunkt()
    except Exception as e:
        return _err(e)


@app.post("/api/ir/receive")
async def api_ir_receive(request: Request):
    b = await _body(request)
    try:
        return actions.ir_receive(float(b.get("seconds", 4)))
    except Exception as e:
        return _err(e)


@app.post("/api/ir/preset")
async def api_ir_preset(request: Request):
    b = await _body(request)
    try:
        return actions.ir_install_preset(b.get("preset", "blaupunkt_tv"), b.get("content"), b.get("filename"))
    except Exception as e:
        return _err(e)


# ---- NFC / RFID / SubGHz / GPIO / ESP32 / BadUSB
@app.post("/api/nfc/read")
async def api_nfc_read(request: Request):
    b = await _body(request)
    try:
        return actions.nfc_read(b.get("save_as"))
    except Exception as e:
        return _err(e)


@app.post("/api/nfc/emulate")
async def api_nfc_emulate(request: Request):
    b = await _body(request)
    try:
        return actions.nfc_emulate(b.get("file", ""), float(b.get("seconds", 3)))
    except Exception as e:
        return _err(e)


@app.post("/api/rfid/read")
async def api_rfid_read(request: Request):
    b = await _body(request)
    try:
        return actions.rfid_read(float(b.get("seconds", 4)))
    except Exception as e:
        return _err(e)


@app.post("/api/subghz/scan")
async def api_subghz_scan(request: Request):
    b = await _body(request)
    try:
        return actions.subghz_scan(int(b.get("frequency", 433920000)), float(b.get("seconds", 4)))
    except Exception as e:
        return _err(e)


@app.post("/api/subghz/tx")
async def api_subghz_tx(request: Request):
    b = await _body(request)
    try:
        return actions.subghz_tx(b.get("key"), int(b.get("frequency", 433920000)), int(b.get("te", 403)),
                                 int(b.get("repeat", 10)), b.get("file"), bool(b.get("confirm_legal", False)))
    except Exception as e:
        return _err(e)


@app.post("/api/badusb/deploy")
async def api_badusb(request: Request):
    b = await _body(request)
    try:
        return actions.badusb_deploy(b.get("filename", "script"), b.get("script", ""))
    except Exception as e:
        return _err(e)


@app.post("/api/gpio")
async def api_gpio(request: Request):
    b = await _body(request)
    try:
        return actions.gpio_control(b.get("action", "read"), b.get("pin", "PA7"), b.get("value"))
    except Exception as e:
        return _err(e)


@app.get("/api/gpio")
def api_gpio_state():
    m = get_manager()
    return {"gpio": m.sandbox.gpio, "mode": m.active.mode}


@app.post("/api/esp32/plan")
async def api_esp_plan(request: Request):
    b = await _body(request)
    try:
        return actions.esp32_flash_plan(b.get("firmware", "marauder"), b.get("port", "/dev/ttyUSB0"),
                                        bool(b.get("fetch_release", False)))
    except Exception as e:
        return _err(e)


@app.post("/api/esp32/uart")
async def api_esp_uart(request: Request):
    b = await _body(request)
    try:
        return actions.esp32_uart(b.get("text", ""))
    except Exception as e:
        return _err(e)


# ---- FAP Studio
@app.get("/api/fap/templates")
def api_templates():
    from .fap_templates import TEMPLATES
    return {"templates": TEMPLATES}


@app.post("/api/fap/scaffold")
async def api_scaffold(request: Request):
    b = await _body(request)
    try:
        return actions.app_scaffold(b.get("name") or b.get("prompt") or "Vibe App", b.get("template"), b.get("prompt", ""))
    except Exception as e:
        return _err(e)


@app.post("/api/fap/run")
async def api_fap_run(request: Request):
    b = await _body(request)
    try:
        return actions.app_run_sandbox(b.get("appid", "vibe_app"), b.get("source"))
    except Exception as e:
        return _err(e)


@app.post("/api/fap/build")
async def api_fap_build(request: Request):
    b = await _body(request)
    try:
        return actions.app_build(b.get("appid", "vibe_app"), b.get("source"))
    except Exception as e:
        return _err(e)


@app.post("/api/fap/deploy")
async def api_fap_deploy(request: Request):
    b = await _body(request)
    try:
        if b.get("source"):
            actions.app_build(b.get("appid", "vibe_app"), b.get("source"))
        return actions.app_deploy_and_run(b.get("appid", "vibe_app"), b.get("category"), bool(b.get("run", True)))
    except Exception as e:
        return _err(e)


@app.post("/api/firmware/check")
async def api_firmware(request: Request):
    b = await _body(request)
    try:
        return actions.firmware_check(b.get("channel", "all"), bool(b.get("download", False)))
    except Exception as e:
        return _err(e)


# ---- MCP
@app.get("/api/mcp/tools")
def api_mcp_tools():
    return {"tools": TOOLS, "count": len(TOOLS)}


@app.post("/api/mcp/call")
async def api_mcp_call(request: Request):
    b = await _body(request)
    return call_tool(b.get("name", ""), b.get("arguments") or {})


@app.get("/api/mcp/config")
def api_mcp_config():
    from .cli import mcp_config_snippets
    return mcp_config_snippets()


@app.post("/mcp")
async def mcp_http(request: Request):
    msg = await request.json()
    if isinstance(msg, list):
        return JSONResponse([r for r in (handle_message(m) for m in msg) if r is not None])
    resp = handle_message(msg)
    if resp is None:
        return JSONResponse({}, status_code=202)
    return JSONResponse(resp)



# ---- KI-Anbieter & Vibecoding
@app.get("/api/providers")
def api_providers():
    from . import providers
    return providers.list_providers()


@app.post("/api/providers/update")
async def api_providers_update(request: Request):
    from . import providers
    b = await _body(request)
    try:
        return providers.update_provider(
            b.get("id", ""),
            api_key=b.get("api_key"),
            model=b.get("model"),
            base_url=b.get("base_url"),
            clear_key=bool(b.get("clear_key", False)),
            label=b.get("label"),
        )
    except Exception as e:
        return _err(e)


@app.post("/api/providers/active")
async def api_providers_active(request: Request):
    from . import providers
    b = await _body(request)
    try:
        return providers.set_active(b.get("id", ""))
    except Exception as e:
        return _err(e)


@app.post("/api/providers/test")
async def api_providers_test(request: Request):
    from . import providers
    b = await _body(request)
    try:
        return providers.test_provider(b.get("id", ""))
    except Exception as e:
        return _err(e)


@app.get("/api/providers/models")
async def api_providers_models(id: str):
    from . import providers
    try:
        return await run_in_threadpool(providers.fetch_models, id)
    except Exception as e:
        return _err(e)


@app.post("/api/vibecode")
async def api_vibecode(request: Request):
    from . import vibecoder
    b = await _body(request)
    try:
        return vibecoder.vibecode(
            b.get("prompt", ""),
            appid=b.get("appid") or None,
            provider=b.get("provider") or None,
            preview=bool(b.get("preview", True)),
        )
    except Exception as e:
        return _err(e)


@app.get("/api/vibecode/projects")
def api_vibecode_projects():
    from . import vibecoder
    return {"projects": vibecoder.list_projects()}


@app.get("/api/vibecode/project")
def api_vibecode_project(appid: str):
    from . import vibecoder
    try:
        return vibecoder.read_project(appid)
    except Exception as e:
        return _err(e)


@app.post("/api/vibecode/save")
async def api_vibecode_save(request: Request):
    from . import vibecoder
    b = await _body(request)
    try:
        appid = b.get("appid") or ""
        files = b.get("files") or {}
        if not appid or not isinstance(files, dict):
            raise ValueError("appid und files erforderlich")
        vibecoder._write_files(appid, {str(k): str(v) for k, v in files.items()})
        return vibecoder.read_project(appid)
    except Exception as e:
        return _err(e)



# ---- Coding Agent
from fastapi.responses import Response, StreamingResponse


@app.post("/api/agent/run")
async def api_agent_run(request: Request):
    from . import coding_agent
    b = await _body(request)
    try:
        return await run_in_threadpool(coding_agent.run_agent, b.get("prompt", ""), b.get("appid") or None, b.get("provider") or None)
    except Exception as e:
        return _err(e)


@app.get("/api/agent/stream")
def api_agent_stream(prompt: str, appid: str = "", provider: str = ""):
    from . import coding_agent
    import json as _json

    def gen():
        import queue
        import threading
        q = queue.Queue()

        def on_event(ev):
            q.put(ev)

        def worker():
            try:
                result = coding_agent.run_agent(prompt, appid=appid or None, provider=provider or None, on_event=on_event)
                payload = {k: v for k, v in result.items() if k != "events"}
                q.put({"type": "result", **payload})
            except Exception as e:
                q.put({"type": "error", "text": str(e)})
            q.put(None)

        import contextvars
        ctx = contextvars.copy_context()
        threading.Thread(target=ctx.run, args=(worker,), daemon=True).start()
        while True:
            ev = q.get()
            if ev is None:
                break
            yield "data: " + _json.dumps(ev, ensure_ascii=False) + "\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/api/agent/versions")
def api_agent_versions(appid: str):
    from . import coding_agent
    return {"appid": appid, "versions": coding_agent.list_snapshots(appid)}


@app.post("/api/agent/rollback")
async def api_agent_rollback(request: Request):
    from . import coding_agent
    b = await _body(request)
    try:
        return coding_agent.rollback(b.get("appid", ""), b.get("version", ""))
    except Exception as e:
        return _err(e)


@app.get("/api/projects/{slug}/preview/{path:path}")
def api_project_preview(slug: str, path: str):
    from . import coding_agent
    target = coding_agent.serve_companion_file(slug, path or "index.html")
    if not target:
        raise HTTPException(404, "Companion-Vorschau nicht gefunden")
    return FileResponse(target)


@app.get("/api/projects/{slug}/export.zip")
def api_project_export(slug: str):
    from . import coding_agent
    data = coding_agent.export_zip(slug)
    return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{slug}.zip"'})



@app.post("/api/hardware/input")
async def api_hardware_input(request: Request):
    b = await _body(request)
    try:
        key = b.get("key", "ok")
        kind = b.get("kind", "short")
        m = get_manager()
        if m.hardware is not None and m.active is m.hardware:
            m.hardware.press(key, kind)
            return {"ok": True, "target": "hardware", "key": key}
        st = m.sandbox.press(key, kind)
        screen = m.sandbox.screen_state()
        return {"ok": True, "target": "preview", "key": key, "screen": screen}
    except Exception as e:
        return _err(e)


# ---- Gerät: Telemetrie, Screenshot, Neustart, Auto-Reconnect
@app.get("/api/device/telemetry")
def api_device_telemetry():
    try:
        return actions.device_telemetry()
    except Exception as e:
        return _err(e)


@app.get("/api/device/screenshot")
def api_device_screenshot():
    try:
        return actions.device_screenshot()
    except Exception as e:
        return _err(e)


@app.post("/api/device/reboot")
async def api_device_reboot(request: Request):
    b = await _body(request)
    try:
        return actions.device_reboot(bool(b.get("confirm", False)))
    except Exception as e:
        return _err(e)


# ---- IR-Bibliothek
@app.get("/api/ir/library")
def api_ir_library():
    try:
        return actions.ir_library()
    except Exception as e:
        return _err(e)


@app.get("/api/ir/file")
def api_ir_file(file: str):
    try:
        return actions.ir_file_buttons(file)
    except Exception as e:
        return _err(e)


@app.post("/api/ir/save")
async def api_ir_save(request: Request):
    b = await _body(request)
    try:
        sigs = b.get("signals") or []
        if not isinstance(sigs, list):
            raise ValueError("signals muss eine Liste sein")
        return actions.ir_save_signals(b.get("filename") or "Gelernt", sigs, b.get("content"))
    except Exception as e:
        return _err(e)


# ---- NFC-Datei schreiben
@app.post("/api/nfc/write")
async def api_nfc_write(request: Request):
    b = await _body(request)
    try:
        return actions.nfc_write_file(b.get("filename", "tag"), b.get("content", ""))
    except Exception as e:
        return _err(e)


# ---- Projekte verwalten
@app.post("/api/projects/delete")
async def api_project_delete(request: Request):
    from . import coding_agent
    b = await _body(request)
    try:
        return coding_agent.delete_project(b.get("appid", ""))
    except Exception as e:
        return _err(e)


@app.post("/api/projects/rename")
async def api_project_rename(request: Request):
    from . import coding_agent
    b = await _body(request)
    try:
        return coding_agent.rename_project(b.get("appid", ""), b.get("name", ""))
    except Exception as e:
        return _err(e)




# ================================================================ Neue Studios
def _download(data: bytes, filename: str, media_type: str):
    from fastapi.responses import Response
    return Response(content=data, media_type=media_type,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.get("/api/media/scenes")
def api_media_scenes():
    from . import media_studio
    return media_studio.scenes()


@app.post("/api/media/generate")
async def api_media_generate(request: Request):
    from . import media_studio
    b = await _body(request)
    try:
        return await run_in_threadpool(
            media_studio.generate, b.get("prompt", ""), b.get("kind", "auto"), b.get("scene", ""),
            b.get("frames"), b.get("seed"), bool(b.get("use_ai")), b.get("provider") or None)
    except Exception as e:
        return _err(e)


@app.post("/api/media/convert")
async def api_media_convert(request: Request):
    import base64
    from . import media_studio
    b = await _body(request)
    try:
        raw = base64.b64decode(b.get("data_b64", "") or "", validate=False)
        if len(raw) > 80 * 1024 * 1024:
            raise media_studio.MediaError("Datei ist größer als 80 MB.")
        return await run_in_threadpool(
            media_studio.convert_upload, raw, b.get("filename", ""), b.get("dither", "floyd"),
            float(b.get("contrast", 1.0) or 1.0), bool(b.get("invert")), int(b.get("fps", 8) or 8),
            int(b.get("max_frames", 32) or 32), int(b.get("threshold", 128) or 128))
    except Exception as e:
        return _err(e)


@app.post("/api/media/export")
async def api_media_export(request: Request):
    from . import media_studio
    b = await _body(request)
    try:
        frames = media_studio._check_frames(b.get("frames"))
        if b.get("invert"):
            frames = media_studio.invert_pixels(frames)
        name = media_studio.safe_name(b.get("name", "studio_anim"))
        fmt = b.get("format", "zip")
        if fmt == "xbm":
            return _download(media_studio.to_c_header(frames, name).encode(), f"{name}.h", "text/plain")
        if fmt == "bm":
            idx = max(0, min(len(frames) - 1, int(b.get("index", 0) or 0)))
            return _download(media_studio.to_bm(frames[idx]), f"frame_{idx}.bm", "application/octet-stream")
        if fmt == "png":
            idx = max(0, min(len(frames) - 1, int(b.get("index", 0) or 0)))
            import base64
            return _download(base64.b64decode(media_studio.pixels_png_b64(frames[idx], 4)), f"{name}.png", "image/png")
        return _download(media_studio.animation_zip(frames, name, int(b.get("fps", 8) or 8)),
                         f"{name}_animation.zip", "application/zip")
    except Exception as e:
        return _err(e)


@app.post("/api/media/upload_flipper")
async def api_media_upload_flipper(request: Request):
    from . import media_studio
    b = await _body(request)
    try:
        frames = media_studio._check_frames(b.get("frames"))
        if b.get("invert"):
            frames = media_studio.invert_pixels(frames)
        return await run_in_threadpool(media_studio.upload_to_flipper, frames, b.get("name", "studio_anim"),
                                       int(b.get("fps", 8) or 8), b.get("target", "dolphin"))
    except Exception as e:
        return _err(e)


@app.get("/api/music/options")
def api_music_options():
    from . import music_studio
    return music_studio.options()


@app.post("/api/music/compose")
async def api_music_compose(request: Request):
    from . import music_studio
    b = await _body(request)
    try:
        if b.get("preset"):
            return music_studio.preset(b["preset"])
        return await run_in_threadpool(
            music_studio.compose, b.get("prompt", ""), b.get("style", ""), b.get("mood", ""),
            b.get("bpm") or None, int(b.get("bars", 8) or 8), b.get("seed"), bool(b.get("use_ai")),
            b.get("provider") or None)
    except Exception as e:
        return _err(e)


@app.post("/api/music/parse")
async def api_music_parse(request: Request):
    from . import music_studio
    b = await _body(request)
    return music_studio.validate_fmf(b.get("fmf", ""))


@app.post("/api/music/download")
async def api_music_download(request: Request):
    from . import music_studio
    b = await _body(request)
    v = music_studio.validate_fmf(b.get("fmf", ""))
    if not v["ok"]:
        return JSONResponse({"ok": False, "error": "Ungültiges .fmf: " + "; ".join(v["errors"][:3])}, status_code=400)
    return _download(b.get("fmf", "").encode(), music_studio._safe(b.get("name", "flipper_track")) + ".fmf", "text/plain")


@app.post("/api/music/save")
async def api_music_save(request: Request):
    from . import music_studio
    b = await _body(request)
    try:
        fn = music_studio.play_on_flipper if b.get("play") else music_studio.save_to_flipper
        return await run_in_threadpool(fn, b.get("fmf", ""), b.get("name", "flipper_track"))
    except Exception as e:
        return _err(e)


@app.get("/api/chat/status")
def api_chat_status():
    from . import agent_chat
    return agent_chat.status()


@app.get("/api/chat/history")
def api_chat_history(session: str = "default"):
    from . import agent_chat
    return agent_chat.history(_chat_session(session))


@app.post("/api/chat/send")
async def api_chat_send(request: Request):
    from . import agent_chat
    b = await _body(request)
    try:
        r = await run_in_threadpool(agent_chat.chat, b.get("message", ""), _chat_session(b.get("session", "default")),
                                    b.get("provider") or None, bool(b.get("force_local")))
        if not r.get("ok"):
            return JSONResponse(r, status_code=400)
        return r
    except Exception as e:
        return _err(e)


@app.post("/api/chat/clear")
async def api_chat_clear(request: Request):
    from . import agent_chat
    b = await _body(request)
    return agent_chat.clear(_chat_session(b.get("session", "default")))





@app.get("/api/media/library")
def api_media_library():
    from . import media_studio
    return media_studio.list_library()


@app.get("/api/media/load")
def api_media_load(path: str):
    from . import media_studio
    try:
        return media_studio.load_from_library(path)
    except Exception as e:
        return _err(e)


@app.get("/api/music/library")
def api_music_library():
    from . import music_studio
    return music_studio.list_library()


@app.get("/api/music/load")
def api_music_load(path: str):
    from . import music_studio
    try:
        return music_studio.load_from_library(path)
    except Exception as e:
        return _err(e)


@app.get("/api/knowledge")
def api_knowledge(q: str = "", top_k: int = 6, doc_id: str = ""):
    from . import knowledge
    out = {
        "ok": True,
        "stats": knowledge.stats(),
        "documents": knowledge.list_documents(),
    }
    if q.strip():
        out["query"] = q.strip()
        out["results"] = knowledge.search(q.strip(), top_k=top_k, doc_id=doc_id or None)
    return out


@app.get("/api/knowledge/doc")
def api_knowledge_doc(id: str):
    from . import knowledge
    doc = knowledge.get_document(id)
    if not doc:
        return JSONResponse({"ok": False, "error": "Dokument nicht gefunden"}, status_code=404)
    return {"ok": True, **doc}


@app.get("/api/knowledge/system-prompt")
def api_knowledge_system_prompt():
    from . import knowledge
    return {"ok": True, "content": knowledge.load_system_prompt(), "path": "docs/SYSTEM_PROMPT_SONARIS_ENGINE.md"}


app.mount("/static", StaticFiles(directory=STATIC), name="static")


def serve(host: str = "127.0.0.1", port: int = 7337) -> None:
    import uvicorn
    uvicorn.run(app, host=host, port=port, log_level="info")
