# 09 · Funktechnik: NFC (13,56 MHz), 125-kHz-RFID & iButton

**Stand:** Offizielle Firmware `1.5.1`, Furi SDK API `88.6`  
**Quellen:** `flipperdevices/flipperzero-firmware` (`lib/nfc/protocols/`, `lib/lfrfid/protocols/`, `lib/ibutton/protocols/`, `documentation/file_formats/NfcFileFormats.md`, `LfRfidFileFormat.md`, `iButtonFileFormat.md`), ST25R3916 Datenblatt.

---

## 1. NFC (13,56 MHz — STMicroelectronics ST25R3916)

### Unterstützte Protokoll-Familien (`lib/nfc/protocols/`)
- **ISO14443-3A & ISO14443-4A (NFC-A):** Grundlage für MIFARE, NTAG, Zahlungskarten, Ausweise (UID 4/7/10 Bytes, ATQA, SAK, ATS).
- **ISO14443-3B & ISO14443-4B (NFC-B):** Smartcards, eIDs (PUPI/UID 4 Bytes, Application Data, Protocol Info).
- **ISO15693-3 & SLIX (NFC-V):** Vicinity Cards (höhere Lesereichweite, Bibliotheken, Skipässe).
- **FeliCa (NFC-F):** Japanische ÖPNV-/Bezahlsysteme (212/424 kbps).
- **MIFARE-Familie:**
  - **MIFARE Ultralight / NTAG21x:** Einfache Page-basierte Speicher (4 Bytes/Page), optionaler 32-Bit-Passwortschutz. Ideal für eigene NDEF-Automatisierungs-Tags!
  - **MIFARE Classic (Mini/1K/4K):** Sektorbasiert (Key A / Key B + Access Bits). **Nur eigene Test-Karten lesen/verwalten; keine fremden Zutrittskarten knacken oder klonen.**
  - **MIFARE DESFire / Plus / NTAG 4xx:** AES/3DES-gesicherte Applikationen & Dateisysteme (ISO14443-4A).
  - **ST25TB & Type 4 Tag (NDEF):** Standardisierte NDEF-Container.

### NFC C-API (Neues modulares API in 1.x / API 88.6)
- **Poller (Lesen):** `<nfc/nfc.h>`, `<nfc/nfc_poller.h>`, `<nfc/nfc_scanner.h>`
  - `Nfc* nfc = nfc_alloc();`
  - `NfcScanner* scanner = nfc_scanner_alloc(nfc);` → erkennt Protokolle asynchron per Callback.
  - `NfcPoller* poller = nfc_poller_alloc(nfc, NfcProtocolIso14443_3a);` → `nfc_poller_start(poller, cb, ctx);`.
- **Listener (Emulation eigener Tags):** `<nfc/nfc_listener.h>`
  - `NfcListener* listener = nfc_listener_alloc(nfc, protocol, nfc_device_data);` → `nfc_listener_start(listener, cb, ctx);`.
- **Parser-Plugins (`NfcSupportedCardsPlugin`):** Externe `.fal`-Plugins unter `/ext/apps_data/nfc/plugins/` parsen anwendungsspezifische Datenformate (z. B. eigene Firmen-/Event-Tags) lesbar in der NFC-App.

---

## 2. 125-kHz LF-RFID

- **Hardware:** Diskrete 125-kHz-Antenne + Analog-Frontend auf der Flipper-Hauptplatine (`gpio_rfid_carrier_out`, `gpio_rfid_data_in`).
- **Modulationen:** ASK (Manchester/Bi-Phase), FSK, PSK.
- **Wichtigste Protokolle (`lib/lfrfid/protocols/`):**
  - **EM4100** (64 Bit, 5-Byte-ID, ASK Manchester — extrem verbreitet bei einfachen Hobby-/Maker-Tags)
  - **HID Prox** (`H10301` 26-Bit, `HIDProx`, `HIDExt`, FSK)
  - **Indala** (`Indala26`, `Indala224`, PSK)
  - **FDX-A / FDX-B** (ISO 11784/11785 — Haustier-Mikrochips, inkl. Temperaturfeld bei manchen Chips)
  - **AWID**, **IOProxXSF**, **Pyramid**, **Viking**, **Paradox**, **Jablotron**, **Keri**, **Gallagher**, **GProxII**, **PAC/Stanley**, **Electra**, **Nexwatch**, **Noralsy**, **Securakey**, **Idteck**, **AVID**.
- **T5577-Schreiben (eigene Test-Tags):**
  - **T5577** ist ein frei programmierbarer 125-kHz-Transponder-Chip (7 Blöcke × 32 Bit EEPROM + Konfigurationsblock 0 für Modulation/Bitrate).
  - Flipper kann eigene `.rfid`-Testdaten (z. B. EM4100) auf leere, eigene T5577-Tags schreiben (Achtung: niemals fremde Zutrittskarten klonen; Passwort-Schutz auf T5577 kann bei Fehlkonfiguration den Tag sperren).

---

## 3. iButton (1-Wire, Kontaktbasiert)

- **Hardware:** 3-Pin-Pogo-Kontakt am Heck + parallel an GPIO Pin 17 (`1W`, `PB14`).
- **Protokolle (`lib/ibutton/protocols/`):**
  - **Dallas 1-Wire:** `DS1990` (64-Bit-ROM-ID mit 8-Bit-Family-Code `0x01` + 48-Bit-Serial + 8-Bit-CRC), `DS1992` / `DS1996` (mit SRAM), `DS1971` (mit EEPROM).
  - **Cyfral** & **Metakom:** Verbreitet bei älteren osteuropäischen Türsprechsystemen (analoge/pulsbasierte Auswertung).
- **Dateiformat:** `.ibtn` (Version 2) unter `/ext/ibutton/`.
