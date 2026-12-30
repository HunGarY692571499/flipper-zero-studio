"""KI-Anbieter und Abo-/CLI-Brücken für das Vibecoding.

API-Anbieter (Schlüssel + Modell) und lokal installierte CLIs (Abos) werden
gemeinsam verwaltet. Einstellungen liegen in ~/.config/flipper-zero-studio/providers.json
(Dateirechte 0600), niemals im Git-Repo. Schlüssel werden in allen Ausgaben maskiert.
"""
from __future__ import annotations

import base64
import contextvars
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

PROVIDERS: dict[str, dict] = {
    "xai": {"label": "xAI (Grok)", "kind": "openai", "base_url": "https://api.x.ai/v1",
            "env": "XAI_API_KEY", "model": "grok-4",
            "models": ["grok-4", "grok-4-fast-non-reasoning", "grok-3", "grok-3-mini"],
            "image_model": "grok-2-image"},
    "openai": {"label": "OpenAI (GPT)", "kind": "openai", "base_url": "https://api.openai.com/v1",
               "env": "OPENAI_API_KEY", "model": "gpt-5",
               "models": ["gpt-5", "gpt-5-mini", "gpt-4.1", "gpt-4.1-mini"],
               "image_model": "gpt-image-1"},
    "openrouter": {"label": "OpenRouter", "kind": "openai", "base_url": "https://openrouter.ai/api/v1",
                   "env": "OPENROUTER_API_KEY", "model": "anthropic/claude-sonnet-4.5",
                   "models": ["anthropic/claude-sonnet-4.5", "openai/gpt-5", "google/gemini-2.5-pro", "qwen/qwen3-coder"]},
    "huggingface": {"label": "Hugging Face", "kind": "openai", "base_url": "https://router.huggingface.co/v1",
                    "env": "HF_TOKEN", "model": "Qwen/Qwen3-Coder-Next",
                    "models": ["Qwen/Qwen3-Coder-Next", "Qwen/Qwen2.5-Coder-32B-Instruct", "Qwen/Qwen3.8-27B",
                               "deepseek-ai/DeepSeek-V4.1-Flash", "meta-llama/Llama-3.3-70B-Instruct"],
                    "image_model": "black-forest-labs/FLUX.1-schnell"},
    "google": {"label": "Google Gemini", "kind": "openai",
               "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
               "env": "GEMINI_API_KEY", "model": "gemini-2.5-pro",
               "models": ["gemini-2.5-pro", "gemini-2.5-flash"],
               "image_model": "imagen-3.0-generate-002"},
    "anthropic": {"label": "Anthropic (Claude)", "kind": "anthropic", "base_url": "https://api.anthropic.com/v1",
                  "env": "ANTHROPIC_API_KEY", "model": "claude-sonnet-4-5-20250929",
                  "models": ["claude-sonnet-4-5-20250929", "claude-sonnet-4-20250514", "claude-opus-4-20250514", "claude-3-5-haiku-20241022"]},
    "ollama": {"label": "Ollama (lokal)", "kind": "ollama", "base_url": "http://127.0.0.1:11434/v1",
               "env": None, "model": "", "models": []},
    "custom": {"label": "Eigener OpenAI-kompatibler Endpunkt", "kind": "openai", "base_url": "",
               "env": "FLIPPER_STUDIO_CUSTOM_API_KEY", "model": "", "models": []},
    "opencode": {"label": "OpenCode (CLI/Abo)", "kind": "cli", "binary": "opencode", "model": "", "models": []},
    "claude_cli": {"label": "Claude Code (CLI/Abo)", "kind": "cli", "binary": "claude", "model": "", "models": []},
    "codex_cli": {"label": "Codex (CLI/Abo)", "kind": "cli", "binary": "codex", "model": "", "models": []},
    "grok_cli": {"label": "Grok CLI (Abo)", "kind": "cli", "binary": "grok", "model": "", "models": []},
}


class ProviderError(Exception):
    pass


# ---- Hosted-Modus (z. B. Hugging Face Space) -------------------------------
# Auf einem öffentlichen Server dürfen API-Schlüssel nicht in einer gemeinsamen
# providers.json landen. Dort schickt jeder Browser seine eigenen Einstellungen
# pro Request im Header X-FZS-Providers mit; der Server hält sie nur für die
# Dauer des Requests im Kontext und schreibt nichts auf die Platte.
_REQUEST: contextvars.ContextVar = contextvars.ContextVar("flipper_studio_request", default=None)
_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def hosted_mode() -> bool:
    flag = os.environ.get("FLIPPER_STUDIO_HOSTED", "").strip().lower()
    if flag in ("1", "true", "yes", "on"):
        return True
    if flag in ("0", "false", "no", "off"):
        return False
    return bool(os.environ.get("SPACE_ID"))


def bind_request(session: str = "", providers_header: str = ""):
    """Setzt Session-ID und (im Hosted-Modus) Browser-Anbieter für den aktuellen Request."""
    sid = session.strip() if session else ""
    if not _SESSION_RE.match(sid):
        sid = ""
    cfg = None
    if providers_header and len(providers_header) < 16384:
        try:
            data = json.loads(base64.b64decode(providers_header.encode("ascii"), validate=True).decode("utf-8"))
            if isinstance(data, dict):
                provs = data.get("providers") if isinstance(data.get("providers"), dict) else {}
                clean = {}
                for pid, entry in provs.items():
                    if pid in PROVIDERS and isinstance(entry, dict):
                        clean[pid] = {k: str(v)[:4096] for k, v in entry.items()
                                      if k in ("api_key", "model", "base_url", "label") and isinstance(v, (str, int, float))}
                active = data.get("active") if data.get("active") in PROVIDERS else ""
                cfg = {"active": active or "", "providers": clean}
        except Exception:
            cfg = None
    return _REQUEST.set({"session": sid, "cfg": cfg})


def reset_request(token) -> None:
    try:
        _REQUEST.reset(token)
    except Exception:
        pass


def current_session() -> str:
    req = _REQUEST.get()
    return (req or {}).get("session", "")


def config_path() -> Path:
    env = os.environ.get("FLIPPER_STUDIO_CONFIG")
    if env:
        return Path(env).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "flipper-zero-studio" / "providers.json"


def load_config() -> dict:
    if hosted_mode():
        req = _REQUEST.get()
        cfg = (req or {}).get("cfg")
        if isinstance(cfg, dict):
            return {"active": cfg.get("active", ""), "providers": {k: dict(v) for k, v in cfg.get("providers", {}).items()}}
        return {"active": "", "providers": {}}
    p = config_path()
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("active", "")
                data.setdefault("providers", {})
                return data
        except Exception:
            pass
    return {"active": "", "providers": {}}


def save_config(cfg: dict) -> Path:
    if hosted_mode():
        req = _REQUEST.get()
        if req is not None:
            req["cfg"] = {"active": cfg.get("active", ""), "providers": {k: dict(v) for k, v in cfg.get("providers", {}).items()}}
        return config_path()
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(p.parent, 0o700)
    except OSError:
        pass
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)
    os.chmod(p, 0o600)
    return p


def mask_key(key: str | None) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "****"
    return f"{key[:3]}...{key[-4:]}"


def _settings(pid: str, cfg: dict | None = None) -> dict:
    if pid not in PROVIDERS:
        raise ProviderError(f"Unbekannter Anbieter '{pid}'. Verfügbar: {', '.join(PROVIDERS)}")
    cfg = cfg or load_config()
    spec = PROVIDERS[pid]
    saved = cfg.get("providers", {}).get(pid, {})
    env_key = (os.environ.get(spec["env"]) if spec.get("env") else "") or ""
    if hosted_mode():
        env_key = ""  # Server-Umgebungsvariablen gehören dem Betreiber, nicht den Besuchern
    key = saved.get("api_key") or env_key
    source = ("browser" if hosted_mode() else "config") if saved.get("api_key") else ("env" if key else "")
    return {
        "api_key": key,
        "key_source": source,
        "model": saved.get("model") or spec.get("model", ""),
        "base_url": (saved.get("base_url") or spec.get("base_url", "")).rstrip("/"),
    }


def cli_path(pid: str) -> str | None:
    spec = PROVIDERS.get(pid, {})
    return shutil.which(spec["binary"]) if spec.get("binary") else None


def ollama_models(base_url: str | None = None, timeout: float = 1.5) -> list[str]:
    base = (base_url or _settings("ollama")["base_url"]).rstrip("/")
    root = base[:-3] if base.endswith("/v1") else base
    try:
        with urllib.request.urlopen(root + "/api/tags", timeout=timeout) as r:
            data = json.loads(r.read().decode())
        return [m.get("name", "") for m in data.get("models", []) if m.get("name")]
    except Exception:
        return []


def is_configured(pid: str, cfg: dict | None = None) -> bool:
    spec = PROVIDERS[pid]
    s = _settings(pid, cfg)
    if spec["kind"] == "cli":
        return cli_path(pid) is not None
    if spec["kind"] == "ollama":
        return bool(ollama_models(s["base_url"]))
    if pid == "custom":
        return bool(s["base_url"] and s["model"])
    return bool(s["api_key"])


def list_providers(check_ollama: bool = True) -> dict:
    cfg = load_config()
    out = []
    for pid, spec in PROVIDERS.items():
        s = _settings(pid, cfg)
        label = spec["label"]
        if pid == "custom" and cfg.get("providers", {}).get("custom", {}).get("label"):
            label = cfg["providers"]["custom"]["label"]
        item = {"id": pid, "label": label, "kind": spec["kind"], "model": s["model"],
                "models": list(spec.get("models", [])), "image_capable": bool(spec.get("image_model"))}
        if spec["kind"] == "cli":
            path = cli_path(pid)
            item.update({"installed": bool(path), "path": path, "configured": bool(path)})
        elif spec["kind"] == "ollama":
            models = ollama_models(s["base_url"]) if check_ollama else []
            item.update({"base_url": s["base_url"], "models": models, "configured": bool(models),
                         "installed": shutil.which("ollama") is not None})
            if not item["model"] and models:
                item["model"] = models[0]
        else:
            if pid == "custom":
                item["custom_label"] = cfg.get("providers", {}).get("custom", {}).get("label", "")
            item.update({"base_url": s["base_url"], "env": spec.get("env"), "key_masked": mask_key(s["api_key"]),
                         "key_source": s["key_source"], "configured": is_configured(pid, cfg)})
        out.append(item)
    hosted = hosted_mode()
    return {"active": active_provider(cfg), "config_path": "Browser (nur diese Sitzung)" if hosted else str(config_path()),
            "storage": "browser" if hosted else "server", "hosted": hosted, "providers": out}


def active_provider(cfg: dict | None = None) -> str:
    cfg = cfg or load_config()
    a = cfg.get("active") or ""
    if a in PROVIDERS and is_configured(a, cfg):
        return a
    for pid in ("xai", "anthropic", "openai", "openrouter", "google", "huggingface", "claude_cli",
                "opencode", "codex_cli", "grok_cli", "ollama", "custom"):
        try:
            if is_configured(pid, cfg):
                return pid
        except Exception:
            continue
    return ""


def set_active(pid: str) -> dict:
    if pid not in PROVIDERS:
        raise ProviderError(f"Unbekannter Anbieter '{pid}'")
    cfg = load_config()
    cfg["active"] = pid
    save_config(cfg)
    return {"ok": True, "active": pid, "configured": is_configured(pid, cfg),
            "storage": "browser" if hosted_mode() else "server"}


def update_provider(pid: str, api_key: str | None = None, model: str | None = None,
                    base_url: str | None = None, clear_key: bool = False, label: str | None = None) -> dict:
    if pid not in PROVIDERS:
        raise ProviderError(f"Unbekannter Anbieter '{pid}'")
    cfg = load_config()
    entry = cfg["providers"].setdefault(pid, {})
    if clear_key:
        entry.pop("api_key", None)
    elif api_key is not None and api_key.strip() and "..." not in api_key:
        entry["api_key"] = api_key.strip()
    if model is not None and model.strip():
        entry["model"] = model.strip()
    if base_url is not None:
        entry["base_url"] = base_url.strip()
    if label is not None and pid == "custom":
        if label.strip():
            entry["label"] = label.strip()[:60]
        else:
            entry.pop("label", None)
    save_config(cfg)
    s = _settings(pid, cfg)
    return {"ok": True, "id": pid, "model": s["model"], "base_url": s["base_url"],
            "key_masked": mask_key(s["api_key"]), "configured": is_configured(pid, cfg),
            "storage": "browser" if hosted_mode() else "server"}


# ---------------------------------------------------------------- Requests
def build_request(pid: str, messages: list[dict], system: str = "", model: str | None = None,
                  max_tokens: int = 8000) -> tuple[str, dict, bytes]:
    """Baut (url, headers, body) für einen Anbieter. Für Tests ohne Netzwerk nutzbar."""
    spec = PROVIDERS[pid]
    s = _settings(pid)
    model = model or s["model"]
    if spec["kind"] == "anthropic":
        url = s["base_url"] + "/messages"
        headers = {"content-type": "application/json", "x-api-key": s["api_key"], "anthropic-version": "2023-06-01"}
        body = {"model": model, "max_tokens": max_tokens, "messages": [m for m in messages if m["role"] != "system"]}
        sys_parts = [system] + [m["content"] for m in messages if m["role"] == "system"]
        if any(sys_parts):
            body["system"] = "\n\n".join(p for p in sys_parts if p)
    else:
        if not s["base_url"]:
            raise ProviderError("Für den eigenen Endpunkt fehlt die Basis-URL.")
        url = s["base_url"] + "/chat/completions"
        headers = {"content-type": "application/json"}
        if s["api_key"]:
            headers["authorization"] = "Bearer " + s["api_key"]
        if pid == "openrouter":
            headers["x-title"] = "Flipper Zero Studio"
        msgs = ([{"role": "system", "content": system}] if system else []) + messages
        body = {"model": model, "messages": msgs}
    return url, headers, json.dumps(body).encode("utf-8")


def parse_response(pid: str, data: dict) -> str:
    if PROVIDERS[pid]["kind"] == "anthropic":
        return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    choices = data.get("choices") or []
    if not choices:
        raise ProviderError(f"Leere Antwort: {json.dumps(data)[:300]}")
    msg = choices[0].get("message", {})
    content = msg.get("content")
    if isinstance(content, list):
        return "".join(c.get("text", "") for c in content if isinstance(c, dict))
    return content or ""


def http_post(url: str, headers: dict, body: bytes, timeout: float = 180.0) -> dict:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:400]
        raise ProviderError(f"HTTP {e.code} von {url.split('/')[2]}: {detail}") from None
    except urllib.error.URLError as e:
        raise ProviderError(f"Keine Verbindung zu {url.split('/')[2]}: {e.reason}") from None


def cli_command(pid: str, prompt: str, model: str | None = None) -> list[str]:
    binary = PROVIDERS[pid]["binary"]
    model = model or _settings(pid)["model"]
    if pid == "opencode":
        cmd = [binary, "run"]
        if model:
            cmd += ["-m", model]
        return cmd + [prompt]
    if pid == "claude_cli":
        cmd = [binary, "-p"]
        if model:
            cmd += ["--model", model]
        return cmd + [prompt]
    if pid == "codex_cli":
        cmd = [binary, "exec", "--skip-git-repo-check"]
        if model:
            cmd += ["-m", model]
        return cmd + [prompt]
    if pid == "grok_cli":
        return [binary, "-p", prompt]
    raise ProviderError(f"{pid} ist keine CLI")


def run_cli(pid: str, prompt: str, timeout: float = 600.0, runner=subprocess.run) -> str:
    path = cli_path(pid)
    if not path:
        raise ProviderError(f"{PROVIDERS[pid]['label']} ist nicht installiert (nicht im PATH).")
    cmd = cli_command(pid, prompt)
    cmd[0] = path
    proc = runner(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise ProviderError(f"{pid} endete mit Code {proc.returncode}: {(proc.stderr or proc.stdout)[-500:]}")
    return proc.stdout


def chat(messages: list[dict], system: str = "", provider: str | None = None, timeout: float = 180.0) -> dict:
    pid = provider or active_provider()
    if not pid:
        raise ProviderError("Kein KI-Anbieter eingerichtet.")
    spec = PROVIDERS[pid]
    if spec["kind"] == "cli":
        prompt = (system + "\n\n" if system else "") + "\n\n".join(
            ("Nutzer: " if m["role"] == "user" else "Assistent: ") + m["content"] for m in messages)
        text = run_cli(pid, prompt)
    else:
        if spec["kind"] != "ollama" and pid != "custom" and not _settings(pid)["api_key"]:
            raise ProviderError(f"Für {spec['label']} ist kein API-Schlüssel hinterlegt.")
        model = None
        if spec["kind"] == "ollama" and not _settings(pid)["model"]:
            models = ollama_models()
            if not models:
                raise ProviderError("Ollama ist nicht erreichbar oder hat keine Modelle.")
            model = models[0]
        url, headers, body = build_request(pid, messages, system, model)
        text = parse_response(pid, http_post(url, headers, body, timeout))
    return {"provider": pid, "label": spec["label"], "text": text}


def test_provider(pid: str) -> dict:
    if pid not in PROVIDERS:
        raise ProviderError(f"Unbekannter Anbieter '{pid}'")
    spec = PROVIDERS[pid]
    if spec["kind"] == "cli":
        path = cli_path(pid)
        if not path:
            return {"id": pid, "ok": False, "detail": f"{spec['binary']} wurde nicht im PATH gefunden."}
        try:
            proc = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=15)
            ver = (proc.stdout or proc.stderr).strip().splitlines()[:1]
            return {"id": pid, "ok": proc.returncode == 0, "detail": f"Installiert: {path} {' '.join(ver)}".strip()}
        except Exception as e:
            return {"id": pid, "ok": False, "detail": f"Gefunden unter {path}, aber Start fehlgeschlagen: {e}"}
    if spec["kind"] == "ollama":
        models = ollama_models()
        return {"id": pid, "ok": bool(models),
                "detail": ("Ollama erreichbar, Modelle: " + ", ".join(models)) if models else "Ollama nicht erreichbar oder keine Modelle installiert."}
    s = _settings(pid)
    if pid != "custom" and not s["api_key"]:
        return {"id": pid, "ok": False, "detail": f"Kein API-Schlüssel hinterlegt (oder {spec.get('env')} setzen)."}
    try:
        r = chat([{"role": "user", "content": "Antworte nur mit: OK"}], provider=pid, timeout=40)
        return {"id": pid, "ok": True, "detail": f"Antwort von {s['model'] or 'Standardmodell'}: {r['text'].strip()[:80]}"}
    except ProviderError as e:
        return {"id": pid, "ok": False, "detail": str(e)}


def fetch_models(pid: str, timeout: float = 12.0) -> dict:
    """Lädt die aktuelle Modellliste live vom Anbieter (OpenAI-kompatibel, Anthropic, Ollama)."""
    if pid not in PROVIDERS:
        raise ProviderError(f"Unbekannter Anbieter '{pid}'")
    spec = PROVIDERS[pid]
    s = _settings(pid)
    if spec["kind"] == "cli":
        return {"ok": True, "id": pid, "models": list(spec.get("models", [])), "source": "cli"}
    if spec["kind"] == "ollama":
        ms = ollama_models(s["base_url"], timeout=timeout)
        return {"ok": bool(ms), "id": pid, "models": ms, "source": "live" if ms else "offline"}
    if not s["base_url"]:
        return {"ok": False, "id": pid, "models": [], "error": "Basis-URL fehlt."}
    url = s["base_url"] + "/models"
    headers = {"accept": "application/json"}
    if spec["kind"] == "anthropic":
        if not s["api_key"]:
            return {"ok": False, "id": pid, "models": list(spec.get("models", [])), "error": "API-Schlüssel fehlt."}
        headers["x-api-key"] = s["api_key"]
        headers["anthropic-version"] = "2023-06-01"
    elif s["api_key"]:
        headers["authorization"] = "Bearer " + s["api_key"]
    elif pid != "openrouter":
        return {"ok": False, "id": pid, "models": list(spec.get("models", [])), "error": "API-Schlüssel fehlt."}
    try:
        req = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        raw = data.get("data") if isinstance(data, dict) else (data if isinstance(data, list) else [])
        ids = []
        for m in raw:
            mid = m.get("id") if isinstance(m, dict) else (str(m) if m else "")
            if mid and mid not in ids:
                ids.append(mid)
        if not ids:
            return {"ok": False, "id": pid, "models": list(spec.get("models", [])), "error": "Keine Modelle zurückgegeben."}
        # Kuratierte Defaults oben halten, wenn sie in der Live-Liste vorkommen
        defaults = [m for m in spec.get("models", []) if m in ids]
        rest = [m for m in ids if m not in defaults]
        merged = (defaults + rest)[:80]
        return {"ok": True, "id": pid, "models": merged, "total": len(ids), "source": "live"}
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:200]
        return {"ok": False, "id": pid, "models": list(spec.get("models", [])), "error": f"HTTP {e.code}: {detail}"}
    except Exception as e:
        return {"ok": False, "id": pid, "models": list(spec.get("models", [])), "error": str(e)[:200]}


def _fetch_bytes(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "SONARIS-Flipper-Studio/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def generate_image(prompt: str, provider: str | None = None, timeout: float = 60.0) -> dict:
    """Erzeugt ein echtes KI-Bild (PNG/JPEG Bytes) über den konfigurierten Anbieter.

    Unterstützt Hugging Face (FLUX.1-schnell via HF Router), OpenAI, xAI, Google Imagen.
    """
    cfg = load_config()
    candidates = [provider] if provider else [active_provider(cfg)]
    for fallback in ("huggingface", "openai", "xai", "google"):
        if fallback not in candidates and is_configured(fallback, cfg):
            candidates.append(fallback)
    pid = next((c for c in candidates if c and c in PROVIDERS and PROVIDERS[c].get("image_model") and is_configured(c, cfg)), "")
    if not pid:
        raise ProviderError("Kein bildfähiger KI-Anbieter eingerichtet (Hugging Face, OpenAI, xAI oder Google).")

    spec = PROVIDERS[pid]
    s = _settings(pid, cfg)
    model = spec["image_model"]
    # Prompt für klares 1-Bit-OLED-Ergebnis optimieren
    styled = (
        f"{prompt.strip()}. High-contrast minimalist black ink silhouette / clean pixel-friendly illustration "
        "on pure solid white background, bold shapes, no gray gradients, no watermark, crisp edges."
    )

    if pid == "huggingface":
        url = "https://router.huggingface.co/fal-ai/fal-ai/flux/schnell"
        headers = {"authorization": "Bearer " + s["api_key"], "content-type": "application/json"}
        body = json.dumps({"prompt": styled, "image_size": "landscape_16_9", "num_inference_steps": 4}).encode("utf-8")
        data = http_post(url, headers, body, timeout=timeout)
        imgs = data.get("images") or []
        if not imgs or not imgs[0].get("url"):
            raise ProviderError("Hugging Face hat kein Bild zurückgegeben.")
        img_bytes = _fetch_bytes(imgs[0]["url"], timeout=timeout)
        return {"ok": True, "provider": pid, "label": spec["label"], "model": model, "bytes": img_bytes}

    if pid in ("openai", "xai"):
        url = s["base_url"] + "/images/generations"
        headers = {"authorization": "Bearer " + s["api_key"], "content-type": "application/json"}
        payload = {"model": model, "prompt": styled, "n": 1}
        if pid == "openai":
            payload["size"] = "1024x1024"
        else:
            payload["response_format"] = "b64_json"
        data = http_post(url, headers, json.dumps(payload).encode("utf-8"), timeout=timeout)
        items = data.get("data") or []
        if not items:
            raise ProviderError(f"{spec['label']} lieferte kein Bild.")
        if items[0].get("b64_json"):
            img_bytes = base64.b64decode(items[0]["b64_json"])
        elif items[0].get("url"):
            img_bytes = _fetch_bytes(items[0]["url"], timeout=timeout)
        else:
            raise ProviderError(f"{spec['label']} lieferte unbekanntes Bildformat.")
        return {"ok": True, "provider": pid, "label": spec["label"], "model": model, "bytes": img_bytes}

    if pid == "google":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:predict?key={s['api_key']}"
        headers = {"content-type": "application/json"}
        payload = {"instances": [{"prompt": styled}], "parameters": {"sampleCount": 1, "aspectRatio": "16:9"}}
        data = http_post(url, headers, json.dumps(payload).encode("utf-8"), timeout=timeout)
        preds = data.get("predictions") or []
        b64 = preds[0].get("bytesBase64Encoded") if preds else ""
        if not b64:
            raise ProviderError("Google Imagen lieferte kein Bild.")
        return {"ok": True, "provider": pid, "label": spec["label"], "model": model, "bytes": base64.b64decode(b64)}

    raise ProviderError(f"Bildgenerierung wird für {spec['label']} nicht unterstützt.")
