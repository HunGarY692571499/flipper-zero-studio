"""Flipper Zero Studio TUI: Vibecoding-Chat mit animiertem Delfin und OLED-Spiegel.

Klartext im Eingabefeld geht an den KI-Vibecoding-Agenten.
Nur Eingaben mit führendem '/' sind Studio-/Gerätebefehle.
"""
from __future__ import annotations

import shlex

from rich.console import Group
from rich.markdown import Markdown
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Footer, Input, RichLog, Static

from . import actions, dolphin, providers, vibecoder
from .manager import get_manager

ORANGE = "#ff8200"
AMBER = "#ffb347"
MUTED = "#8b949e"

HELP_MD = r"""
**Klartext** beschreibt deine App und geht an den **KI-Vibecoder**, z. B.
`Bau eine App zum Herzfrequenz messen` oder `mach das Menü größer` (ändert das aktive Projekt).

| Befehl | Wirkung |
| --- | --- |
| `/provider` | Anbieter & Abos anzeigen |
| `/provider use <id>` | Anbieter aktivieren (xai, openai, openrouter, huggingface, google, anthropic, ollama, custom, opencode, claude_cli, codex_cli, grok_cli) |
| `/provider key <id> <schlüssel>` | API-Schlüssel speichern (nur lokal, Rechte 0600) |
| `/provider model <id> <modell>` | Modell setzen |
| `/provider url <id> <basis-url>` | Basis-URL setzen (custom/ollama) |
| `/provider test [id]` | Verbindung bzw. CLI prüfen |
| `/files [appid]` | Projektdateien anzeigen |
| `/open <appid>` | Projekt als aktiv setzen |
| `/projects` | Vorhandene Projekte |
| `/show <datei>` | Datei des aktiven Projekts mit Syntaxfarben zeigen |
| `/run` · `/build` · `/deploy` | In VM-Sandbox starten · bauen (ufbt) · deployen |
| `/cli <befehl>` | Roher Flipper-CLI-Befehl |
| `/connect <auto\|usb\|bluetooth\|sandbox>` | Verbindung wählen |
| `/status` | Status & Ports |
| `/ir <signal>` · `/ir rx` · `/ir preset` | Blaupunkt-TV-Signal senden · empfangen · Preset |
| `/nfc` · `/subghz [hz]` · `/gpio …` · `/esp32` | Module |
| `/press <taste>` | up down left right ok back |
| `/ls [pfad]` · `/cat <pfad>` | SD-Karte |
| `/firmware [kanal]` · `/mcp` | Firmware-Releases · MCP-Konfiguration |
| `/raw on\|off` | Rohdaten zusätzlich anzeigen |
| `/clear` · `/quit` | Chat leeren · beenden |
"""


def compact_braille(pixels: list[list[int]], fx: int = 2, fy: int = 2) -> str:
    """Verkleinerter Braille-Spiegel: jeder Braille-Punkt fasst einen fx×fy-Block zusammen."""
    bits = {(0, 0): 0x01, (0, 1): 0x02, (0, 2): 0x04, (0, 3): 0x40,
            (1, 0): 0x08, (1, 1): 0x10, (1, 2): 0x20, (1, 3): 0x80}
    h = len(pixels)
    w = len(pixels[0]) if h else 0

    def on(x, y):
        for yy in range(y * fy, min(h, (y + 1) * fy)):
            for xx in range(x * fx, min(w, (x + 1) * fx)):
                if pixels[yy][xx]:
                    return True
        return False

    cols = (w // fx + 1) // 2
    rows = (h // fy + 3) // 4
    lines = []
    for cy in range(rows):
        line = ""
        for cx in range(cols):
            mask = 0
            for (dx, dy), bit in bits.items():
                if on(cx * 2 + dx, cy * 4 + dy):
                    mask |= bit
            line += chr(0x2800 + mask)
        lines.append(line)
    return "\n".join(lines)


def oled_lines(screen: dict, avail_width: int) -> tuple[list[str], str]:
    """Wählt volle (64 Spalten) oder kompakte (32 Spalten) OLED-Darstellung."""
    if avail_width >= 66:
        return screen["braille"].split("\n"), "128×64"
    return compact_braille(screen["pixels"]).split("\n"), "128×64 kompakt"


class FlipperStudioTUI(App):
    CSS = """
    Screen { background: #0b0d10; color: #d6dbe1; }
    #top { height: 9; }
    #dolphin { width: 36; border: round #2a3038; padding: 0 1; background: #12161c; }
    #oled { width: 1fr; border: round #2a3038; padding: 0 1; background: #0f0c08; color: #ffb347; overflow: hidden; }
    #middle { height: 1fr; }
    #chat { width: 1fr; border: round #2a3038; background: #0b0d10; padding: 0 1; scrollbar-size: 1 1; }
    #side { width: 38; border: round #2a3038; background: #12161c; padding: 0 1; }
    #cmd { border: tall #ff8200; background: #12161c; }
    Footer { background: #12161c; }
    Screen.narrow #top { layout: vertical; height: 20; }
    Screen.narrow #dolphin { width: 100%; height: 8; }
    Screen.narrow #oled { width: 100%; height: 12; }
    Screen.narrow #side { display: none; }
    Screen.short #top { layout: vertical; height: 12; }
    Screen.short #dolphin { display: none; }
    Screen.short #oled { width: 100%; height: 12; }
    Screen.veryshort #top { display: none; }
    """
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        Binding("f2", "providers", "Provider"),
        Binding("ctrl+r", "run_vm", "Run VM", priority=True),
        Binding("ctrl+b", "build", "Build", priority=True),
        Binding("ctrl+d", "deploy", "Deploy", priority=True),
        Binding("f3", "deploy", "Deploy"),
        Binding("f1", "help", "Hilfe"),
        Binding("ctrl+q", "quit", "Beenden", priority=True),
        Binding("ctrl+up", "oled_key('up')", "▲", show=False),
        Binding("ctrl+down", "oled_key('down')", "▼", show=False),
        Binding("ctrl+left", "oled_key('left')", "◀", show=False),
        Binding("ctrl+right", "oled_key('right')", "▶", show=False),
        Binding("ctrl+o", "oled_key('ok')", "OK", show=False),
        Binding("escape", "oled_key('back')", "Back", show=False),
    ]

    def __init__(self):
        super().__init__()
        self.tick = 0
        self.mood = "swim"
        self.active_app: str | None = None
        self.raw = False
        self.busy = False

    def compose(self) -> ComposeResult:
        with Horizontal(id="top"):
            yield Static(id="dolphin")
            yield Static(id="oled")
        with Horizontal(id="middle"):
            yield RichLog(id="chat", wrap=True, highlight=False, markup=False)
            yield Static(id="side")
        yield Input(placeholder="Beschreibe deine Flipper-App …   ·   /help für Befehle", id="cmd")
        yield Footer()

    def on_mount(self) -> None:
        self.mgr = get_manager()
        self.apply_layout(self.size.width, self.size.height)
        self.set_interval(0.4, self.animate)
        self.set_interval(1.0, self.refresh_panels)
        active = providers.active_provider()
        self.card("Flipper Zero Studio", [
            f"Modus: {self.mgr.active.mode_label}",
            "Beschreibe einfach deine App in ganzen Sätzen – der Vibecoder baut daraus ein Projekt.",
            (f"KI-Anbieter: {providers.PROVIDERS[active]['label']}" if active else
             "Kein KI-Anbieter verbunden – /provider zeigt, wie du xAI, OpenAI, OpenRouter, HF, Google, Ollama oder OpenCode verbindest. Offline-Vorlagen funktionieren sofort."),
        ], style=ORANGE)
        self.refresh_panels()
        self.query_one("#cmd", Input).focus()

    def on_resize(self, event) -> None:
        self.apply_layout(event.size.width, event.size.height)

    def apply_layout(self, width: int, height: int) -> None:
        self.screen.set_class(width < 112, "narrow")
        self.screen.set_class(height < 30, "short")
        self.screen.set_class(height < 16, "veryshort")

    # ---- Ausgabe -------------------------------------------------------
    @property
    def chat(self) -> RichLog:
        return self.query_one("#chat", RichLog)

    def card(self, title: str, lines: list[str], style: str = ORANGE) -> None:
        body = Text()
        for i, ln in enumerate(lines):
            body.append(ln + ("\n" if i < len(lines) - 1 else ""))
        self.chat.write(Panel(body, title=title, title_align="left", border_style=style, padding=(0, 1)))

    def user_bubble(self, text: str) -> None:
        t = Text()
        t.append("Du  ", style=f"bold {ORANGE}")
        t.append(text)
        self.chat.write(t)

    def animate(self) -> None:
        self.tick += 1
        mode = self.mgr.active.mode
        color = {"usb": "#4ade80", "bluetooth": "#60a5fa"}.get(mode, ORANGE)
        mood = "coding" if self.busy else self.mood
        t = Text()
        t.append("FLIPPER STUDIO ", style=f"bold {ORANGE}")
        t.append(dolphin.badge(mode), style=f"bold black on {color}")
        t.append("\n")
        dw = self.query_one("#dolphin", Static).size.width
        pad = " " * max(0, (dw - 30) // 2)
        for ln in dolphin.dolphin_lines(mood, self.tick):
            t.append(pad + ln + "\n", style=ORANGE)
        t.append(dolphin.MOOD_LABELS.get(mood, ""), style=MUTED)
        self.query_one("#dolphin", Static).update(t)
        if not self.busy and self.mood != "swim" and self.tick % 14 == 0:
            self.mood = "swim"

    def refresh_panels(self) -> None:
        sb = self.mgr.sandbox
        st = sb.screen_state()
        oled_widget = self.query_one("#oled", Static)
        avail = max(10, oled_widget.size.width - 4)
        avail_h = oled_widget.size.height
        if 0 < avail_h < 18:
            lines, label = compact_braille(st["pixels"]).split("\n"), "128×64 kompakt"
        else:
            lines, label = oled_lines(st, avail)
        inner = len(lines[0]) if lines else 0
        oled = Text()
        app = f" · {st['running_app']}" if st.get("running_app") else ""
        oled.append(f"OLED {label}{app}\n", style=f"bold {ORANGE}")
        oled.append("┌" + "─" * inner + "┐\n", style="#5a4632")
        for line in lines:
            oled.append("│", style="#5a4632")
            oled.append(line[:inner], style=AMBER)
            oled.append("│\n", style="#5a4632")
        oled.append("└" + "─" * inner + "┘", style="#5a4632")
        oled_widget.update(oled)

        side = Text()
        side.append("PROJEKT\n", style=f"bold {ORANGE}")
        side.append(f"{self.active_app or '—'}\n")
        if self.active_app:
            for f in vibecoder.list_files(self.active_app)[:10]:
                side.append(f"  {f['path']}\n", style="#c9d1d9")
        active = providers.active_provider()
        side.append("\nKI-ANBIETER\n", style=f"bold {ORANGE}")
        side.append((providers.PROVIDERS[active]["label"] if active else "nicht verbunden") + "\n",
                    style="#c9d1d9" if active else MUTED)
        side.append("\nEREIGNISSE\n", style=f"bold {ORANGE}")
        for ev in sb.events[-8:]:
            side.append(f"{ev['t']} ", style="#6e7681")
            side.append(f"{ev['kind']:<7} ", style=AMBER)
            side.append(f"{ev['message'][:22]}\n")
        if not sb.events:
            side.append("Noch keine.\n", style=MUTED)
        side.append("\nOLED: Strg+Pfeile, Strg+O, Esc\n", style=MUTED)
        self.query_one("#side", Static).update(side)

    # ---- Eingabe -------------------------------------------------------
    def on_input_submitted(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        event.input.value = ""
        if text:
            self.handle_input_text(text)

    def handle_input_text(self, text: str) -> str:
        """Routet Eingaben. Gibt 'command' oder 'vibe' zurück (für Tests)."""
        if text.startswith("/"):
            self.run_command(text)
            return "command"
        self.user_bubble(text)
        self.run_vibe(text)
        return "vibe"

    def action_help(self) -> None:
        self.chat.write(Panel(Markdown(HELP_MD), title="Hilfe", title_align="left", border_style=ORANGE))

    def action_providers(self) -> None:
        self.run_command("/provider list")

    def action_run_vm(self) -> None:
        self.run_command("/run")

    def action_build(self) -> None:
        self.run_command("/build")

    def action_deploy(self) -> None:
        self.run_command("/deploy")

    def action_oled_key(self, key: str) -> None:
        self.mgr.sandbox.press(key)
        self.refresh_panels()

    # ---- Vibecoding ----------------------------------------------------
    @work(thread=True)
    def run_vibe(self, prompt: str) -> None:
        self.busy = True
        active = providers.active_provider()
        self.call_from_thread(self.chat.write, Text(
            f"  ⋯ {'Frage ' + providers.PROVIDERS[active]['label'] if active else 'Erzeuge Offline-Vorlage'} …", style=MUTED))
        try:
            from . import coding_agent
            def on_event(ev):
                kind = ev.get("type")
                if kind in ("start", "done"):
                    return
                title = {"plan": "Plan", "tool": "Datei", "check": "VM-Check", "fix": "Auto-Fix", "snapshot": "Version", "error": "Hinweis"}.get(kind, kind)
                text = ev.get("text") or ev.get("version") or ""
                if kind == "snapshot":
                    text = ev.get("version", "")
                self.call_from_thread(self.card, title, [str(text)])
            r = coding_agent.run_agent(prompt, appid=self.active_app, on_event=on_event)
            self.active_app = r["appid"]
            self.call_from_thread(self.show_agent_result, r)
            self.mood = "happy"
        except Exception as e:
            self.call_from_thread(self.card, "Fehler", [f"{type(e).__name__}: {e}"], "red")
        finally:
            self.busy = False
            self.call_from_thread(self.refresh_panels)

    def show_agent_result(self, r: dict) -> None:
        lines = [r.get("summary") or ""]
        lines.append("Projekt: " + r["appid"] + " · " + r.get("version", "") + " · " + r.get("provider_label", ""))
        for f in r.get("files", []):
            lines.append("  " + f["path"])
        pv = r.get("preview") or {}
        lines.append("VM-Check: " + ("bestanden" if pv.get("ok") else "; ".join(pv.get("issues") or [])))
        if r.get("banner"):
            lines.append(r["banner"])
        versions = ", ".join(v["version"] for v in r.get("versions", []))
        if versions:
            lines.append("Versionen: " + versions + " · /rollback v1")
        self.card("Coding-Agent", lines)

    def show_vibe_result(self, r: dict) -> None:
        head = Text()
        head.append(f" {r['provider_label']} ", style="bold black on #ff8200" if r["provider"] != "offline" else "bold black on #8b949e")
        head.append(f"  Projekt ", style=MUTED)
        head.append(r["appid"], style="bold")
        head.append(f"  · Durchgang {r['iteration']}", style=MUTED)
        if r.get("fullstack"):
            head.append("  · Fullstack ", style="bold black on #60a5fa")
        parts = [head, Text(""), Markdown(r["summary"] or "")]
        tree = Text()
        changed = set(r.get("changed", []))
        for f in r["files"]:
            mark = "●" if f["path"] in changed else "○"
            tree.append(f" {mark} {f['path']}", style="#c9d1d9")
            tree.append(f"  {f['size']} B\n", style=MUTED)
        parts.append(tree)
        v = r.get("validation", {})
        status = Text()
        status.append(" Prüfung: ", style=MUTED)
        status.append("OK" if v.get("ok") else "; ".join(v.get("issues", [])), style="#4ade80" if v.get("ok") else "#f87171")
        pv = r.get("preview", {})
        if pv.get("running_app"):
            status.append("   VM-Sandbox: läuft auf dem OLED-Spiegel", style="#4ade80")
        status.append("\n Weiter: Strg+B bauen · Strg+D deployen · Folge-Prompt ändert dieses Projekt", style=MUTED)
        parts.append(status)
        if r.get("note"):
            parts.append(Text("\n" + r["note"], style="#fbbf24"))
        self.chat.write(Panel(Group(*parts), title="Vibecoder", title_align="left", border_style=ORANGE, padding=(0, 1)))

    # ---- Befehle -------------------------------------------------------
    @work(thread=True)
    def run_command(self, text: str) -> None:
        try:
            self.dispatch(text)
        except Exception as e:
            self.call_from_thread(self.card, "Fehler", [f"{type(e).__name__}: {e}"], "red")
        self.call_from_thread(self.refresh_panels)

    def _need_app(self, args) -> str:
        appid = args[0] if args else self.active_app
        if not appid:
            raise ValueError("Kein aktives Projekt. Beschreibe zuerst deine App.")
        return appid

    def _ui(self, fn, *args, **kwargs):
        try:
            return self.call_from_thread(fn, *args, **kwargs)
        except RuntimeError:
            return fn(*args, **kwargs)

    def dispatch(self, text: str) -> None:
        try:
            parts = shlex.split(text)
        except ValueError:
            parts = text.split()
        cmd, args = parts[0].lower(), parts[1:]
        call = self._ui
        if cmd in ("/quit", "/exit", "/q"):
            call(self.exit)
        elif cmd == "/help":
            call(self.action_help)
        elif cmd == "/clear":
            call(self.chat.clear)
        elif cmd == "/raw":
            self.raw = not (args and args[0] == "off")
            call(self.card, "Rohdaten", ["an" if self.raw else "aus"])
        elif cmd == "/provider":
            self.provider_command(args)
        elif cmd == "/vibe":
            idea = " ".join(args)
            if idea:
                call(self.user_bubble, idea)
                from . import coding_agent
                vib = coding_agent.run_agent(idea, appid=self.active_app)
                self.active_app = vib["appid"]
                call(self.show_agent_result, vib)
        elif cmd == "/rollback":
            from . import coding_agent
            appid = self._need_app(args[1:] if len(args) > 1 else [])
            version = args[0] if args else ""
            r = coding_agent.rollback(self.active_app or appid, version)
            call(self.card, "Rollback", ["Projekt " + r["appid"] + " auf " + r["version"]])
        elif cmd == "/files":
            appid = self._need_app(args)
            files = vibecoder.list_files(appid)
            call(self.card, f"Dateien · {appid}", [f"{f['path']}  ({f['size']} B)" for f in files] or ["Keine Dateien."])
        elif cmd == "/projects":
            call(self.card, "Projekte", vibecoder.list_projects() or ["Noch keine Projekte."])
        elif cmd == "/open":
            if not args:
                raise ValueError("/open <appid>")
            self.active_app = args[0]
            call(self.card, "Aktives Projekt", [args[0]])
        elif cmd == "/show":
            appid = self._need_app([])
            if not args:
                raise ValueError("/show <datei>")
            proj = vibecoder.read_project(appid)
            content = proj["files"].get(args[0])
            if content is None:
                raise ValueError(f"{args[0]} nicht im Projekt {appid}")
            lexer = "c" if args[0].endswith((".c", ".h")) else "python" if args[0].endswith((".py", ".fam")) else "text"
            call(self.chat.write, Panel(Syntax(content, lexer, theme="ansi_dark", line_numbers=True, word_wrap=True),
                                        title=f"{appid}/{args[0]}", title_align="left", border_style="#2a3038"))
        elif cmd in ("/run", "/build", "/deploy"):
            appid = self._need_app(args)
            self.mood = "coding"
            if cmd == "/run":
                r = actions.app_run_sandbox(appid)
                rt = r["screen"].get("runtime", {})
                call(self.card, "VM-Sandbox", [f"{appid} läuft auf dem OLED-Spiegel.",
                                              f"Zeichenaufrufe: {rt.get('draw_calls', 0)}"], "#4ade80")
            elif cmd == "/build":
                r = actions.app_build(appid)
                lines = [f"Methode: {'ufbt' if r['build'] == 'ufbt' else 'Prüfung (ufbt nicht installiert)'}",
                         f"Prüfung: {'OK' if r['validation']['ok'] else ', '.join(r['validation']['issues'])}"]
                if r.get("fap"):
                    lines.append(f"FAP: {r['fap']}")
                if r["build"] != "ufbt":
                    lines.append("Für eine echte .fap: pip install ufbt")
                call(self.card, "Build", lines, "#4ade80" if r["ok"] else "red")
            else:
                r = actions.app_deploy_and_run(appid)
                lines = [f"Ziel: {r['deployed']}", f"Modus: {r['mode_label']}"]
                if r.get("deployed_kind"):
                    lines.append(r["deployed_kind"])
                if r.get("loader_output"):
                    lines.append(r["loader_output"])
                call(self.card, "Deploy", lines, "#4ade80")
            self.mood = "happy"
        elif cmd == "/cli":
            if not args:
                raise ValueError("/cli <befehl>")
            r = actions.cli(" ".join(args))
            call(self.card, f"CLI · {r['mode_label']}", [f">: {r['command']}", r["output"] or "(keine Ausgabe)"])
        elif cmd == "/connect":
            r = actions.connect(args[0] if args else "auto")
            call(self.card, "Verbindung", [f"Aktiv: {r['mode_label']}"])
        elif cmd == "/status":
            r = actions.status()
            usb = ", ".join(p["port"] + (" (Flipper)" if p["is_flipper"] else "") for p in r["ports"]["usb"]) or "keine"
            bt = ", ".join(p["port"] for p in r["ports"]["bluetooth"]) or "keine"
            call(self.card, "Status", [f"Modus: {r['mode_label']}", f"USB: {usb}", f"Bluetooth: {bt}",
                                      f"ufbt: {'installiert' if r['ufbt_installed'] else 'nicht installiert'}"])
        elif cmd == "/ir":
            self.mood = "waves"
            if not args:
                sigs = actions.ir_list_signals()["signals"]
                call(self.card, "IR · Blaupunkt_TV.ir", [", ".join(s["name"] for s in sigs)])
            elif args[0] == "preset":
                r = actions.ir_install_preset("blaupunkt_tv")
                call(self.card, "IR-Preset", [f"Installiert: {r['path']} ({r['mode_label']})", f"{len(r['signals'])} Signale"])
            elif args[0] == "rx":
                r = actions.ir_receive(4)
                call(self.card, "IR empfangen", [str(r.get("raw_output") or f"{r.get('protocol')} A:{r.get('address')} C:{r.get('command')}")])
            elif args[0] == "send" and len(args) >= 4:
                r = actions.ir_send(protocol=args[1], address=args[2], command=args[3])
                call(self.card, "IR gesendet", [f"{r['protocol']} {r['address']} {r['command']} · {r['mode_label']}"])
            else:
                r = actions.ir_send(file="/ext/infrared/Blaupunkt_TV.ir", signal=args[0])
                call(self.card, "IR gesendet", [f"{r.get('name')} → {r['protocol']} {r['address']} {r['command']} · {r['mode_label']}"])
        elif cmd == "/nfc":
            self.mood = "waves"
            r = actions.nfc_read(save_as=args[1] if args[:1] == ["save"] and len(args) > 1 else None)
            lines = [f"{k}: {v}" for k, v in r.items() if k in ("protocol", "uid", "saved", "raw_output")]
            call(self.card, f"NFC · {r['mode_label']}", lines or ["Fertig."])
        elif cmd == "/subghz":
            self.mood = "waves"
            r = actions.subghz_scan(int(args[0]) if args else 433920000, 3)
            call(self.card, f"Sub-GHz · {r['mode_label']}", [str(r.get("raw_output") or r.get("signals")), r.get("safety", "")])
        elif cmd == "/gpio":
            r = actions.gpio_control(args[0], args[1] if len(args) > 1 else "PA7", int(args[2]) if len(args) > 2 else None)
            call(self.card, "GPIO", [f"{r['pin']} {r['action']}: {r.get('value', r.get('output', ''))}"])
        elif cmd == "/esp32":
            fw = args[0] if args and args[0] in ("marauder", "blackmagic") else "marauder"
            r = actions.esp32_flash_plan(fw)
            call(self.card, f"ESP32 · {r['firmware']}", r["steps"] + ["", *r["commands"].values(), "", r["note"]])
        elif cmd == "/press":
            self.mgr.sandbox.press(args[0] if args else "ok")
        elif cmd == "/ls":
            r = actions.storage_list(args[0] if args else "/ext")
            call(self.card, f"SD {r['path']} · {r['mode_label']}",
                 [("[D] " if e["type"] == "dir" else "    ") + e["name"] + (f"  {e['size']} B" if e["type"] == "file" else "") for e in r["entries"]])
        elif cmd == "/cat":
            r = actions.storage_read(args[0])
            call(self.card, args[0], [r.get("text", "[Binärdatei]")])
        elif cmd == "/firmware":
            r = actions.firmware_check(args[0] if args else "all")
            lines = []
            for ch, info in r["releases"].items():
                lines.append(f"{info.get('name', ch)}: {info.get('tag') or info.get('error')}")
            lines.append(r["note"])
            call(self.card, "Firmware", lines)
        elif cmd == "/mcp":
            from .cli import mcp_config_snippets
            import json
            cfg = mcp_config_snippets()
            call(self.chat.write, Panel(Syntax(json.dumps(cfg["grok_build"], indent=2), "json", theme="ansi_dark"),
                                        title="MCP-Konfiguration", title_align="left", border_style="#2a3038"))
        else:
            call(self.card, "Unbekannter Befehl", [f"{cmd} – /help zeigt alle Befehle."], "#fbbf24")

    def provider_command(self, args: list[str]) -> None:
        call = self._ui
        sub = args[0].lower() if args else "list"
        if sub == "list":
            data = providers.list_providers()
            lines = []
            for p in data["providers"]:
                mark = "●" if p["id"] == data["active"] else "○"
                if p["kind"] == "cli":
                    status = "installiert" if p["installed"] else "nicht gefunden"
                elif p["kind"] == "ollama":
                    status = f"{len(p['models'])} Modelle" if p["configured"] else "nicht erreichbar"
                else:
                    status = (f"Schlüssel {p['key_masked']}" + (" (env)" if p["key_source"] == "env" else "")) if p["configured"] else "kein Schlüssel"
                model = p.get("model") or ""
                lines.append(f"{mark} {p['id']}  {p['label']}  ·  {status}" + (f"  ·  {model}" if model else ""))
            lines.append("")
            lines.append("/provider use <id> · /provider key <id> <schlüssel> · /provider model <id> <modell> · /provider test [id]")
            call(self.card, "KI-Anbieter & Abos", lines)
        elif sub == "use" and len(args) > 1:
            r = providers.set_active(args[1])
            call(self.card, "Anbieter", [f"Aktiv: {args[1]}" + ("" if r["configured"] else " (noch nicht eingerichtet)")])
        elif sub == "key" and len(args) > 2:
            r = providers.update_provider(args[1], api_key=args[2])
            call(self.card, "Schlüssel gespeichert", [f"{args[1]}: {r['key_masked']} · Datei nur für dich lesbar (0600)"])
        elif sub == "model" and len(args) > 2:
            r = providers.update_provider(args[1], model=args[2])
            call(self.card, "Modell", [f"{args[1]}: {r['model']}"])
        elif sub == "url" and len(args) > 2:
            r = providers.update_provider(args[1], base_url=args[2])
            call(self.card, "Basis-URL", [f"{args[1]}: {r['base_url']}"])
        elif sub == "test":
            pid = args[1] if len(args) > 1 else providers.active_provider()
            if not pid:
                raise ValueError("Kein Anbieter aktiv. /provider test <id>")
            r = providers.test_provider(pid)
            call(self.card, f"Test · {pid}", [("OK: " if r["ok"] else "Fehlgeschlagen: ") + r["detail"]],
                 "#4ade80" if r["ok"] else "red")
        else:
            call(self.card, "/provider", ["list | use <id> | key <id> <schlüssel> | model <id> <modell> | url <id> <url> | test [id]"])


def headless_demo(width: int = 120) -> str:
    """Nicht-interaktiver Snapshot für Tests und schnelle Vorschau."""
    mgr = get_manager()
    st = mgr.sandbox.screen_state()
    lines = ["SONARIS · FLIPPER ZERO STUDIO  [" + mgr.active.mode_label + "]"]
    for mood in ("swim", "coding", "waves", "happy"):
        lines.append(f"--- Delfin: {mood} ---")
        lines.append(dolphin.dolphin_frame(mood, 0))
    ol, label = oled_lines(st, width)
    lines.append(f"--- OLED {label} ---")
    lines.extend(ol)
    return "\n".join(lines)


def run(headless: bool = False) -> None:
    if headless:
        print(headless_demo())
        return
    FlipperStudioTUI().run()
