"""Generator für echte Flipper-Zero-FAP-Projekte (application.fam + main.c)."""
from __future__ import annotations

import re
import unicodedata

TEMPLATES = {
    "gui": "Custom GUI App",
    "ir_remote": "IR Remote Blaster",
    "nfc": "NFC Inspector",
    "esp32_uart": "ESP32 UART Tool",
    "gpio": "GPIO Tool",
}


def slugify(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    s = re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_").lower()
    if not s:
        s = "vibe_app"
    if s[0].isdigit():
        s = "app_" + s
    return s[:32]


def detect_template(prompt: str, template: str | None = None) -> str:
    if template and template in TEMPLATES:
        return template
    p = (prompt or "").lower()
    if any(k in p for k in ("ir ", "infrarot", "infrared", "fernbed", "remote", "tv")):
        return "ir_remote"
    if "nfc" in p or "rfid" in p or "karte" in p:
        return "nfc"
    if "esp" in p or "uart" in p or "wlan" in p or "wi-fi" in p or "wifi" in p or "marauder" in p:
        return "esp32_uart"
    if "gpio" in p or "pin" in p:
        return "gpio"
    return "gui"


def _c_string(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return s.replace("\\", "\\\\").replace('"', '\\"')[:40]


_HEADER = """// {title}
// Erzeugt von Flipper Zero Studio. Bauen mit: ufbt
#include <furi.h>
#include <gui/gui.h>
#include <input/input.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
"""

_GUI = _HEADER + """
typedef struct {{
    FuriMessageQueue* queue;
    int counter;
    bool running;
}} AppState;

static void app_draw_callback(Canvas* canvas, void* ctx) {{
    AppState* app = ctx;
    char buf[24];
    canvas_clear(canvas);
    canvas_set_font(canvas, FontPrimary);
    canvas_draw_str_aligned(canvas, 64, 11, AlignCenter, AlignBottom, "{title}");
    canvas_draw_line(canvas, 0, 13, 127, 13);
    canvas_set_font(canvas, FontSecondary);
    snprintf(buf, sizeof(buf), "Zaehler: %d", app->counter);
    canvas_draw_str_aligned(canvas, 64, 34, AlignCenter, AlignBottom, buf);
    for(int i = 0; i < 5; i++) {{
        if(i <= ((app->counter % 5) + 5) % 5) {{
            canvas_draw_box(canvas, 14 + i * 20, 40, 16, 6);
        }} else {{
            canvas_draw_frame(canvas, 14 + i * 20, 40, 16, 6);
        }}
    }}
    canvas_draw_str(canvas, 2, 62, "Hoch/Runter: +/-   Zurueck: Ende");
}}

static void app_input_callback(InputEvent* event, void* ctx) {{
    FuriMessageQueue* queue = ctx;
    furi_message_queue_put(queue, event, FuriWaitForever);
}}

int32_t {appid}_app(void* p) {{
    UNUSED(p);
    AppState* app = malloc(sizeof(AppState));
    app->counter = 0;
    app->running = true;
    app->queue = furi_message_queue_alloc(8, sizeof(InputEvent));

    ViewPort* view_port = view_port_alloc();
    view_port_draw_callback_set(view_port, app_draw_callback, app);
    view_port_input_callback_set(view_port, app_input_callback, app->queue);
    Gui* gui = furi_record_open(RECORD_GUI);
    gui_add_view_port(gui, view_port, GuiLayerFullscreen);

    InputEvent event;
    while(app->running) {{
        if(furi_message_queue_get(app->queue, &event, 100) == FuriStatusOk) {{
            if(event.type == InputTypeShort || event.type == InputTypeRepeat) {{
                if(event.key == InputKeyUp) app->counter++;
                if(event.key == InputKeyDown) app->counter--;
                if(event.key == InputKeyOk) app->counter = 0;
                if(event.key == InputKeyBack) app->running = false;
            }}
            view_port_update(view_port);
        }}
    }}

    gui_remove_view_port(gui, view_port);
    view_port_free(view_port);
    furi_record_close(RECORD_GUI);
    furi_message_queue_free(app->queue);
    free(app);
    return 0;
}}
"""

_IR = _HEADER + """
#include <infrared.h>
#include <infrared_transmit.h>

// Blaupunkt-TV-Codes aus Flipper-IRDB (TVs/Blaupunkt/Blaupunkt.ir), Protokoll NECext, Adresse 0x7F00
typedef struct {{
    const char* name;
    uint32_t command;
}} IrButton;

static const IrButton buttons[] = {{
    {{"Power", 0xF50A}},
    {{"Vol+", 0xE11E}},
    {{"Vol-", 0xA05F}},
    {{"Mute", 0xAF50}},
    {{"Source", 0xAC53}},
    {{"Ch+", 0xE01F}},
    {{"Ch-", 0xA35C}},
    {{"Menu", 0xA857}},
}};
#define BUTTON_COUNT (sizeof(buttons) / sizeof(buttons[0]))

typedef struct {{
    FuriMessageQueue* queue;
    size_t index;
    uint32_t sent;
    bool running;
}} AppState;

static void app_draw_callback(Canvas* canvas, void* ctx) {{
    AppState* app = ctx;
    char buf[32];
    canvas_clear(canvas);
    canvas_set_font(canvas, FontPrimary);
    canvas_draw_str(canvas, 2, 10, "{title}");
    canvas_draw_line(canvas, 0, 13, 127, 13);
    canvas_set_font(canvas, FontSecondary);
    for(size_t row = 0; row < 4; row++) {{
        size_t i = (app->index / 4) * 4 + row;
        if(i >= BUTTON_COUNT) break;
        int y = 24 + (int)row * 10;
        if(i == app->index) {{
            canvas_draw_box(canvas, 0, y - 8, 90, 10);
            canvas_set_color(canvas, ColorWhite);
        }}
        canvas_draw_str(canvas, 4, y, buttons[i].name);
        canvas_set_color(canvas, ColorBlack);
    }}
    snprintf(buf, sizeof(buf), "TX: %lu", (unsigned long)app->sent);
    canvas_draw_str(canvas, 94, 30, buf);
    canvas_draw_str(canvas, 94, 42, "OK=Senden");
}}

static void app_input_callback(InputEvent* event, void* ctx) {{
    furi_message_queue_put(ctx, event, FuriWaitForever);
}}

static void send_button(AppState* app) {{
    InfraredMessage msg = {{
        .protocol = InfraredProtocolNEC,
        .address = 0x7F00,
        .command = buttons[app->index].command,
        .repeat = false,
    }};
    infrared_send(&msg, 1);
    app->sent++;
}}

int32_t {appid}_app(void* p) {{
    UNUSED(p);
    AppState* app = malloc(sizeof(AppState));
    memset(app, 0, sizeof(AppState));
    app->running = true;
    app->queue = furi_message_queue_alloc(8, sizeof(InputEvent));
    ViewPort* vp = view_port_alloc();
    view_port_draw_callback_set(vp, app_draw_callback, app);
    view_port_input_callback_set(vp, app_input_callback, app->queue);
    Gui* gui = furi_record_open(RECORD_GUI);
    gui_add_view_port(gui, vp, GuiLayerFullscreen);

    InputEvent e;
    while(app->running) {{
        if(furi_message_queue_get(app->queue, &e, 100) == FuriStatusOk &&
           (e.type == InputTypeShort || e.type == InputTypeRepeat)) {{
            if(e.key == InputKeyUp && app->index > 0) app->index--;
            if(e.key == InputKeyDown && app->index + 1 < BUTTON_COUNT) app->index++;
            if(e.key == InputKeyOk) send_button(app);
            if(e.key == InputKeyBack) app->running = false;
            view_port_update(vp);
        }}
    }}
    gui_remove_view_port(gui, vp);
    view_port_free(vp);
    furi_record_close(RECORD_GUI);
    furi_message_queue_free(app->queue);
    free(app);
    return 0;
}}
"""

_NFC = _HEADER + """
#include <nfc/nfc.h>
#include <nfc/nfc_poller.h>
#include <nfc/protocols/iso14443_3a/iso14443_3a.h>
#include <nfc/protocols/iso14443_3a/iso14443_3a_poller.h>

typedef struct {{
    FuriMessageQueue* queue;
    FuriMutex* mutex;
    char uid[32];
    char info[32];
    bool scanning;
    bool running;
}} AppState;

static NfcCommand nfc_callback(NfcGenericEvent event, void* ctx) {{
    AppState* app = ctx;
    if(event.protocol == NfcProtocolIso14443_3a) {{
        const Iso14443_3aPollerEvent* ev = event.event_data;
        if(ev->type == Iso14443_3aPollerEventTypeReady) {{
            size_t len = 0;
            const uint8_t* uid = nfc_device_get_uid(event.instance, &len);
            furi_mutex_acquire(app->mutex, FuriWaitForever);
            app->uid[0] = 0;
            for(size_t i = 0; i < len && i < 10; i++) {{
                char b[4];
                snprintf(b, sizeof(b), "%02X ", uid[i]);
                strlcat(app->uid, b, sizeof(app->uid));
            }}
            snprintf(app->info, sizeof(app->info), "ISO14443-3A, %u Byte", (unsigned)len);
            app->scanning = false;
            furi_mutex_release(app->mutex);
            return NfcCommandStop;
        }}
    }}
    return NfcCommandContinue;
}}

static void app_draw_callback(Canvas* canvas, void* ctx) {{
    AppState* app = ctx;
    canvas_clear(canvas);
    canvas_set_font(canvas, FontPrimary);
    canvas_draw_str(canvas, 2, 10, "{title}");
    canvas_draw_line(canvas, 0, 13, 127, 13);
    canvas_set_font(canvas, FontSecondary);
    furi_mutex_acquire(app->mutex, FuriWaitForever);
    canvas_draw_str(canvas, 2, 26, app->scanning ? "Suche Karte..." : "OK: Scan starten");
    canvas_draw_str(canvas, 2, 38, "UID:");
    canvas_draw_str(canvas, 26, 38, app->uid[0] ? app->uid : "-");
    canvas_draw_str(canvas, 2, 50, app->info);
    furi_mutex_release(app->mutex);
    canvas_draw_str(canvas, 2, 62, "Zurueck: Ende");
}}

static void app_input_callback(InputEvent* event, void* ctx) {{
    furi_message_queue_put(ctx, event, FuriWaitForever);
}}

int32_t {appid}_app(void* p) {{
    UNUSED(p);
    AppState* app = malloc(sizeof(AppState));
    memset(app, 0, sizeof(AppState));
    app->running = true;
    app->mutex = furi_mutex_alloc(FuriMutexTypeNormal);
    app->queue = furi_message_queue_alloc(8, sizeof(InputEvent));
    Nfc* nfc = nfc_alloc();
    NfcPoller* poller = NULL;

    ViewPort* vp = view_port_alloc();
    view_port_draw_callback_set(vp, app_draw_callback, app);
    view_port_input_callback_set(vp, app_input_callback, app->queue);
    Gui* gui = furi_record_open(RECORD_GUI);
    gui_add_view_port(gui, vp, GuiLayerFullscreen);

    InputEvent e;
    while(app->running) {{
        if(furi_message_queue_get(app->queue, &e, 150) == FuriStatusOk && e.type == InputTypeShort) {{
            if(e.key == InputKeyOk && !poller) {{
                app->scanning = true;
                poller = nfc_poller_alloc(nfc, NfcProtocolIso14443_3a);
                nfc_poller_start(poller, nfc_callback, app);
            }}
            if(e.key == InputKeyBack) app->running = false;
        }}
        if(poller && !app->scanning) {{
            nfc_poller_stop(poller);
            nfc_poller_free(poller);
            poller = NULL;
        }}
        view_port_update(vp);
    }}
    if(poller) {{
        nfc_poller_stop(poller);
        nfc_poller_free(poller);
    }}
    nfc_free(nfc);
    gui_remove_view_port(gui, vp);
    view_port_free(vp);
    furi_record_close(RECORD_GUI);
    furi_message_queue_free(app->queue);
    furi_mutex_free(app->mutex);
    free(app);
    return 0;
}}
"""

_UART = _HEADER + """
#include <furi_hal_serial.h>
#include <furi_hal_serial_control.h>

// UART-Brücke zum ESP32 Wi-Fi Devboard auf den Flipper-GPIO-Pins 13 (TX) / 14 (RX), 115200 Baud.
#define UART_BAUD 115200

typedef struct {{
    FuriMessageQueue* queue;
    FuriStreamBuffer* rx;
    char lines[4][22];
    size_t col;
    uint32_t rx_bytes;
    size_t cmd;
    bool running;
}} AppState;

static const char* commands[] = {{"", "help", "scanap", "stopscan"}};
#define CMD_COUNT 4

static void rx_callback(FuriHalSerialHandle* handle, FuriHalSerialRxEvent event, void* ctx) {{
    AppState* app = ctx;
    if(event & FuriHalSerialRxEventData) {{
        uint8_t b = furi_hal_serial_async_rx(handle);
        furi_stream_buffer_send(app->rx, &b, 1, 0);
    }}
}}

static void push_char(AppState* app, char c) {{
    if(c == '\r') return;
    if(c == '\n' || app->col >= 21) {{
        for(size_t i = 0; i + 1 < 4; i++) strcpy(app->lines[i], app->lines[i + 1]);
        app->lines[3][0] = 0;
        app->col = 0;
        if(c == '\n') return;
    }}
    size_t l = strlen(app->lines[3]);
    if(l < 21) {{
        app->lines[3][l] = c;
        app->lines[3][l + 1] = 0;
        app->col = l + 1;
    }}
}}

static void app_draw_callback(Canvas* canvas, void* ctx) {{
    AppState* app = ctx;
    char buf[32];
    canvas_clear(canvas);
    canvas_set_font(canvas, FontPrimary);
    canvas_draw_str(canvas, 2, 9, "{title}");
    canvas_set_font(canvas, FontSecondary);
    snprintf(buf, sizeof(buf), "RX %lu", (unsigned long)app->rx_bytes);
    canvas_draw_str(canvas, 96, 9, buf);
    canvas_draw_line(canvas, 0, 11, 127, 11);
    for(size_t i = 0; i < 4; i++) canvas_draw_str(canvas, 2, 21 + (int)i * 9, app->lines[i]);
    snprintf(buf, sizeof(buf), "OK sendet: %s", commands[app->cmd][0] ? commands[app->cmd] : "<Enter>");
    canvas_draw_str(canvas, 2, 62, buf);
}}

static void app_input_callback(InputEvent* event, void* ctx) {{
    furi_message_queue_put(ctx, event, FuriWaitForever);
}}

int32_t {appid}_app(void* p) {{
    UNUSED(p);
    AppState* app = malloc(sizeof(AppState));
    memset(app, 0, sizeof(AppState));
    app->running = true;
    app->queue = furi_message_queue_alloc(8, sizeof(InputEvent));
    app->rx = furi_stream_buffer_alloc(256, 1);

    FuriHalSerialHandle* serial = furi_hal_serial_control_acquire(FuriHalSerialIdUsart);
    furi_hal_serial_init(serial, UART_BAUD);
    furi_hal_serial_async_rx_start(serial, rx_callback, app, false);

    ViewPort* vp = view_port_alloc();
    view_port_draw_callback_set(vp, app_draw_callback, app);
    view_port_input_callback_set(vp, app_input_callback, app->queue);
    Gui* gui = furi_record_open(RECORD_GUI);
    gui_add_view_port(gui, vp, GuiLayerFullscreen);

    InputEvent e;
    while(app->running) {{
        uint8_t b;
        while(furi_stream_buffer_receive(app->rx, &b, 1, 0) > 0) {{
            push_char(app, (char)b);
            app->rx_bytes++;
        }}
        if(furi_message_queue_get(app->queue, &e, 50) == FuriStatusOk && e.type == InputTypeShort) {{
            if(e.key == InputKeyRight) app->cmd = (app->cmd + 1) % CMD_COUNT;
            if(e.key == InputKeyLeft) app->cmd = (app->cmd + CMD_COUNT - 1) % CMD_COUNT;
            if(e.key == InputKeyOk) {{
                furi_hal_serial_tx(serial, (const uint8_t*)commands[app->cmd], strlen(commands[app->cmd]));
                furi_hal_serial_tx(serial, (const uint8_t*)"\n", 1);
            }}
            if(e.key == InputKeyBack) app->running = false;
        }}
        view_port_update(vp);
    }}
    furi_hal_serial_async_rx_stop(serial);
    furi_hal_serial_deinit(serial);
    furi_hal_serial_control_release(serial);
    gui_remove_view_port(gui, vp);
    view_port_free(vp);
    furi_record_close(RECORD_GUI);
    furi_message_queue_free(app->queue);
    furi_stream_buffer_free(app->rx);
    free(app);
    return 0;
}}
"""

_GPIO = _HEADER + """
#include <furi_hal_gpio.h>

static const GpioPin* pins[] = {{&gpio_ext_pa7, &gpio_ext_pa6, &gpio_ext_pa4, &gpio_ext_pb3}};
static const char* pin_names[] = {{"PA7 (2)", "PA6 (3)", "PA4 (4)", "PB3 (5)"}};
#define PIN_COUNT 4

typedef struct {{
    FuriMessageQueue* queue;
    size_t index;
    bool state[PIN_COUNT];
    bool running;
}} AppState;

static void app_draw_callback(Canvas* canvas, void* ctx) {{
    AppState* app = ctx;
    canvas_clear(canvas);
    canvas_set_font(canvas, FontPrimary);
    canvas_draw_str(canvas, 2, 10, "{title}");
    canvas_draw_line(canvas, 0, 13, 127, 13);
    canvas_set_font(canvas, FontSecondary);
    for(size_t i = 0; i < PIN_COUNT; i++) {{
        int y = 24 + (int)i * 10;
        if(i == app->index) canvas_draw_str(canvas, 2, y, ">");
        canvas_draw_str(canvas, 10, y, pin_names[i]);
        if(app->state[i]) canvas_draw_box(canvas, 70, y - 7, 20, 8);
        else canvas_draw_frame(canvas, 70, y - 7, 20, 8);
        canvas_draw_str(canvas, 96, y, app->state[i] ? "HIGH" : "LOW");
    }}
}}

static void app_input_callback(InputEvent* event, void* ctx) {{
    furi_message_queue_put(ctx, event, FuriWaitForever);
}}

int32_t {appid}_app(void* p) {{
    UNUSED(p);
    AppState* app = malloc(sizeof(AppState));
    memset(app, 0, sizeof(AppState));
    app->running = true;
    app->queue = furi_message_queue_alloc(8, sizeof(InputEvent));
    for(size_t i = 0; i < PIN_COUNT; i++)
        furi_hal_gpio_init(pins[i], GpioModeOutputPushPull, GpioPullNo, GpioSpeedLow);

    ViewPort* vp = view_port_alloc();
    view_port_draw_callback_set(vp, app_draw_callback, app);
    view_port_input_callback_set(vp, app_input_callback, app->queue);
    Gui* gui = furi_record_open(RECORD_GUI);
    gui_add_view_port(gui, vp, GuiLayerFullscreen);

    InputEvent e;
    while(app->running) {{
        if(furi_message_queue_get(app->queue, &e, 100) == FuriStatusOk && e.type == InputTypeShort) {{
            if(e.key == InputKeyUp && app->index > 0) app->index--;
            if(e.key == InputKeyDown && app->index + 1 < PIN_COUNT) app->index++;
            if(e.key == InputKeyOk) {{
                app->state[app->index] = !app->state[app->index];
                furi_hal_gpio_write(pins[app->index], app->state[app->index]);
            }}
            if(e.key == InputKeyBack) app->running = false;
            view_port_update(vp);
        }}
    }}
    for(size_t i = 0; i < PIN_COUNT; i++) furi_hal_gpio_init_simple(pins[i], GpioModeAnalog);
    gui_remove_view_port(gui, vp);
    view_port_free(vp);
    furi_record_close(RECORD_GUI);
    furi_message_queue_free(app->queue);
    free(app);
    return 0;
}}
"""

_SOURCES = {"gui": _GUI, "ir_remote": _IR, "nfc": _NFC, "esp32_uart": _UART, "gpio": _GPIO}


def application_fam(appid: str, title: str, template: str) -> str:
    return (
        f'App(\n'
        f'    appid="{appid}",\n'
        f'    name="{_c_string(title)}",\n'
        f'    apptype=FlipperAppType.EXTERNAL,\n'
        f'    entry_point="{appid}_app",\n'
        f'    requires=["gui"],\n'
        f'    stack_size=2 * 1024,\n'
        f'    fap_category="{"Infrared" if template == "ir_remote" else "NFC" if template == "nfc" else "GPIO" if template in ("gpio", "esp32_uart") else "Tools"}",\n'
        f'    fap_version="1.0",\n'
        f')\n'
    )


def scaffold(name: str, template: str | None = None, prompt: str = "") -> dict:
    tpl = detect_template(prompt or name, template)
    appid = slugify(name or prompt or "vibe_app")
    title = _c_string(name or prompt or "Vibe App")[:20]
    main_c = _SOURCES[tpl].format(title=title, appid=appid)
    return {
        "appid": appid,
        "name": title,
        "template": tpl,
        "template_label": TEMPLATES[tpl],
        "files": {
            "application.fam": application_fam(appid, title, tpl),
            "main.c": main_c,
        },
    }
