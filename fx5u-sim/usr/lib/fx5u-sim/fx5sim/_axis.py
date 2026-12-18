"""FX5U pulse-unit positioning. No plant, feedback loop or physical I/O."""
import json
import math
from pathlib import Path
from typing import NamedTuple


class _Settings(NamedTuple):
    mode: int
    maximum: int
    bias: int
    acceleration: int
    deceleration: int


def _unique(pairs):
    contents = dict(pairs)
    if len(contents) != len(pairs):
        raise ValueError("축 설정 파일에 같은 키가 두 번 있습니다.")
    return contents


class Profile:
    def __init__(self, path):
        self.path = path
        data = json.loads(Path(__file__).with_name("axis.json").read_text(encoding="utf-8"))
        keys = (1101, 1205, 1209, 1213, 1217)
        allowed = {str(n + i) for n in keys for i in range(4)}
        if path is not None:
            doc = json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
            if not isinstance(doc, dict) or set(doc) != {"format", "changes"} or doc["format"] != "GX Monitor FX5UCPU 1.002C / 1" or not isinstance(doc["changes"], list):
                raise ValueError("GX Monitor의 FX5UCPU .gxparam 파일을 선택하세요.")
            seen = set()
            for record in doc["changes"]:
                if not isinstance(record, list) or len(record) != 3 or not all(isinstance(s, str) for s in record):
                    raise ValueError("축 설정 항목의 형식이 잘못되었습니다.")
                page, key, value = record
                if page != "HighSpeedIO21001" or key not in allowed:
                    raise ValueError(f"{page} / {key} · 펄스 출력 모드, 최고·바이어스 속도와 가감속 시간만 지원합니다.")
                if key in seen or not value.isascii() or not value.isdecimal():
                    raise ValueError(f"중복되거나 잘못된 축 설정입니다. {key}")
                seen.add(key)
                data[key] = value
        self.axes = {}
        for i in range(4):
            cfg = _Settings(*(int(data[str(key + i)]) for key in keys))
            if (data[str(1117 + i)], data[str(1129 + i)]) != ("0", "1"):
                raise ValueError("모터 단위와 배율 1인 프로파일만 지원합니다.")
            if cfg.mode not in (0, 1, 2) or cfg.mode == 2 and i >= 2:
                raise ValueError(f"{i + 1}축의 펄스 출력 모드를 확인하세요. CW/CCW는 1~2축 전용입니다.")
            if not 1 <= cfg.maximum <= 200000 or not 0 <= cfg.bias <= cfg.maximum:
                raise ValueError(f"{i + 1}축의 최고 속도는 1~200000 pps, 바이어스는 0~최고 속도입니다.")
            if not 0 <= cfg.acceleration <= 32767 or not 0 <= cfg.deceleration <= 32767:
                raise ValueError(f"{i + 1}축의 가감속 시간은 0~32767 ms입니다.")
            self.axes[i + 1] = cfg
        for axis in (1, 2):
            if self.axes[axis].mode == 2 and self.axes[axis + 2].mode:
                raise ValueError(f"{axis}축 CW/CCW 출력과 {axis + 2}축의 펄스 출력이 겹칩니다.")


SCAN_MS = 10


class Axis:
    def __init__(self, settings):
        self.settings = settings
        self.origin = self.position = self.target = 0
        self.speed = self.requested = self.limit = 0
        self.owner = self.flag = None
        self.moving = self.stopping = False
        self.wait_ms = 0
        self.state = "대기" if settings.mode else "미사용"
        span = settings.maximum - settings.bias
        self.up = settings.acceleration / (1000 * span) if span else 0
        self.down = settings.deceleration / (1000 * span) if span else 0

    def _command(self, target, speed):
        if not -2147483648 <= target <= 2147483647:
            raise ValueError("위치결정 목표가 32비트 부호 범위를 벗어났습니다.")
        if abs(target - self.origin) > 2147483647:
            raise ValueError("한 번의 위치결정 명령은 2,147,483,647펄스까지 지원합니다.")
        if not 1 <= speed <= 200000:
            raise ValueError("지령 속도는 1~200000 pps 범위여야 합니다.")
        self.target, self.requested = target, speed
        self.limit = min(self.settings.maximum, max(self.settings.bias, speed))

    def start(self, target, speed, pc, flag):
        self.origin = self.position
        self._command(target, speed)
        self.owner, self.flag = pc, flag
        self.stopping = self.reversing = self.reversed = False
        self.moving = True
        self._launch()

    def _launch(self):
        self.exact = self.position
        self.direction = 1 if self.target >= self.position else -1
        self.speed = self.settings.bias
        self._plan()

    def _plan(self):
        # Retain the fractional pulse and velocity when a D register changes mid-move.
        self.anchor = self.exact
        self.length = (self.target - self.anchor) * self.direction
        self.elapsed_ms = 0
        self.initial = self.speed
        bias = self.settings.bias
        braking = (self.speed**2 - bias**2) * self.down / 2
        if self.length < 0 or self.length + 1e-6 < braking:
            self.reversing = self.reversed = True
            self._brake()
            return
        self.peak = self.limit
        if self.up + self.down and self.limit > self.initial:
            squared = (2 * self.length + self.initial**2 * self.up + bias**2 * self.down) / (self.up + self.down)
            self.peak = min(self.limit, math.sqrt(squared))
        ramp = self.up if self.peak > self.initial else self.down
        self.rise = abs(self.peak - self.initial) * ramp
        self.fall = (self.peak - bias) * self.down
        ramps = ((self.peak + self.initial) * self.rise + (self.peak + bias) * self.fall) / 2
        self.flat = max(0, self.length - ramps) / self.peak if self.length else 0
        self.advance(0)

    def change(self, target, speed):
        if target == self.target and speed == self.requested:
            return
        if speed == 0:
            self.requested = self.limit = 0
            self.release()
            return
        if self.reversed and target != self.target:
            raise ValueError("방향 반전 후에는 명령을 다시 기동해야 목표를 변경할 수 있습니다.")
        self._command(target, speed)
        if not self.reversing and not self.wait_ms:
            self._plan()

    def _brake(self):
        self.anchor = self.exact
        self.elapsed_ms = self.rise = self.flat = 0
        self.peak = self.speed
        bias = self.settings.bias
        self.fall = max(0, self.speed - bias) * self.down
        self.length = (self.speed + bias) * self.fall / 2
        self.advance(0)

    def release(self):
        if not self.moving:
            self.owner = None
            return
        self.stopping = True
        self.reversing = False
        self.wait_ms = 0
        self._brake()

    def _travel(self, distance):
        self.exact = self.anchor + self.direction * distance
        # Only whole pulses reach the address registers, in either direction.
        self.position = math.floor(self.exact + 1e-9) if self.direction > 0 else math.ceil(self.exact - 1e-9)

    def advance(self, milliseconds):
        if self.wait_ms:
            self.wait_ms -= milliseconds
            if self.wait_ms > 0:
                return
            milliseconds = -self.wait_ms
            self.wait_ms = 0
            self._launch()
            if not self.moving:
                return
        self.elapsed_ms += milliseconds
        t = self.elapsed_ms / 1000
        remaining = self.rise + self.flat + self.fall - t
        bias = self.settings.bias
        if remaining <= 1e-10:
            self.speed = 0
            if self.stopping or self.reversing:
                self._travel(self.length)
                if self.reversing:
                    self.state = "방향 전환 대기"
                    self.reversing = False
                    self.wait_ms = SCAN_MS + 1 + remaining * 1000
                    return
                self.state = "중단" if self.requested else "속도 0 · 중단"
            else:
                self.position = self.target
                self.state = "완료"
            self.moving = False
            return
        if t < self.rise:
            self.state = "가속" if self.peak > self.initial else "감속"
            self.speed = self.initial + (self.peak - self.initial) * t / self.rise
            distance = (self.initial + self.speed) * t / 2
        elif t < self.rise + self.flat:
            self.state = "정속"
            self.speed = self.peak
            distance = self.rise * (self.initial - self.peak) / 2 + self.elapsed_ms * self.peak / 1000
        else:
            self.state = "정지 중" if self.stopping else "감속"
            self.speed = bias + (self.peak - bias) * remaining / self.fall
            distance = self.length - (bias + self.speed) * remaining / 2
        self._travel(distance)
