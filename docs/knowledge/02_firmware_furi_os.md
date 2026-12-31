# 02 · Firmware-Architektur: FuriOS, FreeRTOS & Furi Core

**Stand:** Offizielle Firmware `1.5.1` (2026-10-15), Furi SDK API `88.6`  
**Quellen:** `flipperdevices/flipperzero-firmware` (`documentation/app_dev/app_dev_furi_api.md`, `documentation/FuriCheck.md`, `documentation/FuriHalBus.md`, `furi/core/*.h`).

---

## 1. Schichtenmodell von FuriOS

1. **Hardware & STM32CubeWB LL:** Niedrigstufige Register- und Peripherie-Treiber.
2. **FuriHAL (`targets/f7/furi_hal/`):** Hardware-Abstraktionsschicht für GPIO, SPI, I2C, Serial, Power, Sub-GHz, NFC, IR, RFID, Speaker, Vibro, USB, BLE, Region.
3. **Furi Core (`furi/core/`):** RTOS-Abstraktion über **FreeRTOS** (Threads, Queues, Mutexe, Semaphore, Timer, EventLoop, Records, Strings, PubSub, Heap-Manager, Logging, Assertions).
4. **System-Services (`applications/services/`):** Langlebige Hintergrunddienste, erreichbar über `furi_record_open(RECORD_*)`:
   - `RECORD_GUI` (`"gui"`) — Display-Compositor & Input-Routing
   - `RECORD_STORAGE` (`"storage"`) — Dateisystem `/ext`, `/int`, `/any`
   - `RECORD_NOTIFICATION` (`"notification"`) — LED, Backlight, Sound, Vibro
   - `RECORD_DIALOGS` (`"dialogs"`) — File-Browser & Systemdialoge
   - `RECORD_BT` (`"bt"`) — Bluetooth Low Energy Service
   - `RECORD_DOLPHIN` (`"dolphin"`) — Dolphin-XP/Stimmung
   - `RECORD_EXPANSION` (`"expansion"`) — Erweiterungsmodule an UART
   - `RECORD_POWER` (`"power"`) — Akku-Info, Ausschalten, Reboot
   - `RECORD_CLI` (`"cli"`) — USB-Serial Command Line Interface
5. **Applikationen (`applications/main/`, `/ext/apps/*.fap`):** Eingebaute Apps und dynamisch geladene ELF-FAPs.

---

## 2. Zentrale Furi-Core-Primitive (`<furi.h>`)

### FuriRecord (Service-Locator)
```c
Gui* gui = furi_record_open(RECORD_GUI);
// ... nutzen ...
furi_record_close(RECORD_GUI); // IMMER paarweise schließen!
```

### FuriThread (`<furi/core/thread.h>`)
- Kapselt FreeRTOS-Tasks.
- `furi_thread_alloc_ex(name, stack_size, callback, context)`
- `furi_thread_start(thread)`, `furi_thread_join(thread)`, `furi_thread_free(thread)`
- Flags zwischen Threads: `furi_thread_flags_set()`, `furi_thread_flags_wait()`
- **Standard-Stack:** für einfache Apps oft `2 * 1024` bis `4 * 1024` Bytes (im Manifest `stack_size`).

### FuriMessageQueue (`<furi/core/message_queue.h>`)
- Thread-sichere FIFO-Queue für Events (z. B. `InputEvent` aus `input_callback` an Main-Loop).
- `furi_message_queue_alloc(msg_count, msg_size)`
- `furi_message_queue_put(queue, &msg, timeout_ticks)` (in ISR/Callback: Timeout `0`!)
- `furi_message_queue_get(queue, &msg, timeout_ticks)` (z. B. `FuriWaitForever` oder `furi_ms_to_ticks(100)`)
- `furi_message_queue_free(queue)`

### FuriMutex & FuriSemaphore (`mutex.h`, `semaphore.h`)
- `furi_mutex_alloc(FuriMutexTypeNormal | FuriMutexTypeRecursive)`
- `furi_mutex_acquire(mutex, FuriWaitForever)` / `furi_mutex_release(mutex)`
- **Achtung:** Mutexe niemals in Interrupt-Kontext (ISR) verwenden; dort Semaphore oder MessageQueue mit Timeout 0 nutzen.

### FuriTimer (`<furi/core/timer.h>`)
- `furi_timer_alloc(callback, FuriTimerTypePeriodic | FuriTimerTypeOnce, context)`
- `furi_timer_start(timer, period_ticks)`, `furi_timer_stop(timer)`, `furi_timer_free(timer)`
- Timer-Callbacks laufen im FreeRTOS-Timer-Daemon-Thread → **kurz halten**, kein blockierendes I/O!

### FuriEventLoop (`<furi/core/event_loop.h>`, modern in API 88.x)
- Ereignisgesteuerte Alternative zu manuellen Polling-Schleifen; unterstützt `FuriEventLoopTimer`, MessageQueues, StreamBuffer und ThreadFlags ohne unnötiges Aufwachen.
- `furi_event_loop_alloc()`, `furi_event_loop_subscribe_message_queue(...)`, `furi_event_loop_run(loop)`, `furi_event_loop_stop(loop)`, `furi_event_loop_free(loop)`.

### FuriPubSub (`<furi/core/pubsub.h>`)
- Publish/Subscribe-Pattern für System-Events (z. B. Input-Events, Power-Events).

### FuriString (`<furi/core/string.h>`)
- Dynamischer, sicherer C-String (`furi_string_alloc()`, `furi_string_printf()`, `furi_string_get_cstr()`, `furi_string_free()`). Verhindert klassische `sprintf`-Buffer-Overflows.

---

## 3. Fehlerbehandlung, Assertions & Logging

- **Logging (`<furi/core/log.h>`):**
  ```c
  #define TAG "MyApp"
  FURI_LOG_E(TAG, "Fehlercode: %d", err);
  FURI_LOG_W(TAG, "Warnung");
  FURI_LOG_I(TAG, "Info");
  FURI_LOG_D(TAG, "Debug");
  ```
- **Assertions (`<furi/core/check.h>`):**
  - `furi_check(expr)` — **auch in Release-Builds aktiv**, bricht bei Fehlschlag mit Crash-Screen (BSOD) ab. Nur für echte Invarianten/OOM nutzen, niemals für erwartbare Nutzer-/Dateifehler!
  - `furi_assert(expr)` — nur in Debug-Builds aktiv.
- **Speicher-Hygiene:** Jedes `*_alloc()` braucht ein korrespondierendes `*_free()` in umgekehrter Reihenfolge. Jeder `furi_record_open()` braucht `furi_record_close()`. Sonst meldet der Flipper beim App-Exit einen Memory-Leak.
