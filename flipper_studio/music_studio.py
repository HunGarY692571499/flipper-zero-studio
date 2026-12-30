"""Musik-Studio: lokale Komposition für den Flipper-Zero-Piezo (Flipper Music Format .fmf).

Lokales, seed-basiertes Motiv-/Markov-Kompositionsmodell mit Musiktheorie-Skalen.
Optionaler KI-Boost mit strikter .fmf-Validierung und automatischem Fallback.
"""
from __future__ import annotations

import hashlib
import random
import re

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

SCALES = {
    "major": [0, 2, 4, 5, 7, 9, 11],
    "minor": [0, 2, 3, 5, 7, 8, 10],
    "dorian": [0, 2, 3, 5, 7, 9, 10],
    "phrygian": [0, 1, 3, 5, 7, 8, 10],
    "harmonic_minor": [0, 2, 3, 5, 7, 8, 11],
    "pentatonic_minor": [0, 3, 5, 7, 10],
    "pentatonic_major": [0, 2, 4, 7, 9],
    "lydian": [0, 2, 4, 6, 7, 9, 11],
}

STYLES = {
    "chiptune": {"label": "Chiptune / 8-Bit", "scale": "major", "bpm": 150, "roots": ["C", "G", "D"],
                 "rhythm": [(4, 4), (8, 3), (8, 2), (16, 1)], "leap": 0.25, "arp": 0.35, "rest": 0.08, "octave": 5},
    "synthwave": {"label": "Cyberpunk / Synthwave", "scale": "minor", "bpm": 110, "roots": ["A", "D", "E"],
                  "rhythm": [(8, 4), (4, 3), (16, 2), (2, 1)], "leap": 0.3, "arp": 0.45, "rest": 0.1, "octave": 5},
    "dark": {"label": "Dark / Hacker", "scale": "phrygian", "bpm": 96, "roots": ["E", "A", "D"],
             "rhythm": [(4, 3), (8, 3), (2, 2), (16, 1)], "leap": 0.2, "arp": 0.2, "rest": 0.18, "octave": 4},
    "retro": {"label": "Retro-Game", "scale": "lydian", "bpm": 140, "roots": ["C", "F", "G"],
              "rhythm": [(8, 4), (4, 2), (16, 3)], "leap": 0.35, "arp": 0.4, "rest": 0.06, "octave": 5},
    "ambient": {"label": "Ambient / Calm", "scale": "pentatonic_major", "bpm": 70, "roots": ["C", "G", "F"],
                "rhythm": [(2, 3), (4, 3), (1, 1)], "leap": 0.15, "arp": 0.1, "rest": 0.2, "octave": 5},
    "alarm": {"label": "Alarm / Signal", "scale": "harmonic_minor", "bpm": 180, "roots": ["A", "E"],
              "rhythm": [(16, 4), (8, 3), (4, 1)], "leap": 0.6, "arp": 0.2, "rest": 0.12, "octave": 6},
    "lofi": {"label": "Lo-Fi / Melancholic", "scale": "dorian", "bpm": 82, "roots": ["D", "A", "G"],
             "rhythm": [(4, 3), (8, 2), (2, 2)], "leap": 0.18, "arp": 0.15, "rest": 0.2, "octave": 5},
    "bass": {"label": "Bass / Arpeggio", "scale": "pentatonic_minor", "bpm": 124, "roots": ["A", "E", "G"],
             "rhythm": [(8, 4), (16, 3), (4, 1)], "leap": 0.4, "arp": 0.7, "rest": 0.08, "octave": 4},
}

MOODS = {
    "energetic": {"label": "Energetisch", "bpm": 15, "rest": -0.04},
    "happy": {"label": "Fröhlich", "bpm": 8, "rest": -0.02, "scale": "major"},
    "dark": {"label": "Düster", "bpm": -8, "rest": 0.05, "scale": "phrygian"},
    "calm": {"label": "Ruhig", "bpm": -18, "rest": 0.08},
    "melancholic": {"label": "Melancholisch", "bpm": -10, "rest": 0.05, "scale": "minor"},
    "tense": {"label": "Spannung", "bpm": 5, "rest": 0.0, "scale": "harmonic_minor"},
    "neutral": {"label": "Neutral", "bpm": 0, "rest": 0.0},
}

_STYLE_WORDS = {
    "synthwave": ("cyberpunk", "synthwave", "synth", "cyber", "neon"),
    "chiptune": ("chiptune", "8-bit", "8bit", "8 bit"),
    "dark": ("dark", "hacker", "düster", "dunkel", "gothic"),
    "retro": ("retro", "game", "spiel", "arcade", "mario"),
    "ambient": ("ambient", "calm", "ruhig", "entspann", "chill"),
    "alarm": ("alarm", "signal", "warn", "sirene", "alert"),
    "lofi": ("lo-fi", "lofi", "melanchol", "traurig", "sad"),
    "bass": ("bass", "arpeggio", "arp"),
}
_MOOD_WORDS = {
    "energetic": ("energet", "schnell", "power", "action", "treibend"),
    "happy": ("fröhlich", "happy", "froh", "heiter"),
    "dark": ("düster", "dark", "finster"),
    "calm": ("ruhig", "calm", "sanft"),
    "melancholic": ("melanchol", "traurig", "sad"),
    "tense": ("spann", "tense", "thriller"),
}


class MusicError(ValueError):
    pass


def midi_to_freq(m: int) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def note_to_midi(name: str, octave: int) -> int:
    return 12 * (octave + 1) + NOTE_NAMES.index(name)


# ------------------------------------------------------------------ Parser
_NOTE_RE = re.compile(r"^(\d+)?(\.?)([A-Ga-gPp])(#|b)?(\d)?(\.?)$")


def parse_fmf(text: str) -> dict:
    """Parst und validiert .fmf. Liefert Header, Events (Frequenz/Dauer) und Fehlerliste."""
    header: dict = {}
    notes_raw = None
    errors: list[str] = []
    for line in (text or "").replace("\r", "").split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            errors.append(f"Ungültige Zeile: {line[:40]}")
            continue
        k, v = line.split(":", 1)
        k, v = k.strip(), v.strip()
        if k == "Notes":
            notes_raw = v
        else:
            header[k] = v
    if header.get("Filetype") != "Flipper Music Format":
        errors.append("Filetype muss 'Flipper Music Format' sein.")
    if header.get("Version", "0") != "0":
        errors.append("Version muss 0 sein.")

    def _int(key, default, lo, hi):
        try:
            val = int(header.get(key, default))
        except ValueError:
            errors.append(f"{key} ist keine Zahl.")
            return default
        if not lo <= val <= hi:
            errors.append(f"{key} außerhalb {lo}–{hi}.")
        return val

    bpm = _int("BPM", 120, 10, 400)
    duration = _int("Duration", 4, 1, 128)
    octave = _int("Octave", 4, 0, 8)
    if notes_raw is None:
        errors.append("Zeile 'Notes:' fehlt.")
        notes_raw = ""
    events = []
    cur_oct = octave
    whole_ms = 4 * 60000.0 / max(1, bpm)
    for tok in [t.strip() for t in notes_raw.split(",") if t.strip()]:
        m = _NOTE_RE.match(tok)
        if not m:
            errors.append(f"Ungültige Note: {tok}")
            continue
        dur_s, dot1, letter, acc, oct_s, dot2 = m.groups()
        dur = int(dur_s) if dur_s else duration
        if dur <= 0 or dur > 128:
            errors.append(f"Ungültige Dauer: {tok}")
            continue
        dotted = bool(dot1 or dot2)
        ms = whole_ms / dur * (1.5 if dotted else 1.0)
        if letter.upper() == "P":
            events.append({"token": tok, "note": "P", "midi": None, "freq": 0.0, "ms": round(ms, 2),
                           "duration": dur, "dotted": dotted})
            continue
        name = letter.upper()
        idx = NOTE_NAMES.index(name)
        if acc == "#":
            idx = (idx + 1) % 12
        elif acc == "b":
            idx = (idx - 1) % 12
        name = NOTE_NAMES[idx]
        if oct_s is not None:
            cur_oct = int(oct_s)
        midi = note_to_midi(name, cur_oct)
        events.append({"token": tok, "note": f"{name}{cur_oct}", "midi": midi, "freq": round(midi_to_freq(midi), 2),
                       "ms": round(ms, 2), "duration": dur, "dotted": dotted, "octave": cur_oct})
    total = sum(e["ms"] for e in events)
    return {"ok": not errors, "errors": errors, "bpm": bpm, "duration": duration, "octave": octave,
            "events": events, "note_count": len(events), "length_ms": round(total, 1),
            "length_s": round(total / 1000, 2)}


def validate_fmf(text: str) -> dict:
    r = parse_fmf(text)
    if r["ok"] and not r["events"]:
        r["ok"] = False
        r["errors"].append("Keine Noten vorhanden.")
    return r


def build_fmf(tokens: list[str], bpm: int, duration: int = 4, octave: int = 4) -> str:
    return ("Filetype: Flipper Music Format\nVersion: 0\n"
            f"BPM: {int(bpm)}\nDuration: {int(duration)}\nOctave: {int(octave)}\n"
            "Notes: " + ", ".join(tokens) + "\n")


# ------------------------------------------------------------------ Komposition
def detect_style(prompt: str, style: str = "") -> str:
    if style and style in STYLES:
        return style
    p = (prompt or "").lower()
    for sid, words in _STYLE_WORDS.items():
        if any(w in p for w in words):
            return sid
    return "chiptune"


def detect_mood(prompt: str, mood: str = "") -> str:
    if mood and mood in MOODS:
        return mood
    p = (prompt or "").lower()
    for mid, words in _MOOD_WORDS.items():
        if any(w in p for w in words):
            return mid
    return "neutral"


def _scale_midis(root: str, scale: str, lo: int, hi: int) -> list[int]:
    root_pc = NOTE_NAMES.index(root)
    ivs = SCALES[scale]
    return [m for m in range(lo, hi + 1) if (m - root_pc) % 12 in ivs]


def _fmt_note(midi: int, dur: int, prev_oct: list[int]) -> str:
    name = NOTE_NAMES[midi % 12]
    octv = midi // 12 - 1
    tok = f"{dur}{name}"
    if octv != prev_oct[0]:
        tok += str(octv)
        prev_oct[0] = octv
    return tok


def _phrase(rng: random.Random, scale: list[int], units: int, st: dict, start_idx: int,
            end_idx: int | None) -> list[tuple]:
    """Erzeugt (midi|None, duration), füllt genau 'units' Sechzehntel."""
    out: list[tuple] = []
    left = units
    idx = max(0, min(len(scale) - 1, start_idx))
    while left > 0:
        choices = [(d, w) for d, w in st["rhythm"] if 16 % d == 0 and 16 // d <= left]
        if not choices:
            choices = [(16, 1)]
        d = rng.choices([c[0] for c in choices], [c[1] for c in choices])[0]
        left -= 16 // d
        if rng.random() < st["rest"] and out and left > 0:
            out.append((None, d))
            continue
        if st["arp"] and rng.random() < st["arp"]:
            step = rng.choice((2, 2, 3, 4, -3, -4))
        elif rng.random() < st["leap"]:
            step = rng.choice((-4, -3, 3, 4, 5, -5))
        else:
            step = rng.choices((-2, -1, 1, 2, 0), (2, 4, 4, 2, 1))[0]
        nxt = idx + step
        if nxt < 0 or nxt >= len(scale):
            nxt = idx - step
        idx = max(0, min(len(scale) - 1, nxt))
        out.append((scale[idx], d))
    if end_idx is not None and out:
        # Kadenz am Phrasenende
        j = len(out) - 1
        out[j] = (scale[max(0, min(len(scale) - 1, end_idx))], out[j][1])
    return out


def compose(prompt: str = "", style: str = "", mood: str = "", bpm: int | None = None, bars: int = 8,
            seed: int | None = None, use_ai: bool = False, provider: str | None = None) -> dict:
    style = detect_style(prompt, style)
    mood = detect_mood(prompt, mood)
    st = dict(STYLES[style])
    md = MOODS[mood]
    bars = max(4, min(16, int(bars or 8)))
    tempo = int(bpm) if bpm else st["bpm"] + md["bpm"]
    tempo = max(40, min(260, tempo))
    st["rest"] = max(0.0, min(0.4, st["rest"] + md["rest"]))
    scale_name = st["scale"]
    if mood in ("happy", "dark", "melancholic", "tense") and style in ("chiptune", "retro", "synthwave", "bass"):
        scale_name = md.get("scale", scale_name)
    if seed is None:
        seed = int(hashlib.sha256(f"{prompt}|{style}|{mood}|{tempo}|{bars}".encode()).hexdigest()[:8], 16)
    rng = random.Random(int(seed))
    root = rng.choice(st["roots"])
    base_oct = st["octave"]
    lo = note_to_midi("C", max(3, base_oct - 1))
    hi = min(note_to_midi("C", 7), note_to_midi("C", min(7, base_oct + 2)) - 1)
    scale = _scale_midis(root, scale_name, lo, hi)
    tonics = [i for i, m in enumerate(scale) if (m - NOTE_NAMES.index(root)) % 12 == 0]
    tonic = tonics[len(tonics) // 2] if tonics else 0
    fifth = min(len(scale) - 1, tonic + (4 if len(SCALES[scale_name]) == 7 else 3))

    # Form
    if bars <= 4:
        form = ["A", "B"]
    elif bars <= 8:
        form = ["A", "A", "B", "A"]
    else:
        form = ["A", "A", "B", "B", "A", "A"] if bars % 6 == 0 else ["A", "B", "A", "B"]
    seg_bars = bars / len(form)
    seg_units = int(round(seg_bars * 16))

    phrase_a = _phrase(rng, scale, seg_units, st, tonic + rng.choice((0, 2, 4)), fifth)
    phrase_b = _phrase(rng, scale, seg_units, st, min(len(scale) - 1, tonic + rng.choice((3, 4, 5))), tonic)
    seq: list[tuple] = []
    seen_a = 0
    for i, part in enumerate(form):
        ph = list(phrase_a if part == "A" else phrase_b)
        if part == "A":
            seen_a += 1
            if seen_a == 2 and len(ph) > 2:
                # A': kleine Variation in der Mitte
                j = rng.randrange(1, len(ph) - 1)
                if ph[j][0] is not None:
                    k = scale.index(ph[j][0])
                    ph[j] = (scale[max(0, min(len(scale) - 1, k + rng.choice((-1, 1, 2))))], ph[j][1])
        if i == len(form) - 1 and ph:
            ph[-1] = (scale[tonic], 2)
        seq.extend(ph)

    tokens: list[str] = []
    prev = [base_oct]
    for midi, d in seq:
        tokens.append(f"{d}P" if midi is None else _fmt_note(midi, d, prev))
    fmf = build_fmf(tokens, tempo, 4, base_oct)
    engine = "lokal (Motiv-/Markov-Modell)"
    ai_info = None
    if use_ai:
        ai_info = _ai_compose(prompt, style, mood, tempo, bars, provider)
        if ai_info and ai_info.get("fmf"):
            fmf = ai_info["fmf"]
            engine = f"KI ({ai_info.get('provider')})"
    parsed = parse_fmf(fmf)
    return {"ok": True, "fmf": fmf, "style": style, "style_label": STYLES[style]["label"], "mood": mood,
            "mood_label": MOODS[mood]["label"], "bpm": parsed["bpm"], "bars": bars, "seed": int(seed),
            "root": root, "scale": scale_name, "form": "-".join(form), "engine": engine, "ai": ai_info,
            "parsed": parsed, "name": suggest_name(prompt, style)}


def suggest_name(prompt: str, style: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", prompt or "")
    base = "_".join(words[:3]).lower() if words else style
    return (base or style)[:32]


def _ai_compose(prompt: str, style: str, mood: str, bpm: int, bars: int, provider: str | None) -> dict | None:
    from . import providers
    pid = provider or providers.active_provider()
    if not pid:
        return {"error": "Kein KI-Anbieter aktiv, lokales Modell verwendet."}
    sys_prompt = (
        "Du komponierst monophone Melodien für den Flipper-Zero-Piezo. Antworte NUR mit einer gültigen "
        "Flipper-Music-Format-Datei:\nFiletype: Flipper Music Format\nVersion: 0\nBPM: <40-260>\nDuration: 4\n"
        "Octave: <4-6>\nNotes: <kommagetrennt, z. B. 8C5, 8E, 4G, 4P; Dauer 1,2,4,8,16,32 optional punktiert, P=Pause>\n"
        f"Stil: {style}, Stimmung: {mood}, BPM etwa {bpm}, Länge etwa {bars} Takte. Tonumfang C4 bis C7.")
    try:
        r = providers.chat([{"role": "user", "content": prompt or f"{style} {mood}"}], system=sys_prompt,
                           provider=pid, timeout=60)
        text = r["text"]
        i = text.find("Filetype:")
        if i < 0:
            return {"provider": pid, "error": "KI lieferte kein .fmf, lokales Modell verwendet."}
        raw_fmf = text[i:].split(chr(96) * 3)[0].strip()
        # Nur gültige FMF-Kopfzeilen + Notes behalten (Trailing-Erklärungen abschneiden)
        kept = []
        for ln in raw_fmf.splitlines():
            st = ln.strip()
            if not st:
                continue
            if re.match(r"^(Filetype|Version|BPM|Duration|Octave|Notes)\s*:", st, re.I):
                kept.append(st)
                if st.lower().startswith("notes:"):
                    break
        fmf = "\n".join(kept) + "\n"
        v = validate_fmf(fmf)
        if not v["ok"]:
            return {"provider": pid, "error": "KI-.fmf ungültig, lokales Modell verwendet: " + "; ".join(v["errors"][:3])}
        return {"provider": pid, "fmf": fmf}
    except Exception as e:
        return {"provider": pid, "error": f"KI nicht verfügbar, lokales Modell verwendet: {str(e)[:160]}"}


PRESETS = {
    "nokia": ("Nokia-Klingelton", "Filetype: Flipper Music Format\nVersion: 0\nBPM: 180\nDuration: 4\nOctave: 5\nNotes: 8E6, 8D6, 4F#5, 4G#5, 8C#6, 8B5, 4D5, 4E5, 8B5, 8A5, 4C#5, 4E5, 2A5\n"),
    "tetris": ("Tetris (Korobeiniki)", "Filetype: Flipper Music Format\nVersion: 0\nBPM: 144\nDuration: 4\nOctave: 5\nNotes: 4E5, 8B4, 8C5, 4D5, 8C5, 8B4, 4A4, 8A4, 8C5, 4E5, 8D5, 8C5, 4B4, 8C5, 4D5, 4E5, 4C5, 4A4, 4A4, 8P\n"),
    "mario": ("Mario-Thema", "Filetype: Flipper Music Format\nVersion: 0\nBPM: 200\nDuration: 4\nOctave: 5\nNotes: 8E5, 8E5, 8P, 8E5, 8P, 8C5, 8E5, 4G5, 4P, 4G4\n"),
    "imperial": ("Imperial March", "Filetype: Flipper Music Format\nVersion: 0\nBPM: 104\nDuration: 4\nOctave: 4\nNotes: 4G4, 4G4, 4G4, 8D#4, 8A#4, 4G4, 8D#4, 8A#4, 2G4, 4D5, 4D5, 4D5, 8D#5, 8A#4, 4F#4, 8D#4, 8A#4, 2G4\n"),
    "startup": ("Flipper Startsignal", "Filetype: Flipper Music Format\nVersion: 0\nBPM: 160\nDuration: 8\nOctave: 5\nNotes: 8C5, 8E5, 8G5, 4C6, 8P, 8G5, 4C6\n"),
}


def options() -> dict:
    return {"styles": [{"id": k, "label": v["label"], "bpm": v["bpm"]} for k, v in STYLES.items()],
            "moods": [{"id": k, "label": v["label"]} for k, v in MOODS.items()],
            "presets": [{"id": k, "label": v[0]} for k, v in PRESETS.items()]}


def preset(pid: str) -> dict:
    if pid not in PRESETS:
        raise MusicError(f"Unbekanntes Preset '{pid}'.")
    label, fmf = PRESETS[pid]
    return {"ok": True, "id": pid, "name": pid, "label": label, "fmf": fmf, "parsed": parse_fmf(fmf), "engine": "Preset"}


def _safe(name: str) -> str:
    n = re.sub(r"[^A-Za-z0-9_-]+", "_", (name or "").strip()).strip("_") or "flipper_track"
    return n[:40]


def save_to_flipper(fmf: str, name: str = "flipper_track") -> dict:
    from . import actions
    from .manager import get_manager
    v = validate_fmf(fmf)
    if not v["ok"]:
        raise MusicError("Ungültiges .fmf: " + "; ".join(v["errors"][:3]))
    m = get_manager()
    actions._ensure_dir(m, "/ext/music_player")
    path = f"/ext/music_player/{_safe(name)}.fmf"
    m.active.storage_write(path, fmf)
    return {**actions._mode(m), "ok": True, "path": path,
            "message": f"Gespeichert unter {path}" + (" (VM-Sandbox)" if m.is_sandbox else "")}


def play_on_flipper(fmf: str, name: str = "flipper_track") -> dict:
    from .manager import get_manager
    saved = save_to_flipper(fmf, name)
    m = get_manager()
    path = saved["path"]
    cmd = f'loader open "Music Player" "{path}"'
    try:
        out = m.active.cli(cmd)
        if out and any(w in out.lower() for w in ("not found", "error", "unknown", "failed")):
            cmd2 = f'loader open Music_Player "{path}"'
            out2 = m.active.cli(cmd2)
            if out2 and not any(w in out2.lower() for w in ("not found", "error", "unknown")):
                cmd, out = cmd2, out2
    except Exception as e:
        out = f"loader: {e}"
    return {**saved, "cli": cmd, "cli_output": (out or "").strip()[:300],
            "message": f"{saved['message']}. Music Player mit {path} gestartet."}


def list_library() -> dict:
    """Listet gespeicherte .fmf-Dateien unter /ext/music_player/."""
    from .manager import get_manager
    m = get_manager()
    items = []
    try:
        entries = m.active.storage_list("/ext/music_player")
    except Exception:
        entries = []
    for e in sorted(entries, key=lambda x: x.get("name", "")):
        if e.get("type") == "file" and e.get("name", "").lower().endswith(".fmf"):
            items.append({"name": e["name"][:-4], "filename": e["name"],
                          "path": f"/ext/music_player/{e['name']}", "size": e.get("size", 0)})
    return {"ok": True, "items": items}


def load_from_library(path: str) -> dict:
    from .manager import get_manager
    if not path or not path.startswith("/ext/music_player/") or not path.lower().endswith(".fmf"):
        raise MusicError("Ungültiger Musik-Pfad.")
    m = get_manager()
    fmf = m.active.storage_read(path).decode("utf-8", "replace")
    parsed = parse_fmf(fmf)
    name = path.rsplit("/", 1)[-1][:-4]
    return {"ok": True, "name": name, "path": path, "fmf": fmf, "parsed": parsed, "engine": "SD-Bibliothek"}
