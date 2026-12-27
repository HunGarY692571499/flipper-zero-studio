"""Animierte Delfin-TUI im Stil einer Coding-Konsole (Textual + Rich)."""
from __future__ import annotations

import json
import shlex

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Footer, Input, RichLog, Static

from . import actions, dolphin
from .manager import get_manager

ORANGE = "#ff8200"
AMBER = "#ffb347"

HELP = """[b #ff8200]Slash-Befehle[/]
  /connect <auto|usb|bluetooth|sandbox>   Verbindung wählen
  /status                                 Status & Ports
  /cli <befehl>                           Roher Flipper-CLI-Befehl
  /ls [pfad]                              SD-Karte auflisten
  /cat <pfad>                             Datei lesen
  /ir <signal>                            Blaupunkt-TV-Signal senden (z. B. Power, Vol_up)
  /ir send <proto> <addr> <cmd>           IR direkt senden
  /ir preset                              Blaupunkt-Preset installieren
  /ir rx                                  IR empfangen
  /nfc [read|save <name>]                 NFC lesen
  /subghz [freq_hz]                       Sub-GHz empfangen
  /gpio <mode|set|read> <pin> [0|1]       GPIO steuern
  /esp32 [plan|marauder|blackmagic|<uart>] ESP32-Flash-Plan / UART
  /vibe <app-idee>                        FAP-Projekt aus Idee erzeugen
  /build [appid]                          Bauen (ufbt oder Sandbox-Validierung)
  /deploy [appid]                         Auf SD deployen und starten
  /run [appid]                            In der VM-Sandbox starten
  /screen                                 OLED-Spiegel aktualisieren
  /press <taste>                          up down left right ok back
  /firmware [kanal]                       Firmware-Releases prüfen
  /mcp                                    MCP-Konfiguration anzeigen
  /clear                                  Log leeren
  /help                                   Diese Hilfe
  /quit                                   Beenden
"""


class DolphinHeader(Static):
    pass


class FlipperStudioTUI(App):
    CSS = """
    Screen { background: #0b0d10; color: #d6dbe1; }
    #top { height: 11; }
    #dolphin { width: 44; border: solid #2a3038; padding: 0 1; background: #12161c; }
    #oled { width: 1fr; border: solid #2a3038; padding: 0 1; background: #0f0c08; color: #ffb347; }
    #middle { height: 1fr; }
    #log { width: 1fr; border: solid #2a3038; background: #0b0d10; }
    #side { width: 46; border: solid #2a3038; background: #12161c; padding: 0 1; }
    #cmd { border: tall #ff8200; background: #12161c; }
    """
    BINDINGS = [
        Binding("ctrl+q", "quit", "Beenden"),
        Binding("f1", "help", "Hilfe"),
        Binding("up", "oled_key('up')", "▲", show=False),
        Binding("down", "oled_key('down')", "▼", show=False),
    ]

    def __init__(self):
        super().__init__()
        self.tick = 0
        self.mood = "swim"
        self.last_app: str | None = None

    def compose(self) -> ComposeResult:
        with Horizontal(id="top"):
            yield DolphinHeader(id="dolphin")
            yield Static(id="oled")
        with Horizontal(id="middle"):
            yield RichLog(id="log", markup=True, wrap=True, highlight=False)
            yield Static(id="side")
        yield Input(placeholder="Befehl oder /help  ·  z. B. /vibe Blaupunkt IR Fernbedienung", id="cmd")
        yield Footer()

    def on_mount(self) -> None:
        self.mgr = get_manager()
        self.set_interval(0.35, self.animate)
        self.set_interval(1.0, self.refresh_panels)
        log = self.query_one("#log", RichLog)
        log.write(f"[b {ORANGE}]Flipper Zero Studio[/]  ·  Vibecoding für Flipper-Apps")
        log.write(f"Modus: [b]{self.mgr.active.mode_label}[/]   ·   /help zeigt alle Befehle")
        self.refresh_panels()
        self.query_one("#cmd", Input).focus()

    # ---- Anzeige -------------------------------------------------------
    def animate(self) -> None:
        self.tick += 1
        label = self.mgr.active.mode_label
        mode = self.mgr.active.mode
        color = {"usb": "#4ade80", "bluetooth": "#60a5fa"}.get(mode, ORANGE)
        art = dolphin.dolphin_frame(self.mood, self.tick)
        t = Text()
        t.append(" FLIPPER ZERO STUDIO ", style=f"bold {ORANGE}")
        t.append(dolphin.badge(mode), style=f"bold black on {color}")
        t.append("\n")
        t.append(art, style=ORANGE)
        t.append("\n ")
        t.append({"swim": "schwimmt", "happy": "freut sich", "waves": "sendet Signale", "coding": "codet"}[self.mood],
                 style="#8b949e")
        self.query_one("#dolphin", Static).update(t)
        if self.mood != "swim" and self.tick % 12 == 0:
            self.mood = "swim"

    def refresh_panels(self) -> None:
        sb = self.mgr.sandbox
        st = sb.screen_state()
        oled = Text()
        title = " OLED 128×64 · VM-Sandbox" if self.mgr.is_sandbox else " OLED 128×64 · VM-Sandbox (Hardware aktiv: CLI-Steuerung)"
        oled.append(title + "\n", style=f"bold {ORANGE}")
        oled.append("┌" + "─" * 64 + "┐\n", style="#5a4632")
        for line in st["braille"].split("\n"):
            oled.append("│", style="#5a4632")
            oled.append(line, style=AMBER)
            oled.append("│\n", style="#5a4632")
        oled.append("└" + "─" * 64 + "┘", style="#5a4632")
        self.query_one("#oled", Static).update(oled)

        side = Text()
        side.append("SIGNAL & EVENT LOG\n", style=f"bold {ORANGE}")
        for ev in sb.events[-14:]:
            side.append(f"{ev['t']} ", style="#6e7681")
            side.append(f"{ev['kind']:<8}", style=AMBER)
            side.append(f"{ev['message'][:30]}\n")
        if not sb.events:
            side.append("Noch keine Ereignisse.\n", style="#6e7681")
        side.append("\nVIBECODING\n", style=f"bold {ORANGE}")
        side.append(f"Projekt: {self.last_app or '—'}\n")
        side.append("/vibe → /build → /deploy\n", style="#8b949e")
        side.append("\nOLED-Steuerung\n", style=f"bold {ORANGE}")
        side.append("/press ok · Pfeile im Eingabefeld\nsenden Tasten, wenn es leer ist.\n", style="#8b949e")
        self.query_one("#side", Static).update(side)

    # ---- Eingabe -------------------------------------------------------
    def on_input_submitted(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        event.input.value = ""
        if text:
            self.run_command(text)

    def action_help(self) -> None:
        self.query_one("#log", RichLog).write(HELP)

    def action_oled_key(self, key: str) -> None:
        inp = self.query_one("#cmd", Input)
        if not inp.value:
            self.mgr.sandbox.press(key)
            self.refresh_panels()

    def write_log(self, msg: str) -> None:
        self.query_one("#log", RichLog).write(msg)

    def show(self, title: str, data) -> None:
        if isinstance(data, str):
            self.write_log(f"[b {ORANGE}]{title}[/]\n{data}")
        else:
            self.write_log(f"[b {ORANGE}]{title}[/]\n" + json.dumps(data, ensure_ascii=False, indent=2))

    @work(thread=True)
    def run_command(self, text: str) -> None:
        try:
            self.dispatch(text)
        except Exception as e:
            self.call_from_thread(self.write_log, f"[red]Fehler:[/] {type(e).__name__}: {e}")
        self.call_from_thread(self.refresh_panels)

    def dispatch(self, text: str) -> None:
        out = self.call_from_thread
        if not text.startswith("/"):
            self.show("CLI", actions.cli(text))
            return
        parts = shlex.split(text)
        cmd, args = parts[0].lower(), parts[1:]
        if cmd in ("/quit", "/exit", "/q"):
            self.call_from_thread(self.exit)
        elif cmd == "/help":
            self.call_from_thread(self.write_log, HELP)
        elif cmd == "/clear":
            self.call_from_thread(self.query_one("#log", RichLog).clear)
        elif cmd == "/connect":
            self.show("Verbindung", actions.connect(args[0] if args else "auto"))
        elif cmd == "/status":
            self.show("Status", actions.status())
        elif cmd == "/cli":
            self.show("CLI", actions.cli(" ".join(args)))
        elif cmd == "/ls":
            self.show("SD", actions.storage_list(args[0] if args else "/ext"))
        elif cmd == "/cat":
            self.show("Datei", actions.storage_read(args[0]))
        elif cmd == "/ir":
            self.mood = "waves"
            if not args:
                self.show("IR", actions.ir_list_signals())
            elif args[0] == "preset":
                self.show("IR-Preset", actions.ir_install_preset(args[1] if len(args) > 1 else "blaupunkt_tv"))
            elif args[0] == "rx":
                self.show("IR RX", actions.ir_receive(4))
            elif args[0] == "send" and len(args) >= 4:
                self.show("IR TX", actions.ir_send(protocol=args[1], address=args[2], command=args[3]))
            else:
                self.show("IR TX", actions.ir_send(file="/ext/infrared/Blaupunkt_TV.ir", signal=args[0]))
        elif cmd == "/nfc":
            self.mood = "waves"
            if args[:1] == ["save"] and len(args) > 1:
                self.show("NFC", actions.nfc_read(save_as=args[1]))
            else:
                self.show("NFC", actions.nfc_read())
        elif cmd == "/subghz":
            self.mood = "waves"
            self.show("Sub-GHz", actions.subghz_scan(int(args[0]) if args else 433920000, 3))
        elif cmd == "/gpio":
            self.show("GPIO", actions.gpio_control(args[0], args[1] if len(args) > 1 else "PA7",
                                                   int(args[2]) if len(args) > 2 else None))
        elif cmd == "/esp32":
            if args and args[0] not in ("plan", "marauder", "blackmagic"):
                self.show("ESP32 UART", actions.esp32_uart(" ".join(args)))
            else:
                fw = args[0] if args and args[0] in ("marauder", "blackmagic") else "marauder"
                self.show("ESP32 Flash-Plan", actions.esp32_flash_plan(fw))
        elif cmd == "/vibe":
            self.mood = "coding"
            idea = " ".join(args) or "Vibe App"
            sc = actions.app_scaffold(idea, prompt=idea)
            self.last_app = sc["appid"]
            self.show(f"Scaffold {sc['appid']} ({sc['template_label']})", sc["files"]["application.fam"] + "\n" + sc["files"]["main.c"])
        elif cmd == "/build":
            self.mood = "coding"
            appid = args[0] if args else self.last_app
            if not appid:
                raise ValueError("Kein Projekt. Erst /vibe <idee>.")
            self.show("Build", actions.app_build(appid))
        elif cmd in ("/deploy", "/run"):
            appid = args[0] if args else self.last_app
            if not appid:
                raise ValueError("Kein Projekt. Erst /vibe <idee>.")
            if cmd == "/run":
                r = actions.app_run_sandbox(appid)
                r.pop("screen", None)
                self.show("VM-Sandbox", r)
            else:
                r = actions.app_deploy_and_run(appid)
                r.pop("screen", None)
                self.show("Deploy", r)
            self.mood = "happy"
        elif cmd == "/screen":
            self.refresh_panels()
        elif cmd == "/press":
            self.mgr.sandbox.press(args[0] if args else "ok")
        elif cmd == "/firmware":
            self.show("Firmware", actions.firmware_check(args[0] if args else "official"))
        elif cmd == "/mcp":
            from .cli import mcp_config_snippets
            self.show("MCP", mcp_config_snippets())
        else:
            self.write_log(f"[yellow]Unbekannter Befehl {cmd}. /help zeigt alle Befehle.[/]")


def headless_demo() -> str:
    """Nicht-interaktiver Snapshot für Tests und schnelle Vorschau."""
    mgr = get_manager()
    st = mgr.sandbox.screen_state()
    lines = []
    lines.append("FLIPPER ZERO STUDIO  [" + mgr.active.mode_label + "]")
    for mood in ("swim", "happy", "waves", "coding"):
        lines.append(f"--- Delfin: {mood} ---")
        lines.append(dolphin.dolphin_frame(mood, 0))
    lines.append("--- OLED 128x64 (Braille) ---")
    lines.append(st["braille"])
    return "\n".join(lines)


def run(headless: bool = False) -> None:
    if headless:
        print(headless_demo())
        return
    FlipperStudioTUI().run()
