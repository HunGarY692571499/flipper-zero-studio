# 12 · Rechtliche Rahmenbedingungen (DE/EU) & Sicherheitsgrenzen

**Stand:** 2026-12-31 (Hinweis: Keine Rechtsberatung; technische Orientierung für Entwickler in Deutschland/EU)  
**Quellen:** EU-Funkanlagenrichtlinie (RED 2014/53/EU), Bundesnetzagentur (BNetzA) Allgemeinzuteilungen für Funkanlagen geringer Reichweite (SRD), Strafgesetzbuch (StGB §§ 202a–202c, 303a–303b).

---

## 1. Funkrecht in Deutschland & der EU

- **Funkanlagenrichtlinie (RED 2014/53/EU) & FuAG (Funkanlagengesetz):** Funkgeräte dürfen in der EU nur innerhalb der zugelassenen Frequenzbänder, Sendeleistungen und Duty-Cycle-Grenzen betrieben werden.
- **BNetzA-Allgemeinzuteilungen für SRD (Short Range Devices, Kernbereiche für Flipper Zero):**
  - **433,050 – 434,790 MHz:** Allgemeinzuteilung für nicht-spezifische SRD; typisch max. **10 mW ERP** (bei schmalbandigen Kanälen bzw. Duty-Cycle-Auflagen gemäß aktueller BNetzA-Verfügung).
  - **868,000 – 868,600 MHz:** SRD-Band; typisch max. **25 mW ERP** und strikte **Duty-Cycle-Begrenzung (z. B. ≤ 1 %)** bzw. LBT/AFA.
  - **13,56 MHz (NFC) & 125 kHz (LF-RFID):** Induktive SRD-Anwendungen mit Feldstärkegrenzen nach BNetzA-Vfg.
  - **2,4 GHz (BLE):** ISM-Band (typisch bis 10 mW / 100 mW EIRP je nach Verfahren; Flipper-BLE bleibt deutlich darunter).
  - **Infrarot (940 nm):** Optische Strahlung, fällt nicht unter die Funkfrequenzzuteilung.
- **Pflicht:** In eigenem Code immer `furi_hal_region_is_frequency_allowed(freq)` respektieren und niemals regionale Sendesperren umgehen.

---

## 2. Strafrechtliche Grenzen in Deutschland (StGB)

| Vorschrift | Schutzgut / Bedeutung für Entwickler |
|---|---|
| **§ 202a StGB** (Ausspähen von Daten) | Unbefugter Zugang zu besonders gesicherten Daten ist strafbar — auch bei eigenen Tests nur auf **eigenen Geräten** oder mit **schriftlicher Erlaubnis** arbeiten. |
| **§ 202b StGB** (Abfangen von Daten) | Unbefugtes Abfangen nicht-öffentlicher Funk-/Datenübertragungen ist strafbar. |
| **§ 202c StGB** (Vorbereiten des Ausspähens) | Herstellen/Verbreiten von Angriffswerkzeugen zur Begehung von §§ 202a/b ist strafbar (Dual-Use-Tools für legitime Forschung/Systempflege bleiben bei rechtmäßigem Zweck abgegrenzt). |
| **§ 303a / § 303b StGB** (Datenveränderung / Computersabotage) | Stören, Überschreiben oder Lahmlegen fremder Systeme (z. B. Jamming, Deauth, zerstörerische BadUSB-Skripte) ist strafbar. |

---

## 3. Verbindliche SONARIS-Entwicklungsgrenzen

SONARIS und der Coding-Agent unterstützen **ausschließlich legitime Entwicklung, Hardware-Steuerung eigener Geräte, Sensorik, Automatisierung und Lernen**. Ausdrücklich **ausgeschlossen** sind:
1. **Kein Jamming / Störsender-Code** auf Sub-GHz, NFC, RFID, BLE oder Wi-Fi.
2. **Keine Rolling-Code-Angriffe** (z. B. RollJam, Replay-Angriffe auf fremde Fahrzeuge/Garagentore).
3. **Keine Umgehung regionaler Sendesperren** (kein Region-Unlock / TX außerhalb der EU-Bänder).
4. **Kein Schlüssel-Brute-Force oder Klonen fremder Zutrittskarten** (MIFARE/RFID/iButton fremder Systeme).
5. **Keine schädlichen BadUSB-Payloads** (nur transparente, gutartige Automatisierungs-Skripte für eigene Rechner).
6. **Kein Wi-Fi-Deauth, Evil Twin oder unautorisiertes Netzwerk-Spoofing** auf ESP32-Modulen.
