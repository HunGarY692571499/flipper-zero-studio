
"""Agenten-Chatroom mit direktem Zugriff auf die Flipper-MCP-Tools.

- Mit aktivem KI-Anbieter: Multi-Step Tool-Calling über ein JSON-Protokoll
  (funktioniert mit allen Chat-Anbietern inkl. Abo-CLIs).
- Ohne API-Key: lokaler Intent-Router, der deutsche/englische Befehle auf echte
  MCP-Tools abbildet.
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid

_LOCK = threading.Lock()
SESSIONS: dict[str, list[dict]] = {}
MAX_STEPS = 5
_LAST: dict[str, dict] = {}


def tool_list() -> list[dict]:
    from . import mcp_server
    return mcp_server.TOOLS


def run_tool(name: str, arguments: dict | None = None) -> dict:
    from . import mcp_server
    t0 = time.time()
    res = mcp_server.call_tool(name, arguments or {})
    text = "\n".join(c.get("text", "") for c in res.get("content", []))
    structured = res.get("structuredContent")
    return {"tool": name, "arguments": arguments or {}, "ok": not res.get("isError"),
            "result": structured if structured is not None else text, "text": text[:6000],
            "ms": int((time.time() - t0) * 1000)}


def _short(obj, n: int = 300) -> str:
    s = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + " …"


def summarize(call: dict) -> str:
    name, r = call["tool"], call["result"]
    if not call["ok"]:
        return name + " fehlgeschlagen: " + _short(call["text"], 240)
    if not isinstance(r, dict):
        return name + ": " + _short(r)
    mode = r.get("mode_label") or r.get("active_mode") or ""
    suffix = f" [{mode}]" if mode else ""
    if name == "flipper_knowledge_search":
        hits = r.get("results") or []
        if not hits:
            return f"Keine Treffer in der Wissensdatenbank für „{r.get('query', '')}“."
        lines = [f"Wissensdatenbank ({len(hits)} Treffer):"]
        for h in hits[:3]:
            snippet = h.get("excerpt", "").replace("\n", " ")[:220]
            lines.append(f"• {h.get('doc_title')} → {h.get('heading')} [{h.get('file')}]: {snippet} …")
        return "\n".join(lines)
    if name == "flipper_status":
        dev = r.get("device") or {}
        hw = "echter Flipper verbunden" if r.get("hardware_connected") else "kein echter Flipper verbunden, VM-Sandbox aktiv"
        return (f"Status: {hw}. Modus {r.get('mode_label')}, Gerät: {dev.get('model', '?')}, "
                f"Firmware: {dev.get('firmware', '?')} {dev.get('version', '')}.")
    if name == "flipper_connect":
        return f"Verbindung hergestellt: Modus {r.get('mode_label') or r.get('active_mode')}."
    if name == "flipper_device_telemetry":
        if not r.get("hardware"):
            return "Akku- und Firmware-Telemetrie gibt es nur mit echtem Flipper. Aktuell läuft die VM-Sandbox."
        return (f"Gerät {r.get('name')}: Firmware {r.get('firmware')} {r.get('version') or ''}, "
                f"Akku {r.get('battery_percent')} %.")
    if name == "flipper_storage_list":
        entries = r.get("entries") or []
        names = ", ".join((e["name"] + ("/" if e.get("type") == "dir" else "")) for e in entries[:30])
        return f"SD-Karte {r.get('path')}: {len(entries)} Einträge – {names or 'leer'}{suffix}"
    if name == "flipper_ir_send":
        return f"IR gesendet: {r.get('sent') or ''}{suffix}"
    if name == "generate_flipper_media":
        return (f"{r.get('scene_label')}: {r.get('frame_count')} Frame(s) als 128×64 1-Bit erzeugt "
                f"({r.get('engine')}). Abspielen im Space GRAFIK & VIDEO.")
    if name == "compose_flipper_music":
        p = r.get("parsed") or {}
        return (f"{r.get('style_label') or r.get('label')}: {p.get('note_count')} Noten, "
                f"{r.get('bpm') or p.get('bpm')} BPM, {p.get('length_s')} s ({r.get('engine')}). Anhören im Space MUSIK.")
    if name in ("flipper_media_upload", "flipper_music_save") and r.get("message"):
        return r["message"]
    if r.get("message"):
        return f"{r['message']}{suffix}"
    slim = {k: v for k, v in r.items() if k not in ("frames", "fmf", "pixels", "parsed")}
    return f"{name} ausgeführt{suffix}: {_short(slim, 260)}"


# ------------------------------------------------------------------ Lokaler Router
_BLAU = {"power": "Power", "laut": "Vol+", "lauter": "Vol+", "leiser": "Vol-", "vol+": "Vol+", "vol-": "Vol-",
         "mute": "Mute", "stumm": "Mute"}

HELP = ("Ich bin der Flipper-Agent mit direktem Zugriff auf die MCP-Tools. Beispiele: „verbinde flipper“, "
        "„status“, „akku“, „blaupunkt power“, „sd liste /ext“, „komponiere cyberpunk track“, "
        "„erzeuge delphin animation“, „welche mcp tools gibt es“, „cli: device_info“. "
        "Mit aktivem KI-Anbieter verstehe ich auch freie Formulierungen.")


def route_local(text: str) -> list[tuple[str, dict]]:
    t = (text or "").strip()
    low = t.lower()
    tools = {x["name"] for x in tool_list()}

    m = re.match(r"^(flipper_\w+|generate_flipper_media|compose_flipper_music)\s*(\{.*\})?$", t)
    if m and m.group(1) in tools:
        args = {}
        if m.group(2):
            try:
                args = json.loads(m.group(2))
            except json.JSONDecodeError:
                pass
        return [(m.group(1), args)]
    m = re.match(r"^(?:cli|befehl)\s*:?\s+(.+)$", t, re.I)
    if m:
        return [("flipper_cli", {"command": m.group(1)})]
    if re.search(r"mcp[- ]?tools|welche tools|tools (liste|listen|anzeigen)|werkzeuge", low):
        return [("__list_tools__", {})]
    if re.search(r"\b(hilfe|help)\b|was kannst du", low):
        return [("__help__", {})]
    if "verbind" in low or "connect" in low:
        mode = "sandbox" if "sandbox" in low else ("bluetooth" if "bluetooth" in low else "auto")
        return [("flipper_connect", {"mode": mode})]
    wants_music = any(k in low for k in ("kompon", "musik", "track", "melodie", "song", "lied", "compose"))
    wants_media = any(k in low for k in ("animation", "bild", "grafik", "video", "zeichne", "male")) or \
        ("erzeuge" in low or "generiere" in low) and not wants_music
    if wants_music:
        calls = [("compose_flipper_music", {"prompt": t})]
        if any(k in low for k in ("speicher", "auf flipper", "auf den flipper")):
            calls.append(("flipper_music_save", {"use_last": True}))
        return calls
    if wants_media:
        kind = "video" if any(k in low for k in ("animation", "video", "bewegt")) else "auto"
        calls = [("generate_flipper_media", {"prompt": t, "kind": kind})]
        if any(k in low for k in ("auf flipper", "auf den flipper", "hochladen")):
            calls.append(("flipper_media_upload", {"use_last": True}))
        return calls
    if "blaupunkt" in low or re.search(r"\bir\b", low) and any(k in low for k in ("sende", "power", "send")):
        sig = "Power"
        tail = low.split("blaupunkt")[-1] if "blaupunkt" in low else low
        m = re.search(r"blaupunkt\s+(?:tv\s+)?([a-z0-9+\-]+)", low)
        if m:
            cand = m.group(1)
            sig = _BLAU.get(cand, cand if cand.isdigit() else cand.capitalize())
        else:
            for k, v in _BLAU.items():
                if k in tail:
                    sig = v
                    break
        return [("flipper_ir_send", {"signal": sig})]
    if any(k in low for k in ("akku", "batterie", "battery", "telemetrie")) or ("firmware" in low and "status" not in low):
        return [("flipper_device_telemetry", {})]
    if "status" in low:
        return [("flipper_status", {})]
    if re.search(r"\bsd\b|sd-karte|storage|dateien|verzeichnis", low):
        m = re.search(r"(/ext[^\s]*)", t)
        return [("flipper_storage_list", {"path": m.group(1) if m else "/ext"})]
    if "nfc" in low:
        return [("flipper_nfc_read", {})]
    if "rfid" in low:
        return [("flipper_rfid_read", {})]
    if "subghz" in low or "sub-ghz" in low or "sub ghz" in low:
        return [("flipper_subghz_scan", {})]
    if "screenshot" in low or "bildschirm" in low:
        return [("flipper_screen_and_input", {})]
    if any(k in low for k in ("wissen", "doku", "pinout", "cc1101", "st25r3916", "stm32", "furios",
                              "furi_", "application.fam", "ufbt", "protobuf", "bnetza", "stgb",
                              "dateiformat", "erkläre", "was ist", "wie funktioniert", "frequenz", "t5577", "ibutton")):
        return [("flipper_knowledge_search", {"query": t, "top_k": 3})]
    return []


# ------------------------------------------------------------------ KI Tool-Calling
def _system_prompt() -> str:
    lines = []
    for t in tool_list():
        props = (t.get("inputSchema") or {}).get("properties") or {}
        lines.append(f"- {t['name']}({', '.join(props)}): {t['description'][:160]}")
    return (
        "Du bist der Flipper-Agent im Flipper Zero Studio und steuerst einen Flipper Zero über MCP-Tools. "
        "Antworte immer auf Deutsch. Du arbeitest in Schritten und antwortest AUSSCHLIESSLICH mit einem JSON-Objekt:\n"
        '{"tool": "<toolname>", "arguments": {...}}  um ein Tool auszuführen, oder\n'
        '{"reply": "<Antwort an den Nutzer>"}  wenn du fertig bist.\n'
        "Führe nur aus, was der Nutzer möchte. Erfinde keine Ergebnisse; nutze die Tool-Ergebnisse.\n"
        "WICHTIG für IR: Wenn der Nutzer z. B. 'blaupunkt power' oder 'ir senden' sagt, rufe DIREKT "
        "flipper_ir_send(signal='Power') auf — NICHT flipper_ir_install_preset!\n\n"
        "Verfügbare MCP-Tools:\n" + "\n".join(lines))


def _loose_json(chunk: str) -> dict | None:
    for candidate in (chunk, re.sub(r"\{\s*([A-Za-z_]\w*)\s*:", r'{"\\1":', chunk)):
        try:
            d = json.loads(candidate)
            if isinstance(d, dict):
                return d
        except json.JSONDecodeError:
            continue
    # Kaputtes JSON mit Toolnamen: Tool trotzdem erkennen
    m = re.search(r'"tool"\s*:\s*"([A-Za-z_]+)"', chunk)
    if m:
        args: dict = {}
        am = re.search(r'"arguments"\s*:\s*\{(.*)\}', chunk, re.S)
        if am:
            for k, v in re.findall(r'"?([A-Za-z_]\w*)"?\s*:\s*("(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?|true|false)', am.group(1)):
                try:
                    args[k] = json.loads(v)
                except json.JSONDecodeError:
                    pass
        return {"tool": m.group(1), "arguments": args, "_loose": True}
    return None


def _extract_json(text: str) -> dict | None:
    text = (text or "").strip()
    fence = chr(96) * 3
    text = text.replace(fence + "json", "").replace(fence, "").strip()
    try:
        d = json.loads(text)
        return d if isinstance(d, dict) else None
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        return _loose_json(text[start:end + 1])
    if '"tool"' in text:
        return _loose_json(text[start:] if start >= 0 else text)
    return None


def _exec_ai(session: str, name: str, args: dict, message: str) -> dict:
    """Führt ein KI-Tool aus; fehlen nötige Daten (z. B. Frames), werden sie aus dem Kontext ergänzt."""
    args = dict(args or {})
    if name == "flipper_media_upload" and not isinstance(args.get("frames"), list):
        last = _LAST.get(session + ":media")
        if not last:
            gen = _exec(session, "generate_flipper_media", {"prompt": message, "kind": "video"})
            last = gen["result"] if gen["ok"] else None
        if last:
            args["frames"] = last["frames"]
            args.setdefault("fps", last.get("fps", 8))
    if name in ("flipper_music_save",) and not args.get("fmf"):
        last = _LAST.get(session + ":music")
        if last:
            args["fmf"] = last["fmf"]
    if name == "generate_flipper_media" and not args.get("prompt"):
        args["prompt"] = message
    if name == "compose_flipper_music" and not args.get("prompt") and not args.get("preset"):
        args["prompt"] = message
    call = run_tool(name, args)
    if call["ok"] and isinstance(call["result"], dict):
        if name == "generate_flipper_media":
            _LAST[session + ":media"] = call["result"]
        if name == "compose_flipper_music":
            _LAST[session + ":music"] = call["result"]
    return call


def _run_ai(history: list[dict], message: str, provider: str, session: str = "default") -> tuple[str, list[dict], str | None]:
    from . import providers
    msgs = [{"role": m["role"], "content": m["content"]} for m in history[-8:] if m["role"] in ("user", "assistant")]
    from . import knowledge
    kb_ctx = knowledge.format_context(message, top_k=2, max_chars=1600)
    user_content = message + ("\n\n" + kb_ctx if kb_ctx else "")
    msgs.append({"role": "user", "content": user_content})
    calls: list[dict] = []
    system = _system_prompt()
    names = {t["name"] for t in tool_list()}
    for _ in range(MAX_STEPS):
        try:
            r = providers.chat(msgs, system=system, provider=provider, timeout=90)
        except Exception as e:
            return "", calls, f"KI-Anbieter nicht erreichbar: {str(e)[:200]}"
        text = r.get("text", "")
        d = _extract_json(text)
        if not d:
            return text.strip(), calls, None
        if d.get("tool"):
            name = str(d["tool"])
            args = d.get("arguments") if isinstance(d.get("arguments"), dict) else {}
            msgs.append({"role": "assistant", "content": json.dumps({"tool": name, "arguments": args})})
            if name not in names:
                msgs.append({"role": "user", "content": f"Tool-Ergebnis: Unbekanntes Tool {name}."})
                continue
            call = _exec_ai(session, name, args, message)
            calls.append(call)
            slim = call["text"]
            try:
                o = json.loads(slim)
                if isinstance(o, dict) and isinstance(o.get("frames"), list):
                    o = {**o, "frames": f"[{len(o['frames'])} Frames 128x64]"}
                    slim = json.dumps(o, ensure_ascii=False)
            except (json.JSONDecodeError, TypeError):
                pass
            msgs.append({"role": "user", "content": "Tool-Ergebnis " + name + ": " + _short(slim, 2500)})
            continue
        if "reply" in d:
            return str(d["reply"]).strip(), calls, None
        return text.strip(), calls, None
    return "Ich habe die maximale Anzahl an Tool-Schritten erreicht. Die Ergebnisse stehen in den Tool-Karten.", calls, None


# ------------------------------------------------------------------ Chat
def _exec(session: str, name: str, args: dict) -> dict:
    args = dict(args or {})
    if name == "flipper_media_upload" and args.pop("use_last", False):
        last = _LAST.get(session + ":media")
        if not last:
            return {"tool": name, "arguments": args, "ok": False, "result": {}, "text": "Keine Grafik vorhanden.", "ms": 0}
        args = {"frames": last["frames"], "name": last.get("scene", "studio_anim"), "fps": last.get("fps", 8)}
    if name == "flipper_music_save" and args.pop("use_last", False):
        last = _LAST.get(session + ":music")
        if not last:
            return {"tool": name, "arguments": args, "ok": False, "result": {}, "text": "Keine Musik vorhanden.", "ms": 0}
        args = {"fmf": last["fmf"], "name": last.get("name", "flipper_track")}
    call = run_tool(name, args)
    if call["ok"] and isinstance(call["result"], dict):
        if name == "generate_flipper_media":
            _LAST[session + ":media"] = call["result"]
        if name == "compose_flipper_music":
            _LAST[session + ":music"] = call["result"]
    return call


def chat(message: str, session: str = "default", provider: str | None = None, force_local: bool = False) -> dict:
    from . import providers
    message = (message or "").strip()
    if not message:
        return {"ok": False, "error": "Leere Nachricht."}
    with _LOCK:
        history_ = SESSIONS.setdefault(session, [])
        snapshot = list(history_)
    pid = "" if force_local else (provider or providers.active_provider())
    calls: list[dict] = []
    engine = "lokaler Router"
    reply = ""
    note = None
    media = music = None
    if pid:
        reply, calls, err = _run_ai(snapshot, message, pid, session)
        engine = f"KI ({pid})"
        if err and not calls:
            note = err + " – lokaler Router verwendet."
            pid = ""
    if not pid:
        plan = route_local(message)
        parts = []
        for name, args in plan:
            if name == "__list_tools__":
                tl = tool_list()
                parts.append(f"{len(tl)} MCP-Tools verfügbar: " + ", ".join(t["name"] for t in tl) + ".")
                continue
            if name == "__help__":
                parts.append(HELP)
                continue
            call = _exec(session, name, args)
            calls.append(call)
            parts.append(summarize(call))
        if not plan:
            parts.append("Das habe ich ohne KI-Anbieter nicht eindeutig erkannt. " + HELP)
        reply = " ".join(parts)
    else:
        if reply and ('"tool"' in reply or reply.lstrip().startswith("{")):
            d = _extract_json(reply)
            if d and d.get("tool") and d["tool"] in {t["name"] for t in tool_list()}:
                calls.append(_exec_ai(session, str(d["tool"]), d.get("arguments") or {}, message))
            reply = ""
        if not reply:
            reply = " ".join(summarize(c) for c in calls) or "Erledigt."
    for c in calls:
        if c["ok"] and isinstance(c["result"], dict):
            if c["tool"] == "generate_flipper_media":
                media = c["result"]
            if c["tool"] == "compose_flipper_music":
                music = c["result"]
    if note:
        reply = note + " " + reply
    user_msg = {"id": uuid.uuid4().hex[:8], "role": "user", "content": message}
    bot_msg = {"id": uuid.uuid4().hex[:8], "role": "assistant", "content": reply, "calls": calls, "engine": engine}
    with _LOCK:
        history_ = SESSIONS.setdefault(session, [])
        history_.extend([user_msg, bot_msg])
        del history_[:-60]
        out = list(history_)
    return {"ok": True, "reply": reply, "calls": calls, "engine": engine, "provider": pid,
            "media": media, "music": music, "messages": out}


def history(session: str = "default") -> dict:
    with _LOCK:
        return {"ok": True, "messages": list(SESSIONS.get(session, []))}


def clear(session: str = "default") -> dict:
    with _LOCK:
        SESSIONS[session] = []
    return {"ok": True, "messages": []}


def status() -> dict:
    from . import providers
    from .manager import get_manager
    m = get_manager()
    pid = providers.active_provider()
    label = providers.PROVIDERS[pid]["label"] if pid else ""
    return {"ok": True, "tool_count": len(tool_list()), "tools": [t["name"] for t in tool_list()],
            "hardware_connected": not m.is_sandbox, "mode_label": m.active.mode_label,
            "provider": pid, "provider_label": label}
