"""FlipperManager: gemeinsame Fassade für auto / usb / bluetooth / sandbox."""
from __future__ import annotations

import os
import threading

from .transport import (FlipperTransport, SerialFlipperTransport, TransportError,
                        list_serial_candidates)
from .vm_sandbox import SandboxError, SandboxFlipperVM

MODES = ("auto", "usb", "bluetooth", "sandbox")


class FlipperManager:
    def __init__(self, mode: str = "auto", sd_root=None, serial_factory=None):
        self.requested_mode = "auto"
        self.serial_factory = serial_factory
        self.sandbox = SandboxFlipperVM(sd_root)
        self.hardware: SerialFlipperTransport | None = None
        self.active: FlipperTransport = self.sandbox
        self.last_error: str | None = None
        self.lock = threading.RLock()
        self.connect(mode)

    # ---- Verbindung ----------------------------------------------------
    def connect(self, mode: str = "auto", port: str | None = None) -> dict:
        mode = (mode or "auto").lower()
        if mode in ("bt", "ble"):
            mode = "bluetooth"
        if mode in ("vm", "vm-sandbox"):
            mode = "sandbox"
        if mode not in MODES:
            raise ValueError(f"Unbekannter Modus '{mode}'. Gültig: {', '.join(MODES)}")
        with self.lock:
            self.requested_mode = mode
            self.last_error = None
            if self.hardware:
                self.hardware.close()
                self.hardware = None
            if mode == "sandbox":
                self.active = self.sandbox
                return self.status()
            cands = list_serial_candidates()
            target = port
            hw_mode = mode
            if not target and mode in ("usb", "auto"):
                flip = [c for c in cands["usb"] if c["is_flipper"]]
                if flip:
                    target, hw_mode = flip[0]["port"], "usb"
                elif mode == "usb" and cands["usb"] and os.environ.get("FLIPPER_ALLOW_ANY_ACM") == "1":
                    target, hw_mode = cands["usb"][0]["port"], "usb"
            if not target and mode in ("bluetooth", "auto"):
                bts = [b for b in cands["bluetooth"] if b.get("exists")]
                if bts:
                    target, hw_mode = bts[0]["port"], "bluetooth"
            if target:
                try:
                    self.hardware = SerialFlipperTransport(target, mode=hw_mode, serial_factory=self.serial_factory)
                    # Verbindung prüfen
                    self.hardware.cli("device_info", timeout=3.0)
                    self.active = self.hardware
                    return self.status()
                except Exception as e:
                    self.last_error = f"{target}: {e}"
                    if self.hardware:
                        self.hardware.close()
                    self.hardware = None
                    if mode != "auto":
                        self.active = self.sandbox
                        raise TransportError(f"Verbindung im Modus '{mode}' fehlgeschlagen: {self.last_error}")
            elif mode != "auto":
                self.active = self.sandbox
                raise TransportError(
                    f"Kein Flipper im Modus '{mode}' gefunden. "
                    + ("USB: /dev/ttyACM* mit VID:PID 0483:5740 erwartet." if mode == "usb"
                       else "Bluetooth: Der Flipper nutzt BLE; bitte eine serielle BLE-Brücke starten und FLIPPER_BT_PORT setzen."))
            self.active = self.sandbox
            return self.status()

    @property
    def mode(self) -> str:
        return self.active.mode

    @property
    def is_sandbox(self) -> bool:
        return self.active is self.sandbox

    def status(self) -> dict:
        cands = list_serial_candidates()
        info: dict
        try:
            info = self.active.device_info()
        except Exception as e:
            info = {"error": str(e)}
        return {
            "requested_mode": self.requested_mode,
            "active_mode": self.active.mode,
            "mode_label": self.active.mode_label,
            "hardware_connected": self.hardware is not None and self.active is self.hardware,
            "sandbox_active": self.is_sandbox,
            "ports": cands,
            "device": info,
            "last_error": self.last_error,
            "bluetooth_note": ("Flipper Zero Bluetooth ist BLE, nicht Bluetooth Classic. "
                               "Eine serielle BLE-Brücke (z. B. ble-serial) bereitstellen und FLIPPER_BT_PORT auf deren Port setzen."),
        }

    # ---- Delegation ----------------------------------------------------
    def __getattr__(self, name):
        # Alles andere an das aktive Backend weiterreichen; Sandbox-Funktionen,
        # die es auf Hardware nicht gibt, werden dort über CLI abgebildet.
        active = self.__dict__.get("active")
        if active is not None and hasattr(active, name):
            return getattr(active, name)
        raise AttributeError(name)


_manager: FlipperManager | None = None
_mlock = threading.Lock()


def get_manager() -> FlipperManager:
    global _manager
    with _mlock:
        if _manager is None:
            _manager = FlipperManager(os.environ.get("FLIPPER_STUDIO_MODE", "auto"))
        return _manager


def set_manager(m: FlipperManager | None) -> None:
    global _manager
    with _mlock:
        _manager = m
