"""FX5 device reads for the monitor and the command line."""
import re
import struct

from gxst import Operand, device


D_WORDS = 8000
# SLMP 3E, local station, CPU module, four-second monitoring timer.
REQUEST = bytes.fromhex("50 00 00 FF FF 03 00")
RESPONSE = bytes.fromhex("D0 00 00 FF FF 03 00")
DEVICES = {"X": 0x9C, "Y": 0x9D, "M": 0x90, "SM": 0x91, "L": 0x92, "B": 0xA0, "SB": 0xA1, "D": 0xA8, "SD": 0xA9, "R": 0xAF, "W": 0xB4, "SW": 0xB5, "TC": 0xC0, "TS": 0xC1, "TN": 0xC2, "CC": 0xC3, "CS": 0xC4, "CN": 0xC5, "STC": 0xC6, "STS": 0xC7, "STN": 0xC8}


class DInt(Operand):
    def __str__(self):
        return f"{self.kind}{self.value}:DINT"


def _address(text):
    match = re.fullmatch(r"U([0-9A-F]{1,3})\\G([0-9]{1,6})", text)
    if match:
        return Operand(f"U{int(match[1], 16):X}\\G", int(match[2]))
    return device(text)


def watch_device(text, axis_speeds):
    if not text.endswith(":DINT"):
        return _address(text)
    start = _address(text[:-5].strip())
    if start.kind.startswith("U") and start.value < 999999:
        return DInt(start.kind, start.value)
    if text in axis_speeds:
        return DInt("SD", start.value)
    if start.kind != "D" or start.value + 1 >= D_WORDS:
        raise ValueError("DINT는 D0~D7998, Uxxx\\G0~Uxxx\\G999998 또는 FX5U 1~4축 최고·바이어스 속도의 시작 주소를 지정하세요.")
    return DInt("D", start.value)


def width(target):
    return 2 if isinstance(target, DInt) else 1


class PLCError(ValueError):
    pass


def receive(sock, size):
    data = bytearray()
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("응답 도중 PLC가 연결을 종료했습니다.")
        data.extend(chunk)
    return data


def read_response(sock, request, expected):
    sock.sendall(REQUEST + struct.pack("<HH", 2 + len(request), 16) + request)
    header = receive(sock, 9)
    length = int.from_bytes(header[7:], "little")
    if header[:7] != RESPONSE or length < 2:
        raise ValueError("SLMP 3E 바이너리 응답이 아닙니다. 포트와 통신 설정을 확인하세요.")
    end_code = int.from_bytes(receive(sock, 2), "little")
    if end_code:
        raise PLCError(f"PLC 종료 코드 0x{end_code:04X}")
    if length != expected + 2:
        raise ValueError(f"응답 데이터 길이 오류 (예상 {expected}, 수신 헤더 {length - 2} 바이트)")
    return receive(sock, expected)


def read_model(sock):
    data = read_response(sock, bytes.fromhex("01 01 00 00"), 18)
    name = data[:16].decode("ascii").rstrip(" ")
    if not name.startswith("FX5") or not name.isprintable():
        raise ValueError(f"iQ-F FX5 모델을 확인할 수 없습니다. 응답 {name!r}")
    return f"{name} (0x{int.from_bytes(data[16:], 'little'):04X})"


def read_devices(sock, target, count):
    kind, start, bit = target.kind, target.value, target.bit
    number = start.to_bytes(3, "little")
    if kind.startswith("U"):
        # JY997D56001-K, Appendix 1. F8 selects the module buffer in the binary example.
        module = int(kind[1:-2], 16)
        request = struct.pack("<HHH3sBHHBH", 0x0401, 0x0080, 0, number, 0xAB, 0, module, 0xF8, count)
    else:
        request = struct.pack("<HH3sBH", 0x0401, int(bit), number, DEVICES[kind], count)
    if not bit:
        fmt = "<i" if isinstance(target, DInt) else f"<{count}H"
        return struct.unpack(fmt, read_response(sock, request, count * 2))
    data = read_response(sock, request, (count + 1) // 2)
    bits = [bit for byte in data for bit in (byte >> 4, byte & 15)]
    if any(bit > 1 for bit in bits) or any(bits[count:]):
        raise ValueError(f"잘못된 {kind} 비트 응답입니다.")
    return bits[:count]


def parse_ranges(text, axis_speeds):
    ranges = []
    total = 0
    for item in text.upper().split(","):
        first, sep, last = item.partition("-")
        start = _address(first.strip()) if sep else watch_device(first.strip(), axis_speeds)
        end = _address(last.strip()) if sep else start
        if start.kind != end.kind or not start.value <= end.value < 1 << 24:
            raise ValueError(f"잘못된 주소 범위 {item!r} (예: D100-D103, M0, X7-X10)")
        count = end.value - start.value + width(start)
        if any(other.kind == start.kind and other.value < start.value + count and start.value < other.value + length for other, length in ranges):
            raise ValueError(f"중복된 모니터 주소가 있습니다. {item.strip()}")
        total += count
        if total > 64:
            raise ValueError("한 번에 최대 64점을 읽을 수 있습니다.")
        ranges.append((start, count))
    return ranges


