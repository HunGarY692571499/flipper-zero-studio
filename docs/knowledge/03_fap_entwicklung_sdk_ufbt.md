# 03 · FAP-App-Entwicklung, application.fam, uFBT & Debugging

**Stand:** Offizielle Firmware `1.5.1`, Furi SDK API `88.6` (`targets/f7/api_symbols.csv`), `flipperzero-ufbt`  
**Quellen:** `flipperdevices/flipperzero-firmware` (`documentation/AppManifests.md`, `documentation/AppsOnSDCard.md`, `documentation/fbt.md`, `documentation/app_dev/app_dev_your_first_app_in_c.md`, `documentation/app_dev/app_dev_debugging_faps.md`, `documentation/UnitTests.md`), `flipperdevices/flipperzero-ufbt/README.md`.

---

## 1. Was ist eine FAP-App?

Eine **Flipper Application Package (`.fap`)** ist eine relokierbare ARM-ELF-Datei, die auf der microSD-Karte unter `/ext/apps/<Kategorie>/<appid>.fap` liegt. Beim Start lädt der Flipper-FAP-Loader die Symbole dynamisch gegen die Symbol-Tabelle der Firmware (`targets/f7/api_symbols.csv`).

- **API-Kompatibilität:** Jede Firmware exportiert eine API-Version `MAJOR.MINOR` (aktuell **`88.6`**).
  - Ein `.fap` läuft nur, wenn **MAJOR identisch** ist und **Firmware-MINOR >= FAP-MINOR**.
  - Bei MAJOR-Sprüngen muss das `.fap` mit dem neuen SDK neu kompiliert werden.

---

## 2. `application.fam` — Vollständige Feld-Referenz

`application.fam` ist eine Python-Manifestdatei mit einem `App(...)`-Aufruf. Nur `appid` und `apptype` sind Pflicht; für externe FAP-Apps gelten diese Felder:

| Parameter | Typ | Bedeutung |
|---|---|---|
| `appid` | `str` | **Pflicht.** Eindeutige App-ID (Snake-Case, z. B. `"sonaris_meter"`) |
| `apptype` | `FlipperAppType` | **Pflicht.** Für SD-Apps immer `FlipperAppType.EXTERNAL` (weitere: `APP`, `SERVICE`, `SYSTEM`, `SETTINGS`, `DEBUG`, `PLUGIN`, `METAPACKAGE`, `MENUEXTERNAL`) |
| `name` | `str` | Anzeigename im Flipper-Menü |
| `entry_point` | `str` | Name der C-Einstiegsfunktion: `int32_t <entry_point>(void* p)` |
| `requires` | `list[str]` | Abhängige Services/Apps, z. B. `["gui", "storage"]` |
| `provides` | `list[str]` | Bereitgestellte virtuelle Features (eher für Firmware-Builds) |
| `conflicts` | `list[str]` | Inkompatible Komponenten |
| `stack_size` | `int` | Stackgröße des Hauptthreads in Bytes (z. B. `2 * 1024` oder `4 * 1024`) |
| `order` | `int` | Sortierreihenfolge im Menü |
| `targets` | `list[str]` | Zielplattformen, Standard `["all"]` (Flipper Zero = `["f7"]`) |
| `sources` | `list[str]` | Dateimuster, Standard `["*.c*"]`; Ausschluss mit `"!pfad"`. Ordner `lib/` ist für `fap_private_libs` reserviert |
| `fap_version` | `str \| tuple` | Version, z. B. `"1.0"` oder `(1, 0)` (nur Major.Minor im Binary gespeichert) |
| `fap_category` | `str` | Unterordner unter `/ext/apps/`, z. B. `"Tools"`, `"GPIO"`, `"Infrared"`, `"NFC"`, `"Sub-GHz"`, `"Games"` |
| `fap_icon` | `str` | 10×10 px 1-Bit-PNG als App-Icon |
| `fap_icon_assets` | `str` | Ordner mit eigenen PNG-Icons; generiert automatisch `<appid>_icons.h` |
| `fap_description` | `str` | Kurzbeschreibung (z. B. für Flipper App Catalog) |
| `fap_author` | `str` | Autor |
| `fap_weburl` | `str` | Projekt-URL |
| `fap_libs` | `list[str]` | Zusätzliche Firmware-Bibliotheken (z. B. `["assets"]`, erhöht RAM/Dateigröße) |
| `fap_private_libs` | `list[Lib]` | Private statische C-Bibliotheken im Ordner `lib/` |
| `fap_extbuild` | `list[ExtFile]` | Externe Build-Schritte |
| `fal_embedded` | `bool` | Nur für `PLUGIN`: Plugin direkt ins Host-FAP einbetten |

### Beispiel-Manifest
```python
App(
    appid="sonaris_demo",
    name="SONARIS Demo",
    apptype=FlipperAppType.EXTERNAL,
    entry_point="sonaris_demo_app",
    requires=["gui"],
    stack_size=2 * 1024,
    fap_version="1.0",
    fap_category="Tools",
    fap_description="Minimale Furi-App",
    fap_author="SONARIS",
)
```

---

## 3. uFBT (micro Flipper Build Tool) — Befehlsreferenz

Installation: `python3 -m pip install --upgrade ufbt` (benötigt Python >= 3.8; lädt eigene ARM-GCC-Toolchain + SDK nach `~/.ufbt`).

| Befehl | Funktion |
|---|---|
| `ufbt` | Kompiliert das FAP im aktuellen Ordner → `dist/<appid>.fap` |
| `ufbt launch` | Kompiliert, lädt `.fap` per USB auf den Flipper und startet es direkt |
| `ufbt debug` | Startet GDB-Debug-Session (mit Wi-Fi Devboard / SWD-Probe) |
| `ufbt cli` | Öffnet interaktive Flipper-CLI über USB |
| `ufbt update` | Aktualisiert das lokale SDK auf das aktuelle Release |
| `ufbt update --channel=release` | Kanal wählen: `release`, `rc` oder `dev` |
| `ufbt update --branch=1.5.1` | Spezifisches Firmware-Release/Branch-SDK laden |
| `ufbt update --index-url=<url>` | 3rd-Party-SDK-Index (z. B. Momentum/Unleashed) nutzen |
| `ufbt dotenv_create` | Erstellt projektspezifische `.env` für isolierte SDK-Version |
| `ufbt vscode_dist` | Generiert VS-Code-IntelliSense- und Launch-Konfiguration |
| `ufbt clean` | Löscht Build-Artefakte |

---

## 4. Debugging & Tests

- **Debug-Modus am Flipper aktivieren:** *Settings → System → Debug → ON* (muss nach Firmware-Updates neu aktiviert werden).
- **Live-Logs über USB-CLI:** `log` (oder `log debug` / `log trace`).
- **SWD-Hardware-Debugging:** Über das offizielle Wi-Fi Devboard (Blackmagic Probe) an Pins 10 (SWC) / 12 (SIO) + `ufbt debug`.
- **Unit-Tests:** Im Voll-Firmware-Repo mit `./fbt test` (MinUnit-Framework, `documentation/UnitTests.md`). Für isolierte FAP-Logik (Parser, Protokoll-Encoder, State-Machines) empfiehlt sich zusätzlich Host-seitiger C-Unit-Test (z. B. `gcc` mit gemockten Typen) oder Python-Verifikation von Dateiformaten.
