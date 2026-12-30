"""FlipperManager: gemeinsame Fassade für auto / usb / bluetooth / sandbox."""
from __future__ import annotations

import os
import threading

from .transport import (FlipperTransport, SerialFlipperTransport, TransportError,
                        classify_error, diagnose_connection, list_serial_candidates,
                        permission_fix_command, port_group_name)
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
        self.last_failure: dict | None = None
        self.lock = threading.RLock()
        # Auto-Reconnect: nach erfolgreicher Verbindung merken wir Port/Modus.
        self.auto_reconnect = False
        self.last_port: str | None = None
        self.last_hw_mode = "usb"
        self.connection_lost = False
        self._last_reconnect_try = 0.0
        self._port_seen = False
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
                    self.hardware.cli("device_info", timeout=5.0)
                    self.active = self.hardware
                    self.last_failure = None
                    self.auto_reconnect = True
                    self.connection_lost = False
                    self.last_port = target
                    self.last_hw_mode = hw_mode
                    self._port_seen = os.path.exists(target)
                    return self.status()
                except Exception as e:
                    self.last_error = f"{target}: {e}"
                    self.last_failure = {"port": target, "code": classify_error(e), "message": str(e)}
                    if self.hardware:
                        self.hardware.close()
                    self.hardware = None
                    if mode != "auto":
                        self.active = self.sandbox
                        raise TransportError(f"Verbindung im Modus '{mode}' fehlgeschlagen: {self.last_error}")
            elif mode != "auto":
                self.active = self.sandbox
                self.last_failure = {"port": None, "code": "NO_DEVICE", "message": "Kein Flipper gefunden."}
                raise TransportError(
                    f"Kein Flipper im Modus '{mode}' gefunden. "
                    + ("USB: /dev/ttyACM* mit VID:PID 0483:5740 erwartet." if mode == "usb"
                       else "Bluetooth: Der Flipper nutzt BLE; bitte eine serielle BLE-Brücke starten und FLIPPER_BT_PORT setzen."))
            self.active = self.sandbox
            return self.status()

    def connect_checked(self, mode: str = "usb", port: str | None = None) -> dict:
        """Verbindet und liefert immer ein strukturiertes Ergebnis mit Diagnose."""
        mode = (mode or "usb").lower()
        if mode == "sandbox":
            st = self.connect("sandbox")
            return {**st, "ok": True}
        try:
            st = self.connect(mode, port)
        except Exception as e:
            st = self.status()
            failure = self.last_failure or {}
            code = failure.get("code") or classify_error(e)
            diag = diagnose_connection(port or failure.get("port"), serial_factory=self.serial_factory)
            if diag.get("error_code") and code in ("HANDSHAKE_TIMEOUT", None):
                code = diag["error_code"]
            if code == "NO_DEVICE" and diag.get("port"):
                code = diag.get("error_code") or code
            fix = diag.get("fix_command")
            if code == "PERMISSION_DENIED" and not fix:
                p = failure.get("port") or diag.get("port") or "/dev/ttyACM0"
                fix = permission_fix_command(p, port_group_name(p) if os.path.exists(p) else "uucp")
            return {**st, "ok": False, "hardware_connected": False, "error": str(e),
                    "error_code": code, "fix_command": fix, "diagnostics": diag}
        if st.get("hardware_connected"):
            return {**st, "ok": True}
        diag = diagnose_connection(port, serial_factory=self.serial_factory)
        failure = self.last_failure or {}
        code = failure.get("code") or diag.get("error_code") or "NO_DEVICE"
        err = self.last_error or diag.get("error") or "Kein Flipper verbunden."
        return {**st, "ok": False, "error": err, "error_code": code,
                "fix_command": diag.get("fix_command"), "diagnostics": diag}

    def disconnect(self) -> dict:
        self.auto_reconnect = False
        self.connection_lost = False
        st = self.connect("sandbox")
        return {**st, "ok": True, "disconnected": True}

    def _drop_hardware(self) -> None:
        if self.hardware:
            try:
                self.hardware.close()
            except Exception:
                pass
        self.hardware = None
        self.active = self.sandbox
        self.connection_lost = True

    def check_link(self) -> None:
        """Erkennt ein abgezogenes Gerät und verbindet bei Rückkehr automatisch neu."""
        import time
        with self.lock:
            if self.hardware is not None and self.active is self.hardware:
                port = self.hardware.port
                if os.path.exists(port):
                    self._port_seen = True
                elif self._port_seen and port.startswith("/dev/"):
                    self.last_error = f"{port}: Verbindung verloren (Gerät abgezogen)."
                    self._drop_hardware()
                return
            if not (self.auto_reconnect and self.connection_lost and self.last_port):
                return
            if time.time() - self._last_reconnect_try < 2.0:
                return
            self._last_reconnect_try = time.time()
            if self.last_port.startswith("/dev/") and not os.path.exists(self.last_port):
                return
            try:
                hw = SerialFlipperTransport(self.last_port, mode=self.last_hw_mode, serial_factory=self.serial_factory)
                hw.cli("device_info", timeout=5.0)
                self.hardware = hw
                self.active = hw
                self.connection_lost = False
                self.last_error = None
            except Exception as e:
                self.last_error = f"{self.last_port}: Auto-Reconnect fehlgeschlagen: {e}"

    def diagnose(self, port: str | None = None) -> dict:
        existing = self.hardware if (self.hardware is not None and self.active is self.hardware) else None
        diag = diagnose_connection(port, serial_factory=self.serial_factory, existing=existing)
        diag["hardware_connected"] = existing is not None
        return diag

    @property
    def mode(self) -> str:
        return self.active.mode

    @property
    def is_sandbox(self) -> bool:
        return self.active is self.sandbox

    def status(self) -> dict:
        self.check_link()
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
            "connection_lost": self.connection_lost,
            "auto_reconnect": self.auto_reconnect,
            "last_port": self.last_port,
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
_session_managers: dict[str, FlipperManager] = {}
_MAX_SESSION_MANAGERS = 48
_mlock = threading.Lock()


def get_manager() -> FlipperManager:
    global _manager
    from . import providers
    from .vm_sandbox import default_sd_root
    sid = providers.current_session() if providers.hosted_mode() else ""
    with _mlock:
        if sid:
            m = _session_managers.get(sid)
            if m is None:
                if len(_session_managers) >= _MAX_SESSION_MANAGERS:
                    oldest = next(iter(_session_managers))
                    _session_managers.pop(oldest, None)
                m = FlipperManager("sandbox", sd_root=default_sd_root() / sid)
                _session_managers[sid] = m
            return m
        if _manager is None:
            _manager = FlipperManager(os.environ.get("FLIPPER_STUDIO_MODE", "auto"))
        return _manager


def set_manager(m: FlipperManager | None) -> None:
    global _manager
    with _mlock:
        _manager = m
        if m is None:
            _session_managers.clear()
