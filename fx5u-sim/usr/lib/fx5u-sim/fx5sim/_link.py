"""SLMP binary 3E subset used by GX Monitor. No outbound socket."""
import socket
import socketserver
import struct
import threading

from ._encoder import Operand
from ._program import check_address


REQUEST = bytes.fromhex("50 00 00 FF FF 03 00")
RESPONSE = bytes.fromhex("D0 00 00 FF FF 03 00")
DEVICES = {"X": 0x9C, "Y": 0x9D, "M": 0x90, "SM": 0x91, "L": 0x92, "B": 0xA0, "SB": 0xA1, "D": 0xA8, "SD": 0xA9, "R": 0xAF, "W": 0xB4, "SW": 0xB5, "TC": 0xC0, "TS": 0xC1, "TN": 0xC2, "CC": 0xC3, "CS": 0xC4, "CN": 0xC5, "STC": 0xC6, "STS": 0xC7, "STN": 0xC8}
_BY_CODE = {code: kind for kind, code in DEVICES.items()}
_MODEL = b"FX5U-32MT/ES".ljust(16) + struct.pack("<H", 0x4A29)


def _command(cpu, request):
    if len(request) < 4:
        return 0xC061, b""
    command, sub = struct.unpack_from("<HH", request)
    if command == 0x0101 and sub == 0 and len(request) == 4:
        return 0, _MODEL
    if command not in (0x0401, 0x1401) or sub not in (0, 1):
        return 0xC059, b""
    if len(request) < 10:
        return 0xC061, b""
    raw, code, count = struct.unpack_from("<3sBH", request, 4)
    if not 1 <= count <= 64:
        return 0xC051, b""
    if code not in _BY_CODE:
        return 0xC05B, b""
    kind = _BY_CODE[code]
    start = int.from_bytes(raw, "little")
    items = [Operand(kind, start + index) for index in range(count)]
    if sub != int(items[0].bit):
        return 0xC05C, b""
    try:
        for item in items:
            check_address(item)
    except ValueError:
        return 0xC056, b""
    payload = request[10:]
    with cpu.lock:
        if command == 0x0401:
            if payload:
                return 0xC061, b""
            values = [cpu.read(item) for item in items]
            if sub:
                values.append(0)
                return 0, bytes((values[i] << 4) | values[i + 1] for i in range(0, count, 2))
            return 0, struct.pack(f"<{count}H", *values)
        if kind == "M" and count == 1:
            if payload not in (b"\x00", b"\x10"):
                return 0xC061, b""
            cpu.write(items[0], payload[0] >> 4)
        elif kind == "D" and count <= 2:
            if len(payload) != count * 2:
                return 0xC061, b""
            for item, value in zip(items, struct.unpack(f"<{count}H", payload), strict=True):
                cpu.write(item, value)
        else:
            return 0xC05C, b""
    return 0, b""


class _Session(socketserver.StreamRequestHandler):
    timeout = 10

    def handle(self):
        with self.server.cpu.lock:
            self.server.clients.add(self.request)
        try:
            while True:
                header = self.rfile.read(9)
                if len(header) != 9 or header[:7] != REQUEST:
                    return
                length = int.from_bytes(header[7:], "little")
                if not 6 <= length <= 16:
                    self.wfile.write(RESPONSE + struct.pack("<HH", 2, 0xC061))
                    return
                body = self.rfile.read(length)
                if len(body) != length:
                    return
                code, payload = _command(self.server.cpu, body[2:])
                self.wfile.write(RESPONSE + struct.pack("<HH", len(payload) + 2, code) + payload)
        except (ConnectionError, TimeoutError):
            return
        finally:
            with self.server.cpu.lock:
                self.server.clients.remove(self.request)


class LocalLink(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    endpoint = ("127.0.0.1", 15001)

    def __init__(self, cpu):
        self.cpu = cpu
        self.clients = set()
        super().__init__(self.endpoint, _Session)
        self.thread = threading.Thread(target=self.serve_forever, args=(0.1,), daemon=True)
        self.thread.start()

    def close(self):
        self.shutdown()
        self.server_close()
        with self.cpu.lock:
            for client in self.clients:
                client.shutdown(socket.SHUT_RDWR)
        self.thread.join()
