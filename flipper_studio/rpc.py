"""Minimaler Flipper-Protobuf-RPC-Client (nur Standardbibliothek).

Wird kurzzeitig genutzt, um den echten 128x64-Bildschirm des Flippers zu lesen
(Screen-Stream). Danach wird die RPC-Sitzung sauber beendet, sodass die CLI
wieder verfügbar ist. Framing: varint-längenpräfixierte PB.Main-Nachrichten.
"""
from __future__ import annotations

import time

# PB.Main Feldnummern (flipperzero-protobuf/flipper.proto)
F_STOP_SESSION = 19
F_GUI_START_STREAM = 20
F_GUI_STOP_STREAM = 21
F_GUI_SCREEN_FRAME = 22

SCREEN_W, SCREEN_H, FRAME_BYTES = 128, 64, 1024


def encode_varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def decode_varint(buf: bytes, pos: int) -> tuple[int, int]:
    shift = 0
    result = 0
    while True:
        if pos >= len(buf):
            raise ValueError("unvollständiger Varint")
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7
        if shift > 63:
            raise ValueError("Varint zu lang")


def encode_main(field: int, payload: bytes = b"", command_id: int = 1) -> bytes:
    """PB.Main mit command_id und einem leeren Unter-Nachrichtenfeld."""
    msg = b""
    if command_id:
        msg += encode_varint((1 << 3) | 0) + encode_varint(command_id)
    msg += encode_varint((field << 3) | 2) + encode_varint(len(payload)) + payload
    return encode_varint(len(msg)) + msg


def parse_main(msg: bytes) -> dict:
    """Liest command_id, command_status, has_next und das content-Feld."""
    pos = 0
    out = {"command_id": 0, "command_status": 0, "has_next": False, "content_field": None, "content": b""}
    while pos < len(msg):
        key, pos = decode_varint(msg, pos)
        field, wire = key >> 3, key & 7
        if wire == 0:
            val, pos = decode_varint(msg, pos)
            if field == 1:
                out["command_id"] = val
            elif field == 2:
                out["command_status"] = val
            elif field == 3:
                out["has_next"] = bool(val)
        elif wire == 2:
            ln, pos = decode_varint(msg, pos)
            out["content_field"] = field
            out["content"] = msg[pos:pos + ln]
            pos += ln
        elif wire == 5:
            pos += 4
        elif wire == 1:
            pos += 8
        else:
            raise ValueError("unbekannter Wire-Type")
    return out


def split_frames(buf: bytes) -> tuple[list[bytes], bytes]:
    """Trennt längenpräfixierte Nachrichten; gibt (Nachrichten, Rest) zurück."""
    msgs = []
    pos = 0
    while pos < len(buf):
        try:
            ln, start = decode_varint(buf, pos)
        except ValueError:
            break
        if start + ln > len(buf):
            break
        msgs.append(buf[start:start + ln])
        pos = start + ln
    return msgs, buf[pos:]


def parse_screen_frame(content: bytes) -> tuple[bytes, int]:
    pos = 0
    data = b""
    orientation = 0
    while pos < len(content):
        key, pos = decode_varint(content, pos)
        field, wire = key >> 3, key & 7
        if wire == 2:
            ln, pos = decode_varint(content, pos)
            if field == 1:
                data = content[pos:pos + ln]
            pos += ln
        elif wire == 0:
            val, pos = decode_varint(content, pos)
            if field == 2:
                orientation = val
        else:
            raise ValueError("unerwarteter Wire-Type im ScreenFrame")
    return data, orientation


def frame_to_pixels(data: bytes, orientation: int = 0) -> list[list[int]]:
    """Flipper-Framebuffer: 8 Seiten à 128 Byte, jedes Byte = 8 vertikale Pixel (LSB oben)."""
    if len(data) < FRAME_BYTES:
        raise ValueError(f"ScreenFrame zu kurz: {len(data)} Byte")
    px = [[0] * SCREEN_W for _ in range(SCREEN_H)]
    for page in range(8):
        for x in range(SCREEN_W):
            b = data[page * SCREEN_W + x]
            for bit in range(8):
                if b & (1 << bit):
                    px[page * 8 + bit][x] = 1
    if orientation == 1:  # HORIZONTAL_FLIP
        px = [row[::-1] for row in px[::-1]]
    return px


class RpcError(Exception):
    pass


def _read_available(ser, deadline: float, want_idle: float = 0.25) -> bytes:
    buf = b""
    last = time.time()
    while time.time() < deadline:
        n = getattr(ser, "in_waiting", 0)
        chunk = ser.read(n or 1)
        if chunk:
            buf += chunk
            last = time.time()
        elif buf and time.time() - last >= want_idle:
            break
        else:
            time.sleep(0.01)
    return buf


def capture_screen(hw, timeout: float = 3.0) -> dict:
    """Liest einen Screenshot vom echten Flipper über den RPC-Screen-Stream.

    hw: SerialFlipperTransport. Die serielle Sperre von hw wird gehalten.
    """
    ser = hw.ser
    if ser is None:
        raise RpcError("Serieller Port ist nicht geöffnet.")
    with hw.lock:
        try:
            if hasattr(ser, "reset_input_buffer"):
                ser.reset_input_buffer()
            ser.write(b"start_rpc_session\r")
            time.sleep(0.15)
            if hasattr(ser, "reset_input_buffer"):
                ser.reset_input_buffer()
            ser.write(encode_main(F_GUI_START_STREAM, command_id=1))
            buf = b""
            frame = None
            orientation = 0
            deadline = time.time() + timeout
            while time.time() < deadline and frame is None:
                n = getattr(ser, "in_waiting", 0)
                chunk = ser.read(n or 1)
                if chunk:
                    buf += chunk
                msgs, buf = split_frames(buf)
                for m in msgs:
                    main = parse_main(m)
                    if main["content_field"] == F_GUI_SCREEN_FRAME:
                        data, orientation = parse_screen_frame(main["content"])
                        if len(data) >= FRAME_BYTES:
                            frame = data
                            break
                if not chunk:
                    time.sleep(0.01)
            if frame is None:
                raise RpcError("Flipper hat keinen Bildschirm-Frame gesendet.")
            pixels = frame_to_pixels(frame, orientation)
            return {"pixels": pixels, "orientation": orientation, "bytes": len(frame)}
        finally:
            # Stream und Sitzung immer beenden, dann CLI-Prompt wiederherstellen.
            try:
                ser.write(encode_main(F_GUI_STOP_STREAM, command_id=2))
                time.sleep(0.05)
                ser.write(encode_main(F_STOP_SESSION, command_id=3))
                _read_available(ser, time.time() + 1.5)
                ser.write(b"\r\n")
                _read_available(ser, time.time() + 1.5)
                if hasattr(ser, "reset_input_buffer"):
                    ser.reset_input_buffer()
            except Exception:
                pass
