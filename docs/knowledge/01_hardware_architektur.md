# 01 · Flipper Zero Hardware-Architektur

**Stand:** Offizielle Firmware `1.5.1` (2026-10-15), Furi SDK API `88.6`, Target `f7`  
**Quellen:** `flipperdevices/flipperzero-firmware` (`targets/f7/furi_hal/furi_hal_resources.h`, `documentation/HardwareTargets.md`), `docs.flipper.net/basics/hardware`, Datenblätter STMicroelectronics STM32WB55RG, Texas Instruments CC1101, STMicroelectronics ST25R3916, TI BQ25896 / BQ27220, Sitronix ST7567.

---

## 1. Mikrocontroller (MCU) & Speicher

| Komponente | Spezifikation | Hinweis für Entwickler |
|---|---|---|
| **SoC / MCU** | **STM32WB55RG** (Dual-Core ARM) | Target-Name im SDK: `f7` |
| **Applikations-Kern** | ARM Cortex-M4 @ **64 MHz** (mit FPU) | Führt FuriOS, Services und alle `.fap`-Apps aus |
| **Funk-Kern (Co-Prozessor)** | ARM Cortex-M0+ @ **32 MHz** | Führt BLE 5.0/5.4 Radio-Stack (STM32WB Wireless Coprocessor Binary) aus |
| **Interner Flash** | **1024 KB (1 MB)** | Firmware + interner Speicher `/int` (LittleFS, stark begrenzt) |
| **Interner SRAM** | **256 KB** (gesamt, geteilt zwischen M4/M0+/System) | Für externe `.fap`-Apps effektiv oft nur ~30–80 KB freier Heap je nach aktiven Services (z. B. BT/Sub-GHz) |
| **Externer Speicher** | **microSD** (FAT32/exFAT, offiziell bis 256 GB, SPI-Anbindung) | Mount-Pfad `/ext`; Apps liegen in `/ext/apps/`, App-Daten in `/ext/apps_data/<appid>/` |

> **Wichtige RAM-Regel:** Immer mit `memmgr_get_free_heap()` (oder CLI `free`) prüfen. Große Puffer (> 4 KB) niemals auf dem Thread-Stack anlegen, sondern auf dem Heap allokieren und beim Beenden freigeben.

---

## 2. Display, Eingabe & Feedback

- **Display:** 1,4" Monochrom-LCD, **128 × 64 Pixel**, Controller **Sitronix ST7567**, SPI-Anbindung (`gpio_display_cs`, `gpio_display_rst_n`, `gpio_display_di`), orangefarbene Hintergrundbeleuchtung (über LP5562 gesteuert). Sonnenlichttauglich, 1-Bit-Farbtiefe (An/Aus).
- **Tasten (6 Hardware-Buttons):** 5-Wege-D-Pad (`Up`, `Down`, `Left`, `Right`, `Ok`) + `Back`-Taste (`gpio_button_up/down/left/right/ok/back`). Entprellt in FuriHAL; liefern `InputEvent` (`Press`, `Release`, `Short`, `Long`, `Repeat`).
- **Buzzer / Lautsprecher:** Piezo-Lautsprecher (`gpio_speaker`, PWM-gesteuert über Timer). Frequenzen ca. 20 Hz – 20 kHz, optimale Lautstärke im Bereich 800 Hz – 4 kHz.
- **Vibrationsmotor:** `gpio_vibro`, steuerbar über Notification-Service oder `furi_hal_vibro_on(bool)`.
- **RGB-Status-LED & Backlight:** 4-Kanal-LED-Treiber **TI LP5562** über I2C (Kanäle R, G, B + Display-Backlight).

---

## 3. Stromversorgung, Akku & PMIC

- **Akku:** 2000 mAh LiPo (3,7 V nominal), bis zu ~7–28 Tage Standby je nach Nutzung.
- **Laderegler (Charger PMIC):** **TI BQ25896** (USB-C, 5 V Ladeeingang, OTG-Boost-Modus für 5 V auf GPIO Pin 1).
- **Fuel Gauge (Akkustandsmessung):** **TI BQ27220** (I2C) — liefert Spannung (mV), Strom (mA), Temperatur (°C), Ladezustand (%), Restkapazität (mAh).
- **USB-C:** USB 2.0 Full Speed (Device-Modus: CDC-Serial, HID, Mass Storage, U2F).

---

## 4. Funk- & Sensor-Subsysteme im Überblick

| Subsystem | Chip / Hardware | Frequenz / Standard |
|---|---|---|
| **Sub-GHz** | **Texas Instruments CC1101** + RF-Switch + 3 Bandpass-Filter | 300–348 MHz, 387–464 MHz, 779–928 MHz (TX regional begrenzt!) |
| **NFC (HF)** | **STMicroelectronics ST25R3916** | 13,56 MHz (ISO14443A/B, ISO15693, FeliCa, NFC-A/B/F/V) |
| **LF-RFID** | Diskretes 125-kHz-Analog-Frontend (`gpio_rfid_carrier_out`, `gpio_rfid_data_in`) | 125 kHz (EM4100, HID Prox, Indala, FDX, T5577 u. a.) |
| **Infrarot (IR)** | 3× 940-nm-IR-LEDs (TX, `IR_TX_Pin`) + **TSOP-75338** Demodulator (RX, 38 kHz, `IR_RX_Pin`) | 30–56 kHz Trägerfrequenz (TX), 38 kHz optimal (RX) |
| **iButton** | 3-Pin-Pogo-Kontakt am Heck (`gpio_ibutton`) | 1-Wire (Dallas DS1990/1992/1996/1971, Cyfral, Metakom) |
| **Bluetooth** | STM32WB55 Cortex-M0+ Radio | BLE 5.0 / 5.4 (2,4 GHz), kein Classic Bluetooth (kein BR/EDR) |

---

## 5. 18-Pin GPIO-Header (Belegung)

**Wichtig:** Alle Logik-Pins arbeiten mit **3,3 V** (teilweise 5 V-tolerant als Eingang, aber niemals ohne Pegelwandler auf 5 V treiben). Pin 1 liefert 5 V nur, wenn OTG/5V-GPIO in den Einstellungen oder per `furi_hal_power_enable_otg()` aktiviert ist (max. ca. 1 A über BQ25896).

| Pin | Bezeichnung | MCU-Pin | Primärfunktion / Bus |
|---|---|---|---|
| **1** | **5V** | — | 5 V Ausgang (schaltbar via OTG/PMIC) |
| **2** | **A7** | `PA7` | SPI MOSI / ADC / GPIO (`gpio_ext_pa7`) |
| **3** | **A6** | `PA6` | SPI MISO / ADC / GPIO (`gpio_ext_pa6`) |
| **4** | **A4** | `PA4` | SPI CS / ADC / GPIO (`gpio_ext_pa4`) |
| **5** | **B3** | `PB3` | SPI SCK / GPIO (`gpio_ext_pb3`) |
| **6** | **B2** | `PB2` | GPIO (`gpio_ext_pb2`) |
| **7** | **C3** | `PC3` | ADC / GPIO (`gpio_ext_pc3`) |
| **8** | **GND** | — | Masse |
| **9** | **3V3** | — | 3,3 V Ausgang (max. ~250 mA gesamt für Peripherie) |
| **10** | **SWC** | `PA14` | SWD Clock (Debugging via Devboard) |
| **11** | **GND** | — | Masse |
| **12** | **SIO** | `PA13` | SWD IO (Debugging via Devboard) |
| **13** | **TX** | `PB6` | **USART1 TX** (CLI / Expansion / UART) |
| **14** | **RX** | `PB7` | **USART1 RX** (CLI / Expansion / UART) |
| **15** | **C1** | `PC1` | **LPUART1 RX** / **I2C3 SDA** / ADC (`gpio_ext_pc1`) |
| **16** | **C0** | `PC0` | **LPUART1 TX** / **I2C3 SCL** / ADC (`gpio_ext_pc0`) |
| **17** | **1W** | `PB14` | 1-Wire (iButton parallel) |
| **18** | **GND** | — | Masse |

> **[UNKLAR / REVISIONSABHÄNGIG]:** Einzelne analoge Toleranzen und maximale OTG-Dauerstromgrenzen hängen von Platinenrevision und Akku-Ladezustand ab; für externe Motoren/Servos immer separate Stromversorgung mit gemeinsamer Masse (GND) verwenden.
