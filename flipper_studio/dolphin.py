"""Flipper-Delfin als Halbblock-Pixelgrafik (▀▄█) mit Animationen.

Jede Figur ist ein Pixelraster (Strings aus '.' und '#'), zwei Pixelzeilen
werden zu einer Terminalzeile zusammengefasst. Zustände:
  swim   – ruhig schwimmen (Schwanz/Körper wippt, Blasen)
  coding – denkt/codet (Code-Symbole blinken)
  waves  – sendet IR/NFC-Wellen aus der Schnauze
  happy  – freut sich nach Build/Deploy (Spritzer, Sternchen)
"""
from __future__ import annotations

# Grundform: Blick nach rechts, Schnauze rechts, Rückenflosse oben, Schwanzflosse links.
BASE = [
    "..............................",
    ".................#####........",
    "................#######.......",
    ".......##################.....",
    "....#######################...",
    ".############################.",
    "###..#######################.#",
    "#.....#####################...",
    ".......#########..#######.....",
    ".........###.......####.......",
    "..............................",
    "..............................",
]
W, H = 30, 12


def _grid(rows=None):
    return [list(r) for r in (rows or BASE)]


def _put(g, x, y, ch="#"):
    if 0 <= y < len(g) and 0 <= x < len(g[0]):
        g[y][x] = ch


def _eye(g):
    # Auge: Pixel freistellen
    _put(g, 24, 5, ".")


def _render(g) -> list[str]:
    lines = []
    for y in range(0, len(g), 2):
        top = g[y]
        bot = g[y + 1] if y + 1 < len(g) else ["."] * len(top)
        line = ""
        for a, b in zip(top, bot):
            a_on, b_on = a != ".", b != "."
            if a_on and b_on:
                line += "█"
            elif a_on:
                line += "▀"
            elif b_on:
                line += "▄"
            else:
                line += " "
        lines.append(line.rstrip())
    return lines


def _swim(tick: int):
    g = _grid()
    phase = tick % 4
    # Schwanzflosse bewegt sich
    if phase in (1, 2):
        _put(g, 0, 5, ".")
        _put(g, 1, 8, "#")
        _put(g, 0, 8, "#")
    if phase == 2:
        # leicht abtauchen
        g = [["."] * W] + g[:-1]
    _eye(g)
    # Blasen
    bx = 28 - (tick % 3)
    _put(g, bx, 1 + (tick % 2), "#")
    return g


def _coding(tick: int):
    g = _grid()
    _eye(g)
    syms = ["#", "."]
    if tick % 2 == 0:
        _put(g, 27, 1)
        _put(g, 29, 2)
        _put(g, 26, 0)
    else:
        _put(g, 28, 0)
        _put(g, 26, 2)
        _put(g, 29, 1)
    return g


def _waves(tick: int):
    g = _grid()
    _eye(g)
    n = tick % 3
    arcs = [[(29, 4), (29, 6)], [(28, 2), (29, 3), (29, 7), (28, 8)], [(26, 0), (28, 1), (28, 9), (26, 10)]]
    for i in range(n + 1):
        for x, y in arcs[i]:
            _put(g, x, y)
    return g


def _happy(tick: int):
    g = _grid()
    if tick % 2 == 1:
        g = g[1:] + [["."] * W]
    _eye(g)
    # Lächeln
    _put(g, 26, 7)
    _put(g, 27, 7)
    for x, y in ((2, 0), (6, 1), (27, 10), (29, 9)):
        if (tick + x) % 2 == 0:
            _put(g, x, y)
    return g


_BUILDERS = {"swim": _swim, "coding": _coding, "waves": _waves, "happy": _happy}
MOOD_LABELS = {"swim": "schwimmt", "coding": "codet …", "waves": "sendet Signale", "happy": "freut sich"}
BADGES = {"usb": " USB ", "bluetooth": " BT ", "sandbox": " VM-SANDBOX "}


def dolphin_lines(mood: str = "swim", tick: int = 0) -> list[str]:
    return _render(_BUILDERS.get(mood, _swim)(tick))


def dolphin_frame(mood: str = "swim", tick: int = 0) -> str:
    return "\n".join(dolphin_lines(mood, tick))


def badge(mode: str) -> str:
    return BADGES.get(mode, f" {mode.upper()} ")


def all_frames() -> dict[str, list[str]]:
    return {m: [dolphin_frame(m, t) for t in range(4)] for m in _BUILDERS}
