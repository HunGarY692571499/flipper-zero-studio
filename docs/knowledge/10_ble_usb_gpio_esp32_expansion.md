# 10 · BLE, USB, GPIO/Busse, ESP32 Wi-Fi-Devboard & Erweiterungen

**Stand:** Offizielle Firmware `1.5.1`, Furi SDK API `88.6`  
**Quellen:** `flipperdevices/flipperzero-firmware` (`documentation/devboard/*.md`, `documentation/ExpansionModules.md`, `targets/f7/furi_hal/furi_hal_resources.h`, `targets/f7/api_symbols.csv`), `docs.flipper.net/gpio-and-modules`.

---

## 1. Bluetooth Low Energy (BLE)

- **Architektur:** Der BLE-Stack läuft isoliert auf dem **Cortex-M0+ Co-Prozessor** des STM32WB55RG; der Cortex-M4 kommuniziert über IPCC-Mailboxen via `RECORD_BT` (`<bt/bt_service/bt.h>`).
- **Kein Classic Bluetooth:** Nur BLE (GAP/GATT, kein A2DP Audio, kein SPP Classic).
- **Standard-Profile im Flipper:**
  - **BLE Serial Profile:** Überträgt das Flipper-RPC-Protobuf-Protokoll drahtlos zur Mobile-App oder PC-Companion.
  - **BLE HID Profile:** Emuliert Bluetooth-Tastatur, Maus, Media-Remote, Präsentations-Clicker oder Gamepad (`<bt/bt_service/bt.h>` + `ble_profile_hid`).
- **App-Pattern:** Vor Nutzung eines eigenen BLE-Profils aktuelles Profil speichern, auf `ble_profile_hid` wechseln, nach App-Ende wieder auf `ble_profile_serial` zurückstellen!

---

## 2. USB-Subsystem (`<furi_hal_usb.h>`)

Der Flipper unterstützt umschaltbare USB-Device-Klassen über `furi_hal_usb_set_config(UsbInterface*, void* ctx)`:
- **USB CDC (VCP):** Standard-Modus für CLI & Protobuf-RPC (VID `0x0483`, PID `0x5740`).
- **USB HID:** Tastatur, Maus, Consumer/Media, Gamepad (`<furi_hal_usb_hid.h>`, z. B. `furi_hal_hid_kb_press()`, `furi_hal_hid_mouse_move()`).
- **USB U2F:** FIDO-Authentifikator (`furi_hal_usb_u2f`).
- **USB Mass Storage:** SD-Karten-Image als USB-Laufwerk mounten.
- **Wichtig:** Wenn eine FAP-App `furi_hal_usb_set_config(&usb_hid, ...)` setzt, muss sie vor dem Beenden zwingend das vorherige USB-Config (`usb_prev = furi_hal_usb_get_config()`) wiederherstellen, sonst verliert der Nutzer CLI/RPC!

---

## 3. GPIO, UART, SPI, I2C & ADC

### GPIO (`<furi_hal_gpio.h>`)
```c
furi_hal_gpio_init(&gpio_ext_pa7, GpioModeOutputPushPull, GpioPullNo, GpioSpeedLow);
furi_hal_gpio_write(&gpio_ext_pa7, true);
// Beim Exit immer auf GpioModeAnalog zurücksetzen (Stromsparen & Schutz)!
furi_hal_gpio_init(&gpio_ext_pa7, GpioModeAnalog, GpioPullNo, GpioSpeedLow);
```

### UART / Serial (`<furi_hal_serial_control.h>`, `<furi_hal_serial.h>`)
- **USART1:** Pin 13 (TX, `PB6`), Pin 14 (RX, `PB7`) → `FuriHalSerialIdUsart`
- **LPUART1:** Pin 16 (TX, `PC0`), Pin 15 (RX, `PC1`) → `FuriHalSerialIdLpuart`
- Immer über `FuriHalSerialHandle* handle = furi_hal_serial_control_acquire(FuriHalSerialIdUsart);` anfordern und beim Exit mit `furi_hal_serial_control_release(handle);` freigeben!

### SPI (`<furi_hal_spi.h>`)
- Externer Bus: `&furi_hal_spi_bus_handle_external` (MOSI=Pin 2/`PA7`, MISO=Pin 3/`PA6`, SCK=Pin 5/`PB3`, CS=Pin 4/`PA4`).
- Immer `furi_hal_spi_acquire(handle)` → `furi_hal_spi_bus_trx(...)` → `furi_hal_spi_release(handle)`.

### I2C (`<furi_hal_i2c.h>`)
- Externer Bus: `&furi_hal_i2c_handle_external` (SCL=Pin 16/`PC0`, SDA=Pin 15/`PC1`, 3,3 V Pull-ups extern empfohlen!).
- Immer `furi_hal_i2c_acquire(handle)` → `furi_hal_i2c_tx/rx/trx(...)` → `furi_hal_i2c_release(handle)`.

---

## 4. Offizielles ESP32-S2 Wi-Fi Developer Board

**Quellen:** `documentation/devboard/`
- **Chipsatz:** ESP32-S2 (2,4-GHz-Wi-Fi, USB-C).
- **Primärzweck:** Offizielle **Blackmagic Probe** für SWD-Hardware-Debugging (Pins 10/12) + drahtlose/USB-Debug-Konsole (`ufbt debug`, Logs lesen).
- **Firmware-Flashing:** `BOOT`-Taste halten → `RESET` drücken (oder USB anstecken mit gehaltener `BOOT`-Taste) → ROM-Bootloader → flashen via `esptool.py` oder Web-Flasher.
- **UART-Bridge:** Flipper-App *GPIO → USB-UART Bridge* verbindet PC-USB transparent mit Pins 13/14 (oder 15/16) des ESP32.
- **Sicherheitsgrenze:** Keine Wi-Fi-Deauth-, Evil-Twin- oder unautorisierte Netzwerkinjektions-Anleitungen.

---

## 5. Erweiterungsmodule

- **Expansion Protocol:** Automatische Erkennung & RPC-Zugriff über UART (z. B. Video Game Module mit RP2040/DVI/IMU).
- **Gängige Maker-Module:** GPS-Empfänger (NMEA über UART 9600 Baud), I2C-Sensoren (BME280, OLED, Pulssensor MAX30102), externe CC1101/NRF24-Boards (SPI, eigene Antenne — stets gesetzliche Sendeleistung beachten!).
