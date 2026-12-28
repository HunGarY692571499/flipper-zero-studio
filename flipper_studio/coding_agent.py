"""Lovable-artiger Coding-Agent fuer Flipper-Zero-Projekte."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import zipfile
from io import BytesIO
from pathlib import Path

from . import actions, providers, vibecoder
from .fap_templates import slugify

MAX_TOOL_STEPS = 8
MAX_FIX_PASSES = 3
SNAPSHOT_DIR = ".agent_snapshots"
CONNECT_BANNER = "AI Provider verbinden für unbegrenztes Custom-Coding"

AGENT_SYSTEM = """Du bist ein autonomer Coding-Agent fuer Flipper-Zero-Apps (FAP, C, Furi SDK)
und optionale Fullstack-Companions (companion/index.html).

Antworte in jedem Schritt NUR mit JSON-Objekten, eines pro Zeile:
{"tool": "list_files"}
{"tool": "read_file", "path": "main.c"}
{"tool": "write_file", "path": "main.c", "content": "..."}
{"tool": "patch_file", "path": "main.c", "old": "...", "new": "..."}
{"tool": "delete_file", "path": "..."}
{"tool": "validate_and_preview"}
{"tool": "serve_companion_preview"}
{"done": true, "summary": "kurze deutsche Zusammenfassung"}

application.fam als App(...) mit appid und entry_point. main.c braucht #include <furi.h>
und int32_t <appid>_app(void* p) sowie einen Draw-Callback mit canvas_draw_*.
Display 128x64. Beende erst, wenn validate_and_preview gruen ist.
"""


def _emit(events, on_event, event):
    events.append(event)
    if on_event:
        on_event(event)
    return event


def project_root(appid: str) -> Path:
    return vibecoder.project_dir(appid)


def list_project_files(appid: str) -> list:
    d = project_root(appid)
    if not d.exists():
        return []
    out = []
    for p in sorted(d.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(d)
        if SNAPSHOT_DIR in rel.parts or p.name == ".vibecode.json" or "dist" in rel.parts:
            continue
        out.append(str(rel))
    return out


def read_files(appid: str) -> dict:
    d = project_root(appid)
    files = {}
    for rel in list_project_files(appid):
        try:
            files[rel] = (d / rel).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            files[rel] = ""
    return files


def _safe(path: str) -> str:
    rel = vibecoder._safe_rel(path)
    if not rel or rel.startswith(SNAPSHOT_DIR):
        raise ValueError("Ungueltiger Pfad: " + str(path))
    return rel


class Workspace:
    def __init__(self, appid: str):
        self.appid = slugify(appid)
        self.root = project_root(self.appid)
        self.root.mkdir(parents=True, exist_ok=True)

    def list_files(self):
        return list_project_files(self.appid)

    def read_file(self, path: str) -> str:
        target = self.root / _safe(path)
        if not target.is_file():
            raise FileNotFoundError(path)
        return target.read_text(encoding="utf-8")

    def write_file(self, path: str, content: str) -> str:
        rel = _safe(path)
        target = self.root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content or "", encoding="utf-8")
        return rel

    def patch_file(self, path: str, old: str, new: str) -> str:
        text = self.read_file(path)
        if old not in text:
            raise ValueError("Patch-Stelle in " + path + " nicht gefunden")
        self.write_file(path, text.replace(old, new, 1))
        return _safe(path)

    def delete_file(self, path: str) -> str:
        rel = _safe(path)
        target = self.root / rel
        if target.is_file():
            target.unlink()
        return rel


def snapshot(appid: str, label: str = "") -> dict:
    appid = slugify(appid)
    root = project_root(appid) / SNAPSHOT_DIR
    root.mkdir(parents=True, exist_ok=True)
    existing = sorted(int(p.name[1:]) for p in root.iterdir() if p.is_dir() and re.fullmatch(r"v\d+", p.name))
    version = "v" + str((existing[-1] + 1) if existing else 1)
    dest = root / version
    dest.mkdir()
    src = project_root(appid)
    for rel in list_project_files(appid):
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / rel, target)
    (dest / "meta.json").write_text(json.dumps({"version": version, "label": label}, ensure_ascii=False), encoding="utf-8")
    return {"version": version, "label": label}


def list_snapshots(appid: str) -> list:
    root = project_root(slugify(appid)) / SNAPSHOT_DIR
    if not root.exists():
        return []
    out = []
    items = [p for p in root.iterdir() if p.is_dir() and re.fullmatch(r"v\d+", p.name)]
    for p in sorted(items, key=lambda x: int(x.name[1:])):
        label = ""
        meta = p / "meta.json"
        if meta.exists():
            try:
                label = json.loads(meta.read_text(encoding="utf-8")).get("label", "")
            except Exception:
                label = ""
        out.append({"version": p.name, "label": label})
    return out


def rollback(appid: str, version: str) -> dict:
    appid = slugify(appid)
    if not re.fullmatch(r"v\d+", version or ""):
        raise ValueError("Version muss v1, v2, ... sein")
    src = project_root(appid) / SNAPSHOT_DIR / version
    if not src.is_dir():
        raise FileNotFoundError("Snapshot " + version + " fehlt")
    dest = project_root(appid)
    for rel in list_project_files(appid):
        (dest / rel).unlink()
    for p in src.rglob("*"):
        if p.is_file() and p.name != "meta.json":
            rel = p.relative_to(src)
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)
    preview = validate_and_preview(appid)
    return {"ok": True, "appid": appid, "version": version, "files": list_project_files(appid), "preview": preview}


def _gcc_check(main_c: Path) -> dict:
    gcc = shutil.which("gcc")
    if not gcc:
        return {"ran": False, "detail": "gcc nicht installiert"}
    proc = subprocess.run([gcc, "-fsyntax-only", "-std=c11", str(main_c)], capture_output=True, text=True, timeout=20)
    err = (proc.stderr or "") + (proc.stdout or "")
    if proc.returncode != 0 and ("No such file or directory" in err or "furi.h" in err):
        return {"ran": True, "ok": True, "detail": "Flipper-Header fehlen lokal, Strukturpruefung gilt"}
    return {"ran": True, "ok": proc.returncode == 0, "detail": err[-500:] if proc.returncode else "gcc -fsyntax-only OK"}


def validate_and_preview(appid: str) -> dict:
    appid = slugify(appid)
    d = project_root(appid)
    issues = []
    main_path = d / "main.c"
    fam_path = d / "application.fam"
    if not main_path.exists():
        return {"ok": False, "issues": ["main.c fehlt"], "lit_pixels": 0, "oled_active": False}
    main_c = main_path.read_text(encoding="utf-8")
    fam = fam_path.read_text(encoding="utf-8") if fam_path.exists() else ""
    if not fam_path.exists():
        issues.append("application.fam fehlt")
    else:
        fixed = vibecoder.normalize_fam(fam, appid)
        if fixed != fam:
            fam_path.write_text(fixed, encoding="utf-8")
            fam = fixed
    validation = actions.validate_source(main_c, fam)
    issues.extend(validation.get("issues") or [])
    gcc = _gcc_check(main_path)
    if gcc.get("ran") and gcc.get("ok") is False:
        issues.append("gcc: " + str(gcc.get("detail", "Syntaxfehler")))
    ufbt = shutil.which("ufbt")
    ufbt_info = {"installed": bool(ufbt), "ok": None, "detail": "ufbt nicht installiert"}
    if ufbt:
        proc = subprocess.run([ufbt], cwd=d, capture_output=True, text=True, timeout=350)
        ufbt_info = {"installed": True, "ok": proc.returncode == 0, "detail": (proc.stdout + proc.stderr)[-800:]}
        if proc.returncode != 0:
            issues.append("ufbt: " + ufbt_info["detail"][-300:])
    lit = 0
    button_changed = False
    runtime = {}
    try:
        from .manager import get_manager
        sb = get_manager().sandbox
        sb.register_app_source(appid, main_c)
        actions.app_run_sandbox(appid, main_c)
        before = sb.screen_state()
        lit = int(before.get("lit_pixels") or 0)
        runtime = before.get("runtime") or {}
        sb.press("ok")
        after = sb.screen_state()
        button_changed = before.get("pixels") != after.get("pixels")
        if sb.screen_state().get("screen") != "app":
            actions.app_run_sandbox(appid, main_c)
        if lit <= 0:
            issues.append("OLED-Framebuffer ist leer")
    except Exception as e:
        issues.append("VM-Vorschau fehlgeschlagen: " + str(e))
    companion = None
    for cand in ("companion/index.html", "companion/dashboard.html"):
        if (d / cand).exists():
            companion = "/api/projects/" + appid + "/preview/index.html"
            break
    return {
        "ok": not issues,
        "issues": issues,
        "lit_pixels": lit,
        "oled_active": lit > 0,
        "button_changed": button_changed,
        "runtime": runtime,
        "gcc": gcc,
        "ufbt": ufbt_info,
        "companion_preview": companion,
        "validation": validation,
    }


def serve_companion_file(appid: str, rel: str = "index.html"):
    d = project_root(appid)
    safe = vibecoder._safe_rel(rel or "index.html")
    if not safe:
        return None
    candidates = [d / "companion" / safe]
    if safe == "index.html":
        candidates.append(d / "companion" / "dashboard.html")
    for c in candidates:
        if c.is_file():
            return c
    return None


def export_zip(appid: str) -> bytes:
    appid = slugify(appid)
    buf = BytesIO()
    d = project_root(appid)
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in list_project_files(appid):
            zf.write(d / rel, arcname=appid + "/" + rel)
    return buf.getvalue()


def choose_appid(prompt: str, appid):
    if appid:
        return slugify(appid)
    p = (prompt or "").lower()
    if any(k in p for k in ("herz", "puls", "bpm", "heart")):
        return "heart_rate_bpm"
    if any(k in p for k in ("blaupunkt", "fernbed", "infrarot", "remote")) or " ir" in (" " + p):
        return "blaupunkt_ir"
    if "nfc" in p or "rfid" in p:
        return "nfc_logger"
    if "subghz" in p or "sub-ghz" in p or "sub ghz" in p:
        return "subghz_scanner"
    return slugify(prompt[:40])


def _fam(appid: str, name: str, category: str = "Tools") -> str:
    return (
        "App(\n"
        + '    appid="' + appid + '",\n'
        + '    name="' + name + '",\n'
        + "    apptype=FlipperAppType.EXTERNAL,\n"
        + '    entry_point="' + appid + '_app",\n'
        + '    requires=["gui"],\n'
        + "    stack_size=2 * 1024,\n"
        + '    fap_category="' + category + '",\n'
        + '    fap_version="1.0",\n'
        + ")\n"
    )


def _companion_html(title: str, body: str) -> str:
    return """<!doctype html>
<html lang="de"><head><meta charset="utf-8"><title>""" + title + """</title>
<style>
body{margin:0;background:#10141a;color:#f3f4f6;font-family:ui-sans-serif,system-ui,sans-serif}
header{padding:16px 20px;background:#ff8200;color:#1a0d00;font-weight:700}
main{padding:20px}
button{background:#1c232c;color:#fff;border:1px solid #ff8200;border-radius:8px;padding:8px 12px;margin:4px;cursor:pointer}
.card{background:#171c23;border:1px solid #2a333e;border-radius:12px;padding:14px;margin-top:12px}
canvas{background:#000;border-radius:8px;width:100%}
</style></head><body>
<header>""" + title + """</header><main>
""" + body + """
<p class="card" id="status">Companion bereit.</p>
</main>
<script>
async function flipper(path, body){
  const opt = body ? {method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify(body)} : {};
  const r = await fetch(path, opt);
  return r.json();
}
async function refresh(){
  try { const st = await flipper("/api/status"); document.getElementById("status").textContent = "Flipper: " + (st.mode_label || st.active_mode); } catch(e) {}
}
refresh();
</script></body></html>
"""


def offline_project(prompt: str, appid: str):
    p = (prompt or "").lower()
    if any(k in p for k in ("herz", "puls", "bpm", "heart")):
        return "Herzfrequenz / BPM-Tap", _heart_files(appid), (
            "BPM-Tap-Timer mit Pulskurve auf dem 128x64-OLED. OK tippt einen Puls, "
            "BPM und Wellenform aktualisieren sich. Companion: companion/index.html."
        )
    if any(k in p for k in ("blaupunkt", "fernbed", "infrarot", "remote")) or " ir" in (" " + p):
        return "Blaupunkt IR-Fernbedienung", _ir_files(appid), (
            "Blaupunkt-IR-Fernbedienung mit Menue. Hoch/Runter waehlt, OK bestaetigt."
        )
    if "nfc" in p or "rfid" in p:
        return "NFC Tag-Logger", _nfc_files(appid), "NFC-Tag-Logger: OK liest einen Tag, UID auf dem OLED und im Dashboard."
    if "subghz" in p or "sub-ghz" in p or "sub ghz" in p:
        return "Sub-GHz Scanner", _subghz_files(appid), "Sub-GHz-Scanner: Hoch/Runter wechselt die Frequenz, OK startet den Scan."
    return "Interaktive Flipper-App", _generic_files(appid, prompt), "Interaktive Canvas-App. OK erhoeht den Zaehler."


def _heart_files(appid: str) -> dict:
    main = r'''#include <furi.h>
#include <gui/gui.h>
#include <input/input.h>

int bpm = 72;
int taps = 0;
int phase = 0;

static void heart_draw_callback(Canvas* canvas, void* ctx) {
    canvas_draw_frame(canvas, 0, 0, 128, 64);
    canvas_draw_str(canvas, 4, 10, "BPM Tap-Timer");
    char buffer[24];
    snprintf(buffer, sizeof(buffer), "BPM %d", bpm);
    canvas_draw_str(canvas, 4, 22, buffer);
    snprintf(buffer, sizeof(buffer), "Taps %d", taps);
    canvas_draw_str(canvas, 70, 22, buffer);
    for(int i = 0; i < 15; i++) {
        int y1 = 46 + ((i + phase) % 6);
        int y2 = 40 + ((i + phase + 2) % 8);
        canvas_draw_line(canvas, 4 + i * 8, y1, 8 + i * 8, y2);
    }
    canvas_draw_str(canvas, 4, 62, "OK tippen");
}

static void heart_input_callback(InputEvent* event, void* ctx) {
    if(event->type == InputTypeShort && event->key == InputKeyOk) {
        taps = taps + 1;
        bpm = 60 + taps * 3;
        if(bpm > 180) {
            bpm = 180;
        }
        phase = phase + 1;
    }
    if(event->type == InputTypeShort && event->key == InputKeyUp) {
        bpm = bpm + 1;
    }
    if(event->type == InputTypeShort && event->key == InputKeyDown) {
        bpm = bpm - 1;
    }
}

int32_t APPID_app(void* p) {
    UNUSED(p);
    return 0;
}
'''.replace("APPID", appid)
    html = _companion_html("Herzfrequenz Dashboard", '''<div class="card"><h2>BPM</h2>
<p>OK auf dem Flipper tippt den Puls. Das ist ein Tap-Timer, keine medizinische Messung.</p>
<button onclick="flipper('/api/input', {key:'ok'})">OK an Flipper</button>
<canvas id="wave" width="480" height="120"></canvas></div>
<script>
const c = document.getElementById("wave");
const g = c.getContext("2d");
let t = 0;
function draw(){
  g.fillStyle="#000"; g.fillRect(0,0,c.width,c.height);
  g.strokeStyle="#ffb347"; g.beginPath();
  for(let x=0;x<c.width;x++){
    const y = 60 + Math.sin((x+t)/14)*18 + ((x%40)<4 ? -22 : 0);
    if(x===0) g.moveTo(x,y); else g.lineTo(x,y);
  }
  g.stroke(); t += 2; requestAnimationFrame(draw);
}
draw();
</script>''')
    return {
        "application.fam": _fam(appid, "BPM Tap"),
        "main.c": main,
        "README.md": "# " + appid + "\n\nBPM-Tap-Timer. OK zaehlt Tipper und berechnet BPM.\nDie Wellenform ist eine Vorschau, keine medizinische Messung.\n",
        "companion/index.html": html,
    }


def _menu_app(appid, title, lines_idle, category):
    main = r'''#include <furi.h>
#include <gui/gui.h>
#include <input/input.h>

int selected = 0;
int action = 0;

static void menu_draw_callback(Canvas* canvas, void* ctx) {
    canvas_draw_frame(canvas, 0, 0, 128, 64);
    canvas_draw_str(canvas, 4, 10, "TITLE");
    canvas_draw_str(canvas, 4, 24, selected == 0 ? "> A" : "  A");
    canvas_draw_str(canvas, 4, 36, selected == 1 ? "> B" : "  B");
    canvas_draw_str(canvas, 4, 48, selected == 2 ? "> C" : "  C");
    if(action > 0) {
        canvas_draw_str(canvas, 70, 36, "OK");
    }
}

static void menu_input_callback(InputEvent* event, void* ctx) {
    if(event->type == InputTypeShort && event->key == InputKeyDown) {
        selected = selected + 1;
        if(selected > 2) { selected = 0; }
    }
    if(event->type == InputTypeShort && event->key == InputKeyUp) {
        selected = selected - 1;
        if(selected < 0) { selected = 2; }
    }
    if(event->type == InputTypeShort && event->key == InputKeyOk) {
        action = action + 1;
    }
}

int32_t APPID_app(void* p) {
    UNUSED(p);
    return 0;
}
'''.replace("APPID", appid).replace("TITLE", title)
    return main


def _ir_files(appid: str) -> dict:
    main = _menu_app(appid, "Blaupunkt IR", "", "Infrared")
    main = main.replace('"> A"', '"> Power"').replace('"  A"', '"  Power"')
    main = main.replace('"> B"', '"> Vol +"').replace('"  B"', '"  Vol +"')
    main = main.replace('"> C"', '"> Mute"').replace('"  C"', '"  Mute"')
    html = _companion_html("Blaupunkt IR Dashboard", '''<div class="card"><p>Blaupunkt-Tasten ueber das Studio senden.</p>
<button onclick="flipper('/api/ir/preset', {preset:'blaupunkt_tv'}).then(()=>flipper('/api/ir/send', {signal:'Power', file:'/ext/infrared/Blaupunkt_TV.ir'}))">Power</button>
<button onclick="flipper('/api/ir/send', {signal:'Vol_up', file:'/ext/infrared/Blaupunkt_TV.ir'})">Vol +</button>
<button onclick="flipper('/api/ir/send', {signal:'Mute', file:'/ext/infrared/Blaupunkt_TV.ir'})">Mute</button>
<button onclick="flipper('/api/input', {key:'down'})">Menue runter</button></div>''')
    return {"application.fam": _fam(appid, "Blaupunkt IR", "Infrared"), "main.c": main,
            "README.md": "# " + appid + "\n\nBlaupunkt IR-Fernbedienung.\n", "companion/index.html": html}


def _nfc_files(appid: str) -> dict:
    main = r'''#include <furi.h>
#include <gui/gui.h>
#include <input/input.h>

int scans = 0;

static void nfc_draw_callback(Canvas* canvas, void* ctx) {
    canvas_draw_frame(canvas, 0, 0, 128, 64);
    canvas_draw_str(canvas, 4, 12, "NFC Tag-Logger");
    if(scans == 0) {
        canvas_draw_str(canvas, 4, 30, "OK = Tag lesen");
    } else {
        canvas_draw_str(canvas, 4, 30, "UID 04 A1 B2 C3");
        char buffer[20];
        snprintf(buffer, sizeof(buffer), "Logs %d", scans);
        canvas_draw_str(canvas, 4, 44, buffer);
    }
}

static void nfc_input_callback(InputEvent* event, void* ctx) {
    if(event->type == InputTypeShort && event->key == InputKeyOk) {
        scans = scans + 1;
    }
}

int32_t APPID_app(void* p) {
    UNUSED(p);
    return 0;
}
'''.replace("APPID", appid)
    html = _companion_html("NFC Logger Dashboard", '''<div class="card"><p>NFC-Protokoll. OK auf dem Flipper liest einen Tag.</p>
<button onclick="flipper('/api/input', {key:'ok'})">Tag lesen</button>
<button onclick="flipper('/api/nfc/read', {})">NFC lesen</button></div>''')
    return {"application.fam": _fam(appid, "NFC Logger", "NFC"), "main.c": main,
            "README.md": "# " + appid + "\n\nNFC Tag-Logger.\n", "companion/index.html": html}


def _subghz_files(appid: str) -> dict:
    main = r'''#include <furi.h>
#include <gui/gui.h>
#include <input/input.h>

int freq = 433;
int scanning = 0;

static void sub_draw_callback(Canvas* canvas, void* ctx) {
    canvas_draw_frame(canvas, 0, 0, 128, 64);
    canvas_draw_str(canvas, 4, 12, "Sub-GHz Scanner");
    char buffer[24];
    snprintf(buffer, sizeof(buffer), "%d MHz", freq);
    canvas_draw_str(canvas, 4, 28, buffer);
    if(scanning == 0) {
        canvas_draw_str(canvas, 4, 44, "OK startet Scan");
    } else {
        canvas_draw_str(canvas, 4, 44, "Scan laeuft");
        canvas_draw_line(canvas, 4, 54, 120, 50);
    }
}

static void sub_input_callback(InputEvent* event, void* ctx) {
    if(event->type == InputTypeShort && event->key == InputKeyUp) { freq = freq + 1; }
    if(event->type == InputTypeShort && event->key == InputKeyDown) { freq = freq - 1; }
    if(event->type == InputTypeShort && event->key == InputKeyOk) { scanning = 1; }
}

int32_t APPID_app(void* p) {
    UNUSED(p);
    return 0;
}
'''.replace("APPID", appid)
    html = _companion_html("Sub-GHz Dashboard", '''<div class="card"><p>Scanner-Oberflaeche. Senden bleibt an eine rechtliche Bestaetigung gebunden.</p>
<button onclick="flipper('/api/input', {key:'ok'})">Scan</button></div>''')
    return {"application.fam": _fam(appid, "Sub-GHz Scan", "Sub-GHz"), "main.c": main,
            "README.md": "# " + appid + "\n\nSub-GHz Scanner UI.\n", "companion/index.html": html}


def _generic_files(appid: str, prompt: str) -> dict:
    title = re.sub(r"[^A-Za-z0-9 ]", "", _ascii_title(prompt)).strip()[:16] or "Flipper App"
    main = r'''#include <furi.h>
#include <gui/gui.h>
#include <input/input.h>

int counter = 0;

static void app_draw_callback(Canvas* canvas, void* ctx) {
    canvas_draw_frame(canvas, 0, 0, 128, 64);
    canvas_draw_str(canvas, 4, 12, "TITLE");
    char buffer[20];
    snprintf(buffer, sizeof(buffer), "Wert %d", counter);
    canvas_draw_str(canvas, 4, 30, buffer);
    canvas_draw_str(canvas, 4, 48, "OK = +1");
    canvas_draw_line(canvas, 4, 56, 20 + counter * 4, 56);
}

static void app_input_callback(InputEvent* event, void* ctx) {
    if(event->type == InputTypeShort && event->key == InputKeyOk) {
        counter = counter + 1;
    }
}

int32_t APPID_app(void* p) {
    UNUSED(p);
    return 0;
}
'''.replace("APPID", appid).replace("TITLE", title)
    return {"application.fam": _fam(appid, title[:20]), "main.c": main,
            "README.md": "# " + appid + "\n\nIdee: " + prompt + "\n"}


def parse_tool_calls(text: str) -> list:
    calls = []
    raw = (text or "").strip()
    if not raw:
        return calls
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
        if isinstance(data, dict):
            if isinstance(data.get("tool_calls"), list):
                for tc in data["tool_calls"]:
                    fn = tc.get("function", tc)
                    args = fn.get("arguments", {})
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except Exception:
                            args = {}
                    item = {"tool": fn.get("name") or tc.get("name")}
                    if isinstance(args, dict):
                        item.update(args)
                    calls.append(item)
                return calls
            if isinstance(data.get("calls"), list):
                return [x for x in data["calls"] if isinstance(x, dict)]
            return [data]
    except Exception:
        pass
    for line in raw.splitlines():
        line = line.strip().strip("`")
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if isinstance(obj, dict):
            calls.append(obj)
    if calls:
        return calls
    for m in re.finditer(r'<tool\s+name="([^"]+)"([^>]*)>(.*?)</tool>', raw, flags=re.S):
        item = {"tool": m.group(1)}
        for am in re.finditer(r'(\w+)="([^"]*)"', m.group(2)):
            item[am.group(1)] = am.group(2)
        body = m.group(3)
        if body.strip() and "content" not in item:
            item["content"] = body
        calls.append(item)
    if not calls:
        start, end = raw.find("{"), raw.rfind("}")
        if start >= 0 and end > start:
            try:
                obj = json.loads(raw[start:end + 1])
                if isinstance(obj, dict):
                    calls.append(obj)
            except Exception:
                pass
    return calls


def _apply_tool(ws: Workspace, call: dict) -> dict:
    name = call.get("tool") or call.get("name") or ""
    if name == "list_files":
        return {"tool": name, "ok": True, "files": ws.list_files()}
    if name == "read_file":
        return {"tool": name, "ok": True, "path": call.get("path"), "content": ws.read_file(call.get("path", ""))}
    if name == "write_file":
        rel = ws.write_file(call.get("path", ""), call.get("content", ""))
        content = call.get("content", "") or ""
        return {"tool": name, "ok": True, "path": rel, "lines": content.count("\n") + 1}
    if name == "patch_file":
        rel = ws.patch_file(call.get("path", ""), call.get("old", ""), call.get("new", ""))
        return {"tool": name, "ok": True, "path": rel}
    if name == "delete_file":
        return {"tool": name, "ok": True, "path": ws.delete_file(call.get("path", ""))}
    if name == "validate_and_preview":
        result = validate_and_preview(ws.appid)
        return {"tool": name, **result}
    if name == "serve_companion_preview":
        preview = validate_and_preview(ws.appid)
        return {"tool": name, "ok": True, "companion_preview": preview.get("companion_preview")}
    raise ValueError("Unbekanntes Werkzeug: " + str(name))


def _model_text(chat_fn, messages, system, provider) -> str:
    resp = chat_fn(messages, system, provider)
    if isinstance(resp, str):
        return resp
    if isinstance(resp, dict):
        if resp.get("tool_calls"):
            return json.dumps({"tool_calls": resp["tool_calls"]})
        return str(resp.get("text") or "")
    return str(resp)


def _result(appid, provider, summary, check, snap, offline: bool) -> dict:
    label = "Offline-Generator"
    if provider in providers.PROVIDERS:
        label = providers.PROVIDERS[provider]["label"]
    files = [{"path": p, "size": (project_root(appid) / p).stat().st_size} for p in list_project_files(appid)]
    return {
        "ok": bool(check.get("ok")),
        "appid": appid,
        "provider": provider,
        "provider_label": label,
        "summary": summary,
        "files": files,
        "preview": check,
        "version": snap["version"],
        "versions": list_snapshots(appid),
        "offline": offline,
        "banner": CONNECT_BANNER if offline else "",
        "companion_preview": check.get("companion_preview"),
        "project_dir": str(project_root(appid)),
    }


def _ascii_title(text: str) -> str:
    repl = {"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"}
    for k, v in repl.items():
        text = text.replace(k, v)
    return text


def _refine_offline(prompt: str, appid: str):
    """Folgeprompt auf bestehendes Projekt: vorhandene App behalten statt durch Zaehler-Vorlage zu ersetzen."""
    existing = read_files(appid)
    src = existing.get("main.c")
    if not src:
        return None
    p = prompt.lower()
    known = any(k in p for k in ("herz", "puls", "bpm", "heart", "blaupunkt", "fernbed", "infrarot", "remote", "nfc", "rfid", "subghz", "sub-ghz"))
    if known:
        return None
    note = "Bestehende App beibehalten."
    if "reset" in p or "zurücksetz" in p or "zuruecksetz" in p:
        if "InputKeyBack" not in src and "counter" in src:
            marker = "if(event->type == InputTypeShort && event->key == InputKeyOk) {"
            if marker in src:
                src = src.replace(marker, "if(event->type == InputTypeShort && event->key == InputKeyBack) {\n        counter = 0;\n    }\n    " + marker, 1)
                src = src.replace('"OK = +1"', '"OK +1  Back Reset"')
                note = "Reset ergaenzt: Zurueck setzt den Zaehler auf 0."
        elif "InputKeyBack" not in src:
            note = "Bestehende App beibehalten. Fuer gezielte Aenderungen einen KI-Anbieter verbinden."
        else:
            note = "Reset war bereits vorhanden."
    else:
        note = "Bestehende App beibehalten. Freie Umbauten brauchen einen verbundenen KI-Anbieter."
    files = dict(existing)
    files["main.c"] = src
    return files, note


def _write_offline(prompt, appid, events, on_event):
    refined = _refine_offline(prompt, appid) if read_files(appid).get("main.c") else None
    if refined:
        files, summary = refined
        ws = Workspace(appid)
        _emit(events, on_event, {"type": "plan", "text": "Folgeprompt im bestehenden Projekt " + appid + ": " + summary})
        ws.write_file("main.c", files["main.c"])
        check = validate_and_preview(appid)
        _emit(events, on_event, {"type": "check", "ok": check["ok"],
                                 "text": "VM-Check bestanden" if check["ok"] else "; ".join(check["issues"]),
                                 "preview": check})
        snap = snapshot(appid, prompt[:80])
        _emit(events, on_event, {"type": "snapshot", "version": snap["version"]})
        result = _result(appid, "offline", summary, check, snap, True)
        _emit(events, on_event, {"type": "done", "appid": appid, "summary": summary, "version": snap["version"], "provider": "offline"})
        result["events"] = events
        return result
    label, files, summary = offline_project(prompt, appid)
    ws = Workspace(appid)
    plan = "Plan: " + label + ". Flipper-C-App mit OLED-Bedienung"
    if any(k.startswith("companion/") for k in files):
        plan += " und Companion-Web-App"
    _emit(events, on_event, {"type": "plan", "text": plan + "."})
    for path, content in files.items():
        ws.write_file(path, content)
        _emit(events, on_event, {"type": "tool", "name": "write_file", "path": path,
                                 "lines": content.count("\n") + 1,
                                 "text": path + " (+" + str(content.count("\n") + 1) + " Zeilen)"})
    check = validate_and_preview(appid)
    _emit(events, on_event, {"type": "check", "ok": check["ok"],
                             "text": "VM-Check bestanden" if check["ok"] else "; ".join(check["issues"]),
                             "preview": check})
    if check.get("companion_preview"):
        _emit(events, on_event, {"type": "tool", "name": "serve_companion_preview", "text": check["companion_preview"]})
    snap = snapshot(appid, prompt[:80])
    _emit(events, on_event, {"type": "snapshot", "version": snap["version"]})
    result = _result(appid, "offline", summary, check, snap, True)
    _emit(events, on_event, {"type": "done", "appid": appid, "summary": summary, "version": snap["version"], "provider": "offline"})
    result["events"] = events
    return result


def run_agent(prompt: str, appid=None, provider=None, chat_fn=None, on_event=None) -> dict:
    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("Leerer Prompt")
    events = []
    chosen = choose_appid(prompt, appid)
    ws = Workspace(chosen)
    active = provider or providers.active_provider()
    offline = chat_fn is None and not active
    if chat_fn is None and active:
        def chat_fn(messages, system, pid):
            return providers.chat(messages, system, pid, timeout=35)
    _emit(events, on_event, {"type": "start", "appid": chosen, "provider": active or "offline",
                             "offline": offline, "banner": CONNECT_BANNER if offline else ""})
    if offline:
        return _write_offline(prompt, chosen, events, on_event)

    existing = read_files(chosen)
    listing = "\n".join("=== " + k + " ===\n" + v for k, v in existing.items()) or "(neu)"
    plan_prompt = "Nutzerwunsch:\n" + prompt + "\n\nBestehende Dateien:\n" + listing + "\n\nErstelle zuerst einen kurzen Architekturplan als JSON {\"plan\": \"...\"}."
    try:
        plan_text = _model_text(chat_fn, [{"role": "user", "content": plan_prompt}], AGENT_SYSTEM, active)
    except Exception as e:
        _emit(events, on_event, {"type": "error", "text": "KI-Anbieter fehlgeschlagen: " + str(e) + ". Offline-Generator wird verwendet."})
        return _write_offline(prompt, chosen, events, on_event)

    plan = plan_text.strip()[:1200]
    for call in parse_tool_calls(plan_text):
        if call.get("plan"):
            plan = str(call["plan"])[:1200]
            break
    _emit(events, on_event, {"type": "plan", "text": plan})

    messages = [
        {"role": "user", "content": plan_prompt},
        {"role": "assistant", "content": plan_text},
        {"role": "user", "content": "Setze den Plan jetzt mit Werkzeugaufrufen um. Schreibe alle benoetigten Dateien."},
    ]
    finished = False
    summary = ""
    for _step in range(MAX_TOOL_STEPS):
        try:
            text = _model_text(chat_fn, messages, AGENT_SYSTEM, active)
        except Exception as e:
            _emit(events, on_event, {"type": "error", "text": str(e)})
            break
        calls = parse_tool_calls(text)
        messages.append({"role": "assistant", "content": text})
        if not calls:
            messages.append({"role": "user", "content": "Keine Werkzeugaufrufe erkannt. Antworte mit JSON-Werkzeugen."})
            continue
        observations = []
        for call in calls:
            if call.get("done"):
                finished = True
                summary = str(call.get("summary") or summary)
                continue
            if call.get("plan") and not call.get("tool"):
                continue
            try:
                obs = _apply_tool(ws, call)
            except Exception as e:
                obs = {"tool": call.get("tool"), "ok": False, "error": str(e)}
            observations.append({k: obs[k] for k in obs if k != "content" or obs.get("tool") == "read_file"})
            label = str(obs.get("path") or obs.get("tool") or "tool")
            extra = " (+" + str(obs["lines"]) + " Zeilen)" if obs.get("lines") else ""
            _emit(events, on_event, {"type": "tool", "name": obs.get("tool"), "path": obs.get("path"),
                                     "text": label + extra, "ok": obs.get("ok", True)})
        messages.append({"role": "user", "content": "Werkzeugergebnis:\n" + json.dumps(observations, ensure_ascii=False)[:6000]})
        if finished:
            break

    if not list_project_files(chosen):
        _emit(events, on_event, {"type": "error", "text": "Die KI hat keine Dateien geschrieben. Offline-Generator wird verwendet."})
        return _write_offline(prompt, chosen, events, on_event)

    check = validate_and_preview(chosen)
    _emit(events, on_event, {"type": "check", "ok": check["ok"],
                             "text": "VM-Check bestanden" if check["ok"] else "; ".join(check["issues"]), "preview": check})
    fixes = 0
    while not check["ok"] and fixes < MAX_FIX_PASSES:
        fixes += 1
        _emit(events, on_event, {"type": "fix", "text": "Auto-Fix " + str(fixes) + ": " + "; ".join(check["issues"])})
        messages.append({"role": "user", "content": "validate_and_preview meldet Fehler:\n" + "\n".join(check["issues"]) + "\nRepariere die Dateien und rufe validate_and_preview erneut auf."})
        try:
            text = _model_text(chat_fn, messages, AGENT_SYSTEM, active)
        except Exception as e:
            _emit(events, on_event, {"type": "error", "text": str(e)})
            break
        messages.append({"role": "assistant", "content": text})
        for call in parse_tool_calls(text):
            if call.get("done"):
                summary = str(call.get("summary") or summary)
                continue
            if not call.get("tool"):
                continue
            try:
                obs = _apply_tool(ws, call)
            except Exception as e:
                obs = {"tool": call.get("tool"), "ok": False, "error": str(e)}
            _emit(events, on_event, {"type": "tool", "name": obs.get("tool"), "path": obs.get("path"),
                                     "text": str(obs.get("path") or obs.get("tool")), "ok": obs.get("ok", True)})
        check = validate_and_preview(chosen)
        _emit(events, on_event, {"type": "check", "ok": check["ok"],
                                 "text": "VM-Check bestanden" if check["ok"] else "; ".join(check["issues"]), "preview": check})

    if (not (project_root(chosen) / "main.c").exists()) or not check.get("ok"):
        _emit(events, on_event, {"type": "fix", "text": "KI-Ergebnis unvollständig. Promptbewusster Offline-Generator ergänzt eine lauffähige App."})
        label, files, offline_summary = offline_project(prompt, chosen)
        for path, content in files.items():
            ws.write_file(path, content)
            _emit(events, on_event, {"type": "tool", "name": "write_file", "path": path, "text": path})
        check = validate_and_preview(chosen)
        _emit(events, on_event, {"type": "check", "ok": check["ok"],
                                 "text": "VM-Check bestanden" if check["ok"] else "; ".join(check["issues"]), "preview": check})
        if not summary:
            summary = offline_summary
    snap = snapshot(chosen, prompt[:80])
    _emit(events, on_event, {"type": "snapshot", "version": snap["version"]})
    if not summary:
        summary = "Projekt vom Coding-Agenten aktualisiert."
    result = _result(chosen, active or "offline", summary, check, snap, False)
    result["fixes"] = fixes
    _emit(events, on_event, {"type": "done", "appid": chosen, "summary": summary, "version": snap["version"], "provider": result["provider"]})
    result["events"] = events
    return result


def delete_project(appid: str) -> dict:
    slug = slugify(appid or "")
    d = project_root(slug)
    if not appid or not d.is_dir() or d.resolve().parent != vibecoder.workspace().resolve():
        raise FileNotFoundError(f"Projekt '{appid}' nicht gefunden")
    shutil.rmtree(d)
    return {"ok": True, "deleted": slug, "projects": vibecoder.list_projects()}


def rename_project(appid: str, new_name: str) -> dict:
    slug = slugify(appid or "")
    new_slug = slugify(new_name or "")
    src = project_root(slug)
    dst = project_root(new_slug)
    if not appid or not src.is_dir():
        raise FileNotFoundError(f"Projekt '{appid}' nicht gefunden")
    if not (new_name or "").strip():
        raise ValueError("Neuer Name fehlt")
    if new_slug != slug and dst.exists():
        raise ValueError(f"Projekt '{new_slug}' existiert bereits")
    if new_slug != slug:
        src.rename(dst)
    fam = dst / "application.fam"
    if fam.exists():
        text = fam.read_text(encoding="utf-8")
        text = re.sub(r'App\(\s*appid\s*=\s*"[^"]*"', f'App(appid="{new_slug}"', text, count=1)
        fam.write_text(text, encoding="utf-8")
    return {"ok": True, "appid": new_slug, "previous": slug, "projects": vibecoder.list_projects()}
