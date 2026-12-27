"""128x64 monochromer Framebuffer + Renderer (Bitmap-Font, Formen, Braille/ASCII-Export)."""
from __future__ import annotations

from .font5x7 import FONT_H, FONT_W, glyph, text_width

WIDTH = 128
HEIGHT = 64

# Braille-Punktbits: (dx, dy) -> Bit
_BRAILLE = {(0, 0): 0x01, (0, 1): 0x02, (0, 2): 0x04, (0, 3): 0x40,
            (1, 0): 0x08, (1, 1): 0x10, (1, 2): 0x20, (1, 3): 0x80}


class Framebuffer:
    """Einfacher 1-Bit-Framebuffer. Pixel sind 0 (aus) oder 1 (an, orange)."""

    def __init__(self, width: int = WIDTH, height: int = HEIGHT):
        self.width = width
        self.height = height
        self.pixels = bytearray(width * height)
        self.color = 1

    # ---- Basis -------------------------------------------------------
    def clear(self) -> None:
        self.pixels = bytearray(self.width * self.height)

    def set_color(self, color) -> None:
        if isinstance(color, str):
            self.color = 0 if "White" in color else 1
        else:
            self.color = 1 if color else 0

    def dot(self, x: int, y: int, color: int | None = None) -> None:
        x = int(x)
        y = int(y)
        if 0 <= x < self.width and 0 <= y < self.height:
            self.pixels[y * self.width + x] = self.color if color is None else (1 if color else 0)

    def get(self, x: int, y: int) -> int:
        if 0 <= x < self.width and 0 <= y < self.height:
            return self.pixels[y * self.width + x]
        return 0

    def count_lit(self) -> int:
        return sum(self.pixels)

    # ---- Formen ------------------------------------------------------
    def line(self, x0: int, y0: int, x1: int, y1: int) -> None:
        x0, y0, x1, y1 = int(x0), int(y0), int(x1), int(y1)
        dx = abs(x1 - x0)
        dy = -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        while True:
            self.dot(x0, y0)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def box(self, x: int, y: int, w: int, h: int) -> None:
        x, y, w, h = int(x), int(y), int(w), int(h)
        for yy in range(y, y + max(0, h)):
            for xx in range(x, x + max(0, w)):
                self.dot(xx, yy)

    def frame(self, x: int, y: int, w: int, h: int) -> None:
        x, y, w, h = int(x), int(y), int(w), int(h)
        if w <= 0 or h <= 0:
            return
        self.line(x, y, x + w - 1, y)
        self.line(x, y + h - 1, x + w - 1, y + h - 1)
        self.line(x, y, x, y + h - 1)
        self.line(x + w - 1, y, x + w - 1, y + h - 1)

    def rframe(self, x: int, y: int, w: int, h: int, r: int = 2) -> None:
        x, y, w, h, r = int(x), int(y), int(w), int(h), int(r)
        self.line(x + r, y, x + w - 1 - r, y)
        self.line(x + r, y + h - 1, x + w - 1 - r, y + h - 1)
        self.line(x, y + r, x, y + h - 1 - r)
        self.line(x + w - 1, y + r, x + w - 1, y + h - 1 - r)
        for i in range(1, r):
            self.dot(x + i, y + r - i)
            self.dot(x + w - 1 - i, y + r - i)
            self.dot(x + i, y + h - 1 - r + i)
            self.dot(x + w - 1 - i, y + h - 1 - r + i)

    def rbox(self, x: int, y: int, w: int, h: int, r: int = 2) -> None:
        self.box(x, y, w, h)
        # Ecken abrunden: Eckpixel löschen
        for cx, cy in ((x, y), (x + w - 1, y), (x, y + h - 1), (x + w - 1, y + h - 1)):
            old = self.color
            self.dot(cx, cy, 0 if old else 1)

    def circle(self, x: int, y: int, r: int, fill: bool = False) -> None:
        x, y, r = int(x), int(y), int(r)
        for yy in range(-r, r + 1):
            for xx in range(-r, r + 1):
                d = xx * xx + yy * yy
                if (fill and d <= r * r + r) or (not fill and abs(d - r * r) <= r):
                    self.dot(x + xx, y + yy)

    # ---- Text --------------------------------------------------------
    def str(self, x: int, y: int, text: str) -> None:
        """Zeichnet Text; y ist die Grundlinie (wie canvas_draw_str auf dem Flipper)."""
        x = int(x)
        top = int(y) - FONT_H + 1
        for ch in str(text):
            g = glyph(ch)
            for col in range(FONT_W):
                bits = g[col]
                for row in range(FONT_H):
                    if bits & (1 << row):
                        self.dot(x + col, top + row)
            x += FONT_W + 1

    def str_top(self, x: int, y: int, text: str) -> None:
        self.str(x, int(y) + FONT_H - 1, text)

    def str_centered(self, y: int, text: str) -> None:
        self.str((self.width - text_width(str(text))) // 2, y, text)

    # ---- Export ------------------------------------------------------
    def rows(self) -> list[list[int]]:
        return [list(self.pixels[y * self.width:(y + 1) * self.width]) for y in range(self.height)]

    def bits(self) -> str:
        return "".join("1" if p else "0" for p in self.pixels)

    def to_braille(self) -> str:
        lines = []
        for cy in range(0, self.height, 4):
            line = []
            for cx in range(0, self.width, 2):
                mask = 0
                for (dx, dy), bit in _BRAILLE.items():
                    if self.get(cx + dx, cy + dy):
                        mask |= bit
                line.append(chr(0x2800 + mask))
            lines.append("".join(line))
        return "\n".join(lines)

    def to_ascii(self) -> str:
        lines = []
        for y in range(0, self.height, 2):
            line = []
            for x in range(self.width):
                top = self.get(x, y)
                bot = self.get(x, y + 1)
                line.append("█" if top and bot else "▀" if top else "▄" if bot else " ")
            lines.append("".join(line).rstrip())
        return "\n".join(lines)

    def copy(self) -> "Framebuffer":
        fb = Framebuffer(self.width, self.height)
        fb.pixels = bytearray(self.pixels)
        return fb
