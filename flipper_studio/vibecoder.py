"""Fullstack-Vibecoding-Agent für Flipper-Zero-Apps.

Nimmt eine Beschreibung in natürlicher Sprache, fragt den aktiven KI-Anbieter
(API oder Abo-CLI) und schreibt ein mehrteiliges Projekt nach workspace_apps/<slug>/.
Folge-Prompts ändern das aktive Projekt anhand des bisherigen Verlaufs.
Ohne eingerichteten Anbieter wird offline eine passende Vorlage erzeugt.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import actions, knowledge, providers
from .fap_templates import detect_template, scaffold, slugify

_FALLBACK_SYSTEM_PROMPT = """Du bist ein erfahrener Flipper-Zero-Entwickler und Fullstack-Engineer.
Du schreibst echte, kompilierbare Flipper-Zero-Apps (FAP) in C mit dem Furi SDK:
- Includes: <furi.h>, <gui/gui.h>, <gui/view_port.h>, <input/input.h>; je nach Bedarf
  <infrared.h>, <infrared_transmit.h>, <nfc/nfc.h>, <nfc/nfc_poller.h>, <furi_hal_gpio.h>,
  <furi_hal_serial.h>, <furi_hal_serial_control.h>, <storage/storage.h>, <notification/notification_messages.h>.
- application.fam mit appid, name, apptype=FlipperAppType.EXTERNAL, entry_point="<appid>_app", requires=["gui"].
- Entry-Point: int32_t <appid>_app(void* p). GUI über ViewPort mit draw_callback und input_callback,
  Eingaben über FuriMessageQueue. Sauber aufräumen (gui_remove_view_port, view_port_free, ...).
- Display ist 128x64 Pixel, monochrom. Texte kurz halten.
- Keine Platzhalter, kein Pseudocode, keine TODOs. Vollständige Dateien.
- Wenn ein Sensor (z. B. Pulssensor) gebraucht wird, beschreibe die reale Verdrahtung an den GPIO-Pins
  und lies echte Signale; erfinde keine Messwerte als echt.

Wenn der Nutzer Fullstack, Web-Dashboard, Datenlogging, Companion oder PC-Anbindung verlangt,
ergänze einen Begleitteil unter companion/: z. B. companion/bridge.py (liest per pyserial die
Flipper-CLI bzw. USB-Serial) und companion/dashboard.html oder eine kleine FastAPI-App,
plus companion/README.md mit Startbefehlen.

Antworte AUSSCHLIESSLICH mit einem JSON-Objekt ohne Markdown-Rahmen:
{"appid": "<slug>", "summary": "<2-4 Sätze auf Deutsch, was die App macht und wie man sie bedient>",
 "files": {"application.fam": "...", "main.c": "...", "README.md": "..."}}
Bei Folge-Prompts: ändere das bestehende Projekt kohärent und gib ALLE Dateien vollständig zurück.
"""

SYSTEM_PROMPT = knowledge.load_system_prompt() or _FALLBACK_SYSTEM_PROMPT


def get_system_prompt() -> str:
    return knowledge.load_system_prompt() or _FALLBACK_SYSTEM_PROMPT

FULLSTACK_WORDS = ("fullstack", "full-stack", "full stack", "dashboard", "web", "companion", "logging",
                   "datenlog", "protokoll", "csv", "serial bridge")

SAFE_PATH = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]*$")


def workspace() -> Path:
    return actions.workspace_root()


def project_dir(appid: str) -> Path:
    return workspace() / slugify(appid)


def _safe_rel(path: str) -> str | None:
    p = path.strip().lstrip("/")
    while p.startswith("./"):
        p = p[2:]
    if not p or ".." in p.split("/") or not SAFE_PATH.match(p):
        return None
    return p


def parse_model_output(text: str) -> dict:
    """Liest JSON {appid, summary, files} oder Markdown-Blöcke mit Dateinamen."""
    raw = text.strip()
    candidates = [raw]
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw, flags=re.S)
    if m:
        candidates.insert(0, m.group(1))
    start, end = raw.find("{"), raw.rfind("}")
    if start >= 0 and end > start:
        candidates.append(raw[start:end + 1])
    for c in candidates:
        try:
            data = json.loads(c)
        except Exception:
            continue
        if isinstance(data, dict) and isinstance(data.get("files"), dict) and data["files"]:
            files = {}
            for k, v in data["files"].items():
                rel = _safe_rel(str(k))
                if rel and isinstance(v, str):
                    files[rel] = v
            if files:
                return {"appid": str(data.get("appid") or ""), "summary": str(data.get("summary") or ""), "files": files}
    files: dict[str, str] = {}
    for m in re.finditer(r"(?:^|\n)([^\n]{0,120})\n```([\w+-]*)\n(.*?)```", "\n" + raw, flags=re.S):
        header, lang, body = m.group(1), m.group(2), m.group(3)
        name = None
        fm = re.search(r"([\w./-]+\.(?:c|h|fam|md|py|html|js|css|txt|json|fap))\b", header + " " + lang)
        if fm:
            name = fm.group(1)
        else:
            fm = re.search(r"^\s*(?://|#|<!--)\s*(?:file:)?\s*([\w./-]+\.[A-Za-z0-9]+)", body)
            if fm:
                name = fm.group(1)
        if name:
            rel = _safe_rel(name)
            if rel:
                files[rel] = body
    if files:
        summary = raw.split("```", 1)[0].strip()
        return {"appid": "", "summary": summary[:600], "files": files}
    raise ValueError("Die KI-Antwort enthielt keine erkennbaren Projektdateien.")


def normalize_fam(fam: str, appid: str, name: str = "") -> str:
    """Bringt application.fam in die von ufbt erwartete App(...)-Form."""
    if "appid=" in fam.replace(" ", "") and "App(" in fam:
        return fam
    q = chr(34) + "?"
    found = re.search(r"appid\s*[:=]\s*" + q + r"([A-Za-z0-9_]+)", fam)
    aid = found.group(1) if found else slugify(appid)
    nm = re.search(r"(?m)^\s*name\s*[:=]\s*" + chr(34) + r"?([^" + chr(34) + r"\n]+)", fam)
    label = (nm.group(1).strip().strip(chr(34)) if nm else (name or aid))[:32]
    entry = re.search(r"entry_point\s*[:=]\s*" + q + r"([A-Za-z0-9_]+)", fam)
    ep = entry.group(1) if entry else f"{aid}_app"
    cat = re.search(r"fap_category\s*[:=]\s*" + q + r"([A-Za-z0-9_ ]+)", fam)
    category = cat.group(1).strip() if cat else "Tools"
    return (
        "App(\n"
        f'    appid="{aid}",\n'
        f'    name="{label}",\n'
        "    apptype=FlipperAppType.EXTERNAL,\n"
        f'    entry_point="{ep}",\n'
        '    requires=["gui"],\n'
        "    stack_size=2 * 1024,\n"
        f'    fap_category="{category}",\n'
        '    fap_version="1.0",\n'
        ")\n"
    )


def list_files(appid: str) -> list[dict]:
    d = project_dir(appid)
    out = []
    if not d.exists():
        return out
    for p in sorted(d.rglob("*")):
        rel = p.relative_to(d)
        if p.is_file() and not any(part in ("dist", ".git", "__pycache__", ".agent_snapshots") for part in rel.parts) \
                and p.name != ".vibecode.json":
            out.append({"path": str(rel), "size": p.stat().st_size})
    return out


def read_project(appid: str) -> dict:
    d = project_dir(appid)
    files = {}
    for f in list_files(appid):
        try:
            files[f["path"]] = (d / f["path"]).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            files[f["path"]] = "[Binärdatei]"
    meta = {}
    mp = d / ".vibecode.json"
    if mp.exists():
        try:
            meta = json.loads(mp.read_text(encoding="utf-8"))
        except Exception:
            meta = {}
    return {"appid": slugify(appid), "project_dir": str(d), "files": files, "meta": meta}


def list_projects() -> list[str]:
    w = workspace()
    if not w.exists():
        return []
    return sorted(p.name for p in w.iterdir() if p.is_dir() and (p / "main.c").exists())


def _write_files(appid: str, files: dict[str, str]) -> None:
    d = project_dir(appid)
    d.mkdir(parents=True, exist_ok=True)
    for rel, content in files.items():
        safe = _safe_rel(rel)
        if not safe:
            continue
        target = d / safe
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


def _companion(appid: str, title: str) -> dict[str, str]:
    bridge = '''#!/usr/bin/env python3
"""Companion-Bridge für __TITLE__.

Liest die Flipper-CLI über USB-Serial und stellt die empfangenen Zeilen
als JSON unter http://127.0.0.1:7340/api/lines bereit. Nur Standardbibliothek.
"""
import glob
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

LINES: list[str] = []


def find_port():
    ports = sorted(glob.glob("/dev/ttyACM*"))
    return ports[0] if ports else None


def reader() -> None:
    try:
        import serial  # pyserial, wird vom Studio mitinstalliert
    except ImportError:
        LINES.append("pyserial fehlt")
        return
    port = find_port()
    if not port:
        LINES.append("Kein Flipper an /dev/ttyACM* gefunden")
        return
    with serial.Serial(port, 230400, timeout=1) as s:
        s.write(b"\\r")
        while True:
            line = s.readline().decode("utf-8", "replace").rstrip()
            if line:
                LINES.append(line)
                del LINES[:-500]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/api/lines"):
            body = json.dumps({"lines": LINES[-100:]}).encode()
            ctype = "application/json"
        else:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard.html"), "rb") as f:
                body = f.read()
            ctype = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    threading.Thread(target=reader, daemon=True).start()
    print("Dashboard: http://127.0.0.1:7340")
    HTTPServer(("127.0.0.1", 7340), Handler).serve_forever()
'''
    dashboard = '''<!doctype html>
<html lang="de"><head><meta charset="utf-8"><title>__TITLE__ – Dashboard</title>
<style>body{background:#0b0d10;color:#e6e9ee;font-family:ui-monospace,monospace;padding:24px}
h1{color:#ff8200} pre{background:#12161c;border:1px solid #232a33;padding:12px;min-height:300px}</style></head>
<body><h1>__TITLE__</h1><p>Live-Ausgabe der Flipper-CLI über die Companion-Bridge.</p><pre id="out">Warte auf Daten …</pre>
<script>
async function tick(){try{const r=await fetch('/api/lines');const d=await r.json();
document.getElementById('out').textContent=d.lines.join('\\n')||'Noch keine Zeilen empfangen.';}catch(e){}}
setInterval(tick,1000);tick();
</script></body></html>
'''
    readme = (f"# Companion für {title}\n\nStart: `python3 companion/bridge.py`, dann http://127.0.0.1:7340 öffnen.\n"
              "Die Bridge liest Zeilen von der Flipper-CLI über USB. Die App auf dem Flipper muss ihre Daten "
              "über die CLI bzw. serielle Ausgabe bereitstellen.\n")
    return {"companion/bridge.py": bridge.replace("__TITLE__", title),
            "companion/dashboard.html": dashboard.replace("__TITLE__", title),
            "companion/README.md": readme}


def _offline(prompt: str, appid: str | None, fullstack: bool) -> dict:
    name = appid or prompt
    tpl = detect_template(prompt)
    sc = scaffold(name[:40], tpl, prompt)
    files = dict(sc["files"])
    files["README.md"] = (f"# {sc['name']}\\n\\nOffline aus der Vorlage **{sc['template_label']}** erzeugt.\\n\\n"
                          f"Idee: {prompt}\\n\\nBauen: `ufbt` im Projektordner. Start in der VM-Sandbox über das Studio.\\n")
    if fullstack:
        files.update(_companion(sc["appid"], sc["name"]))
    return {"appid": sc["appid"], "summary": f"Offline-Vorlage „{sc['template_label']}“ erzeugt.", "files": files,
            "template": tpl}


NO_PROVIDER_HINT = ("Kein KI-Anbieter verbunden. Verbinde xAI, OpenAI, OpenRouter, Hugging Face, Google, Anthropic, "
                    "Ollama oder eine Abo-CLI (OpenCode, Claude Code, Codex) mit /provider in der TUI oder im "
                    "Web-UI-Tab „AI Provider“. Bis dahin wird offline eine passende Vorlage erzeugt.")


def vibecode(prompt: str, appid: str | None = None, provider: str | None = None, preview: bool = True,
             chat_fn=None) -> dict:
    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("Leerer Prompt")
    fullstack = any(w in prompt.lower() for w in FULLSTACK_WORDS)
    active = provider or providers.active_provider()
    history: list[dict] = []
    existing: dict[str, str] = {}
    if appid:
        proj = read_project(appid)
        existing = proj["files"]
        history = proj["meta"].get("history", [])
        if any(k.startswith("companion/") for k in existing):
            fullstack = True

    kb_hits = knowledge.search(prompt, top_k=3)
    kb_ctx = knowledge.format_context(prompt, top_k=3, max_chars=3000)
    used = "offline"
    note = ""
    if active:
        messages = []
        for h in history[-8:]:
            messages.append({"role": "user", "content": h["prompt"]})
            messages.append({"role": "assistant", "content": h.get("summary", "")})
        user = prompt
        if kb_ctx:
            user += "\n\n" + kb_ctx
        if existing:
            user += "\\n\\nAktuelles Projekt:\\n" + "\\n".join(f"=== {k} ===\\n{v}" for k, v in existing.items())
        if fullstack:
            user += "\\n\\nBitte zusätzlich einen Fullstack-Companion unter companion/ erstellen."
        messages.append({"role": "user", "content": user})
        try:
            resp = (chat_fn or providers.chat)(messages, get_system_prompt(), active)
            parsed = parse_model_output(resp["text"])
            files = parsed["files"]
            if "main.c" not in files and not existing:
                raise ValueError("Antwort ohne main.c")
            new_id = slugify(appid or parsed.get("appid") or prompt[:40])
            if fullstack and not any(k.startswith("companion/") for k in files) \
                    and not any(k.startswith("companion/") for k in existing):
                files.update(_companion(new_id, new_id))
            result = {"appid": new_id, "summary": parsed.get("summary") or "Projekt aktualisiert.", "files": files}
            used = active
        except Exception as e:
            note = f"KI-Anbieter {active} fehlgeschlagen: {e}. Offline-Vorlage verwendet."
            result = _offline(prompt, appid, fullstack)
    else:
        note = NO_PROVIDER_HINT
        result = _offline(prompt, appid, fullstack)

    new_id = slugify(appid or result["appid"])
    _write_files(new_id, result["files"])
    d = project_dir(new_id)
    history.append({"prompt": prompt, "summary": result["summary"], "provider": used})
    (d / ".vibecode.json").write_text(json.dumps({"history": history[-20:]}, ensure_ascii=False, indent=2), encoding="utf-8")

    main_c = (d / "main.c").read_text(encoding="utf-8") if (d / "main.c").exists() else ""
    from .manager import get_manager
    sb = get_manager().sandbox
    if main_c:
        sb.register_app_source(new_id, main_c)
        sb.storage_mkdir(f"/ext/apps_src/{new_id}")
        sb.storage_write(f"/ext/apps_src/{new_id}/main.c", main_c)
    fam_path = d / "application.fam"
    fam = fam_path.read_text(encoding="utf-8") if fam_path.exists() else ""
    fixed = normalize_fam(fam, new_id)
    if fixed != fam:
        fam_path.write_text(fixed, encoding="utf-8")
        fam = fixed
    validation = actions.validate_source(main_c, fam)
    files_now = list_files(new_id)
    out = {
        "ok": True,
        "appid": new_id,
        "provider": used,
        "provider_label": providers.PROVIDERS[used]["label"] if used in providers.PROVIDERS else "Offline-Vorlage",
        "summary": result["summary"],
        "note": note,
        "project_dir": str(d),
        "files": files_now,
        "changed": sorted(result["files"]),
        "validation": validation,
        "fullstack": any(f["path"].startswith("companion/") for f in files_now),
        "iteration": len(history),
        "knowledge_hits": [{"file": h["file"], "heading": h["heading"], "score": h["score"]} for h in kb_hits],
    }
    if preview and main_c:
        try:
            r = actions.app_run_sandbox(new_id, main_c)
            out["preview"] = {"running_app": r["screen"]["running_app"], "runtime": r["screen"].get("runtime", {})}
        except Exception as e:
            out["preview"] = {"error": str(e)}
    return out
