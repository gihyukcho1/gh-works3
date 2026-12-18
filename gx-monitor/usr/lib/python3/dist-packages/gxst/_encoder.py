"""FX5U instruction segments. These bytes do not contain a project or PRG header."""
import re
from dataclasses import dataclass
from struct import pack

from ._parser import STError


DIRECT = re.compile(r"(?:(?:S[MD]|[MDLR])[0-9]+|[XY][0-7]+|S?[WB][0-9A-F]+)", re.I)
_BIT = {"X": 0x8000, "Y": 0x8020, "SM": 0x8040, "M": 0x8060, "L": 0x8080, "B": 0x82C0, "SB": 0x82E0, "TS": 0x8980, "CS": 0x88C0, "STS": 0x8A40}
_COIL = {"TC": 0x4C, "CC": 0x46, "STC": 0x52}
_CONTACT = {"LD": 0, "LDI": 1, "AND": 6, "ANI": 7, "OR": 12, "ORI": 13, "OUT": 18, "SET": 19, "RST": 20}
_SINGLE = {"ANB": 0xE029, "ORB": 0xE02A, "INV": 0xE02E, "END": 0xE03F}
_WORD = {"D": 9, "R": 10, "SD": 11, "W": 20, "SW": 21, "K": 96, "H": 97, "TN": 0x204C, "CN": 0x2046, "STN": 0x2052}
_OP = {"=": 0x4D, "<>": 0x4E, ">": 0x4F, "<=": 0x50, "<": 0x51, ">=": 0x52, "+": 0x68, "-": 0x6B, "WAND": 0x7C, "WOR": 0x7F, "WXOR": 0x82, "MOV": 0xAC}


# Common program records use their own identifiers, independent of SLMP and CPU opcodes.
_PC_OP = {
    "LD": (0, 0), "LDI": (0, 1), "AND": (0, 2), "ANI": (0, 3), "OR": (0, 4), "ORI": (0, 5), "INV": (0, 8),
    "ANB": (1, 0), "ORB": (1, 1), "OUT": (2, 0), "SET": (2, 3), "RST": (2, 4), "PLS": (2, 5), "PLF": (2, 6), "END": (2, 21),
    "P": (3, 0), "CJ": (0x25, 0), "MOV": (0x24, 0), "+": (0x21, 1), "-": (0x21, 3), "WAND": (0x27, 1), "WOR": (0x27, 3), "WXOR": (0x27, 5),
    "=": (0x10, 0), "<>": (0x10, 1), ">": (0x10, 2), ">=": (0x10, 3), "<": (0x10, 4), "<=": (0x10, 5)
}
_PC_DEVICE = {"M": 1, "SM": 2, "L": 3, "X": 16, "Y": 17, "B": 20, "SB": 21, "D": 32, "SD": 33, "R": 39, "W": 48, "SW": 49, "P": 101, "K": 160, "H": 166}
for prefix, code in (("T", 66), ("C", 70), ("ST", 74)):
    for suffix in "CSN":
        _PC_DEVICE[prefix + suffix] = code


def _common(op, args, steps):
    coil = op == "OUT" and len(args) == 2
    group, instruction = (2, 1) if coil else _PC_OP[op]
    raw = bytearray((7, group, steps, instruction, 0, 255, 7))
    for arg in args:
        code = 161 if coil and arg.kind == "K" else _PC_DEVICE[arg.kind]
        data = (arg.value & 0xFFFF).to_bytes(1 if 0 <= arg.value <= 255 else 2, "little")
        length = len(data) + 4
        raw.extend((length, 160, code, *data, length))
    return raw


@dataclass(frozen=True, slots=True)
class Operand:
    kind: str
    value: int

    def __str__(self):
        if self.kind in ("X", "Y"):
            return f"{self.kind}{self.value:o}"
        if self.kind in ("B", "SB", "W", "SW", "H"):
            return f"{self.kind}{self.value:X}"
        return f"{self.kind}{self.value}"

    @property
    def bit(self):
        return self.kind in _BIT or self.kind in _COIL

    @property
    def constant(self):
        return self.kind in ("K", "H")


def device(text):
    name = text.upper()
    field = re.fullmatch(r"(ST|T|C)([0-9]+)\.([SCN])", name)
    if field:
        return Operand(field[1] + field[3], int(field[2]))
    match = re.fullmatch(r"(SM|SD|SW|SB|(?:ST|T|C)[SCN]|[DMRLXYWB])([0-9A-F]+)", name)
    if not match:
        raise ValueError(f"지원하지 않는 직접 주소입니다. {text}")
    kind, number = match.groups()
    if kind in ("X", "Y"):
        if not re.fullmatch("[0-7]+", number):
            raise ValueError(f"{name} · X/Y 번호는 8진수입니다.")
        return Operand(kind, int(number, 8))
    if kind in ("B", "W", "SB", "SW"):
        return Operand(kind, int(number, 16))
    if not number.isdecimal():
        raise ValueError(f"{name} · {kind} 번호는 10진수입니다.")
    return Operand(kind, int(number))


def _encode(op, args):
    if op in _SINGLE:
        return (_SINGLE[op],)
    if op == "OUT" and len(args) == 2:
        timer, preset = args
        return (0xE012, _COIL[timer.kind], timer.value, _WORD[preset.kind], preset.value)
    if op == "RST" and args[0].kind in _COIL:
        target = args[0]
        return (_BIT[target.kind[:-1] + "S"] + 0x3014, target.value, 0)
    if op in ("PLS", "PLF"):
        target = args[0]
        return (_BIT[target.kind] + (0x3016 if op == "PLS" else 0x3017), target.value, 0)
    if op in _CONTACT:
        arg, = args
        return (_BIT[arg.kind] + _CONTACT[op], arg.value)
    if op == "CJ":
        return (0xE0BB, 0x26, args[0].value)
    if op == "P":
        return (0xE01F, args[0].value)

    # Short form packs the three-bit descriptors of all operands together.
    # Limit compact register numbers to the 11 bits that round-trip in both directions.
    compact = all(0 <= a.value < 32768 if a.constant else a.kind in ("D", "R", "SD") and a.value < 2048 for a in args)
    if compact:
        flags = 0
        words = []
        for i, arg in enumerate(args):
            if arg.constant:
                flag, value = (4 if arg.kind == "H" else 0), arg.value
            else:
                flag = 1
                value = (_WORD[arg.kind] << 11) | arg.value
            flags |= flag << (3 * i)
            words.append(value)
        return (0xC000 | _OP[op], flags, *words)

    words = [0xE000 | _OP[op]]
    for arg in args:
        value = arg.value & 0xFFFF
        words.extend((_WORD[arg.kind] | ((value & 0x8000) >> 2), value & 0x7FFF))
    return tuple(words)


@dataclass(slots=True)
class Segment:
    data: bytes
    pcode: bytes
    listing: str
    steps: int
    extended: bool


def _il_name(arg):
    if arg.kind[:-1] in ("C", "T", "ST"):
        return f"{arg.kind[:-1]}{arg.value}"
    return str(arg)


def encode(instructions):
    body = bytearray()
    pcode = bytearray()
    listing = []
    for offset, op, args in instructions:
        words = _encode(op, args)
        pcode.extend(_common(op, args, len(words)))
        text = str(args[0]) if op == "P" else " ".join([op, *map(_il_name, args)])
        listing.append(f"{len(body)//2:05}   {text}")
        body.extend(pack(f"<{len(words)}H", *words))
        if len(body) > 64000 * 2:
            raise STError(offset, "FX5UCPU 64,000 스텝을 초과했습니다.")
    steps = len(body) // 2
    extended = any(arg.kind in ("D", "R", "SD") and 2048 <= arg.value <= 4095 for _, _, args in instructions for arg in args)
    return Segment(pack("<I", steps) + body, bytes(pcode), "\n".join(listing), steps, extended)
