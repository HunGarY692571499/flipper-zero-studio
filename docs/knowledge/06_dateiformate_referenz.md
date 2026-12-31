# 06 · Flipper-Dateiformate — Vollständige Referenz

**Stand:** Offizielle Firmware `1.5.1`  
**Quellen:** `flipperdevices/flipperzero-firmware/documentation/file_formats/` (`InfraredFileFormats.md`, `SubGhzFileFormats.md`, `NfcFileFormats.md`, `LfRfidFileFormat.md`, `iButtonFileFormat.md`, `BadUsbScriptFormat.md`, `TarHeatshrinkFormat.md`), `documentation/UniversalRemotes.md`.

Fast alle Flipper-Dateien nutzen das textbasierte **FlipperFormat** (`Key: Value`, UTF-8, `\n`, Kommentare mit `#`) mit Pflicht-Header `Filetype:` und `Version:`.

---

## 1. Infrarot (`.ir`) — `/ext/infrared/`

```text
Filetype: IR signals file
Version: 1
#
name: Power
type: parsed
protocol: NECext
address: 04 FB 00 00
command: 08 F7 00 00
#
name: CustomRaw
type: raw
frequency: 38000
duty_cycle: 0.330000
data: 9000 4500 560 560 560 1690
```
- `type: parsed` → `protocol`, `address` (4 Hex-Bytes LSB-first), `command` (4 Hex-Bytes LSB-first).
- `type: raw` → `frequency` (Hz, typ. 38000), `duty_cycle` (0.33), `data` (alternierende Mark/Space-Dauern in Mikrosekunden µs).

---

## 2. Sub-GHz (`.sub`) — `/ext/subghz/`

### Statischer Key (`Flipper SubGhz Key File`)
```text
Filetype: Flipper SubGhz Key File
Version: 1
Frequency: 433920000
Preset: FuriHalSubGhzPresetOok650Async
Protocol: Princeton
Bit: 24
Key: 00 00 00 00 00 A5 5A 01
TE: 400
```

### Raw-Aufzeichnung (`Flipper SubGhz RAW File`)
```text
Filetype: Flipper SubGhz RAW File
Version: 1
Frequency: 433920000
Preset: FuriHalSubGhzPresetOok650Async
Protocol: RAW
RAW_Data: 500 -500 1000 -500 500 -1000
```
- Positive Werte = High (Carrier An) in µs, negative Werte = Low (Carrier Aus) in µs. Mehrere `RAW_Data:`-Zeilen erlaubt (typisch <= 512 Werte pro Zeile).

---

## 3. NFC (`.nfc`, Version 4) — `/ext/nfc/`

```text
Filetype: Flipper NFC device
Version: 4
Device type: ISO14443-3A
UID: 04 48 6A 32 33 58 80
ATQA: 00 44
SAK: 00
```
- Gültige `Device type`-Werte u. a.: `ISO14443-3A`, `ISO14443-3B`, `ISO14443-4A`, `ISO14443-4B`, `NTAG/Ultralight`, `Mifare Classic`, `Mifare DESFire`, `ISO15693-3`, `FeliCa`, `SLIX`, `ST25TB`.
- Je nach Typ folgen spezifische Felder (z. B. `ATS:`, `Pages total:` + `Page 0:` bei NTAG/Ultralight, `Mifare Classic type: 1K` + `Block 0:` bis `Block 63:`).

---

## 4. 125-kHz LF-RFID (`.rfid`) — `/ext/lfrfid/`

```text
Filetype: Flipper RFID key
Version: 1
Key type: EM4100
Data: 01 23 45 67 89
```
- Unterstützte `Key type`: `EM4100`, `H10301`, `Idteck`, `Indala26`, `IOProxXSF`, `AWID`, `FDX-A`, `FDX-B`, `AVID`, `HIDProx`, `HIDExt`, `Pyramid`, `PyramidExt`, `Viking`, `Jablotron`, `Paradox`, `PAC/Stanley`, `Keri`, `Gallagher`, `GProxII`.

---

## 5. iButton (`.ibtn`, Version 2) — `/ext/ibutton/`

```text
Filetype: Flipper iButton key
Version: 2
Protocol: DS1990
Rom Data: 01 23 45 67 89 AB CD EF
```
- Protokolle: `DS1990`, `DS1992` (+`Sram Data`), `DS1996` (+`Sram Data`), `DS1971` (+`Eeprom Data`), `DSGeneric*`, `Cyfral` (`Data:`), `Metakom` (`Data:`).

---

## 6. Flipper Music Format (`.fmf`) — `/ext/music_player/`

```text
Filetype: Flipper Music Format
Version: 0
BPM: 120
Duration: 4
Octave: 5
Notes: 4C, 4E, 4G, 2C6, 4P, 8A#4, 4B.
```
- `BPM`: Tempo (typ. 40–300), `Duration`: Standard-Notendauer (`1, 2, 4, 8, 16, 32`), `Octave`: Standard-Oktave (`4..7`).
- Notensyntax: `[Dauer][Note: C..B oder P=Pause][# optional][Oktave optional][. punktiert optional]`, getrennt durch Komma.

---

## 7. Dolphin-Animationen (`.bm`, `meta.txt`, `manifest.txt`) — `/ext/dolphin/`

- **`.bm`:** 128×64 1-Bit-Bitmap (roh 1024 Bytes oder Heatshrink-komprimiert mit 4-Byte-Header `0x01 0x00 <len_lo> <len_hi>`).
- **`meta.txt`** (im Animationsordner):
  ```text
  Filetype: Flipper Animation
  Version: 1
  Width: 128
  Height: 64
  Passive frames: 8
  Active frames: 0
  Frames order: 0 1 2 3 4 5 6 7
  Active cycles: 0
  Frame rate: 6
  Duration: 3600
  Active cooldown: 0
  Bubble slots: 0
  ```
- **`manifest.txt`** (in `/ext/dolphin/`): Listet aktive Animationen (`Name:`, `Min butthurt:`, `Max butthurt:`, `Min level:`, `Max level:`, `Weight:`).

---

## 8. BadUSB / Extended DuckyScript (`.txt`) — `/ext/badusb/`

Kompatibel mit DuckyScript 1.0 + Flipper-Erweiterungen:
- `ID <VID>:<PID> [Manufacturer:Product]` (muss in Zeile 1 stehen!)
- `REM <Kommentar>`, `DELAY <ms>`, `DEFAULT_DELAY <ms>`
- `STRING <text>`, `STRINGLN <text>`, `STRING_DELAY <ms>`, `DEFAULT_STRING_DELAY <ms>`, `ALTSTRING <text>`
- Modifier: `CTRL/CONTROL`, `SHIFT`, `ALT`, `GUI/WINDOWS`, kombinierbar (`CTRL-SHIFT ESC`)
- `HOLD <key>` / `RELEASE <key>`, `REPEAT <n>`, `MEDIA <PLAYPAUSE|VOLUMEUP|...>`, `SYSRQ <char>`, `WAIT_FOR_BUTTON_PRESS`
- Nur für legitime Automatisierung auf eigenen Rechnern (z. B. wiederkehrende Entwickler-/Test-Eingaben)!

---

## 9. U2F (`.u2f`) — `/ext/u2f/`

- Speichert FIDO U2F Zertifikat/Schlüssel-Metadaten und den monoton steigenden Signatur-Zähler für USB-HID-FIDO-Authentifizierung (`applications/main/u2f/`).
- **[UNKLAR / INTERN]:** Das genaue Binärformat der kryptografisch verschlüsselten Key-Daten wird intern durch die STM32WB55-Enklave/Hardware-Keys geschützt und soll nicht manuell editiert werden.
