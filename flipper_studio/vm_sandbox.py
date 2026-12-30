"""Flipper-VM-Sandbox: ein zustandsbehafteter, lokaler virtueller Flipper Zero.

Enthält:
- virtuelle SD-Karte (Ordner auf der Festplatte, Pfade wie /ext/...)
- 128x64 OLED-Framebuffer mit Menüführung per D-Pad
- virtuellen Signal-Bus + Ereignislog (IR, NFC, RFID, Sub-GHz, GPIO, BadUSB, ESP32-UART)
- Mini-Runtime, die Canvas-Zeichenbefehle aus FAP-Quellcode (C oder Python-Stil) ausführt
- CLI-Interpreter, der die echte Flipper-CLI-Syntax nachbildet

Alle Funk-/Kartenaktionen sind hier SIMULIERT und werden im Ergebnis als solche markiert.
"""
from __future__ import annotations

import base64
import os
import re
import shutil
import threading
import time
from importlib import resources
from pathlib import Path

from .framebuffer import Framebuffer, text_width

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def default_sd_root() -> Path:
    env = os.environ.get("FLIPPER_STUDIO_SD")
    if env:
        return Path(env).expanduser()
    if (PROJECT_ROOT / "pyproject.toml").exists() and os.access(PROJECT_ROOT, os.W_OK):
        return PROJECT_ROOT / "sandbox_sd"
    return Path.home() / ".local" / "share" / "flipper-zero-studio" / "sandbox_sd"


SD_FOLDERS = [
    "infrared", "nfc", "subghz", "apps", "apps/Infrared", "apps/NFC", "apps/GPIO",
    "apps/Tools", "apps/Media", "badusb", "lfrfid", "ibutton", "dolphin", "update", "uart",
]

MAIN_MENU = [
    ("Sub-GHz", "subghz"),
    ("125 kHz RFID", "rfid"),
    ("NFC", "nfc"),
    ("Infrared", "ir"),
    ("GPIO", "gpio"),
    ("iButton", "ibutton"),
    ("Bad USB", "badusb"),
    ("Apps", "apps"),
    ("Dolphin", "dolphin"),
    ("Settings", "settings"),
]

GPIO_PINS = ["PA7", "PA6", "PA4", "PB3", "PB2", "PC3", "PC1", "PC0"]

IR_PROTOCOLS = ["NEC", "NECext", "NEC42", "NEC42ext", "Samsung32", "RC6", "RC5", "RC5X",
                "SIRC", "SIRC15", "SIRC20", "Kaseikyo", "RCA"]

BUTTONS = ["up", "down", "left", "right", "ok", "back"]


class SandboxError(Exception):
    pass


# ---------------------------------------------------------------------------
# IR-Dateiformat
# ---------------------------------------------------------------------------

def parse_ir_file(text: str) -> list[dict]:
    signals: list[dict] = []
    cur: dict | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            continue
        key, _, val = line.partition(":")
        key = key.strip()
        val = val.strip()
        if key == "name":
            cur = {"name": val}
            signals.append(cur)
        elif cur is not None:
            cur[key] = val
    return signals


def _hex_le(value: str) -> str:
    """'00 7F 00 00' -> Hex-String ohne führende Nullen, wie ihn 'ir tx' erwartet."""
    parts = value.split()
    if not parts:
        return "00"
    num = 0
    for i, p in enumerate(parts):
        num |= int(p, 16) << (8 * i)
    return f"{num:02X}"


# ---------------------------------------------------------------------------
# Mini-Runtime für FAP-Quellcode
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(
    r'"(?:\\.|[^"\\])*"'          # String
    r"|'(?:\\.|[^'\\])*'"          # Char
    r"|0[xX][0-9a-fA-F]+"          # Hex
    r"|\d+"                        # Zahl
    r"|[A-Za-z_][A-Za-z0-9_]*(?:\s*(?:->|\.)\s*[A-Za-z_][A-Za-z0-9_]*)*"  # Bezeichner
    r"|\+\+|--|\+=|-=|\*=|/\="
    r"|==|!=|<=|>=|&&|\|\||[+\-*/%<>=!&|^]"
    r"|[(),;{}\[\]?:]"
)


def _tokenize(src: str) -> list[str]:
    src = re.sub(r"/\*.*?\*/", " ", src, flags=re.S)
    src = re.sub(r"//[^\n]*", " ", src)
    src = re.sub(r"(?m)^\s*#[^\n]*", " ", src)  # Präprozessor
    src = re.sub(r"(?m)^\s*@[^\n]*", " ", src)  # Python-Dekoratoren
    # C-Casts entfernen: (int)x, (unsigned long)x, (size_t)x, (uint8_t*)p
    src = re.sub(r"\(\s*(?:const\s+)?(?:unsigned\s+|signed\s+)?(?:int|long|short|char|float|double|size_t|u?int(?:8|16|32)_t|bool)(?:\s+(?:long|int))?\s*\**\s*\)", " ", src)
    return _TOKEN_RE.findall(src)


class _Parser:
    """Winziger Parser für Ausdrücke und Anweisungen (C- und Python-Stil)."""

    def __init__(self, tokens: list[str]):
        self.t = tokens
        self.i = 0

    def peek(self, k: int = 0) -> str | None:
        j = self.i + k
        return self.t[j] if j < len(self.t) else None

    def next(self) -> str | None:
        tok = self.peek()
        self.i += 1
        return tok

    def accept(self, tok: str) -> bool:
        if self.peek() == tok:
            self.i += 1
            return True
        return False

    # expression := or
    def expr(self):
        return self.ternary()

    def or_expr(self):
        left = self.and_expr()
        while self.peek() == "||":
            self.next()
            right = self.and_expr()
            left = ("or", left, right)
        return left

    def and_expr(self):
        left = self.cmp()
        while self.peek() == "&&":
            self.next()
            right = self.cmp()
            left = ("and", left, right)
        return left

    def cmp(self):
        left = self.add()
        while self.peek() in ("==", "!=", "<", ">", "<=", ">="):
            op = self.next()
            right = self.add()
            left = ("cmp", op, left, right)
        return left

    def add(self):
        left = self.mul()
        while self.peek() in ("+", "-"):
            op = self.next()
            right = self.mul()
            left = ("bin", op, left, right)
        return left

    def mul(self):
        left = self.unary()
        while self.peek() in ("*", "/", "%"):
            op = self.next()
            right = self.unary()
            left = ("bin", op, left, right)
        return left

    def unary(self):
        if self.peek() in ("-", "!"):
            op = self.next()
            return ("unary", op, self.unary())
        return self.postfix()

    def ternary(self):
        cond = self.or_expr()
        if self.peek() == "?":
            self.next()
            a = self.expr()
            self.accept(":")
            b = self.ternary()
            return ("tern", cond, a, b)
        return cond

    def postfix(self):
        node = self.primary()
        while self.peek() == "(":
            self.next()
            args = []
            if self.peek() != ")":
                args.append(self.expr())
                while self.accept(","):
                    args.append(self.expr())
            self.accept(")")
            node = ("call", node, args)
        while self.peek() in ("[", "."):
            if self.peek() == "[":
                self.next()
                idx = self.expr()
                self.accept("]")
                node = ("index", node, idx)
            else:
                self.next()
                field = self.next()
                node = ("field", node, field)
        return node

    def primary(self):
        tok = self.next()
        if tok is None:
            return ("lit", 0)
        if tok == "(":
            e = self.expr()
            self.accept(")")
            return e
        if tok.startswith('"'):
            return ("lit", bytes(tok[1:-1], "utf-8").decode("unicode_escape", "ignore"))
        if tok.startswith("'"):
            inner = tok[1:-1]
            return ("lit", ord(inner[0]) if inner else 0)
        if re.fullmatch(r"0[xX][0-9a-fA-F]+", tok):
            return ("lit", int(tok, 16))
        if tok.isdigit():
            return ("lit", int(tok))
        if tok in ("true", "True"):
            return ("lit", 1)
        if tok in ("false", "False", "NULL"):
            return ("lit", 0)
        return ("var", re.sub(r"\s+", "", tok))


_TYPES = {"int", "uint8_t", "uint16_t", "uint32_t", "int8_t", "int16_t", "int32_t", "size_t",
          "bool", "char", "float", "unsigned", "const", "static", "Canvas*", "Canvas"}


def _parse_block(p: _Parser, stop_tokens: tuple = ()) -> list:
    stmts = []
    while p.peek() is not None and p.peek() not in stop_tokens:
        s = _parse_stmt(p)
        if s is not None:
            stmts.append(s)
    return stmts


def _parse_stmt(p: _Parser):
    tok = p.peek()
    if tok == ";":
        p.next()
        return None
    if tok == "{":
        p.next()
        body = _parse_block(p, ("}",))
        p.accept("}")
        return ("block", body)
    if tok == "if":
        p.next()
        p.accept("(")
        cond = p.expr()
        p.accept(")")
        then = _parse_stmt(p)
        otherwise = None
        if p.peek() == "else":
            p.next()
            otherwise = _parse_stmt(p)
        return ("if", cond, then, otherwise)
    if tok in ("while",):
        p.next()
        p.accept("(")
        cond = p.expr()
        p.accept(")")
        body = _parse_stmt(p)
        return ("while", cond, body)
    if tok == "for":
        p.next()
        p.accept("(")
        init = _parse_stmt(p)  # includes ';'
        cond = p.expr()
        p.accept(";")
        if p.peek() in ("++", "--"):
            op = p.next()
            v = p.expr()
            step = ("post", op, v)
        else:
            step = p.expr()
            if p.peek() == "=" and step[0] == "var":
                p.next()
                step = ("bin", "=", step, p.expr())
            elif p.peek() in ("++", "--"):
                op = p.next()
                step = ("post", op, step)
            elif p.peek() in ("+=", "-="):
                op = p.next()
                rhs = p.expr()
                step = ("post", op, step, rhs)
        p.accept(")")
        body = _parse_stmt(p)
        return ("for", init, cond, step, body)
    if tok in ("return", "break", "continue"):
        p.next()
        if tok == "return" and p.peek() not in (";", "}", None):
            p.expr()
        p.accept(";")
        return (tok,)
    if tok in _TYPES or (tok and tok.endswith("_t")):
        # Deklaration: Typ name [= expr] ;
        p.next()
        while p.peek() == "*":
            p.next()
        name = p.next()
        if p.peek() == "(":
            # Funktionsdefinition/-kopf -> überspringen bis Block
            depth = 0
            while p.peek() is not None:
                t = p.next()
                if t == "(":
                    depth += 1
                elif t == ")":
                    depth -= 1
                    if depth == 0:
                        break
            if p.peek() == "{":
                p.next()
                _parse_block(p, ("}",))
                p.accept("}")
            else:
                p.accept(";")
            return None
        init = None
        if p.accept("="):
            init = p.expr()
        while p.peek() not in (";", None, "}"):
            p.next()
        p.accept(";")
        return ("decl", name, init)
    # Ausdruck / Zuweisung
    e = p.expr()
    if p.peek() in ("++", "--") and e[0] == "var":
        op = p.next()
        p.accept(";")
        return ("assign", "+=" if op == "++" else "-=", e, ("lit", 1))
    if p.peek() in ("=", "+=", "-=", "*=", "/="):
        op = p.next()
        rhs = p.expr()
        p.accept(";")
        return ("assign", op, e, rhs)
    if p.peek() == ":" and e[0] == "var":
        # Python: if cond:  / while cond:  -> hier nicht, aber Funktionsdefs 'def x():'
        p.next()
        return None
    p.accept(";")
    return ("expr", e)


def _extract_functions(src: str) -> dict[str, list[str]]:
    """Findet Funktionskörper (C: 'name(...) {' und Python 'def name(...):')."""
    funcs: dict[str, list[str]] = {}
    clean = re.sub(r"/\*.*?\*/", " ", src, flags=re.S)
    clean = re.sub(r"//[^\n]*", " ", clean)
    # C-Funktionen
    for m in re.finditer(r"(?:^|[\n;}])\s*(?:static\s+)?[A-Za-z_][\w\s\*]*?\b([A-Za-z_]\w*)\s*\(([^;{}]*)\)\s*\{", clean):
        name = m.group(1)
        if name in ("if", "while", "for", "switch"):
            continue
        start = m.end()
        depth = 1
        j = start
        while j < len(clean) and depth:
            if clean[j] == "{":
                depth += 1
            elif clean[j] == "}":
                depth -= 1
            j += 1
        funcs[name] = _tokenize(clean[start:j - 1])
    # Python-Funktionen
    lines = src.splitlines()
    for idx, line in enumerate(lines):
        m = re.match(r"^(\s*)def\s+([A-Za-z_]\w*)\s*\(", line)
        if not m:
            continue
        indent = len(m.group(1))
        body = []
        for nxt in lines[idx + 1:]:
            if nxt.strip() and (len(nxt) - len(nxt.lstrip())) <= indent:
                break
            body.append(_py_to_c_line(nxt))
        funcs[m.group(2)] = _tokenize("\n".join(body))
    return funcs


def _py_to_c_line(line: str) -> str:
    s = line.rstrip()
    s = re.sub(r"#.*$", "", s)
    stripped = s.strip()
    if stripped.startswith(("if ", "elif ", "while ")) and stripped.endswith(":"):
        kw = "if" if not stripped.startswith("elif") else "else if"
        cond = stripped.split(" ", 1)[1][:-1]
        cond = cond.replace(" and ", " && ").replace(" or ", " || ").replace("not ", "!")
        return f"{kw} ({cond}) {{"
    if stripped == "else:":
        return "} else {"
    if stripped.startswith("for ") and stripped.endswith(":"):
        m = re.match(r"for\s+(\w+)\s+in\s+range\((.*)\)\s*:", stripped)
        if m:
            args = [a.strip() for a in m.group(2).split(",")]
            v = m.group(1)
            if len(args) == 1:
                return f"for ({v} = 0; {v} < {args[0]}; {v} = {v} + 1) {{"
            step = args[2] if len(args) > 2 else "1"
            return f"for ({v} = {args[0]}; {v} < {args[1]}; {v} = {v} + {step}) {{"
    return s


def _balance_python_blocks(tokens: list[str]) -> list[str]:
    # Python-Blöcke wurden mit '{' geöffnet, aber nicht geschlossen. Klammern zählen und am Ende schließen.
    opens = tokens.count("{")
    closes = tokens.count("}")
    return tokens + ["}"] * max(0, opens - closes)


def _format_c(fmt: str, vals: list) -> str:
    """Sehr kleine snprintf-Teilmenge: %s %d %i %u %lu %ld %x %c %%."""
    out = []
    i = 0
    vi = 0
    while i < len(fmt):
        ch = fmt[i]
        if ch != "%":
            out.append(ch)
            i += 1
            continue
        j = i + 1
        if j < len(fmt) and fmt[j] == "%":
            out.append("%")
            i = j + 1
            continue
        while j < len(fmt) and fmt[j] in "0123456789.-+ #lhz":
            j += 1
        if j >= len(fmt):
            break
        spec = fmt[j]
        val = vals[vi] if vi < len(vals) else 0
        vi += 1
        if spec == "s":
            out.append(str(val))
        elif spec in "diu":
            try:
                out.append(str(int(val)))
            except Exception:
                out.append("0")
        elif spec in "xX":
            try:
                out.append(format(int(val), spec))
            except Exception:
                out.append("0")
        elif spec == "c":
            out.append(chr(int(val)) if isinstance(val, (int, float)) else str(val)[:1])
        else:
            out.append("%" + spec)
        i = j + 1
    return "".join(out)


class MiniRuntime:
    """Führt die Zeichenbefehle eines FAP-Quellcodes auf einem Framebuffer aus.

    Unterstützt: canvas_clear, canvas_draw_str, canvas_draw_str_aligned,
    canvas_draw_box, canvas_draw_frame, canvas_draw_rbox, canvas_draw_rframe,
    canvas_draw_line, canvas_draw_dot, canvas_draw_circle, canvas_draw_disc,
    canvas_set_color, canvas_set_font (ignoriert), einfache Variablen,
    if/else, while, for-Schleifen und Hilfsfunktionen ohne Rückgabewert.
    """

    MAX_STEPS = 20000

    def __init__(self, source: str, title: str = "App"):
        self.source = source
        self.title = title
        self.functions = _extract_functions(source)
        self.vars: dict[str, object] = {}
        self.lists: dict[str, list] = {}
        self.log: list[str] = []
        self.steps = 0
        self.draw_calls = 0
        self.unsupported: set[str] = set()
        self._scan_lists(source)
        self._scan_globals(source)
        self.draw_fn = self._find_draw()
        self.input_fn = self._find_input()

    def _scan_lists(self, src: str) -> None:
        for m in re.finditer(r"(?:const\s+char\s*\*\s*(?:const\s+)?|char\s*\*\s*)(\w+)\s*\[\s*\]\s*=\s*\{([^}]*)\}", src):
            self.lists[m.group(1)] = re.findall(r'"((?:\\.|[^"\\])*)"', m.group(2))
        for m in re.finditer(r"\b(\w+)\s*\[\s*\]\s*=\s*\{(.*?)\}\s*;", src, flags=re.S):
            if m.group(1) in self.lists:
                continue
            names = re.findall(r'\{\s*"((?:\\.|[^"\\])*)"', m.group(2))
            if names:
                self.lists[m.group(1)] = names
        for m in re.finditer(r"^\s*(\w+)\s*=\s*\[([^\]]*)\]", src, flags=re.M):
            items = re.findall(r'"((?:\\.|[^"\\])*)"', m.group(2))
            if items:
                self.lists[m.group(1)] = items

    def _scan_globals(self, src: str) -> None:
        clean = re.sub(r"/\*.*?\*/", " ", src, flags=re.S)
        clean = re.sub(r"//[^\n]*", " ", clean)
        for m in re.finditer(r"(?m)^\s*(?:static\s+)?(?:const\s+)?(?:u?int(?:8|16|32)_t|int|bool|size_t|unsigned)\s+([A-Za-z_]\w*)\s*(?:=\s*(-?\w+))?\s*;", clean):
            val = m.group(2)
            try:
                self.vars[m.group(1)] = int(val, 0) if val is not None else 0
            except ValueError:
                self.vars[m.group(1)] = 1 if val == "true" else 0
        for m in re.finditer(r"(?m)^\s*#\s*define\s+([A-Za-z_]\w*)\s+\(?\s*sizeof\s*\(\s*(\w+)\s*\)\s*/\s*sizeof", src):
            if m.group(2) in self.lists:
                self.vars.setdefault(m.group(1), len(self.lists[m.group(2)]))
        for m in re.finditer(r"(?m)^\s*#\s*define\s+([A-Za-z_]\w*)\s+\(?\s*(0[xX][0-9a-fA-F]+|\d+)", src):
            self.vars.setdefault(m.group(1), int(m.group(2), 0))
        for m in re.finditer(r"(?m)^([A-Za-z_]\w*)\s*=\s*(-?\d+)\s*$", src):
            self.vars.setdefault(m.group(1), int(m.group(2)))

    def _find_draw(self) -> str | None:
        for name in self.functions:
            if "draw" in name.lower() and "callback" in name.lower():
                return name
        for name in self.functions:
            if "draw" in name.lower() or "render" in name.lower():
                return name
        return None

    def _find_input(self) -> str | None:
        for name in self.functions:
            low = name.lower()
            if "input" in low and ("callback" in low or "handler" in low or "event" in low):
                return name
        for name in self.functions:
            if "input" in name.lower() and name != self.draw_fn:
                return name
        return None

    # ---- Auswertung ----------------------------------------------------
    def _eval(self, node):
        self.steps += 1
        kind = node[0]
        if kind == "lit":
            return node[1]
        if kind == "var":
            name = node[1]
            if name in self.vars:
                return self.vars[name]
            tail = re.split(r"->|\.", name)[-1]
            if tail in self.vars:
                return self.vars[tail]
            if name in self.lists:
                return self.lists[name]
            if tail in ("ColorWhite", "ColorBlack"):
                return tail
            if tail.startswith("Align"):
                return tail
            if tail.startswith("InputKey"):
                return tail
            if tail.startswith("InputType"):
                return tail
            return 0
        if kind == "tern":
            return self._eval(node[2]) if self._eval(node[1]) else self._eval(node[3])
        if kind == "field":
            return self._eval(node[1])
        if kind == "index":
            base = self._eval(node[1])
            idx = self._eval(node[2])
            if isinstance(base, list) and isinstance(idx, int) and -len(base) <= idx < len(base):
                return base[idx]
            if node[1][0] == "var":
                lst = self.lists.get(node[1][1])
                if lst and isinstance(idx, int) and 0 <= idx < len(lst):
                    return lst[idx]
            return ""
        if kind == "bin":
            a, b = self._eval(node[2]), self._eval(node[3])
            try:
                a = a if isinstance(a, (int, float)) else 0
                b = b if isinstance(b, (int, float)) else 0
                if node[1] == "+":
                    return a + b
                if node[1] == "-":
                    return a - b
                if node[1] == "*":
                    return a * b
                if node[1] == "/":
                    return int(a / b) if b else 0
                if node[1] == "%":
                    return int(a % b) if b else 0
            except Exception:
                return 0
        if kind == "unary":
            v = self._eval(node[2])
            if node[1] == "-":
                return -v if isinstance(v, (int, float)) else 0
            return 0 if v else 1
        if kind == "cmp":
            a, b = self._eval(node[2]), self._eval(node[3])
            op = node[1]
            try:
                return int({"==": a == b, "!=": a != b, "<": a < b, ">": a > b,
                            "<=": a <= b, ">=": a >= b}[op])
            except TypeError:
                return int(str(a) == str(b)) if op == "==" else 0
        if kind == "and":
            return int(bool(self._eval(node[1])) and bool(self._eval(node[2])))
        if kind == "or":
            return int(bool(self._eval(node[1])) or bool(self._eval(node[2])))
        if kind == "call":
            return 0
        return 0

    def _exec(self, stmts: list, fb: Framebuffer) -> str | None:
        for s in stmts:
            if self.steps > self.MAX_STEPS:
                self.log.append("Abbruch: Schrittlimit erreicht")
                return "return"
            self.steps += 1
            k = s[0]
            if k == "block":
                r = self._exec(s[1], fb)
                if r:
                    return r
            elif k == "decl":
                self.vars[s[1]] = self._eval(s[2]) if s[2] is not None else 0
            elif k == "assign":
                target = s[2]
                if target[0] == "var":
                    name = re.split(r"->|\.", target[1])[-1]
                    val = self._eval(s[3])
                    if s[1] != "=":
                        cur = self.vars.get(name, 0)
                        cur = cur if isinstance(cur, (int, float)) else 0
                        v = val if isinstance(val, (int, float)) else 0
                        val = {"+=": cur + v, "-=": cur - v, "*=": cur * v,
                               "/=": int(cur / v) if v else 0}[s[1]]
                    self.vars[name] = val
            elif k == "expr":
                e = s[1]
                if e[0] == "call":
                    self._call(e, fb)
            elif k == "if":
                if self._eval(s[1]):
                    r = self._exec([s[2]] if s[2] else [], fb)
                elif s[3]:
                    r = self._exec([s[3]], fb)
                else:
                    r = None
                if r:
                    return r
            elif k == "while":
                guard = 0
                while self._eval(s[1]) and guard < 2000:
                    guard += 1
                    r = self._exec([s[2]] if s[2] else [], fb)
                    if r == "break":
                        break
                    if r == "return":
                        return r
            elif k == "for":
                if s[1]:
                    self._exec([s[1]], fb)
                guard = 0
                while self._eval(s[2]) and guard < 2000:
                    guard += 1
                    r = self._exec([s[4]] if s[4] else [], fb)
                    if r == "break":
                        break
                    if r == "return":
                        return r
                    self._apply_step(s[3])
            elif k in ("return", "break", "continue"):
                return k
        return None

    def _apply_step(self, e) -> None:
        # for-Schritt: i++, ++i, i--, i += n, i = i + n
        if e is None:
            return
        if e[0] == "unary" and e[2][0] == "var":
            pass
        if e[0] == "bin" and e[1] in ("+", "-") and e[2][0] == "var" and e[3][0] == "var" and e[3][1] in ("+", "-"):
            name = e[2][1]
            cur = self.vars.get(name, 0)
            self.vars[name] = cur + (1 if e[3][1] == "+" else -1)
            return
        if e[0] == "post":
            tgt = e[2]
            if tgt[0] == "var":
                name = tgt[1]
                cur = self.vars.get(name, 0)
                if e[1] == "++":
                    self.vars[name] = cur + 1
                elif e[1] == "--":
                    self.vars[name] = cur - 1
                elif e[1] == "+=":
                    self.vars[name] = cur + self._eval(e[3])
                elif e[1] == "-=":
                    self.vars[name] = cur - self._eval(e[3])
            return
        if e[0] == "bin" and e[1] == "=" and e[2][0] == "var":
            self.vars[e[2][1]] = self._eval(e[3])

    def _call(self, e, fb: Framebuffer) -> None:
        target = e[1]
        name = target[1] if target[0] == "var" else ""
        dotted = "." in name
        name = re.split(r"\.", name)[-1]
        if dotted and not name.startswith("canvas_") and name.startswith("draw_"):
            name = "canvas_" + name  # Python-Stil: canvas.draw_str(...)
        elif dotted and name in ("clear", "set_color", "set_font"):
            name = "canvas_" + name
        if name == "snprintf" and len(e[2]) >= 3:
            buf = e[2][0]
            bname = buf[1] if isinstance(buf, tuple) and buf and buf[0] == "var" else ""
            bname = re.split(r"->|\.", bname)[-1] if bname else ""
            fmt = self._eval(e[2][2])
            vals = [self._eval(a) for a in e[2][3:]]
            text = _format_c(str(fmt), vals)
            if bname:
                self.vars[bname] = text
            return
        args = [self._eval(a) for a in e[2]]
        a = args if dotted else (args[1:] if args else [])
        if name == "canvas_clear":
            fb.clear()
        elif name == "canvas_set_color":
            fb.set_color(args[-1] if args else 1)
        elif name == "canvas_draw_str" and len(a) >= 3:
            fb.str(a[0], a[1], a[2])
        elif name == "canvas_draw_str_aligned" and len(a) >= 5:
            x, y, h, v, text = a[0], a[1], str(a[2]), str(a[3]), str(a[4])
            w = text_width(text)
            if "Center" in h:
                x = x - w // 2
            elif "Right" in h:
                x = x - w
            if "Center" in v:
                y = y + 3
            elif "Top" in v:
                y = y + 6
            fb.str(x, y, text)
        elif name == "canvas_draw_box" and len(a) >= 4:
            fb.box(*a[:4])
        elif name == "canvas_draw_frame" and len(a) >= 4:
            fb.frame(*a[:4])
        elif name == "canvas_draw_rbox" and len(a) >= 4:
            fb.rbox(*a[:5])
        elif name == "canvas_draw_rframe" and len(a) >= 4:
            fb.rframe(*a[:5])
        elif name == "canvas_draw_line" and len(a) >= 4:
            fb.line(*a[:4])
        elif name == "canvas_draw_dot" and len(a) >= 2:
            fb.dot(a[0], a[1])
        elif name == "canvas_draw_circle" and len(a) >= 3:
            fb.circle(a[0], a[1], a[2], False)
        elif name == "canvas_draw_disc" and len(a) >= 3:
            fb.circle(a[0], a[1], a[2], True)
        elif name.startswith("canvas_"):
            self.unsupported.add(name)
        elif name in self.functions:
            self._run_function(name, fb)
        elif name in ("print", "FURI_LOG_I", "FURI_LOG_D"):
            self.log.append(" ".join(str(x) for x in args))
        if name.startswith("canvas_draw"):
            self.draw_calls += 1

    def _run_function(self, name: str, fb: Framebuffer) -> None:
        toks = _balance_python_blocks(self.functions.get(name, []))
        p = _Parser(toks)
        body = _parse_block(p)
        self._exec(body, fb)

    def render(self, fb: Framebuffer) -> dict:
        self.steps = 0
        self.draw_calls = 0
        fb.clear()
        if self.draw_fn:
            self._run_function(self.draw_fn, fb)
        else:
            # Kein Draw-Callback gefunden: alle Funktionen ausführen, die zeichnen
            for name, toks in self.functions.items():
                if any(t.startswith("canvas_draw") for t in toks):
                    self._run_function(name, fb)
        if self.draw_calls == 0:
            fb.frame(0, 0, 128, 64)
            fb.str_centered(14, self.title[:20])
            fb.str_centered(30, "Keine canvas_draw_*")
            fb.str_centered(42, "Aufrufe gefunden")
            fb.str_centered(58, "[Back] Beenden")
        return {"draw_function": self.draw_fn, "input_function": self.input_fn,
                "draw_calls": self.draw_calls, "unsupported": sorted(self.unsupported),
                "log": list(self.log)}

    def handle_input(self, key: str, kind: str = "short") -> None:
        self.vars["event.key"] = f"InputKey{key.capitalize()}"
        self.vars["event->key"] = f"InputKey{key.capitalize()}"
        self.vars["key"] = f"InputKey{key.capitalize()}"
        self.vars["event.type"] = f"InputType{kind.capitalize()}"
        self.vars["event->type"] = f"InputType{kind.capitalize()}"
        self.vars["type"] = f"InputType{kind.capitalize()}"
        for k in BUTTONS:
            self.vars[f"InputKey{k.capitalize()}"] = f"InputKey{k.capitalize()}"
        for t in ("short", "long", "press", "release", "repeat"):
            self.vars[f"InputType{t.capitalize()}"] = f"InputType{t.capitalize()}"
        if self.input_fn:
            dummy = Framebuffer()
            self._run_function(self.input_fn, dummy)


# ---------------------------------------------------------------------------
# Die VM
# ---------------------------------------------------------------------------

_DOLPHIN_SPRITE = [
    "        ######      ",
    "      ##      ##    ",
    "     #          #   ",
    "   ##   #        #  ",
    "###             #   ",
    "   ##          #    ",
    "     #        #     ",
    "      ##    ##      ",
    "        ####        ",
]


class SandboxFlipperVM:
    """Virtueller Flipper Zero. Öffentliche Methoden spiegeln die CLI-Funktionen."""

    mode = "sandbox"
    mode_label = "VM-SANDBOX"

    def __init__(self, sd_root: Path | str | None = None):
        self.sd_root = Path(sd_root) if sd_root else default_sd_root()
        self.lock = threading.RLock()
        self.fb = Framebuffer()
        self.events: list[dict] = []
        self.signals: list[dict] = []
        self.screen = "desktop"
        self.menu_index = 0
        self.sub_index = 0
        self.scroll = 0
        self.dolphin = {"name": "Flippy", "level": 1, "mood": "happy", "xp": 0}
        self.gpio = {p: {"mode": 0, "value": 0} for p in GPIO_PINS}
        self.power_5v = 0
        self.running_app: str | None = None
        self.runtime: MiniRuntime | None = None
        self.runtime_info: dict = {}
        self.app_sources: dict[str, str] = {}
        self.last_ir: dict | None = None
        self.last_nfc: dict | None = None
        self.emulating: str | None = None
        self.esp32_attached = True
        self.esp32_console: list[str] = ["[sim] ESP32 Wi-Fi Devboard (virtuell) bereit", "[sim] > "]
        self.bt_connected = False
        self.booted_at = time.time()
        self.firmware = {"firmware": "Flipper-VM Sandbox", "version": "1.0.0",
                         "hardware": "virtual", "note": "Simuliert, keine echte Hardware"}
        self._ensure_sd()
        self.render()

    # ---- SD ------------------------------------------------------------
    def _ensure_sd(self) -> None:
        ext = self.sd_root / "ext"
        ext.mkdir(parents=True, exist_ok=True)
        for f in SD_FOLDERS:
            (ext / f).mkdir(parents=True, exist_ok=True)
        preset = ext / "infrared" / "Blaupunkt_TV.ir"
        if not preset.exists():
            data = resources.files("flipper_studio").joinpath("data/Blaupunkt_TV.ir").read_text(encoding="utf-8")
            preset.write_text(data, encoding="utf-8")
        readme = ext / "dolphin" / "README.txt"
        if not readme.exists():
            readme.write_text("Virtuelle SD-Karte der Flipper-VM-Sandbox.\n", encoding="utf-8")

    def _resolve(self, path: str) -> Path:
        p = (path or "/ext").strip()
        if not p.startswith("/"):
            p = "/ext/" + p
        if not (p == "/ext" or p.startswith("/ext/")):
            raise SandboxError(f"Nur Pfade unter /ext werden unterstützt: {path}")
        rel = p[len("/ext"):].lstrip("/")
        target = (self.sd_root / "ext" / rel).resolve()
        base = (self.sd_root / "ext").resolve()
        if target != base and base not in target.parents:
            raise SandboxError(f"Pfad verlässt die SD-Karte: {path}")
        return target

    def _vpath(self, target: Path) -> str:
        rel = target.resolve().relative_to((self.sd_root / "ext").resolve())
        return "/ext" + ("/" + str(rel) if str(rel) != "." else "")

    def storage_list(self, path: str = "/ext") -> list[dict]:
        t = self._resolve(path)
        if not t.exists():
            raise SandboxError(f"Storage error: path not found ({path})")
        if t.is_file():
            return [{"name": t.name, "type": "file", "size": t.stat().st_size}]
        out = []
        for c in sorted(t.iterdir(), key=lambda x: (x.is_file(), x.name.lower())):
            if c.is_dir():
                out.append({"name": c.name, "type": "dir", "size": 0})
            else:
                out.append({"name": c.name, "type": "file", "size": c.stat().st_size})
        return out

    def storage_read(self, path: str) -> bytes:
        t = self._resolve(path)
        if not t.is_file():
            raise SandboxError(f"Storage error: file not found ({path})")
        return t.read_bytes()

    def storage_write(self, path: str, data: bytes | str) -> int:
        t = self._resolve(path)
        if t.is_dir():
            raise SandboxError("Storage error: path is a directory")
        t.parent.mkdir(parents=True, exist_ok=True)
        raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
        t.write_bytes(raw)
        self.log_event("storage", f"geschrieben {self._vpath(t)} ({len(raw)} B)")
        return len(raw)

    def storage_mkdir(self, path: str) -> None:
        self._resolve(path).mkdir(parents=True, exist_ok=True)

    def storage_remove(self, path: str, recursive: bool = False) -> None:
        t = self._resolve(path)
        if t == (self.sd_root / "ext").resolve():
            raise SandboxError("Die SD-Wurzel kann nicht gelöscht werden")
        if not t.exists():
            raise SandboxError(f"Storage error: not found ({path})")
        if t.is_dir():
            if recursive:
                shutil.rmtree(t)
            else:
                t.rmdir()
        else:
            t.unlink()
        self.log_event("storage", f"gelöscht {path}")

    # ---- Logging -------------------------------------------------------
    def log_event(self, kind: str, message: str, **extra) -> None:
        ev = {"t": time.strftime("%H:%M:%S"), "kind": kind, "message": message, "simulated": True}
        ev.update(extra)
        self.events.append(ev)
        del self.events[:-300]

    def signal(self, bus: str, action: str, detail: dict) -> None:
        s = {"t": time.strftime("%H:%M:%S"), "bus": bus, "action": action, "simulated": True}
        s.update(detail)
        self.signals.append(s)
        del self.signals[:-300]
        self.log_event(bus, f"{action}: " + ", ".join(f"{k}={v}" for k, v in detail.items()))

    # ---- IR ------------------------------------------------------------
    def ir_tx(self, protocol: str, address: str, command: str) -> dict:
        proto = next((p for p in IR_PROTOCOLS if p.lower() == protocol.lower()), None)
        if not proto:
            raise SandboxError(f"Unbekanntes IR-Protokoll '{protocol}'. Verfügbar: {', '.join(IR_PROTOCOLS)}")
        for v in (address, command):
            if not re.fullmatch(r"(0x)?[0-9a-fA-F]{1,8}", str(v)):
                raise SandboxError(f"Adresse/Kommando muss hexadezimal sein: {v}")
        self.last_ir = {"protocol": proto, "address": str(address).upper(), "command": str(command).upper()}
        self.signal("ir", "TX", dict(self.last_ir))
        self.dolphin["xp"] += 1
        self._flash("IR TX", f"{proto} {self.last_ir['address']} {self.last_ir['command']}")
        return {"ok": True, "simulated": True, **self.last_ir}

    def ir_send_named(self, path: str, name: str) -> dict:
        text = self.storage_read(path).decode("utf-8", "replace")
        sigs = parse_ir_file(text)
        sig = next((s for s in sigs if s.get("name", "").lower() == name.lower()), None)
        if not sig:
            raise SandboxError(f"Signal '{name}' nicht in {path}. Vorhanden: {', '.join(s.get('name', '?') for s in sigs)}")
        if sig.get("type") == "raw":
            self.signal("ir", "TX raw", {"name": name, "frequency": sig.get("frequency", "")})
            self._flash("IR TX raw", name)
            return {"ok": True, "simulated": True, "name": name, "type": "raw"}
        res = self.ir_tx(sig.get("protocol", "NEC"), _hex_le(sig.get("address", "00")), _hex_le(sig.get("command", "00")))
        res["name"] = name
        res["file"] = path
        return res

    def ir_rx(self, timeout: float = 2.0) -> dict:
        # Simulierter Empfang: liefert das zuletzt gesendete Signal oder Power vom Blaupunkt-Preset.
        if self.last_ir:
            got = dict(self.last_ir)
        else:
            got = {"protocol": "NECext", "address": "7F00", "command": "F50A"}
        got.update({"simulated": True, "ok": True,
                    "note": "Simulierter Empfang in der VM (letztes TX-Signal bzw. Blaupunkt Power)."})
        self.last_ir = {k: got[k] for k in ("protocol", "address", "command")}
        self.signal("ir", "RX", dict(self.last_ir))
        return got

    # ---- NFC / RFID ----------------------------------------------------
    def nfc_read(self) -> dict:
        tag = {"ok": True, "simulated": True, "protocol": "ISO14443-3A (MIFARE Classic 1K)",
               "uid": "04 A2 1B 6C 7F 5D 80", "atqa": "00 04", "sak": "08",
               "note": "Virtueller Beispiel-Tag der Sandbox."}
        self.last_nfc = tag
        self.signal("nfc", "READ", {"uid": tag["uid"], "protocol": "MIFARE Classic"})
        self._flash("NFC gelesen", tag["uid"])
        return tag

    def nfc_emulate(self, path: str) -> dict:
        self.storage_read(path)
        self.emulating = f"NFC {path}"
        self.signal("nfc", "EMULATE", {"file": path})
        self.screen = "status"
        self.status_lines = ["NFC Emulation", Path(path).name, "[Back] Stopp"]
        self.render()
        return {"ok": True, "simulated": True, "emulating": path}

    def rfid_read(self) -> dict:
        res = {"ok": True, "simulated": True, "type": "EM4100", "data": "1A 2B 3C 4D 5E"}
        self.signal("rfid", "READ", {"type": "EM4100", "data": res["data"]})
        return res

    # ---- Sub-GHz -------------------------------------------------------
    def subghz_rx(self, frequency: int = 433920000, seconds: float = 2.0) -> dict:
        found = [
            {"protocol": "Princeton", "frequency": frequency, "key": "00 00 00 00 00 4C 5D 6E", "bits": 24},
        ]
        self.signal("subghz", "RX", {"frequency": frequency, "decoded": len(found)})
        return {"ok": True, "simulated": True, "frequency": frequency, "signals": found,
                "note": "Simulierter Empfang in der VM."}

    def subghz_tx(self, key: str, frequency: int, te: int = 400, repeat: int = 10) -> dict:
        self.signal("subghz", "TX", {"key": key, "frequency": frequency, "te": te, "repeat": repeat})
        return {"ok": True, "simulated": True, "key": key, "frequency": frequency,
                "safety": "Nur auf Frequenzen senden, die in deiner Region erlaubt sind, und nur eigene Geräte steuern."}

    # ---- GPIO / ESP32 --------------------------------------------------
    def gpio_mode(self, pin: str, mode: int) -> dict:
        pin = pin.upper()
        if pin not in self.gpio:
            raise SandboxError(f"Unbekannter Pin {pin}. Gültig: {', '.join(GPIO_PINS)}")
        self.gpio[pin]["mode"] = 1 if int(mode) else 0
        self.signal("gpio", "MODE", {"pin": pin, "mode": "output" if int(mode) else "input"})
        return {"ok": True, "pin": pin, **self.gpio[pin]}

    def gpio_set(self, pin: str, value: int) -> dict:
        pin = pin.upper()
        if pin not in self.gpio:
            raise SandboxError(f"Unbekannter Pin {pin}. Gültig: {', '.join(GPIO_PINS)}")
        self.gpio[pin]["value"] = 1 if int(value) else 0
        self.signal("gpio", "SET", {"pin": pin, "value": self.gpio[pin]["value"]})
        return {"ok": True, "pin": pin, **self.gpio[pin]}

    def gpio_read(self, pin: str) -> dict:
        pin = pin.upper()
        if pin not in self.gpio:
            raise SandboxError(f"Unbekannter Pin {pin}. Gültig: {', '.join(GPIO_PINS)}")
        self.signal("gpio", "READ", {"pin": pin, "value": self.gpio[pin]["value"]})
        return {"ok": True, "pin": pin, **self.gpio[pin]}

    def esp32_uart(self, text: str) -> dict:
        self.esp32_console.append(f"> {text}")
        reply = {
            "": "",
            "help": "Simulierter Marauder-artiger Hilfetext: scanap, list -a, stopscan, reboot",
            "scanap": "[sim] 3 Access Points gefunden (virtuell)",
            "info": "[sim] ESP32-WROOM Devboard, virtuelle Firmware",
        }.get(text.strip().lower(), f"[sim] Echo: {text}")
        if reply:
            self.esp32_console.append(reply)
        del self.esp32_console[:-200]
        self.signal("esp32", "UART", {"tx": text})
        return {"ok": True, "simulated": True, "sent": text, "console": self.esp32_console[-20:]}

    # ---- Apps ----------------------------------------------------------
    def register_app_source(self, appid: str, source: str) -> None:
        self.app_sources[appid] = source

    def launch(self, name: str, source: str | None = None) -> dict:
        with self.lock:
            if source is None:
                source = self.app_sources.get(name)
            if source is None:
                # Suche Quellcode auf der SD: /ext/apps_src/<name>/main.c oder neben der .fap
                for cand in (f"/ext/apps_src/{name}/main.c", f"/ext/apps/{name}.c"):
                    try:
                        source = self.storage_read(cand).decode("utf-8", "replace")
                        break
                    except SandboxError:
                        pass
            if source is None:
                builtin = self._builtin_app(name)
                if builtin:
                    self.running_app = name
                    self.screen = "builtin"
                    self.builtin = builtin
                    self.sub_index = 0
                    self.render()
                    self.log_event("app", f"gestartet (eingebaut): {name}")
                    return {"ok": True, "app": name, "runtime": "builtin"}
                raise SandboxError(f"App '{name}' nicht gefunden. Erst bauen/hochladen oder Quellcode registrieren.")
            self.runtime = MiniRuntime(source, title=name)
            self.runtime_info = {}
            self.running_app = name
            self.screen = "app"
            self.render()
            self.log_event("app", f"gestartet in VM: {name} (Draw: {self.runtime.draw_fn})")
            return {"ok": True, "app": name, "runtime": "mini", **self.runtime_info}

    def _builtin_app(self, name: str) -> str | None:
        low = name.lower().strip()
        table = {"infrared": "ir", "ir": "ir", "nfc": "nfc", "subghz": "subghz", "sub-ghz": "subghz",
                 "gpio": "gpio", "125 khz rfid": "rfid", "rfid": "rfid", "bad usb": "badusb",
                 "badusb": "badusb", "ibutton": "ibutton", "apps": "apps"}
        if low in table:
            return table[low]
        if low.endswith(".fap"):
            return None
        return None

    def close_app(self) -> dict:
        prev = self.running_app
        self.running_app = None
        self.runtime = None
        self.emulating = None
        self.screen = "menu"
        self.render()
        self.log_event("app", f"geschlossen: {prev}")
        return {"ok": True, "closed": prev}

    # ---- Eingabe & Rendering -------------------------------------------
    def _flash(self, title: str, detail: str) -> None:
        self.flash_msg = (title, detail, time.time())

    def press(self, key: str, kind: str = "short") -> dict:
        key = key.lower()
        if key not in BUTTONS:
            raise SandboxError(f"Unbekannte Taste '{key}'. Gültig: {', '.join(BUTTONS)}")
        with self.lock:
            self.flash_msg = None
            scr = self.screen
            if scr == "app" and self.runtime:
                if key == "back" and kind in ("short", "long"):
                    self.close_app()
                else:
                    self.runtime.handle_input(key, kind)
                    self.render()
            elif scr == "desktop":
                if key in ("ok", "down", "up", "left", "right"):
                    self.screen = "menu"
                    self.menu_index = 0
            elif scr == "menu":
                if key == "up":
                    self.menu_index = (self.menu_index - 1) % len(MAIN_MENU)
                elif key == "down":
                    self.menu_index = (self.menu_index + 1) % len(MAIN_MENU)
                elif key == "ok":
                    self._open_menu_item(MAIN_MENU[self.menu_index][1])
                elif key == "back":
                    self.screen = "desktop"
            elif scr == "builtin":
                self._builtin_input(key)
            elif scr in ("status", "dolphin", "settings", "list"):
                if key == "back":
                    self.screen = "menu"
                elif scr == "list":
                    n = max(1, len(getattr(self, "list_items", [])))
                    if key == "up":
                        self.sub_index = (self.sub_index - 1) % n
                    elif key == "down":
                        self.sub_index = (self.sub_index + 1) % n
                    elif key == "ok" and getattr(self, "list_items", None):
                        item = self.list_items[self.sub_index]
                        if self.list_kind == "apps":
                            try:
                                self.launch(item)
                            except SandboxError as e:
                                self.status_lines = ["Fehler", str(e)[:22], ""]
                                self.screen = "status"
                        elif self.list_kind == "ir":
                            try:
                                self.ir_send_named("/ext/infrared/Blaupunkt_TV.ir", item)
                            except SandboxError:
                                pass
            self.render()
            self.log_event("input", f"Taste {key} {kind}")
            return self.screen_state()

    def _open_menu_item(self, item: str) -> None:
        if item == "dolphin":
            self.screen = "dolphin"
        elif item == "settings":
            self.screen = "settings"
        elif item == "apps":
            apps = []
            try:
                for folder in self.storage_list("/ext/apps"):
                    if folder["type"] == "dir":
                        for f in self.storage_list(f"/ext/apps/{folder['name']}"):
                            if f["name"].endswith(".fap"):
                                apps.append(f["name"][:-4])
                    elif folder["name"].endswith(".fap"):
                        apps.append(folder["name"][:-4])
            except SandboxError:
                pass
            for a in self.app_sources:
                if a not in apps:
                    apps.append(a)
            self.list_items = apps or ["(keine Apps)"]
            self.list_kind = "apps"
            self.list_title = "Apps"
            self.sub_index = 0
            self.screen = "list"
        elif item == "ir":
            try:
                sigs = parse_ir_file(self.storage_read("/ext/infrared/Blaupunkt_TV.ir").decode())
                self.list_items = [s["name"] for s in sigs]
            except SandboxError:
                self.list_items = []
            self.list_kind = "ir"
            self.list_title = "IR: Blaupunkt_TV"
            self.sub_index = 0
            self.screen = "list"
        else:
            self.builtin = item
            self.screen = "builtin"
            self.sub_index = 0

    def _builtin_input(self, key: str) -> None:
        b = getattr(self, "builtin", "")
        if key == "back":
            self.screen = "menu"
            return
        if b == "ir" and key == "ok":
            self.ir_rx()
        elif b == "nfc" and key == "ok":
            self.nfc_read()
        elif b == "subghz" and key == "ok":
            self.subghz_rx()
        elif b == "rfid" and key == "ok":
            self.rfid_read()

    def render(self) -> None:
        fb = self.fb
        fb.clear()
        fb.color = 1
        scr = self.screen
        if scr == "desktop":
            self._draw_desktop(fb)
        elif scr == "menu":
            self._draw_list(fb, "Menü", [m[0] for m in MAIN_MENU], self.menu_index)
        elif scr == "list":
            self._draw_list(fb, getattr(self, "list_title", "Liste"), getattr(self, "list_items", []), self.sub_index)
        elif scr == "app" and self.runtime:
            self.runtime_info = self.runtime.render(fb)
        elif scr == "builtin":
            self._draw_builtin(fb)
        elif scr == "dolphin":
            fb.str(2, 9, f"Dolphin: {self.dolphin['name']}")
            fb.line(0, 12, 127, 12)
            self._draw_dolphin(fb, 4, 20)
            fb.str(50, 28, f"Level {self.dolphin['level']}")
            fb.str(50, 40, f"Mood: {self.dolphin['mood']}")
            fb.str(50, 52, f"XP: {self.dolphin['xp']}")
        elif scr == "settings":
            fb.str(2, 9, "Settings")
            fb.line(0, 12, 127, 12)
            fb.str(4, 24, "Modus: Studio")
            fb.str(4, 36, "Display: 128x64")
            fb.str(4, 48, "SD: virtuell /ext")
        elif scr == "status":
            for i, line in enumerate(getattr(self, "status_lines", [])):
                fb.str_centered(20 + i * 12, line)
        fm = getattr(self, "flash_msg", None)
        if fm and time.time() - fm[2] < 2.5 and scr != "app":
            fb.box(8, 18, 112, 30)
            fb.color = 0
            fb.frame(8, 18, 112, 30)
            fb.str_centered(31, fm[0][:18])
            fb.str_centered(43, fm[1][:18])
            fb.color = 1

    def _draw_dolphin(self, fb: Framebuffer, x: int, y: int) -> None:
        for j, row in enumerate(_DOLPHIN_SPRITE):
            for i, ch in enumerate(row):
                if ch == "#":
                    fb.dot(x + i, y + j)

    def _draw_desktop(self, fb: Framebuffer) -> None:
        # Statusleiste
        fb.str(2, 7, "FZ")
        fb.str(22, 7, time.strftime("%H:%M"))
        fb.frame(112, 1, 14, 7)
        fb.box(114, 3, 9, 3)
        fb.box(126, 3, 1, 3)
        fb.line(0, 9, 127, 9)
        self._draw_dolphin(fb, 6, 20)
        fb.str(46, 26, self.dolphin["name"])
        fb.str(46, 38, f"Lvl {self.dolphin['level']}  {self.dolphin['mood']}")
        fb.str(46, 50, "OK = Menue")
        fb.line(0, 55, 127, 55)
        fb.str_centered(63, "FLIPPER ZERO  READY")

    def _draw_list(self, fb: Framebuffer, title: str, items: list[str], index: int) -> None:
        fb.str(2, 8, title[:20])
        fb.line(0, 10, 127, 10)
        visible = 4
        start = max(0, min(index - 1, max(0, len(items) - visible)))
        for row, i in enumerate(range(start, min(len(items), start + visible))):
            y = 22 + row * 12
            label = items[i][:19]
            if i == index:
                fb.rbox(1, y - 9, 122, 12, 2)
                fb.color = 0
                fb.str(5, y, label)
                fb.color = 1
            else:
                fb.str(5, y, label)
        if len(items) > visible:
            h = max(4, 50 * visible // len(items))
            pos = 12 + int((50 - h) * index / max(1, len(items) - 1))
            fb.line(126, 12, 126, 62)
            fb.box(125, pos, 3, h)

    def _draw_builtin(self, fb: Framebuffer) -> None:
        b = getattr(self, "builtin", "")
        titles = {"ir": "Infrared", "nfc": "NFC", "subghz": "Sub-GHz", "gpio": "GPIO",
                  "rfid": "125 kHz RFID", "badusb": "Bad USB", "ibutton": "iButton"}
        fb.str(2, 8, titles.get(b, b) + " (VM)")
        fb.line(0, 10, 127, 10)
        if b == "ir":
            fb.str(4, 24, "OK: Empfangen")
            if self.last_ir:
                fb.str(4, 36, f"{self.last_ir['protocol']} A:{self.last_ir['address']}")
                fb.str(4, 48, f"C:{self.last_ir['command']}")
            else:
                fb.str(4, 36, "Noch kein Signal")
        elif b == "nfc":
            fb.str(4, 24, "OK: Karte lesen")
            if self.last_nfc:
                fb.str(4, 38, "UID:")
                fb.str(4, 50, self.last_nfc["uid"])
        elif b == "subghz":
            fb.str(4, 24, "OK: Empfangen")
            fb.str(4, 36, "433.92 MHz AM650")
            fb.str(4, 50, f"Signale: {sum(1 for s in self.signals if s['bus'] == 'subghz')}")
        elif b == "gpio":
            for i, p in enumerate(GPIO_PINS):
                x = 4 + (i % 4) * 31
                y = 26 + (i // 4) * 22
                fb.str(x, y, p)
                if self.gpio[p]["value"]:
                    fb.box(x, y + 3, 8, 6)
                else:
                    fb.frame(x, y + 3, 8, 6)
        elif b == "badusb":
            fb.str(4, 26, "Skripte unter")
            fb.str(4, 38, "/ext/badusb")
        else:
            fb.str(4, 30, "OK: Lesen")
        fb.str(4, 62, "[Back] Zurueck")

    def screen_state(self) -> dict:
        with self.lock:
            self.render()
            return {
                "mode": "sandbox",
                "mode_label": "VM-SANDBOX",
                "available": True,
                "width": 128,
                "height": 64,
                "screen": self.screen,
                "running_app": self.running_app,
                "pixels": self.fb.rows(),
                "braille": self.fb.to_braille(),
                "lit_pixels": self.fb.count_lit(),
                "runtime": self.runtime_info if self.screen == "app" else {},
            }

    # ---- CLI-Interpreter -----------------------------------------------
    def cli(self, command: str) -> str:
        cmd = command.strip()
        if not cmd:
            return ""
        parts = cmd.split()
        head = parts[0]
        args = parts[1:]
        try:
            if head in ("device_info", "info", "!"):
                return "\n".join([
                    "hardware_model                   : Flipper Zero (VM-Sandbox)",
                    "hardware_name                    : Flippy",
                    "firmware_origin_fork             : Flipper-VM Sandbox",
                    "firmware_version                 : 1.0.0",
                    "firmware_target                  : 7",
                    "radio_ble_mac                    : 00 00 00 00 00 00",
                ])
            if head == "storage":
                return self._cli_storage(args)
            if head == "ir":
                if args[:1] == ["tx"] and len(args) >= 4:
                    r = self.ir_tx(args[1], args[2], args[3])
                    return f"[sim] IR TX {r['protocol']} {r['address']} {r['command']}"
                if args[:1] == ["rx"]:
                    r = self.ir_rx()
                    return f"{r['protocol']}, A:{r['address']}, C:{r['command']} (sim)"
                return "Usage:\nir rx [raw]\nir tx <protocol> <address> <command>"
            if head == "loader":
                if args[:1] == ["list"]:
                    names = ["Infrared", "NFC", "Sub-GHz", "GPIO", "Bad USB", "125 kHz RFID", "iButton"]
                    names += sorted(self.app_sources)
                    return "Apps:\n" + "\n".join(f"\t{n}" for n in names)
                if args[:1] == ["open"] and len(args) >= 2:
                    import shlex
                    try:
                        parsed = shlex.split(" ".join(args[1:]))
                    except ValueError:
                        parsed = args[1:]
                    name = parsed[0] if parsed else " ".join(args[1:])
                    arg_file = parsed[1] if len(parsed) > 1 else ""
                    self.launch(name)
                    if arg_file:
                        self.fb.clear()
                        self.fb.text(4, 4, name[:20], 1)
                        self.fb.line(0, 14, 127, 14, 1)
                        self.fb.text(4, 24, "Spielt:", 1)
                        self.fb.text(4, 36, arg_file.rsplit("/", 1)[-1][:20], 1)
                        self.fb.text(4, 52, "BACK = Beenden", 1)
                        self.log("loader", f"open {name} {arg_file}")
                        return f"Application \"{name}\" is running ({arg_file})"
                    return f"Application \"{name}\" is running"
                if args[:1] == ["close"]:
                    self.close_app()
                    return "Application was closed"
                if args[:1] == ["info"]:
                    return f"Application \"{self.running_app}\" is running" if self.running_app else "No application is running"
                return "Usage: loader <list|open|info|close>"
            if head == "input":
                if args[:1] == ["send"] and len(args) >= 2:
                    self.press(args[1], args[2] if len(args) > 2 else "short")
                    return ""
                return "Usage: input send <key> <type>"
            if head == "gpio":
                if args[:1] == ["mode"] and len(args) >= 3:
                    self.gpio_mode(args[1], int(args[2]))
                    return ""
                if args[:1] == ["set"] and len(args) >= 3:
                    self.gpio_set(args[1], int(args[2]))
                    return ""
                if args[:1] == ["read"] and len(args) >= 2:
                    return str(self.gpio_read(args[1])["value"])
                return "Usage: gpio <mode|set|read> <pin_name> [0/1]"
            if head == "subghz":
                if args[:1] == ["rx"]:
                    r = self.subghz_rx(int(args[1]) if len(args) > 1 else 433920000)
                    s = r["signals"][0]
                    return f"Packets received\n{s['protocol']} {s['bits']}bit\nKey: {s['key']} (sim)"
                if args[:1] == ["tx"] and len(args) >= 3:
                    self.subghz_tx(args[1], int(args[2]))
                    return "[sim] subghz tx done"
                return "Usage: subghz <chat|tx|rx|rx_raw|decode_raw|tx_from_file>"
            if head == "nfc":
                return "[sim] NFC-Shell: dump -f <path>, scanner, emulate -f <path>, exit"
            if head == "rfid":
                if args[:1] == ["read"]:
                    r = self.rfid_read()
                    return f"{r['type']} {r['data']} (sim)"
                return "Usage: rfid <read|write|emulate>"
            if head == "power":
                if args[:1] == ["reboot"]:
                    self.screen = "desktop"
                    self.running_app = None
                    self.runtime = None
                    self.render()
                    return ""
                if args[:1] == ["5v"] and len(args) > 1:
                    self.power_5v = int(args[1])
                    return ""
                return "Usage: power <off|reboot|reboot2dfu|5v|3v3>"
            if head == "bt":
                return "HCI_Version: VM-Sandbox (simuliert)\nHCI_Revision: 0"
            if head == "uptime":
                s = int(time.time() - self.booted_at)
                return f"Uptime: {s // 3600}h{(s % 3600) // 60}m{s % 60}s"
            if head in ("help", "?"):
                return ("Available commands:\n! ? bt device_info gpio help info input ir loader nfc\n"
                        "power rfid storage subghz uptime")
            if head == "update":
                return "[sim] update: In der VM wird keine Firmware installiert."
            return f"'{head}' command not found, use 'help' or '?' to get a list of available commands"
        except SandboxError as e:
            return str(e)

    def _cli_storage(self, args: list[str]) -> str:
        if not args:
            return "Usage: storage <list|tree|read|write|mkdir|remove|...>"
        sub = args[0]
        path = args[1] if len(args) > 1 else "/ext"
        if sub in ("list", "tree"):
            items = self.storage_list(path)
            if not items:
                return "\tEmpty"
            return "\n".join((f"\t[D] {i['name']}" if i["type"] == "dir" else f"\t[F] {i['name']} {i['size']}b") for i in items)
        if sub == "read":
            data = self.storage_read(path)
            return f"Size: {len(data)}\n" + data.decode("utf-8", "replace")
        if sub == "mkdir":
            self.storage_mkdir(path)
            return ""
        if sub == "remove":
            self.storage_remove(path, recursive=True)
            return ""
        if sub == "stat":
            t = self._resolve(path)
            if not t.exists():
                return "Storage error: file/dir not exist"
            return "Directory" if t.is_dir() else f"File, size: {t.stat().st_size}b"
        if sub == "write" and len(args) > 2:
            self.storage_write(path, " ".join(args[2:]))
            return ""
        return "Usage: storage <list|tree|read|write|mkdir|remove>"

    def device_info(self) -> dict:
        return {"mode": "sandbox", "connected": True, "hardware": False,
                "model": "Flipper Zero (VM-Sandbox)", "firmware": self.firmware["firmware"],
                "version": self.firmware["version"], "sd_root": str(self.sd_root / "ext"),
                "dolphin": dict(self.dolphin)}

    def close(self) -> None:
        pass
