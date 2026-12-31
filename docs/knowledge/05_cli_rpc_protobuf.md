# 05 · CLI-Befehle, Protobuf-RPC & Expansion-Protokoll

**Stand:** Offizielle Firmware `1.5.1`, `flipperdevices/flipperzero-protobuf`  
**Quellen:** `flipperdevices/flipperzero-protobuf` (`flipper.proto`, `storage.proto`, `gui.proto`, `system.proto`, `application.proto`, `gpio.proto`, `desktop.proto`, `property.proto`), `flipperdevices/flipperzero-firmware` (`documentation/ExpansionModules.md`, `applications/services/cli/`).

---

## 1. Flipper USB-CDC CLI

- **Verbindung:** USB-Serial (Linux: `/dev/ttyACM0`, macOS: `/dev/cu.usbmodemflip_*`, Windows: `COMx`), **230400 Baud**, 8N1, Prompt `>: `.
- **USB-IDs:** VID `0x0483` (STMicroelectronics), PID `0x5740` (VCP).

### Wichtigste CLI-Befehle

| Kategorie | Befehle (Auswahl) |
|---|---|
| **System / Diagnose** | `device_info`, `info device`, `info power`, `power info`, `power reboot`, `power off`, `uptime`, `date`, `free`, `ps`, `log [error\|warn\|info\|debug\|trace]`, `sysctl` |
| **Dateisystem** | `storage info /ext`, `storage list /ext`, `storage stat <path>`, `storage read <path>`, `storage write <path>`, `storage remove <path>`, `storage mkdir <path>`, `storage md5 <path>` |
| **Apps & Eingabe** | `loader list`, `loader open <app> [args]`, `loader close`, `input send <up\|down\|left\|right\|ok\|back> <press\|release\|short\|long>`, `input dump` |
| **Infrarot** | `ir tx <proto> <addr> <cmd>`, `ir tx RAW F:<freq> DC:<dc> <samples...>`, `ir rx [raw]`, `ir universal <path> <signal>` |
| **Sub-GHz** | `subghz rx <freq>`, `subghz tx <key> <freq> <te> <repeat>`, `subghz tx_from_file <path>`, `subghz chat <freq>` |
| **NFC / RFID** | `nfc detect`, `nfc emulate`, `rfid read`, `rfid emulate <type> <data>` |
| **GPIO / Peripherie** | `gpio mode <pin> <0\|1>`, `gpio set <pin> <0\|1>`, `gpio read <pin>`, `led <r\|g\|b\|bl> <0..255>`, `vibro <0\|1>`, `music_player <path.fmf>`, `otg <0\|1>` |
| **Bluetooth / RPC** | `bt hci_info`, `start_rpc_session` (schaltet die serielle Leitung auf binäres Protobuf-RPC um!) |

---

## 2. Flipper RPC-Protokoll (Protobuf)

Das RPC-Protokoll dient für zuverlässige, strukturierte Kommunikation zwischen Flipper und Companion-Apps (z. B. qFlipper, Mobile-App, Python-Clients, SONARIS).

### Transport & Framing
1. Über **USB-CDC** durch Senden von `start_rpc_session\r` in der CLI (oder über **BLE Serial Service** direkt).
2. Jede Protobuf-Nachricht (`PB.Main`) wird mit einem **Varint-Length-Prefix** (delimited protobuf) übertragen.
3. Jede Nachricht trägt `command_id` (uint32), `command_status` (`PB.CommandStatus`), `has_next` (bool für Streaming/Chunking) und genau ein Payload-Feld (`oneof content`).

### Proto-Module & zentrale Messages (`flipperzero-protobuf`)

- **`system.proto`:** `PingRequest/Response`, `RebootRequest` (OS/DFU/Update), `DeviceInfoRequest/Response`, `PowerInfoRequest/Response`, `GetDateTimeRequest/Response`, `SetDateTimeRequest`, `PlayAudiovisualAlertRequest`, `ProtobufVersionRequest/Response`, `UpdateRequest`.
- **`storage.proto`:** `InfoRequest`, `ListRequest`, `StatRequest`, `ReadRequest` (gestreamt via `has_next`), `WriteRequest`, `DeleteRequest`, `MkdirRequest`, `Md5sumRequest`, `RenameRequest`, `BackupCreate/RestoreRequest`.
- **`gui.proto`:**
  - `StartScreenStreamRequest` / `StopScreenStreamRequest` → Flipper sendet laufend `ScreenFrame` (1024 Bytes = 128×64 / 8 Bit, XBM-ähnliches Seitenlayout!).
  - `SendInputEventRequest` (Key + Type).
  - `StartVirtualDisplayRequest` / `StopVirtualDisplayRequest` → Host zeichnet direkt auf dem Flipper-Display!
- **`application.proto`:** `StartRequest`, `LockStatusRequest`, `AppExitRequest`, `AppLoadFileRequest`, `AppButtonPressRequest`, `AppButtonReleaseRequest`, `AppStateResponse`, `DataExchangeRequest`.
- **`gpio.proto`:** `SetPinMode`, `SetInputPull`, `GetPinMode`, `ReadPin`, `WritePin`, `GetOtgMode`, `SetOtgMode`.
- **`desktop.proto`:** `IsLockedRequest`, `UnlockRequest`, `StatusSubscribeRequest`.
- **`property.proto`:** `GetRequest` / `GetResponse` (z. B. `devinfo.*`).

### Wichtige `CommandStatus`-Codes
- `OK (0)`, `ERROR (1)`, `ERROR_DECODE (2)`, `ERROR_NOT_IMPLEMENTED (3)`, `ERROR_BUSY (4)`
- `ERROR_STORAGE_NOT_READY (5)`, `ERROR_STORAGE_EXIST (6)`, `ERROR_STORAGE_NOT_EXIST (7)`, `ERROR_STORAGE_DENIED (9)`
- `ERROR_APP_CANT_START (16)`, `ERROR_APP_SYSTEM_LOCKED (17)`, `ERROR_VIRTUAL_DISPLAY_ALREADY_STARTED (19)`

---

## 3. Expansion Module Protocol (`documentation/ExpansionModules.md`)

Erlaubt intelligenten GPIO-Zusatzmodulen automatische Erkennung und direkten RPC-Zugriff auf den Flipper:
- **Pins:** USART (TX Pin 13, RX Pin 14) oder LPUART (TX Pin 15, RX Pin 16).
- **Timing:** Timeout-Intervall `Tto = 250 ms`, Baud-Rate-Switch Dead Time `Tdt = 25 ms`.
- **Frame-Aufbau:** `[Header (1 B)] [Contents (variabel)] [Checksum (1 B)]` (XOR-Prüfsumme).
- **Funktionen:** Automatische Modul-Erkennung, Baudrate-Aushandlung, eingebetteter Flipper-RPC-Tunnel.
