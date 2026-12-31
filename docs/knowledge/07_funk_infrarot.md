# 07 · Funktechnik: Infrarot (IR) im Detail

**Stand:** Offizielle Firmware `1.5.1`, Furi SDK API `88.6`  
**Quellen:** `flipperdevices/flipperzero-firmware` (`lib/infrared/encoder_decoder/`, `documentation/file_formats/InfraredFileFormats.md`, `documentation/UniversalRemotes.md`), `docs.flipper.net/infrared`.

---

## 1. Hardware & Physik

- **Sender (TX):** 3× 940-nm-Infrarot-LEDs am Gehäuse-Kopf (`IR_TX_Pin`), getrieben über PWM-Timer mit konfigurierbarer Trägerfrequenz (typisch **30–56 kHz**, Standard **38 kHz**) und Duty Cycle (typisch **33 %**).
- **Empfänger (RX):** Integrierter Bandpass-Demodulator **TSOP-75338** (`IR_RX_Pin`), abgestimmt auf **38 kHz** (empfängt auch 36 kHz / 40 kHz mit leicht reduzierter Reichweite).
- **Sichtlinie:** Optische Kommunikation (Line-of-Sight), typische Reichweite 3–10 m; keine funkrechtliche Sendeleistungs-Genehmigung nötig (optisches Spektrum).

---

## 2. Alle offiziellen IR-Protokolle (`lib/infrared/encoder_decoder/`)

| Protokoll-Familie | Varianten im SDK | Typische Geräte | Träger / Codierung |
|---|---|---|---|
| **NEC** | `NEC`, `NECext`, `NEC42`, `NEC42ext` | Sehr viele TVs (inkl. **Blaupunkt**), LED-Strips, Beamer, Klimaanlagen | 38 kHz, Pulse Distance (9 ms Leader + 4,5 ms Space) |
| **Samsung** | `Samsung32` | Samsung TVs, Soundbars | 38 kHz, 4,5 ms Leader + 4,5 ms Space |
| **Philips RC5** | `RC5`, `RC5X` | Philips, Marantz, HiFi-Anlagen | 36 kHz, Manchester-Codierung (Bi-Phase) mit Toggle-Bit |
| **Philips RC6** | `RC6` | Philips TVs, Media Center | 36 kHz, Manchester mit Toggle-Bit |
| **Sony SIRC** | `SIRC`, `SIRC15`, `SIRC20` | Sony TVs, Kameras, Audio | 40 kHz, Pulse Width (2,4 ms Leader) |
| **Kaseikyo** | `Kaseikyo` (u. a. Panasonic, JVC, Denon) | Panasonic TVs, AV-Receiver | 36,7–38 kHz, 48 Bit |
| **Pioneer** | `Pioneer` | Pioneer Audio/Video | 40 kHz |
| **RCA** | `RCA` | RCA / Thomson Geräte | 56 kHz |
| **RAW** | Beliebige Mark/Space-Timings (µs) | Klimaanlagen (Zustands-Frames), Exoten | Frei wählbar (z. B. 38000 Hz, DC 0.33) |

---

## 3. Universal Remotes (`documentation/UniversalRemotes.md`)

- Liegen als große `.ir`-Bibliotheken unter `/ext/infrared/assets/` (z. B. `tv.ir`, `ac.ir`, `audio.ir`, `projectors.ir`).
- Mehrere Signale mit identischem `name:` (z. B. `POWER`, `VOL_UP`, `MUTE`) werden nacheinander gesendet, um gängige Hersteller abzudecken.

---

## 4. IR-Entwicklung in C (Furi SDK)

### Senden eines geparsten Signals (`<infrared.h>`, `<infrared_transmit.h>`)
```c
#include <infrared.h>
#include <infrared_transmit.h>

static void send_necext_power(void) {
    InfraredMessage msg = {
        .protocol = InfraredProtocolNECext,
        .address = 0x0000FB04, // LSB-first aus "04 FB 00 00"
        .command = 0x0000F708, // LSB-first aus "08 F7 00 00"
        .repeat = false,
    };
    infrared_send(&msg, 1);
}
```

### Senden eines RAW-Signals
```c
static const uint32_t timings[] = {9000, 4500, 560, 560, 560, 1690};
infrared_send_raw_ext(timings, COUNT_OF(timings), true, 38000, 0.33f);
```

### Empfangen mit `InfraredWorker` (`<infrared_worker.h>`)
- `infrared_worker_alloc()` → `infrared_worker_rx_set_received_signal_callback(worker, cb, ctx)` → `infrared_worker_rx_start(worker)`.
- Im Callback: `infrared_worker_signal_is_decoded(signal)` prüft, ob ein bekanntes Protokoll erkannt wurde (`infrared_worker_get_decoded_signal`), sonst RAW-Timings via `infrared_worker_get_raw_signal`.
- Beim Beenden unbedingt `infrared_worker_rx_stop()` und `infrared_worker_free()` aufrufen!

### Praxisbeispiel: Eigener Blaupunkt-TV
- Blaupunkt-TVs nutzen häufig `NEC` oder `NECext` (z. B. Adresse `04 FB 00 00` oder `00 FF 00 00`).
- Am zuverlässigsten: Taste der Original-Fernbedienung mit Flipper IR-Learn (`ir rx` oder IR-App) einlesen und als `/ext/infrared/blaupunkt_tv.ir` speichern.
