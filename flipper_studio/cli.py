"""Kommandozeilen-Einstieg: flipper-studio <tui|ui|mcp|status|call|config>."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _server_command() -> list[str]:
    venv_py = PROJECT_ROOT / ".venv" / "bin" / "python"
    py = str(venv_py) if venv_py.exists() else sys.executable
    return [py, "-m", "flipper_studio", "mcp"]


def mcp_config_snippets() -> dict:
    cmd = _server_command()
    entry = {"command": cmd[0], "args": cmd[1:], "env": {"FLIPPER_STUDIO_MODE": "auto"}}
    return {
        "grok_build": {"mcpServers": {"flipper-zero": entry}},
        "claude_code_command": "claude mcp add flipper-zero -- " + " ".join(cmd),
        "claude_code": {"mcpServers": {"flipper-zero": entry}},
        "cursor": {"mcpServers": {"flipper-zero": entry}},
        "http_endpoint": "POST http://127.0.0.1:7337/mcp (JSON-RPC 2.0, wenn 'flipper-studio ui' läuft)",
        "hinweis": "Modus 'auto' nutzt einen per USB angeschlossenen Flipper, sonst die VM-Sandbox.",
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="flipper-studio", description="Flipper Zero Studio – MCP, Delfin-TUI, Web-UI mit VM-Sandbox")
    sub = p.add_subparsers(dest="cmd")
    t = sub.add_parser("tui", help="Animierte Delfin-TUI starten")
    t.add_argument("--headless-demo", action="store_true", help="Nicht-interaktiver Snapshot")
    u = sub.add_parser("ui", help="Web-UI + VM-Sandbox starten")
    u.add_argument("--host", default="127.0.0.1")
    u.add_argument("--port", type=int, default=7337)
    sub.add_parser("mcp", help="MCP-Server (JSON-RPC über stdio)")
    s = sub.add_parser("status", help="Hardware-/BT-/Sandbox-Status")
    s.add_argument("--json", action="store_true")
    c = sub.add_parser("call", help="MCP-Tool direkt aufrufen: call <tool> '<json-args>'")
    c.add_argument("tool")
    c.add_argument("args", nargs="?", default="{}")
    sub.add_parser("config", help="MCP-Konfiguration für Grok Build / Claude Code / Cursor ausgeben")
    sub.add_parser("tools", help="MCP-Tools auflisten")
    a = p.parse_args(argv)

    if a.cmd == "mcp":
        from .mcp_server import serve_stdio
        serve_stdio()
        return 0
    if a.cmd == "tui":
        from .tui import run
        run(headless=a.headless_demo)
        return 0
    if a.cmd == "ui":
        from .web_ui import serve
        print(f"Flipper Zero Studio Web-UI: http://{a.host}:{a.port}", flush=True)
        serve(a.host, a.port)
        return 0
    if a.cmd == "status":
        from . import actions
        st = actions.status()
        if a.json:
            print(json.dumps(st, ensure_ascii=False, indent=2))
        else:
            print(f"Aktiver Modus : {st['mode_label']} ({st['active_mode']})")
            print(f"Hardware      : {'verbunden' if st['hardware_connected'] else 'nicht verbunden'}")
            usb = ", ".join(f"{x['port']}{' (Flipper)' if x['is_flipper'] else ''}" for x in st["ports"]["usb"]) or "keine"
            bt = ", ".join(x["port"] for x in st["ports"]["bluetooth"]) or "keine"
            print(f"USB-Ports     : {usb}")
            print(f"BT-Ports      : {bt}")
            print(f"ufbt          : {'installiert' if st['ufbt_installed'] else 'nicht installiert'}")
            if st.get("last_error"):
                print(f"Letzter Fehler: {st['last_error']}")
        return 0
    if a.cmd == "call":
        from .mcp_server import call_tool
        res = call_tool(a.tool, json.loads(a.args))
        print(res["content"][0]["text"])
        return 1 if res.get("isError") else 0
    if a.cmd == "config":
        print(json.dumps(mcp_config_snippets(), ensure_ascii=False, indent=2))
        return 0
    if a.cmd == "tools":
        from .mcp_server import TOOLS
        for tdef in TOOLS:
            print(f"{tdef['name']:<32} {tdef['description']}")
        return 0
    p.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
