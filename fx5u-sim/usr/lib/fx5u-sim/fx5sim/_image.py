"""Decode only the standalone instruction segments exported by GX Monitor F7."""
from struct import unpack_from

from ._encoder import Operand, _BIT, _COIL, _CONTACT, _OP, _SINGLE, _WORD, encode


_SINGLE_OP = {code: op for op, code in _SINGLE.items()}
_CONTACT_OP = {base + shift: (op, kind) for kind, base in _BIT.items() for op, shift in _CONTACT.items()}
_COIL_KIND = {code: kind for kind, code in _COIL.items()}
_WORD_KIND = {code: kind for kind, code in _WORD.items()}
_MATH_OP = {code: op for op, code in _OP.items()}
_SPECIAL = {_BIT[kind[:-1] + "S"] + 0x3014: ("RST", kind) for kind in _COIL}
for _kind in ("M", "Y", "B", "L"):
    _SPECIAL[_BIT[_kind] + 0x3016] = ("PLS", _kind)
    _SPECIAL[_BIT[_kind] + 0x3017] = ("PLF", _kind)


def _operand(kind, value):
    return Operand(kind, value - 65536 if kind == "K" and value >= 32768 else value)


def _instruction(word, take):
    if word in _SINGLE_OP:
        return _SINGLE_OP[word], ()
    if word in _CONTACT_OP:
        op, kind = _CONTACT_OP[word]
        return op, (Operand(kind, take()),)
    if word in _SPECIAL:
        op, kind = _SPECIAL[word]
        item = Operand(kind, take())
        if take() != 0:
            raise ValueError("지원하지 않는 펄스 명령 형식입니다.")
        return op, (item,)
    if word == 0xE0BB:
        if take() != 0x26:
            raise ValueError("지원하지 않는 분기 형식입니다.")
        return "CJ", (Operand("P", take()),)
    if word == 0xE01F:
        return "P", (Operand("P", take()),)
    if word == 0xE012:
        coil = Operand(_COIL_KIND[take()], take())
        preset = Operand(_WORD_KIND[take()], take())
        if preset.kind not in ("K", "D", "R", "W", "SD", "SW") or coil.kind != "CC" and preset.kind == "K" and not 1 <= preset.value <= 32767:
            raise ValueError("타이머 또는 카운터 설정값 형식 오류입니다.")
        return "OUT", (coil, preset)
    if word & 0xFF00 not in (0xC000, 0xE000):
        raise ValueError(f"미지원 명령 0x{word:04X}")
    op = _MATH_OP[word & 255]
    count = 3 if op in ("+", "-", "WAND", "WOR", "WXOR") else 2
    args = []
    if word & 0xFF00 == 0xC000:
        flags = take()
        for index in range(count):
            desc = flags >> (3 * index) & 7
            raw = take()
            if desc == 1:
                args.append(Operand(_WORD_KIND[raw >> 11], raw & 2047))
            elif desc in (0, 4):
                args.append(_operand("K" if desc == 0 else "H", raw))
            else:
                raise ValueError("미지원 단축 피연산자입니다.")
    else:
        for index in range(count):
            tag, raw = take(), take()
            if tag in _WORD_KIND:
                args.append(_operand(_WORD_KIND[tag], raw))
            else:
                args.append(_operand(_WORD_KIND[tag & ~0x2000], raw | ((tag & 0x2000) << 2)))
    return op, tuple(args)


def decode(data):
    if len(data) < 6 or len(data) > 128004 or int.from_bytes(data[:4], "little") * 2 != len(data) - 4:
        raise ValueError("FX5 명령 구간 길이가 올바르지 않습니다.")
    words = unpack_from(f"<{len(data) // 2 - 2}H", data, 4)
    pos = 0

    def take():
        nonlocal pos
        if pos == len(words):
            raise ValueError("명령 끝부분이 잘렸습니다.")
        pos += 1
        return words[pos - 1]

    code = []
    depth = 0
    while pos < len(words):
        offset = pos
        try:
            op, args = _instruction(take(), take)
        except KeyError as error:
            raise ValueError(f"스텝 {offset} · 알 수 없는 명령 또는 피연산자입니다.") from error
        if op == "END" and pos != len(words):
            raise ValueError("END 명령 뒤에 데이터가 있습니다.")
        # F7 balances the condition stack before each jump and at each label.
        if op in ("LD", "LDI", "=", "<>", "<", "<=", ">", ">="):
            depth += 1
        elif op in ("P", "END"):
            if depth:
                raise ValueError(f"스텝 {offset} · {op} 앞에 남은 조건이 있습니다.")
        elif op in ("AND", "ANI", "OR", "ORI", "INV", "ANB", "ORB"):
            depth -= int(op in ("ANB", "ORB"))
            if depth < 1:
                raise ValueError(f"스텝 {offset} · {op}에 필요한 조건이 없습니다.")
        else:
            if depth != 1:
                raise ValueError(f"스텝 {offset} · {op} 앞의 실행 조건을 확인하세요.")
            depth = 0
        code.append((offset, op, args))
    if code[-1][1] != "END":
        raise ValueError("END 명령이 없습니다.")
    if len(code) == 1:
        raise ValueError("END 외에 실행할 명령이 없습니다.")
    segment = encode(code)
    if segment.data != data:
        raise ValueError("GX Monitor가 내보낸 형식과 일치하지 않습니다.")
    return code, segment.listing
