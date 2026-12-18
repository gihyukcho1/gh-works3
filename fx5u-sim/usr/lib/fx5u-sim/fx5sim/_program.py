"""The ST front end and instruction encoder are private copies from the same F7 build."""
import re
from pathlib import Path

from ._compiler import _Builder, _LIMITS, _atom, _flatten
from ._encoder import Operand, encode
from ._gx3 import GXProject
from ._image import decode
from ._parser import STError, parse
from ._xml import XMLProgram


MOTION = ("DRVA", "DRVI", "DDRVA", "DDRVI")
SYSTEM = {"SM": {400, 401, 402, 403, 8029, 8329}, "SD": {420}}
for _index in range(4):
    SYSTEM["SM"].update((5500 + _index, 5516 + _index))
    SYSTEM["SD"].update(5500 + _index * 40 + n for n in (*range(6), *range(16, 22)))


def check_address(item):
    if not 0 <= item.value < _LIMITS[item.kind]:
        raise ValueError(f"{item} · FX5U 기본 범위를 벗어났습니다.")
    if item.kind in ("SB", "SW") or item.kind in SYSTEM and item.value not in SYSTEM[item.kind]:
        raise ValueError(f"{item} · 모의 동작을 지원하지 않는 시스템 디바이스입니다.")


def _move_operand(node, bits, speed):
    literal = node.text.upper().replace("_", "")
    if node.kind in ("Signed Integer", "Signed Constant", "Unary Exp"):
        literal = "".join(t.text for t in node.parts).replace("_", "")
    if re.fullmatch(r"K?[+-]?[0-9]+", literal):
        value = int(literal.removeprefix("K"))
        low, high = (1, 65535 if bits == 16 else 2147483647) if speed else (-(1 << (bits - 1)), (1 << (bits - 1)) - 1)
        if not low <= value <= high:
            raise STError(node.offset, f"위치결정 상수 범위는 {low} ~ {high}입니다.")
        return Operand("K", value)
    item = _atom(node)
    if item.kind not in ("D", "W", "R") or item.value + bits // 16 > _LIMITS[item.kind]:
        raise STError(node.offset, "위치·속도에는 정수 또는 D, R, W의 연속 워드가 필요합니다.")
    return item


class _ScanBuilder(_Builder):
    def call(self, node):
        name, params = node.parts
        op = name.text.upper()
        if op in MOTION:
            self.move(node, None)
        elif op == "OUT_C" and len(params.parts) == 3:
            self.counter(node, list(_flatten(params.parts[1], "Expression List")))
        else:
            super().call(node)

    def counter(self, node, args):
        if len(args) != 3:
            raise STError(node.offset, "OUT_C(실행 조건, 카운터, 설정값) 형식이 필요합니다.")
        enable, coil, preset = args
        number = re.fullmatch(r"CC?([0-9]+)", coil.text.upper())
        if not number or int(number[1]) >= _LIMITS["CC"]:
            raise STError(coil.offset, "FX5U 카운터는 C0~C255를 지정하세요.")
        literal = preset.text.upper().replace("_", "")
        value = Operand("K", int(literal.removeprefix("K"))) if re.fullmatch(r"K?[0-9]+", literal) else _atom(preset)
        if value.kind not in ("D", "R", "W", "SD", "K") or value.kind == "K" and not 0 <= value.value <= 65535:
            raise STError(preset.offset, "카운터 설정값은 0~65535 또는 16비트 워드 주소가 필요합니다.")
        self.condition(enable, 1)
        self.emit(node, "OUT", Operand("CC", int(number[1])), value)

    def assignment(self, node):
        left, _, right = node.parts
        if right.kind == "Function Call" and right.parts[0].text.upper() in MOTION:
            eno = _atom(left)
            if eno.kind not in ("M", "Y", "L", "B"):
                raise STError(left.offset, "위치결정의 ENO에는 비트 출력이 필요합니다.")
            self.move(right, eno)
        else:
            super().assignment(node)

    def move(self, node, eno):
        name, params = node.parts
        op = name.text.upper()
        args = list(_flatten(params.parts[1], "Expression List")) if len(params.parts) == 3 else []
        if len(args) != 5:
            raise STError(node.offset, f"{op}(실행 조건, 위치, 속도, 축 번호, 완료 비트) 형식이 필요합니다.")
        en, position, speed, number, flag = args
        axis, done = _atom(number), _atom(flag)
        if axis.kind != "K" or not 1 <= axis.value <= 4:
            raise STError(number.offset, "내장 1~4축의 FX5 형식 K1~K4를 지원합니다.")
        if done.kind not in ("M", "L", "B", "Y") or done.value + 1 >= _LIMITS[done.kind]:
            raise STError(flag.offset, "완료·이상 플래그로 연속된 비트 두 개가 필요합니다.")
        if eno in (done, Operand(done.kind, done.value + 1)):
            raise STError(flag.offset, "ENO와 완료·이상 플래그의 주소가 겹칩니다.")
        self.condition(en, 1)
        bits = 32 if op.startswith("DD") else 16
        operands = (_move_operand(position, bits, False), _move_operand(speed, bits, True), axis, done)
        self.emit(node, op, *operands, *(() if eno is None else (eno,)))


def _compile(source, labels):
    root = parse(source)
    pending = [root]
    while pending:
        node = pending.pop()
        if node.kind == "Identifier" and node.text.upper() in labels:
            target = labels[node.text.upper()]
            if target is None:
                raise STError(node.offset, f"{node.text} · 단일 고정 주소 라벨이 필요합니다.")
            node.text = target
        pending.extend(node.parts)
    builder = _ScanBuilder()
    builder.block(root)
    if not builder.code:
        raise STError(0, "실행할 ST 문장이 없습니다.")
    if builder.exit_point is not None:
        builder.emit(root, "P", builder.exit_point)
    builder.emit(root, "END")
    if not any(op in MOTION for _, op, args in builder.code):
        image = encode(builder.code)
        decoded, _ = decode(image.data)
        if [(op, args) for _, op, args in builder.code] != [(op, args) for _, op, args in decoded]:
            raise ValueError("명령을 다시 읽은 결과가 ST 빌드와 일치하지 않습니다.")
    elif len(builder.code) > 64000:
        raise ValueError("가상 위치결정 프로그램이 64000개 명령을 초과합니다.")
    return builder.code


class Program:
    def __init__(self, path):
        self.path = Path(path)
        raw = self.path.read_bytes()
        self.labels = {}
        ext = self.path.suffix.lower()
        self.binary = ext == ".fx5code"
        if self.binary:
            self.code, self.source = decode(raw)
        else:
            if ext == ".gx3":
                project = GXProject(raw)
                if len(project.sources) != 1:
                    raise ValueError("여러 본문이 있는 GX3는 GX Monitor에서 대상 ST 한 개를 XML로 내보내세요.")
                self.source, = project.sources.values()
                self.labels = project.labels
            elif ext == ".xml":
                project = XMLProgram(raw.decode("utf-8-sig"))
                self.source, self.labels = project.source, project.labels
            elif ext == ".st":
                self.source = raw.decode("utf-8-sig")
            else:
                raise ValueError("ST, XML, GX3 또는 GX Monitor의 .fx5code 파일을 선택하세요.")
            try:
                self.code = _compile(self.source, self.labels)
            except STError as error:
                line = self.source.count("\n", 0, error.offset) + 1
                column = error.offset - self.source.rfind("\n", 0, error.offset)
                raise ValueError(f"{line}행 {column}열 · {error}") from error
            except RecursionError as error:
                raise ValueError("프로그램의 중첩이 너무 깊습니다.") from error
        self.pointers = {}
        self.used = set()
        self.axes = set()
        for pc, (_, op, args) in enumerate(self.code):
            if op == "P":
                if args[0] in self.pointers:
                    raise ValueError(f"중복된 분기점입니다. {args[0]}")
                self.pointers[args[0]] = pc
            if op in MOTION:
                self.axes.add(args[2].value)
                self.used.add(Operand(args[3].kind, args[3].value + 1))
                if op.startswith("DD"):
                    for item in args[:2]:
                        if not item.constant:
                            self.used.add(Operand(item.kind, item.value + 1))
            if op in ("MOV", "+", "-", "WAND", "WOR", "WXOR") and args[-1].kind not in ("D", "W", "R"):
                raise ValueError(f"허용되지 않는 워드 출력입니다. {args[-1]}")
            if op in ("OUT", "SET", "RST", "PLF", "PLS") and args[0].kind not in ("M", "Y", "L", "B", "TC", "CC", "STC"):
                raise ValueError(f"허용되지 않는 비트 출력입니다. {args[0]}")
            for item in args:
                if item.constant or item.kind == "P":
                    continue
                try:
                    check_address(item)
                except ValueError as error:
                    raise ValueError(f"{self.location(pc)} · {error}") from error
                if item.kind in ("TC", "CC", "STC"):
                    self.used.update(Operand(item.kind[:-1] + suffix, item.value) for suffix in "SN")
                if item.kind != "SM" or item.value not in (400, 401):
                    self.used.add(item)
        for _, op, args in self.code:
            if op == "CJ" and args[0] not in self.pointers:
                raise ValueError(f"정의되지 않은 분기점입니다. {args[0]}")

    def location(self, pc):
        offset = self.code[pc][0]
        if self.binary:
            return f"스텝 {offset}"
        return str(self.source.count("\n", 0, offset) + 1) + "행"
