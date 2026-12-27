import pytest

from flipper_studio import actions
from flipper_studio.framebuffer import Framebuffer
from flipper_studio.vm_sandbox import MiniRuntime, parse_ir_file


def test_sd_preloaded(isolated_env):
    vm = isolated_env.sandbox
    names = {e["name"] for e in vm.storage_list("/ext")}
    for folder in ("infrared", "nfc", "subghz", "apps", "badusb"):
        assert folder in names
    files = [e["name"] for e in vm.storage_list("/ext/infrared")]
    assert "Blaupunkt_TV.ir" in files


def test_blaupunkt_preset_codes(isolated_env):
    sigs = parse_ir_file(isolated_env.sandbox.storage_read("/ext/infrared/Blaupunkt_TV.ir").decode())
    by = {s["name"]: s for s in sigs}
    assert by["Power"]["protocol"] == "NECext"
    r = actions.ir_send(file="/ext/infrared/Blaupunkt_TV.ir", signal="Power")
    assert r["ok"] and r["protocol"] == "NECext"
    assert r["address"] == "7F00" and r["command"] == "F50A"
    assert r["simulated"] is True
    for name in ("Vol_up", "Vol_dn", "Mute", "Source"):
        assert actions.ir_send(file="Blaupunkt_TV.ir", signal=name)["ok"]


def test_framebuffer_and_braille():
    fb = Framebuffer()
    assert fb.count_lit() == 0
    fb.dot(0, 0)
    fb.str(10, 20, "OK")
    assert fb.count_lit() > 1
    br = fb.to_braille().split("\n")
    assert len(br) == 16 and all(len(line) == 64 for line in br)
    assert br[0][0] == chr(0x2801)


def test_dpad_navigation(isolated_env):
    vm = isolated_env.sandbox
    assert vm.screen == "desktop"
    vm.press("ok")
    assert vm.screen == "menu"
    vm.press("down")
    assert vm.menu_index == 1
    vm.press("up")
    assert vm.menu_index == 0
    vm.press("ok")  # Sub-GHz
    assert vm.screen == "builtin"
    vm.press("back")
    assert vm.screen == "menu"
    vm.press("back")
    assert vm.screen == "desktop"
    st = vm.screen_state()
    assert st["width"] == 128 and st["height"] == 64
    assert len(st["pixels"]) == 64 and len(st["pixels"][0]) == 128
    assert st["lit_pixels"] > 100


def test_storage_roundtrip_and_traversal(isolated_env):
    actions.storage_write("/ext/nfc/test.txt", "hallo")
    assert actions.storage_read("/ext/nfc/test.txt")["text"] == "hallo"
    assert any(e["name"] == "test.txt" for e in actions.storage_list("/ext/nfc")["entries"])
    actions.storage_delete("/ext/nfc/test.txt")
    with pytest.raises(Exception):
        actions.storage_read("/ext/nfc/test.txt")
    with pytest.raises(Exception):
        isolated_env.sandbox.storage_read("/ext/../../etc/passwd")


def test_cli_interpreter(isolated_env):
    vm = isolated_env.sandbox
    assert "Flipper Zero" in vm.cli("device_info")
    assert "Blaupunkt_TV.ir" in vm.cli("storage list /ext/infrared")
    assert "Infrared" in vm.cli("loader list")
    vm.cli("loader open NFC")
    assert vm.running_app == "NFC"
    vm.cli("loader close")
    assert vm.running_app is None


def test_mini_runtime_c_and_input():
    src = """
static int counter = 0;
static void app_draw_callback(Canvas* canvas, void* ctx) {
    canvas_clear(canvas);
    canvas_draw_frame(canvas, 0, 0, 128, 64);
    for (int i = 0; i < counter + 2; i++) {
        canvas_draw_box(canvas, 10 + i * 10, 40, 6, 6);
    }
}
static void app_input_callback(InputEvent* event, void* ctx) {
    if (event->key == InputKeyUp) {
        counter++;
    }
}
"""
    rt = MiniRuntime(src)
    fb = Framebuffer()
    info = rt.render(fb)
    assert info["draw_calls"] == 3
    rt.handle_input("up")
    info = rt.render(fb)
    assert rt.vars["counter"] == 1
    assert info["draw_calls"] == 4


def test_mini_runtime_python_style():
    src = """
counter = 0
def draw(canvas):
    canvas.draw_str(2, 10, "Py")
    for i in range(3):
        canvas.draw_box(4 + i * 10, 30, 6, 6)
def on_input(event):
    if event.key == InputKeyOk:
        counter += 1
"""
    rt = MiniRuntime(src)
    fb = Framebuffer()
    assert rt.render(fb)["draw_calls"] == 4
    rt.handle_input("ok")
    assert rt.vars["counter"] == 1


def test_gpio_and_signals(isolated_env):
    actions.gpio_control("mode", "PA7", 1)
    r = actions.gpio_control("set", "PA7", 1)
    assert r["gpio"]["PA7"]["value"] == 1
    assert actions.subghz_tx(key="1A2B3C")["blocked"] is True
    assert actions.subghz_tx(key="1A2B3C", confirm_legal=True)["ok"] is True
    assert actions.nfc_read(save_as="karte")["saved"] == "/ext/nfc/karte.nfc"
    assert actions.nfc_emulate("/ext/nfc/karte.nfc")["ok"]
