# 08 · Funktechnik: Sub-GHz (CC1101) im Detail

**Stand:** Offizielle Firmware `1.5.1`, Furi SDK API `88.6`  
**Quellen:** `flipperdevices/flipperzero-firmware` (`targets/f7/furi_hal/furi_hal_region.c`, `lib/subghz/protocols/`, `documentation/file_formats/SubGhzFileFormats.md`), Texas Instruments CC1101 Datenblatt, BNetzA SRD-Allgemeinzuteilungen.

---

## 1. Hardware: Texas Instruments CC1101

- **Frequenzbereiche der Hardware:** 300–348 MHz, 387–464 MHz, 779–928 MHz (3 interne Bandpass-Filter + RF-Switch auf der Flipper-Platine).
- **Anbindung:** SPI (`CC1101_CS_Pin`) + Async-Datenpin (`CC1101_G0_Pin`) für präzises OOK/FSK-Timing über STM32-Timer/DMA.
- **Max. Sendeleistung:** bis ca. +10 bis +12 dBm (regional durch Firmware begrenzt!).

---

## 2. Modulationen & offizielle CC1101-Presets

| Preset-Name (in `.sub` & C-SDK) | Modulation | Typische Bandbreite / Nutzung |
|---|---|---|
| `FuriHalSubGhzPresetOok270Async` | **OOK / ASK** (On-Off Keying) | ~270 kHz RX-BW — schmalbandige Funksteckdosen, Garagentore, Sensoren |
| `FuriHalSubGhzPresetOok650Async` | **OOK / ASK** | ~650 kHz RX-BW — universeller Standard für 433,92-MHz-Fernbedienungen |
| `FuriHalSubGhzPreset2FSKDev238Async` | **2-FSK** | ~2,38 kHz Hub — Wetterstationen, industrielle Telemetrie |
| `FuriHalSubGhzPreset2FSKDev476Async` | **2-FSK** | ~47,6 kHz Hub — schnellere FSK-Sensoren, Pager/Telemetrie |
| `FuriHalSubGhzPresetGFSK9_99KbAsync` | **GFSK** | 9,99 kbps — digitale Funkmodule |
| `FuriHalSubGhzPresetMSK99_97KbAsync` | **MSK** | 99,97 kbps — High-Speed-Datenpakete |

---

## 3. Regionale Frequenzfreigaben in `furi_hal_region.c` (Firmware 1.5.1)

Die offizielle Firmware prüft vor **jedem** Senden (`furi_hal_region_is_frequency_allowed(freq)`) die konfigurierte Hardware-Region:

| Region (`country_code`) | Erlaubte TX-Bänder (Hz) | Limit in `furi_hal_region.c` |
|---|---|---|
| **EU / DE (`"EU"`)** | **433,050 – 434,790 MHz** und **868,150 – 868,550 MHz** | `power_limit = 12`, `duty_cycle = 50` |
| **US / CA / AU (`"US"`)** | 304,10 – 321,95 MHz · 433,05 – 434,79 MHz · 915,00 – 928,00 MHz | `power_limit = 12`, `duty_cycle = 50` |
| **JP (`"JP"`)** | 312,00 – 315,25 MHz · 920,50 – 923,50 MHz | `power_limit = 12`, `duty_cycle = 50` |

> **Wichtig für Deutschland/EU:** In der EU gelten zusätzlich gesetzliche **BNetzA-SRD-Limits** (u. a. 433,92 MHz max. **10 mW ERP**, 868 MHz max. **25 mW ERP** und strikte Duty-Cycle-Grenzen von z. B. 0,1 %–1 %). Regionale Sendesperren dürfen **nicht** umgangen werden.

---

## 4. Statische Protokolle (Auswahl aus 50+ Decodern in `lib/subghz/protocols/`)

Für eigene Funksteckdosen, Klingeln, Wetterstationen und Lernzwecke unterstützt das SDK u. a.:
- **Statische OOK-Codes:** `Princeton` (PT2262/EV1527), `Came` (12/24 Bit), `Nice FLO`, `Linear`, `Linear Delta3`, `Holtek` / `Holtek HT12X`, `Intertechno V3`, `GateTX`, `Clemsa`, `Dooya`, `Feron`, `Hormann`, `Marantec`, `Honeywell WDB`, `Megacode`, `SMC5326`, `Ansonic`, `Bett`, `Doitrand`, `Mastercode`.
- **RAW / BinRAW:** Aufzeichnung und Wiedergabe eigener unverschlüsselter Testsignale.

> **Sicherheitsgrenze:** Dynamische/Rolling-Code-Systeme (z. B. KeeLoq, Nice Flor-S, Somfy, SecPlus) dienen bei legitimen Tests ausschließlich dem passiven Lernen/Analysieren eigener Geräte. **Kein Jamming, keine RollJam-Techniken, keine Replay-Angriffe gegen fremde Systeme.**

---

## 5. Sub-GHz C-API Lebenszyklus (Grundgerüst)

```c
#include <furi_hal_subghz.h>
#include <lib/subghz/subghz_tx_rx_worker.h>
// Immer:
// 1. furi_hal_region_is_frequency_allowed(freq) prüfen vor jedem TX!
// 2. furi_hal_subghz_reset() -> furi_hal_subghz_load_custom_preset(...)
// 3. furi_hal_subghz_set_frequency_and_path(freq)
// 4. Nach RX/TX IMMER furi_hal_subghz_idle() und furi_hal_subghz_sleep() aufrufen,
//    sonst bleibt der CC1101 aktiv und entlädt den Akku!
```
