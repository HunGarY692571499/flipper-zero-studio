# 04 · GUI-Architektur, Canvas, ViewDispatcher, Scenes & Services

**Stand:** Offizielle Firmware `1.5.1`, Furi SDK API `88.6`  
**Quellen:** `flipperdevices/flipperzero-firmware` (`documentation/app_dev/app_dev_gui.md`, `applications/services/gui/modules/*.h`, `documentation/js/js_about.md`).

---

## 1. Zwei GUI-Architekturmuster

### Muster A: `ViewPort` (Minimalistisch, Ideal für Einzelbildschirm-Apps, Spiele, Oszilloskop)
- Direkter Zugriff auf 128×64 `Canvas*` über `draw_callback(Canvas* canvas, void* ctx)`.
- Eingaben über `input_callback(InputEvent* event, void* ctx)` → in `FuriMessageQueue` legen (niemals schweres Rendering oder blockierendes I/O im Callback!).
- Registrierung am GUI-Service:
  ```c
  Gui* gui = furi_record_open(RECORD_GUI);
  ViewPort* vp = view_port_alloc();
  view_port_draw_callback_set(vp, render_cb, app);
  view_port_input_callback_set(vp, input_cb, app);
  gui_add_view_port(gui, vp, GuiLayerFullscreen);
  // Update anstoßen:
  view_port_update(vp);
  // Aufräumen (EXAKTE Reihenfolge!):
  gui_remove_view_port(gui, vp);
  view_port_free(vp);
  furi_record_close(RECORD_GUI);
  ```

### Muster B: `ViewDispatcher` + `SceneManager` (Professionell für Multi-Screen-Apps)
- Trennt **Views** (UI-Darstellung) von **Scenes** (Anwendungslogik & Navigation-Stack).
- `ViewDispatcher` verwaltet benannte Views (`uint32_t view_id`), leitet Navigation-Events (`Back`), Custom-Events und Tick-Events an den `SceneManager` weiter.
- `SceneManager` hält einen History-Stack (`scene_manager_next_scene`, `scene_manager_previous_scene`, `scene_manager_search_and_switch_to_previous_scene`).
- Jede Scene implementiert 3 Callbacks: `on_enter(void* ctx)`, `on_event(void* ctx, SceneManagerEvent ev)`, `on_exit(void* ctx)`.

---

## 2. Alle eingebauten GUI-Module (`<gui/modules/...>`)

Verifiziert gegen `applications/services/gui/modules/*.h` in Firmware 1.5.1:

| Header | Komponente | Typischer Einsatz |
|---|---|---|
| `submenu.h` | **Submenu** | Scrollbare Menüliste mit Callbacks |
| `menu.h` | **Menu** | Hauptmenü mit animierten Icons |
| `popup.h` | **Popup** | Kurzzeitige Statusmeldung (Icon + Header + Text + Timeout) |
| `dialog_ex.h` | **DialogEx** | Dialog mit Links-/Mitte-/Rechts-Buttons |
| `widget.h` | **Widget** | Flexibler Container (Strings, Multiline, Buttons, Icons) |
| `text_box.h` | **TextBox** | Scrollbarer langer Text / Log-Viewer |
| `text_input.h` | **TextInput** | Bildschirmtastatur für Texteingabe |
| `byte_input.h` | **ByteInput** | Hex-Byte-Eingabe (z. B. UIDs, Adressen) |
| `number_input.h` | **NumberInput** | Zahleneingabe (z. B. Frequenz, Pin) |
| `date_time_input.h` | **DateTimeInput** | Datum/Uhrzeit-Eingabe |
| `variable_item_list.h` | **VariableItemList** | Einstellungsliste mit Links/Rechts-Werten |
| `button_menu.h` / `button_panel.h` | **ButtonMenu / ButtonPanel** | 2D-Tastenraster (z. B. IR-Fernbedienung) |
| `file_browser.h` | **FileBrowser** | Datei-Auswahldialog auf SD-Karte |
| `loading.h` | **Loading** | Sanduhr-/Ladeanimation |
| `empty_screen.h` | **EmptyScreen** | Leerer Übergangsscreen |
| `validators.h` | **Validators** | Dateinamen-Validierung für `TextInput` |

---

## 3. Canvas-API (`<gui/canvas.h>`)

Koordinatensystem: `x ∈ [0..127]`, `y ∈ [0..63]`, Ursprung `(0, 0)` oben links.
- **Schriften (`canvas_set_font`):** `FontPrimary` (fett), `FontSecondary` (normal, kompakt), `FontKeyboard` (Monospace), `FontBigNumbers` (große Ziffern).
- **Text:** `canvas_draw_str(c, x, y, text)`, `canvas_draw_str_aligned(c, x, y, AlignCenter, AlignCenter, text)`, `canvas_string_width(c, text)`.
- **Formen:** `canvas_clear(c)`, `canvas_set_color(c, ColorBlack | ColorWhite | ColorXOR)`, `canvas_draw_dot`, `canvas_draw_line`, `canvas_draw_frame`, `canvas_draw_rframe`, `canvas_draw_box`, `canvas_draw_rbox`, `canvas_draw_circle`, `canvas_draw_disc`.
- **Bitmaps & Icons:** `canvas_draw_xbm(c, x, y, w, h, bits)`, `canvas_draw_icon(c, x, y, &I_my_icon)`.

---

## 4. Storage-, Notification- & Dialog-Services

### Storage (`<storage/storage.h>`, `<flipper_format/flipper_format.h>`)
- Pfade: `EXT_PATH("apps_data/myapp/config.txt")` → `/ext/apps_data/myapp/config.txt`, `APP_DATA_PATH("config.txt")` (bevorzugt für eigene App-Daten!).
- `Storage* storage = furi_record_open(RECORD_STORAGE);`
- `File* file = storage_file_alloc(storage);` → `storage_file_open(file, path, FSAM_WRITE, FSOM_CREATE_ALWAYS)` → `storage_file_write(...)` → `storage_file_close(file)` → `storage_file_free(file)`.
- Für strukturierte Flipper-Dateien (`.ir`, `.sub`, `.nfc`): immer `FlipperFormat*` (`flipper_format_file_alloc(storage)`) nutzen!

### Notification (`<notification/notification_messages.h>`)
- `NotificationApp* notif = furi_record_open(RECORD_NOTIFICATION);`
- Vordefinierte Sequenzen: `&sequence_success`, `&sequence_error`, `&sequence_blink_cyan_100`, `&sequence_single_vibro`, `&sequence_display_backlight_on`, `&sequence_display_backlight_enforce_on`.
- Aufruf: `notification_message(notif, &sequence_success);`

---

## 5. Alternative: Flipper JavaScript SDK (mJS)

Offizielle Firmware 1.5.1 enthält eine eingebaute JS-Engine (`documentation/js/`) für schnelle Skripte auf `/ext/apps/Scripts/*.js`.
- Unterstützte Module: `gui` (Submenu, Dialog, TextInput, ByteInput, TextBox, Widget, FilePicker, Loading), `gpio`, `serial`, `storage`, `notification`, `badusb`, `event_loop`, `flipper`, `math`.
- **Grenzen:** Kein direkter Low-Level-Zugriff auf Sub-GHz/NFC/IR-Raw-Treiber und geringere Performance als C-FAPs. Für Hardware-/Funk-Apps ist C-FAP Standard.
