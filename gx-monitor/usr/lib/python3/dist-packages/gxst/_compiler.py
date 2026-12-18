"""Compile a GX ST body using direct FX5U devices only."""
import re

from ._encoder import Operand, device, encode
from ._parser import STError, parse


# Device counts from the 1.002C FX5UCPU profile. No temporary D/M allocation.
_LIMITS = {"X": 1024, "Y": 1024, "M": 7680, "L": 7680, "SM": 10000, "D": 8000, "SD": 12000, "R": 32768, "W": 512, "SW": 512, "B": 256, "SB": 256, "TS": 512, "TC": 512, "TN": 512, "CS": 256, "CC": 256, "CN": 256, "STS": 16, "STC": 16, "STN": 16}
_COMPARISONS = ("Compare Exp", "Equality Exp")
_LOGIC = {"And Exp": ("AND", "ANI", "ANB"), "Or Exp": ("OR", "ORI", "ORB")}


def _integer(node, text):
    try:
        value = int(text)
    except ValueError as error:
        raise STError(node.offset, "INT 상수의 숫자를 확인하세요.") from error
    if not -32768 <= value <= 32767:
        raise STError(node.offset, f"INT 범위 초과 · {value}")
    return Operand("K", value)


def _atom(node):
    text = node.text.upper()
    if node.kind in ("TRUE", "FALSE"):
        return Operand("SM", 400 if node.kind == "TRUE" else 401)
    if node.kind == "Bool Literal" and node.parts[1].text.upper() in ("TRUE", "FALSE", "1", "0"):
        return Operand("SM", 400 if node.parts[1].text.upper() in ("TRUE", "1") else 401)
    if node.kind in ("Integer Literal", "Bit String Literal") and node.parts[0].text.upper() in ("+", "INT#", "WORD#"):
        return _atom(node.parts[1])
    if node.kind in ("Unary Exp", "Signed Integer", "Signed Constant") and node.parts[0].kind in ("-", "+"):
        operand = node.parts[1]
        if operand.kind in ("IntLiteral", "DecLiteral"):
            return _integer(node, node.parts[0].text + operand.text.replace("_", ""))
    if node.kind in ("IntLiteral", "DecLiteral"):
        return _integer(node, text.replace("_", ""))
    if node.kind in ("HexInt", "OctalInt", "BinaryInt"):
        base, digits = text.split("#")
        value = int(digits.replace("_", ""), int(base))
        if value > 65535:
            raise STError(node.offset, "16비트 리터럴 범위 초과")
        return Operand("H", value)
    if node.kind != "Identifier":
        raise STError(node.offset, f"단일 비트 또는 16비트 피연산자가 필요합니다. 현재 형식 · {node.kind}")
    if re.fullmatch(r"K[+-]?[0-9]+", text):
        return _integer(node, text[1:])
    if re.fullmatch(r"H[0-9A-F]{1,4}", text):
        return Operand("H", int(text[1:], 16))
    try:
        arg = device(text)
    except ValueError as error:
        raise STError(node.offset, str(error)) from error
    if arg.kind in ("TC", "CC", "STC"):
        raise STError(node.offset, "코일은 접점으로 읽을 수 없습니다. TS, CS, STS를 사용하세요.")
    if arg.value >= _LIMITS[arg.kind]:
        raise STError(node.offset, f"{text} · FX5UCPU 기본 프로파일 범위를 벗어났습니다.")
    return arg


def _word(node):
    arg = _atom(node)
    if arg.bit:
        raise STError(node.offset, "16비트 값이 필요한 위치에 비트가 사용되었습니다.")
    return arg


def _bit(node):
    if node.kind in ("IntLiteral", "DecLiteral") and node.text in ("0", "1"):
        return Operand("SM", 400 if node.text == "1" else 401)
    arg = _atom(node)
    if not arg.bit:
        raise STError(node.offset, "BOOL 값이 필요한 위치에 워드가 사용되었습니다.")
    return arg


def _flatten(node, kind):
    pending = [node]
    while pending:
        current = pending.pop()
        if current.kind == kind:
            pending.extend([current.parts[-1], current.parts[0]])
        else:
            yield current


class _Builder:
    def __init__(self):
        self.code = []
        self.pointers = 0
        self.loops = []
        self.counters = set()
        self.exit_point = None

    def emit(self, node, op, *args):
        self.code.append((node.offset, op, args))

    def pointer(self, node):
        if self.pointers >= 2048:
            raise STError(node.offset, "FX5U 기본 포인터 범위를 초과했습니다.")
        result = Operand("P", self.pointers)
        self.pointers += 1
        return result

    def jump(self, node, target):
        self.emit(node, "LD", Operand("SM", 400))
        self.emit(node, "CJ", target)

    def condition(self, node, depth):
        if depth > 8:
            raise STError(node.offset, "조건식을 더 작은 식으로 나누세요.")
        if node.kind == "Unary Exp" and node.parts[0].kind == "NOT":
            self.condition(node.parts[1], depth)
            self.emit(node, "INV")
        elif node.kind in _LOGIC:
            op, inverse, combine = _LOGIC[node.kind]
            terms = iter(_flatten(node, node.kind))
            self.condition(next(terms), depth)
            for term in terms:
                if term.kind == "Unary Exp" and term.parts[0].kind == "NOT" and not term.parts[1].parts:
                    self.emit(term, inverse, _bit(term.parts[1]))
                elif not term.parts:
                    self.emit(term, op, _bit(term))
                else:
                    self.condition(term, depth + 1)
                    self.emit(term, combine)
        elif node.kind in _COMPARISONS or node.kind == "Xor Exp":
            left, op, right = node.parts
            a, b = _atom(left), _atom(right)
            if a.bit and not b.bit:
                b = _bit(right)
            elif b.bit and not a.bit:
                a = _bit(left)
            if a.bit and b.bit and op.kind in ("XOR", "<>", "="):
                self.emit(node, "LD", a)
                self.emit(node, "OR", b)
                self.emit(node, "LD", a)
                self.emit(node, "AND", b)
                self.emit(node, "INV")
                self.emit(node, "ANB")
                if op.kind == "=":
                    self.emit(node, "INV")
            elif not a.bit and not b.bit and op.kind != "XOR":
                self.emit(node, op.kind, a, b)
            else:
                raise STError(op.offset, "비교하는 두 값의 자료형과 연산자를 확인하세요.")
        else:
            self.emit(node, "LD", _bit(node))

    def assignment(self, node):
        left, _, right = node.parts
        dest = _atom(left)
        if left.kind != "Identifier" or dest.kind not in ("M", "Y", "L", "B", "D", "R", "W"):
            raise STError(left.offset, f"{left.text} · 대입 대상은 M/Y/L/B 또는 D/R/W만 지원합니다.")
        if dest in self.counters:
            raise STError(left.offset, f"반복 중인 FOR 변수 {dest}에 다시 대입할 수 없습니다.")
        if dest.bit:
            self.condition(right, 1)
            self.emit(left, "OUT", dest)
            return
        self.emit(left, "LD", Operand("SM", 400))
        if right.kind in ("Add Exp", "And Exp", "Or Exp", "Xor Exp"):
            a, op, b = right.parts
            opcode = op.kind if right.kind == "Add Exp" else {"AND": "WAND", "&": "WAND", "OR": "WOR", "XOR": "WXOR"}[op.kind]
            self.emit(right, opcode, _word(a), _word(b), dest)
        elif right.kind == "Unary Exp" and right.parts[0].kind == "NOT":
            self.emit(right, "WXOR", _word(right.parts[1]), Operand("H", 65535), dest)
        elif right.kind == "Unary Exp" and right.parts[0].kind == "-" and right.parts[1].kind == "Identifier":
            self.emit(right, "-", Operand("K", 0), _word(right.parts[1]), dest)
        elif right.kind == "Mult Exp":
            raise STError(right.offset, "곱셈·나눗셈·MOD는 추가 워드 할당이 필요해 빌드할 수 없습니다.")
        else:
            self.emit(right, "MOV", _word(right), dest)

    def call(self, node):
        name, arguments = node.parts
        op = name.text.upper()
        if op not in ("SET", "RST", "PLS", "PLF", "OUT_T", "OUT_C"):
            raise STError(node.offset, f"지원하지 않는 함수 또는 FB입니다. {name.text}")
        timer = op in ("OUT_T", "OUT_C")
        args = list(_flatten(arguments.parts[1], "Expression List")) if len(arguments.parts) == 3 else []
        if len(args) != (3 if timer else 2) or any(arg.kind == "Param Assignment" for arg in args):
            raise STError(arguments.offset, f"{op}에 필요한 인수를 순서대로 지정하세요.")
        self.condition(args[0], 1)
        raw = args[1].text.upper()
        coil = re.fullmatch(r"(T|ST|C)C?([0-9]+)", raw)
        if coil:
            try:
                target = device(coil[1] + "C" + coil[2])
            except ValueError as error:
                raise STError(args[1].offset, f"잘못된 코일 주소입니다. {raw}") from error
            if target.value >= _LIMITS[target.kind]:
                raise STError(args[1].offset, f"{raw} · FX5UCPU 기본 프로파일 범위를 벗어났습니다.")
        else:
            target = _atom(args[1])
        if timer:
            if target.kind not in (("TC", "STC") if op == "OUT_T" else ("CC",)):
                raise STError(args[1].offset, f"{op}의 코일 주소를 확인하세요.")
            preset = _word(args[2])
            if preset.kind not in ("K", "D", "R", "W", "SD", "SW") or preset.kind == "K" and preset.value < 1:
                raise STError(args[2].offset, "설정값에는 1~32767 또는 16비트 워드 주소가 필요합니다.")
            self.emit(node, "OUT", target, preset)
            return
        if target.kind not in ("M", "Y", "L", "B") and not (op == "RST" and coil):
            raise STError(args[1].offset, f"{op}의 출력 주소를 확인하세요.")
        self.emit(node, op, target)

    def if_block(self, node):
        done = self.pointer(node)
        while node.kind in ("If Statement", "Else If Statement"):
            condition, block, rest = node.parts[1], node.parts[3], node.parts[4]
            skip = self.pointer(node) if rest.parts else done
            self.condition(condition, 1)
            self.emit(condition, "INV")
            self.emit(condition, "CJ", skip)
            self.block(block)
            if rest.parts:
                self.jump(node, done)
                self.emit(node, "P", skip)
            node = rest
        if node.parts:
            self.block(node.parts[1])
        self.emit(node, "P", done)

    def case_block(self, node):
        selector, choices, other = node.parts[1], node.parts[3], node.parts[4]
        variable = _word(selector)
        done = self.pointer(node)
        intervals = []
        for choice in _flatten(choices, "Case Element List"):
            skip = self.pointer(choice)
            for i, test in enumerate(_flatten(choice.parts[0], "Case List")):
                bounds = test.parts[::2] if test.kind == "Case" else [test]
                lo, hi = _word(bounds[0]), _word(bounds[-1])
                if lo.value > hi.value or any(a <= hi.value and b >= lo.value for a, b in intervals):
                    raise STError(test.offset, "CASE 범위가 겹치거나 역순입니다.")
                intervals.append((lo.value, hi.value))
                if len(bounds) == 1:
                    self.emit(test, "=", variable, lo)
                else:
                    self.emit(test, ">=", variable, lo)
                    self.emit(test, "<=", variable, hi)
                    self.emit(test, "ANB")
                if i:
                    self.emit(test, "ORB")
            self.emit(choice, "INV")
            self.emit(choice, "CJ", skip)
            self.block(choice.parts[2])
            self.jump(choice, done)
            self.emit(choice, "P", skip)
        if other.parts:
            self.block(other.parts[1])
        self.emit(node, "P", done)

    def loop(self, node):
        entry, done = self.pointer(node), self.pointer(node)
        again = entry if node.kind == "While Statement" else self.pointer(node)
        self.loops.append((again, done))
        if node.kind == "For Statement":
            spec = node.parts[1].parts
            init = spec[0]
            variable = _word(init.parts[0])
            limit = _word(spec[2])
            step = _word(spec[4]) if len(spec) == 5 else Operand("K", 1)
            if limit.kind != "K" or step.kind != "K" or not step.value:
                raise STError(spec[2].offset, "FOR의 TO와 BY에는 정수 상수가 필요하며 BY는 0일 수 없습니다.")
            if not -32768 <= limit.value + step.value <= 32767:
                raise STError(spec[2].offset, "FOR 종료 시 INT 범위를 벗어날 수 있습니다.")
            self.assignment(init)
            self.counters.add(variable)
            self.emit(node, "P", entry)
            self.emit(node, ">" if step.value > 0 else "<", variable, limit)
            self.emit(node, "CJ", done)
            self.block(node.parts[3])
            self.emit(node, "P", again)
            self.emit(node, "LD", Operand("SM", 400))
            self.emit(node, "+", variable, step, variable)
            self.jump(node, entry)
            self.counters.remove(variable)
        elif node.kind == "While Statement":
            self.emit(node, "P", entry)
            self.condition(node.parts[1], 1)
            self.emit(node, "INV")
            self.emit(node, "CJ", done)
            self.block(node.parts[3])
            self.jump(node, entry)
        else:
            self.emit(node, "P", entry)
            self.block(node.parts[1])
            self.emit(node, "P", again)
            self.condition(node.parts[3], 1)
            self.emit(node, "INV")
            self.emit(node, "CJ", entry)
        self.loops.pop()
        self.emit(node, "P", done)

    def block(self, body):
        for node in body.parts:
            match node.kind:
                case "Assignment":
                    self.assignment(node)
                case "Function Block Call":
                    self.call(node)
                case "If Statement":
                    self.if_block(node)
                case "Case Statement":
                    self.case_block(node)
                case "For Statement" | "While Statement" | "Repeat Statement":
                    self.loop(node)
                case "EXIT" | "CONTINUE":
                    if not self.loops:
                        raise STError(node.offset, f"{node.kind}는 반복문 안에서만 쓸 수 있습니다.")
                    again, done = self.loops[-1]
                    self.jump(node, done if node.kind == "EXIT" else again)
                case "RETURN":
                    if self.exit_point is None:
                        self.exit_point = self.pointer(node)
                    self.jump(node, self.exit_point)
                case "Empty Statement":
                    continue
                case _:
                    raise STError(node.offset, f"구문 분석은 가능하지만 FX5 코드 생성은 지원하지 않습니다. {node.kind}")


def compile_source(source, labels):
    root = parse(source)
    pending = [root]
    while pending:
        node = pending.pop()
        if node.kind == "Identifier" and node.text.upper() in labels:
            bound = labels[node.text.upper()]
            if bound is None:
                raise STError(node.offset, f"{node.text} · 단일 고정 주소가 있는 전역 BOOL/INT 라벨만 빌드할 수 있습니다.")
            node.text = bound
        pending.extend(reversed(node.parts))
    builder = _Builder()
    try:
        builder.block(root)
    except RecursionError as error:
        raise STError(root.offset, "문장 중첩이 너무 깊습니다.") from error
    if not builder.code:
        raise STError(0, "빌드할 ST 문장이 없습니다.")
    if builder.exit_point is not None:
        builder.emit(root, "P", builder.exit_point)
    builder.emit(root, "END")
    return encode(builder.code)
