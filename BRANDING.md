# SONARIS – Branding

**Name:** SONARIS
**Untertitel:** Flipper Zero Studio

Die Idee: Das Echolot (Sonar) des Delfins trifft auf die Signale des Flipper Zero (Infrarot, NFC, Sub-GHz). Die Rückenflosse steht für den Flipper-Delfin, die Wellen für das Abtasten und Senden von Signalen.

Vorab geprüft (29.12.2026): Es gibt eine Flipper-Firmware namens „Sonar“ (Screenreader für blinde Nutzer, Projekt Flipper Access). Ein Flipper-Projekt mit dem Namen „SONARIS“ wurde nicht gefunden.

## Logo

![SONARIS Logo](flipper_studio/static/brand/sonaris-logo.svg)

| Datei | Zweck |
| --- | --- |
| `flipper_studio/static/brand/sonaris-logo.svg` | Logo (Flosse in Flipper-Orange, drei Sonar-Wellen in Sonar-Cyan auf Navy) |
| `flipper_studio/static/brand/favicon.svg` | Favicon |
| `flipper_studio/static/brand/sonaris_128x64.png` | 1-Bit-Grafik 128×64 für das Flipper-Display (Boot/Idle) |
| `flipper_studio/static/brand/sonaris_128x64.bm` | Dieselbe Grafik im Flipper-`.bm`-Format (z. B. für Dolphin-Animationen) |
| `flipper_studio/static/brand/sonaris_128x64.xbm` | Dieselbe Grafik als XBM/C-Array (`sonaris_bits`) für eigene Apps |

![1-Bit 128x64](flipper_studio/static/brand/sonaris_128x64_preview.png)

Auf den Flipper bringen: `sonaris_128x64.bm` z. B. nach `/ext/dolphin/` in einen Animationsordner legen oder das XBM in einer eigenen App mit `canvas_draw_xbm(canvas, 0, 0, sonaris_width, sonaris_height, sonaris_bits)` zeichnen.

## Farben

| Rolle | Name | Wert |
| --- | --- | --- |
| Hintergrund | Tiefes Schwarz | `#04070E` |
| Flächen | Navy | `#071426` / `#0B1D33` |
| Akzent | Flipper-Orange | `#FF8200` |
| Zweitakzent | Sonar-Cyan | `#22D3EE` |
| Text | Hell | `#E8EEF6` |
| Sekundärtext | Blaugrau | `#8FA3BA` |

## Schriften

Lokal eingebunden aus `flipper_studio/static/fonts/`, kein CDN. Alle drei stehen unter der SIL Open Font License 1.1.

| Einsatz | Schrift |
| --- | --- |
| HUD-Überschriften, Wortmarke | Orbitron |
| Oberfläche, Buttons, Tabs | Rajdhani (Medium, SemiBold, Bold) |
| Code, Konsolen, Statuswerte | JetBrains Mono |

## Komponenten

Xbox-Game-HUD-Stil: Tabs in Großbuchstaben mit oranger Fokuslinie, kantige Kacheln mit feiner Cyan-Kontur, Statuschips in Mono-Schrift, Pills für KI- und Gerätestatus, Toasts mit Cyan-Rand. Dezente Sonar-Puls-Animation am Logo und an aktiven Statuspunkten. Beim Start erscheint ein kurzer Ladescreen mit Logo, Sonar-Ringen und Ladebalken (Klick überspringt ihn).

Kein einswarm-Branding: keine Bienen, Waben oder Gold.
