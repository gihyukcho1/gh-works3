"""Local GX Works3 parameter drafts. No access to the PLC transport."""
import json
import re
import zlib
from decimal import Decimal, localcontext
from ipaddress import IPv4Address
from pathlib import Path

from gxst import parameter_records

from . import _pid


FORMAT = "GX Monitor FX5UCPU 1.002C / 1"
POSITION = "HighSpeedIO21001"
# JY997D56301-G, section 4.2. Axis blocks are 40 SD words apart.
_AXIS_DEVICES = {
    str(1205 + offset * 4 + axis): f"SD{base + axis * 40}" + (":DINT" if offset < 2 else "")
    for offset, base in enumerate((5516, 5518, 5520, 5521)) for axis in range(4)
}
AXIS_SPEEDS = frozenset(addr for addr in _AXIS_DEVICES.values() if addr.endswith(":DINT"))


def _numeric(text):
    if len(text) > 32 or not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", text):
        raise ValueError("숫자를 입력하세요.")
    return Decimal(text)


def _servo_value(field, text):
    if field["type"] == "Hex":
        digits = len(field["initial"])
        if len(text) != digits or not re.fullmatch("[0-9A-Fa-f]+", text):
            raise ValueError(f"{digits}자리 16진수를 입력하세요.")
        if not any(int(low, 16) <= int(text, 16) <= int(high, 16) for low, high in field["limits"]):
            raise ValueError("16진수 설정 범위를 벗어났습니다.")
        return
    value = _numeric(text)
    places = max(-Decimal(v).as_tuple().exponent for pair in field["limits"] for v in pair)
    if len(text.partition(".")[2].rstrip("0")) > places:
        raise ValueError(f"소수점 이하 {places}자리까지 입력하세요.")
    if not any(Decimal(low) <= value <= Decimal(high) for low, high in field["limits"]):
        raise ValueError("앰프의 설정 범위를 벗어났습니다.")


def check_value(field, text):
    if not isinstance(text, str) or "\0" in text or "\n" in text or "\r" in text:
        raise ValueError("하나의 문자열 값이 필요합니다.")
    if field["locked"]:
        raise ValueError("읽기 전용 항목입니다.")
    if text == field["initial"] and "conditional" not in field:
        return
    kind = field["type"]
    if kind in ("Hex", "Dec"):
        _servo_value(field, text)
    elif kind.startswith("Combo"):
        if text not in field["choices"]:
            raise ValueError("목록에 있는 설정을 선택하세요.")
    elif kind == "PIDAddress":
        _pid.address(text, field["limits"])
    elif kind == "PIDNumber" and text == "":
        return
    elif kind in ("Integer", "UInteger", "TimeSpan", "PIDNumber"):
        low, high, step = field["limits"]
        factor = field["scale"]
        value = _numeric(text)
        with localcontext() as context:
            context.prec = len(text) + len(str(factor))
            value *= factor
        if not low <= value <= high or value != value.to_integral_value():
            raise ValueError(f"{Decimal(low) / factor} ~ {Decimal(high) / factor} 범위로 입력하세요.")
        if step and value % step:
            raise ValueError(f"설정 단위는 {Decimal(step) / factor}입니다.")
    elif kind == "IPAdress":
        try:
            IPv4Address(text)
        except ValueError as error:
            raise ValueError("IPv4 형식으로 입력하세요.") from error
    elif kind == "Device":
        if not re.fullmatch(r"X[01]?[0-7]", text.upper()):
            raise ValueError("RUN 접점은 X0 ~ X17 범위의 8진수 주소입니다.")
    elif kind == "String":
        if "devices" in field:
            match = re.fullmatch(r"([A-Z]+)([0-9]{1,6})", text.upper())
            for device, low, high, octal in field["devices"]:
                if match and match[1] == device and low <= int(match[2]) <= high and (not octal or re.fullmatch("[0-7]+", match[2])):
                    return
            raise ValueError("허용 주소  ·  " + ", ".join(f"{name}{low} ~ {name}{high}" for name, low, high, octal in field["devices"]))
        low, high, restriction = field["limits"]
        if not low <= len(text) <= high:
            raise ValueError(f"문자 길이는 {low} ~ {high}자입니다.")
        if restriction == "szFileNameExcludeChar" and re.search(r'[\\/:*?"<>|]', text):
            raise ValueError("파일명에 허용되지 않는 문자가 있습니다.")
    else:
        raise ValueError(f"편집을 지원하지 않는 형식입니다. {kind}")


def _source_value(field, parts):
    kind = field["type"]
    if kind == "String" and parts and len(parts[0]) == 4:
        length = int.from_bytes(parts[0], "little")
        if length == 0 and len(parts) == 1:
            return ""
        if len(parts) == 2 and len(parts[1]) == length * 2:
            return parts[1].decode("utf-16-le")
    widths = {"ComboBool": 1, "ComboUInt": 4, "UInteger": 4, "Integer": 4, "IPAdress": 4, "TimeSpan": 8}
    if kind not in widths or len(parts) != 1 or len(parts[0]) != widths[kind]:
        raise ValueError(f"{field['name']} 값이 이 설치본의 GX3 형식과 다릅니다.")
    value = int.from_bytes(parts[0], "little", signed=kind == "Integer")
    if kind == "IPAdress":
        return str(IPv4Address(value)) if value else ""
    return format(Decimal(value) / field["scale"], "f")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"중복 키가 있습니다. {key}")
        result[key] = value
    return result


class Parameters:
    def __init__(self):
        raw = Path("/usr/share/gx-monitor/parameters.z").read_bytes()
        catalog = json.loads(zlib.decompress(raw))
        self.cpu = catalog["FX5UCPU"]
        self.cpu["PID"] = _pid.page()
        self.servo = catalog["servo"]
        self.pages = self.cpu | self.servo
        self.changes = {}
        self.saved = {}
        self.applied = {}

    @property
    def modified(self):
        return self.changes != self.saved

    def value(self, page, key):
        if (page, key) in self.changes:
            return self.changes[page, key]
        return self.pages[page]["fields"][key]["initial"]

    def change(self, page, key, value):
        field = self.pages[page]["fields"][key]
        if field["locked"]:
            raise ValueError(f"{field['name']} · 읽기 전용입니다.")
        if value == field["initial"]:
            self.changes.pop((page, key), None)
        else:
            self.changes[page, key] = value

    def import_table(self, data, page, keys):
        fields = {key: self.cpu[page]["fields"][key] for key in keys if not self.cpu[page]["fields"][key]["locked"]}
        records = parameter_records(data, {f["id"] for f in fields.values()})
        draft = {}
        for key, field in fields.items():
            value = _source_value(field, records[field["id"]])
            try:
                check_value(field, value)
            except ValueError as error:
                raise ValueError(f"{field['name']} · {error}") from error
            draft[key] = value
        before = self.changes.copy()
        for key, value in draft.items():
            self.change(page, key, value)
        errors = self.problems()
        if errors:
            self.changes = before
            raise ValueError(next(iter(errors.values())))
        return len(draft)

    def watch(self, page, key):
        if page == POSITION and key in _AXIS_DEVICES:
            return _AXIS_DEVICES[key]
        if page == "HighSpeedIO":
            field = self.cpu[page]["fields"][key]
            if field["group"] in (3, 4):
                pin = "X" if field["group"] == 3 else "Y"
                return f"{pin}{field['column'] - 1:o}"
        if page == "PID":
            key = key.removesuffix(".addr") + ".addr"
            text = self.value(page, key)
            if text:
                return _pid.address(text, self.cpu[page]["fields"][key]["limits"])
        return None

    def field(self, page, key):
        spec = self.pages[page]
        field = spec["fields"][key]
        if page == POSITION and 1205 <= int(key) <= 1212:
            axis = (int(key) - 1205) % 4
            if self.value(POSITION, str(1117 + axis)) in ("0", "4", "5", "6"):
                low, high, step = field["limits"]
                return dict(field, limits=[low, 200000, step], help=field["help"].splitlines()[0], conditional=True)
        if page in self.cpu and page != "PID" and key in spec["bounds"]:
            for control, option, low, high in spec["bounds"][key]:
                if self.value(page, control) == option:
                    return dict(field, limits=[low, high, field["limits"][2]], conditional=True)
        return field

    def output(self, axis):
        if self.value(POSITION, str(1101 + axis)) == "2":
            return str(axis + 2)
        return self.value(POSITION, str(1109 + axis))

    def state(self, page):
        spec = self.pages[page]
        disabled = {}
        units = {}
        for control, rules in spec["disable"].items():
            if control not in spec["fields"]:
                continue
            selected = self.value(page, control)
            for option, targets in rules:
                if selected == option:
                    disabled.update((key, control) for key in targets)
        if page in self.servo:
            return disabled, units
        if page != "PID":
            for keys, selections, targets in spec["multi"]:
                if [self.value(page, k) for k in keys] == selections:
                    disabled.update((key, keys[0]) for key in targets)
        for keys, selections, suffix, targets in spec["units"]:
            if [self.value(page, i) for i in keys] == selections:
                units.update((key, suffix) for key in targets)
        return disabled, units

    def outputs(self):
        for axis in range(4):
            key = str(1101 + axis)
            mode = self.value(POSITION, key)
            if mode == "0":
                continue
            row = 41001 + axis * 80
            line = row + (32 if mode == "2" else 0)
            yield line, axis, POSITION, key
            yield line + 16, int(self.output(axis)), POSITION, key if mode == "2" else str(1109 + axis)
            if self.value(POSITION, str(1401 + axis)) == "1":
                yield row + 64, int(self.value(POSITION, str(1413 + axis))), POSITION, None
        for channel in range(4):
            if self.value("HighSpeedIO22001", str(1101 + channel)) == "1":
                key = str(1201 + channel)
                yield 42001 + channel * 16, int(self.value("HighSpeedIO22001", key)), "HighSpeedIO22001", key

    def assignments(self, group):
        # High Speed I/O tables use 16 successive item IDs per X or Y row.
        if group == 4:
            rows = list(self.outputs())
            used = [pin for row, pin, page, key in rows if key]
            return {str(row + pin): "◇" if key is None else "!" if used.count(pin) > 1 else "●" for row, pin, page, key in rows}
        cells = {}
        for pin in range(16):
            source = str(10102 + (pin // 8) * 100 + pin % 8)
            cells[str(31001 + pin)] = self.value("InputAnswerTime", source)
            interrupt = self.value("HighSpeedIO11001", str(1101 + pin))
            if interrupt != "0":
                cells[str(32001 + (int(interrupt) - 1) % 3 * 16 + pin)] = "●"
            if interrupt == "4":
                cells[str(33001 + pin)] = "●"
        for channel in range(8):
            page = "HighSpeedIO12001"
            mode = self.value(page, str(1301 + channel))
            if self.value(page, str(1101 + channel)) == "0" or mode == "7":
                continue
            row = (41 + min(int(mode), 3)) * 1000 + 1 + channel * 16
            for pin in range(16):
                symbol = self.value(page, str(row + pin))
                if symbol == "P" and self.value(page, str(1401 + channel)) == "0":
                    continue
                if symbol == "E" and self.value(page, str(1501 + channel)) == "0":
                    continue
                if symbol:
                    cells[str(34001 + channel * 16 + pin)] = symbol
        for axis in range(4):
            if self.value("HighSpeedIO13001", str(1101 + axis)) == "1":
                pin = int(self.value("HighSpeedIO13001", str(1201 + axis)))
                cells[str(35001 + axis * 16 + pin)] = "●"

            def parameter(base):
                return int(self.value(POSITION, str(base + axis)))

            if not parameter(1101):
                continue
            row = 36001 + axis * 144
            if parameter(1301):
                cells[str(row + 16 * parameter(1309) + parameter(1305))] = "●"
            if parameter(1313):
                offset = 3 + parameter(1325) if parameter(1317) else 2
                cells[str(row + 16 * offset + parameter(1321))] = "●"
            if parameter(1401):
                cells[str(row + 80 + parameter(1421))] = "◇"
                cells[str(row + 96 + 16 * parameter(1433) + parameter(1429))] = "◇"
            for index in range(100):
                method = 210003 + axis * 100000 + index * 11
                if self.value(POSITION, str(method)) == "5":
                    cells[str(row + 128 + int(self.value(POSITION, str(method + 6))))] = "◇"
        return cells

    def check_position(self, errors):
        assigned = {}
        for row, pin, page, key in self.outputs():
            if key is None:
                continue
            name = self.cpu["HighSpeedIO"]["fields"][str(row)]["name"]
            if pin in assigned:
                errors[page, key] = f"Y{pin:o}에 {assigned[pin]} 및 {name} 출력이 중복 지정되었습니다."
            assigned[pin] = name
        for axis in range(4):
            if self.value(POSITION, str(1101 + axis)) == "0":
                continue
            maximum = str(1205 + axis)
            bias = str(1209 + axis)
            if (POSITION, maximum) in errors or (POSITION, bias) in errors:
                continue
            low, high = Decimal(self.value(POSITION, bias)), Decimal(self.value(POSITION, maximum))
            if low > high:
                errors[POSITION, bias] = f"축 {axis + 1}의 바이어스 속도가 최고속도보다 큽니다."
                continue
            for index in range(100):
                method = 210003 + axis * 100000 + index * 11
                key = str(method + 3)
                if self.value(POSITION, str(method)) in ("0", "6", "7", "10") or (POSITION, key) in errors:
                    continue
                if not low <= Decimal(self.value(POSITION, key)) <= high:
                    errors[POSITION, key] = f"축 {axis + 1} 표 {index + 1}의 지령 속도가 바이어스 속도와 최고속도 범위를 벗어났습니다."

    def problems(self):
        errors = {}
        for (page, key), value in self.changes.items():
            try:
                check_value(self.field(page, key), value)
            except ValueError as error:
                errors[page, key] = str(error)
        for page in ("AnalogInput", "HighSpeedIO22001"):
            for key in self.cpu[page]["bounds"]:
                try:
                    check_value(self.field(page, key), self.value(page, key))
                except ValueError as error:
                    errors[page, key] = str(error)
        self.check_position(errors)
        _pid.validate(self, errors)
        return errors

    def encode(self):
        if self.problems():
            raise ValueError("파라미터 오류를 수정한 뒤 저장하세요.")
        records = [[page, key, value] for (page, key), value in sorted(self.changes.items())]
        return json.dumps({"format": FORMAT, "changes": records}, ensure_ascii=False, indent=2).encode()

    def load(self, data):
        contents = json.loads(data.decode("utf-8"), object_pairs_hook=_unique)
        if not isinstance(contents, dict) or set(contents) != {"format", "changes"} or contents["format"] != FORMAT or not isinstance(contents["changes"], list):
            raise ValueError("일치하는 GX Monitor FX5UCPU 파라미터 파일이 필요합니다.")
        draft = {}
        for record in contents["changes"]:
            if not isinstance(record, list) or len(record) != 3 or not all(isinstance(s, str) for s in record):
                raise ValueError("파라미터 레코드 형식 오류입니다.")
            page, key, value = record
            if page not in self.pages or key not in self.pages[page]["fields"] or (page, key) in draft:
                raise ValueError(f"알 수 없거나 중복된 파라미터입니다. {page} / {key}")
            check_value(self.pages[page]["fields"][key], value)
            draft[page, key] = value
        original = self.changes
        self.changes = draft
        errors = self.problems()
        if errors:
            self.changes = original
            raise ValueError(next(iter(errors.values())))
        self.applied = draft.copy()
        self.saved = draft.copy()
