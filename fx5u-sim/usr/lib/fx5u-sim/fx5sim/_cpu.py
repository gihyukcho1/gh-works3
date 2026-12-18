"""Transactional scan of the subset produced by GX Monitor F7."""
import operator
import threading
from array import array
from copy import copy

from ._axis import Axis, SCAN_MS
from ._compiler import _LIMITS
from ._encoder import Operand
from ._program import MOTION, check_address


_COMPARE = {"=": operator.eq, "<>": operator.ne, ">": operator.gt, "<": operator.lt, ">=": operator.ge, "<=": operator.le}
_MATH = {"+": operator.add, "-": operator.sub, "WAND": operator.and_, "WOR": operator.or_, "WXOR": operator.xor}
_COILS = ("TC", "STC", "CC")


def _signed(value):
    return value - 65536 if value >= 32768 else value


def _pair(words, index, value):
    words[index] = value & 65535
    words[index + 1] = (value >> 16) & 65535


class CPU:
    def __init__(self, program, profile):
        self.lock = threading.RLock()
        self.reset(program, profile)

    def reset(self, program, profile):
        with self.lock:
            self.program, self.profile = program, profile
            self.scans = 0
            self.fault = ""
            self.memory = {kind: array("H", [0]) * size for kind, size in _LIMITS.items()}
            self.memory["SM"][400] = 1
            self.edges = set()
            self.remainders = {}
            self.axes = {n: Axis(settings) for n, settings in profile.axes.items()}
            for n, axis in self.axes.items():
                base = 5516 + 40 * (n - 1)
                words = self.memory["SD"]
                _pair(words, base, axis.settings.maximum)
                _pair(words, base + 2, axis.settings.bias)
                words[base + 4] = axis.settings.acceleration
                words[base + 5] = axis.settings.deceleration

    def read(self, item):
        with self.lock:
            check_address(item)
            return self.memory[item.kind][item.value]

    def write(self, item, value):
        with self.lock:
            check_address(item)
            if item.kind not in ("X", "Y", "M", "B", "L", "D", "W", "R"):
                raise ValueError(f"{item} · 내부 상태는 직접 바꿀 수 없습니다.")
            if type(value) is not int or not (0 <= value <= 1 if item.bit else -32768 <= value <= 65535):
                raise ValueError("비트에는 0/1, 워드에는 -32768~65535를 입력하세요.")
            self._put(item, value)

    def _value(self, item):
        return item.value & 65535 if item.constant else self.memory[item.kind][item.value]

    def _put(self, item, value):
        self.memory[item.kind][item.value] = value & 65535

    def _coil(self, coil, on, preset):
        kind, index = coil.kind, coil.value
        contact = self.memory[kind[:-1] + "S"]
        count = self.memory[kind[:-1] + "N"]
        last = self._value(coil)
        self._put(coil, on)
        if preset is None or kind == "TC" and not on:
            contact[index] = count[index] = 0
            self.remainders[coil] = 0
            return
        if kind == "CC":
            if on and not last and not contact[index]:
                limit = max(1, self._value(preset))
                count[index] += 1
                contact[index] = count[index] >= limit
            return
        if not on or kind == "STC" and contact[index]:
            return
        limit = self._value(preset)
        if not 1 <= limit <= 32767:
            raise ValueError(f"{coil} 설정값은 1~32767이어야 합니다.")
        if count[index] < limit:
            if coil not in self.remainders:
                self.remainders[coil] = 0
            ticks, self.remainders[coil] = divmod(self.remainders[coil] + SCAN_MS, 100)
            count[index] += ticks
        contact[index] = count[index] >= limit

    def _motion_value(self, item, wide, speed):
        if item.constant:
            return item.value
        value = self._value(item)
        if not wide:
            return value if speed else _signed(value)
        value |= self.memory[item.kind][item.value + 1] << 16
        return value - 4294967296 if value >= 2147483648 else value

    def _publish(self, number, axis):
        i = number - 1
        words, bits = self.memory["SD"], self.memory["SM"]
        _pair(words, 5500 + 40 * i, axis.position)
        _pair(words, 5502 + 40 * i, axis.position)
        _pair(words, 5504 + 40 * i, round(axis.speed))
        if not axis.moving and axis.owner is not None:
            flag = axis.flag
            self.memory[flag.kind][flag.value + int(axis.stopping)] = 1
            if axis.stopping and axis.owner not in self.edges:
                axis.owner = None
        bits[5500 + i] = axis.owner is not None
        bits[5516 + i] = axis.moving and not axis.wait_ms
        self._completion()

    def _completion(self):
        finished = [a for a in self.axes.values() if a.owner is not None and not a.moving]
        self.memory["SM"][8029] = any(not a.stopping for a in finished)
        self.memory["SM"][8329] = self.busy_error or any(a.stopping for a in finished)

    def _motion(self, pc, op, args, on):
        position, velocity, number, flag = args[:4]
        axis = self.axes[number.value]
        rising = on and pc not in self.edges
        if not on:
            self.edges.discard(pc)
            if axis.owner == pc and (not axis.stopping or not axis.moving):
                axis.release()
                self._publish(number.value, axis)
        elif rising and axis.owner is not None:
            # A busy-axis request fails independently. The first command continues.
            self.edges.add(pc)
            self.memory[flag.kind][flag.value] = 0
            self.memory[flag.kind][flag.value + 1] = 1
            self.busy_error = True
            self._completion()
        elif rising or axis.owner == pc and axis.moving and not axis.stopping:
            wide = op.startswith("DD")
            target = self._motion_value(position, wide, False)
            if op.endswith("I"):
                target += axis.position if rising else axis.origin
            speed = self._motion_value(velocity, wide, True)
            if rising:
                axis.start(target, speed, pc, flag)
                self.edges.add(pc)
                self.memory[flag.kind][flag.value] = self.memory[flag.kind][flag.value + 1] = 0
            else:
                axis.change(target, speed)
            self._publish(number.value, axis)
        if len(args) == 5:
            self._put(args[4], on)

    def step(self):
        with self.lock:
            if self.fault:
                raise ValueError(self.fault)
            for number in self.program.axes:
                if self.axes[number].settings.mode == 0:
                    raise ValueError(f"{number}축 미사용 · 펄스 출력 모드를 지정한 .gxparam을 여세요.")
            before = self.memory, self.edges, self.remainders, self.axes
            self.memory = {kind: data[:] for kind, data in self.memory.items()}
            self.edges = self.edges.copy()
            self.remainders = self.remainders.copy()
            self.axes = {number: copy(axis) for number, axis in self.axes.items()}
            self.pc = 0
            try:
                self._execute()
            except (ValueError, IndexError) as error:
                self.memory, self.edges, self.remainders, self.axes = before
                reason = "명령 스택 또는 피연산자가 올바르지 않습니다." if isinstance(error, IndexError) else str(error)
                self.fault = f"{self.program.location(self.pc)} · {reason}"
                raise ValueError(self.fault) from error
            self.scans += 1
            self.memory["SD"][420] = self.scans & 65535

    def _execute(self):
        self.memory["SM"][402] = self.scans == 0
        self.memory["SM"][403] = self.scans != 0
        self.busy_error = False
        self._completion()
        for number, axis in self.axes.items():
            if axis.moving:
                axis.advance(SCAN_MS)
                self._publish(number, axis)
        stack = []
        for _ in range(100000):
            _, op, args = self.program.code[self.pc]
            if op == "END":
                if stack:
                    raise ValueError("END에서 처리되지 않은 조건이 남았습니다.")
                return
            if op == "P":
                self.pc += 1
                continue
            if op in ("LD", "LDI"):
                stack.append(bool(self._value(args[0])) ^ (op == "LDI"))
            elif op in ("AND", "ANI", "OR", "ORI"):
                bit = bool(self._value(args[0])) ^ (op in ("ANI", "ORI"))
                stack[-1] = stack[-1] and bit if op in ("AND", "ANI") else stack[-1] or bit
            elif op == "INV":
                stack[-1] = not stack[-1]
            elif op in ("ANB", "ORB"):
                other = stack.pop()
                stack[-1] = stack[-1] and other if op == "ANB" else stack[-1] or other
            elif op in _COMPARE:
                stack.append(_COMPARE[op](_signed(self._value(args[0])), _signed(self._value(args[1]))))
            elif op == "CJ":
                if stack.pop():
                    self.pc = self.program.pointers[args[0]]
                    continue
            elif op in _MATH or op == "MOV":
                if stack.pop():
                    value = self._value(args[0])
                    if op != "MOV":
                        value = _MATH[op](value, self._value(args[1]))
                    self._put(args[-1], value)
            elif op in MOTION:
                self._motion(self.pc, op, args, stack.pop())
            elif op in ("OUT", "SET", "RST", "PLS", "PLF"):
                on = stack.pop()
                item = args[0]
                if item.kind in _COILS:
                    if op == "OUT":
                        self._coil(item, on, args[1])
                    elif on:
                        self._coil(item, False, None)
                elif op == "OUT":
                    self._put(item, on)
                elif op in ("SET", "RST"):
                    if on:
                        self._put(item, op == "SET")
                else:
                    previous = self.pc in self.edges
                    self._put(item, on and not previous if op == "PLS" else previous and not on)
                    if on:
                        self.edges.add(self.pc)
                    else:
                        self.edges.discard(self.pc)
            else:
                raise ValueError(f"미지원 명령입니다. {op}")
            self.pc += 1
        raise ValueError("한 스캔에서 명령 100,000개를 초과했습니다. 반복 조건을 확인하세요.")
