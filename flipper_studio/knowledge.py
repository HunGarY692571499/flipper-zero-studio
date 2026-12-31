"""Lokale Flipper-Zero-Wissensdatenbank mit BM25-Retrieval und Systemprompt-Loader.

Indiziert alle Markdown-Dateien unter docs/knowledge/ nach docs/knowledge/index.json
und liefert ohne externe/bezahlte Dienste die relevantesten Fachabschnitte für den
Coding-Agenten (vibecoder.py), den Agent-Chat (agent_chat.py), MCP und die Web-UI.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
KNOWLEDGE_DIR = ROOT_DIR / "docs" / "knowledge"
INDEX_PATH = KNOWLEDGE_DIR / "index.json"
SYSTEM_PROMPT_PATH = ROOT_DIR / "docs" / "SYSTEM_PROMPT_SONARIS_ENGINE.md"

_TOKEN_RE = re.compile(r"[a-z0-9äöüß_][a-z0-9äöüß_.-]{1,}", re.I)

_STOPWORDS = frozenset({
    "der", "die", "das", "und", "oder", "für", "mit", "von", "auf", "ein", "eine",
    "einer", "eines", "einem", "einen", "den", "dem", "des", "ist", "sind", "wird",
    "werden", "nicht", "auch", "als", "bei", "aus", "nur", "wie", "man", "zur",
    "zum", "sich", "über", "nach", "unter", "durch", "kann", "muss", "alle",
    "the", "and", "for", "with", "from", "that", "this", "are", "was", "not",
})

_DOC_TAGS: dict[str, list[str]] = {
    "01_hardware_architektur": ["hardware", "stm32wb55", "mcu", "sram", "flash", "display", "st7567", "gpio", "pinout", "akku", "pmic", "bq25896", "bq27220", "buzzer", "vibro", "led"],
    "02_firmware_furi_os": ["firmware", "furios", "freertos", "furi", "record", "thread", "messagequeue", "mutex", "semaphore", "timer", "eventloop", "pubsub", "memmgr", "heap", "stack"],
    "03_fap_entwicklung_sdk_ufbt": ["fap", "application.fam", "manifest", "ufbt", "fbt", "sdk", "api", "88.6", "build", "debug", "gdb", "unittest", "kompilieren"],
    "04_gui_canvas_scenes_services": ["gui", "viewport", "viewdispatcher", "scenemanager", "canvas", "submenu", "popup", "textinput", "widget", "dialog", "input", "storage", "notification", "icons", "javascript", "mjs"],
    "05_cli_rpc_protobuf": ["cli", "rpc", "protobuf", "serial", "cdc", "230400", "screenstream", "virtualdisplay", "expansion", "uart", "commandstatus"],
    "06_dateiformate_referenz": ["dateiformate", "flipperformat", ".ir", ".sub", ".nfc", ".rfid", ".ibtn", ".fmf", ".bm", "meta.txt", "manifest.txt", "badusb", "duckyscript", ".u2f"],
    "07_funk_infrarot": ["infrarot", "ir", "nec", "necext", "samsung", "rc5", "rc6", "sirc", "kaseikyo", "raw", "universal", "blaupunkt", "tsop", "38khz", "infrared_send"],
    "08_funk_subghz": ["subghz", "cc1101", "ook", "ask", "fsk", "gfsk", "msk", "preset", "433", "868", "frequenz", "region", "princeton", "came", "nice", "eu"],
    "09_funk_nfc_rfid_ibutton": ["nfc", "st25r3916", "iso14443", "iso15693", "felica", "mifare", "ntag", "ultralight", "desfire", "rfid", "125khz", "em4100", "hid", "indala", "t5577", "ibutton", "dallas", "cyfral", "metakom"],
    "10_ble_usb_gpio_esp32_expansion": ["ble", "bluetooth", "usb", "hid", "cdc", "gpio", "uart", "usart", "lpuart", "spi", "i2c", "adc", "esp32", "devboard", "blackmagic", "swd", "expansion"],
    "11_fullstack_companion_mcp": ["fullstack", "companion", "python", "pyserial", "webserial", "webusb", "qflipper", "mcp", "dashboard", "momentum", "unleashed"],
    "12_recht_sicherheit_grenzen_de_eu": ["recht", "sicherheit", "deutschland", "eu", "bnetza", "red", "srd", "stgb", "202a", "202b", "202c", "303a", "grenzen", "legal"],
}

_CACHE: dict | None = None


def tokenize(text: str) -> list[str]:
    out: list[str] = []
    for tok in _TOKEN_RE.findall((text or "").lower()):
        tok = tok.strip(".-")
        if len(tok) >= 2 and tok not in _STOPWORDS:
            out.append(tok)
            if "_" in tok or "-" in tok or "." in tok:
                for part in re.split(r"[_.-]+", tok):
                    if len(part) >= 2 and part not in _STOPWORDS:
                        out.append(part)
    return out


def _extract_meta(text: str, stem: str) -> tuple[str, str, str]:
    title = stem
    stand = ""
    sources = ""
    for line in text.splitlines()[:15]:
        if line.startswith("# ") and title == stem:
            title = line[2:].strip()
        elif line.startswith("**Stand:**"):
            stand = line.replace("**Stand:**", "").strip()
        elif line.startswith("**Quellen:**"):
            sources = line.replace("**Quellen:**", "").strip()
    return title, stand, sources


def _chunk_markdown(path: Path) -> tuple[dict, list[dict]]:
    text = path.read_text(encoding="utf-8")
    stem = path.stem
    title, stand, sources = _extract_meta(text, stem)
    tags = list(_DOC_TAGS.get(stem, []))

    sections = re.split(r"(?m)^(?=##\s+)", text)
    chunks: list[dict] = []
    for idx, sec in enumerate(sections):
        sec = sec.strip()
        if not sec:
            continue
        lines = sec.splitlines()
        heading = lines[0].lstrip("#").strip() if lines[0].startswith("#") else title
        body = "\n".join(lines[1:]).strip() if lines[0].startswith("#") else sec
        if not body and idx == 0:
            continue
        chunk_id = f"{stem}#s{idx}"
        chunks.append({
            "id": chunk_id,
            "doc_id": stem,
            "file": path.name,
            "doc_title": title,
            "heading": heading,
            "tags": tags,
            "stand": stand,
            "sources": sources,
            "text": sec,
            "chars": len(sec),
        })
    doc_meta = {
        "id": stem,
        "file": path.name,
        "title": title,
        "stand": stand,
        "sources": sources,
        "tags": tags,
        "chunks": len(chunks),
        "chars": len(text),
    }
    return doc_meta, chunks


def build_index(write: bool = True) -> dict:
    """Erstellt den vollständigen Chunk- & Tag-Index aus docs/knowledge/*.md."""
    global _CACHE
    docs: list[dict] = []
    chunks: list[dict] = []
    if KNOWLEDGE_DIR.exists():
        for md in sorted(KNOWLEDGE_DIR.glob("*.md")):
            dmeta, dchunks = _chunk_markdown(md)
            docs.append(dmeta)
            chunks.extend(dchunks)
    payload = {
        "version": 1,
        "firmware_ref": "1.5.1",
        "sdk_api_ref": "88.6",
        "doc_count": len(docs),
        "chunk_count": len(chunks),
        "documents": docs,
        "chunks": chunks,
    }
    if write and KNOWLEDGE_DIR.exists():
        INDEX_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    _CACHE = None
    return payload


def _load_index() -> dict:
    global _CACHE
    if _CACHE is not None:
        return _CACHE
    if INDEX_PATH.exists():
        try:
            data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        except Exception:
            data = build_index(write=False)
    else:
        data = build_index(write=False)

    # Precompute BM25 stats in memory
    chunks = data.get("chunks", [])
    doc_freqs: Counter[str] = Counter()
    tokenized: list[tuple[Counter[str], int]] = []
    total_len = 0
    for ch in chunks:
        # Boost heading & tags by repeating them
        weighted = f"{ch.get('doc_title', '')} {ch.get('heading', '')} {ch.get('heading', '')} {' '.join(ch.get('tags', []))} {' '.join(ch.get('tags', []))} {ch.get('text', '')}"
        toks = tokenize(weighted)
        tf = Counter(toks)
        tokenized.append((tf, len(toks)))
        total_len += len(toks)
        for t in tf.keys():
            doc_freqs[t] += 1
    avgdl = (total_len / len(chunks)) if chunks else 1.0
    data["_bm25"] = {"df": doc_freqs, "tok": tokenized, "avgdl": avgdl, "n": len(chunks)}
    _CACHE = data
    return data


def list_documents() -> list[dict]:
    data = _load_index()
    return list(data.get("documents", []))


def get_document(doc_id: str) -> dict | None:
    clean = Path(doc_id).stem
    path = KNOWLEDGE_DIR / f"{clean}.md"
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8")
    title, stand, sources = _extract_meta(text, clean)
    return {
        "id": clean,
        "file": path.name,
        "title": title,
        "stand": stand,
        "sources": sources,
        "tags": _DOC_TAGS.get(clean, []),
        "content": text,
    }


def search(query: str, top_k: int = 5, doc_id: str | None = None) -> list[dict]:
    """Okapi-BM25-Suche über alle Wissens-Chunks (100 % lokal, kostenlos)."""
    data = _load_index()
    chunks = data.get("chunks", [])
    bm = data.get("_bm25") or {}
    q_tokens = tokenize(query)
    if not q_tokens or not chunks:
        return []

    df: Counter[str] = bm["df"]
    toks = bm["tok"]
    avgdl: float = bm["avgdl"]
    n_docs: int = bm["n"]
    k1, b = 1.5, 0.75

    scored: list[tuple[float, dict]] = []
    q_lower = query.lower().strip()
    for idx, ch in enumerate(chunks):
        if doc_id and ch.get("doc_id") != doc_id:
            continue
        tf, dl = toks[idx]
        score = 0.0
        for qt in q_tokens:
            f = tf.get(qt, 0)
            if f == 0:
                continue
            n_q = df.get(qt, 0)
            idf = math.log(1.0 + (n_docs - n_q + 0.5) / (n_q + 0.5))
            score += idf * (f * (k1 + 1.0)) / (f + k1 * (1.0 - b + b * dl / avgdl))
        # Exact phrase bonus
        if q_lower and q_lower in ch.get("text", "").lower():
            score += 2.5
        if score > 0:
            scored.append((score, ch))

    scored.sort(key=lambda item: item[0], reverse=True)
    out: list[dict] = []
    for score, ch in scored[: max(1, min(top_k, 15))]:
        excerpt = ch["text"]
        if len(excerpt) > 1400:
            excerpt = excerpt[:1400].rstrip() + " …"
        out.append({
            "id": ch["id"],
            "doc_id": ch["doc_id"],
            "file": ch["file"],
            "doc_title": ch["doc_title"],
            "heading": ch["heading"],
            "tags": ch["tags"],
            "stand": ch["stand"],
            "sources": ch["sources"],
            "score": round(score, 3),
            "excerpt": excerpt,
        })
    return out


def format_context(query: str, top_k: int = 3, max_chars: int = 3200) -> str:
    """Formatiert die relevantesten Wissens-Chunks kompakt für LLM-System-/User-Kontext."""
    hits = search(query, top_k=top_k)
    if not hits:
        return ""
    parts: list[str] = ["[SONARIS FLIPPER-WISSENSDATENBANK — RELEVANTE FACHABSCHNITTE]"]
    used = len(parts[0])
    for h in hits:
        block = f"### {h['doc_title']} — {h['heading']} ({h['file']})\n{h['excerpt']}\n"
        if used + len(block) > max_chars:
            remaining = max_chars - used - 20
            if remaining > 200:
                parts.append(block[:remaining].rstrip() + " …")
            break
        parts.append(block)
        used += len(block)
    return "\n".join(parts)


def load_system_prompt() -> str:
    """Lädt den SONARIS-Engine-Systemprompt aus docs/SYSTEM_PROMPT_SONARIS_ENGINE.md."""
    if SYSTEM_PROMPT_PATH.exists():
        return SYSTEM_PROMPT_PATH.read_text(encoding="utf-8").strip()
    return ""


def stats() -> dict:
    data = _load_index()
    return {
        "firmware_ref": data.get("firmware_ref", "1.5.1"),
        "sdk_api_ref": data.get("sdk_api_ref", "88.6"),
        "doc_count": data.get("doc_count", 0),
        "chunk_count": data.get("chunk_count", 0),
        "system_prompt_chars": len(load_system_prompt()),
        "index_exists": INDEX_PATH.exists(),
    }
