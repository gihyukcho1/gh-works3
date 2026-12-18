"""FX5 User's Manual (Application), JY997D55401-AH, section 36.6."""
import re
from decimal import Decimal


# Local form IDs are separate from manufacturer node IDs. An empty initial
# entry represents an unassigned value in the offline form.
_MODES = {"0": "Standard PID Control", "1": "Heating/Cooling PID Control"}
_BASIC = (
    ("enable", "To Use or Not to Use PID Control Function", "PID 제어 사용 여부", {"0": "Not Use", "1": "Use"}, "0", "", (), "both"),
    ("mode", "Control Mode Selection", "표준 또는 가열·냉각 제어", _MODES, "0", "", (), "both"),
    ("action", "Direct Action/Reverse Action Selection", "정동작 또는 역동작", {"0": "Direct Action", "1": "Reverse Action"}, "1", "", (), "standard"),
    ("sv", "Target Value (SV)", "목표값", (-32760, 32760), "", "", ("D", "R"), "both"),
    ("pv", "Process Value (PV)", "측정값을 읽을 주소", None, "", "", ("SD", "D", "R"), "both"),
    ("mv", "Output Value (MV)", "표준 출력값 저장 주소", None, "", "", ("D", "R"), "standard"),
    ("mvh", "Heating Output Value (MVh)", "가열 출력값 저장 주소", None, "", "", ("D", "R"), "thermal"),
    ("mvc", "Cooling Output Value (MVc)", "냉각 출력값 저장 주소", None, "", "", ("D", "R"), "thermal"),
    ("kp", "Proportional Gain (KP)", "비례 게인", (0, 32767), "", "%", ("D", "R"), "standard"),
    ("kph", "Heating Proportional Gain (KPh)", "가열 비례 게인", (0, 32767), "", "%", ("D", "R"), "thermal"),
    ("kpc", "Cooling Proportional Gain (KPc)", "냉각 비례 게인", (1, 32767), "", "%", ("D", "R"), "thermal"),
    ("ti", "Integral Time (TI)", "적분 시간", (0, 32767), "", "×100 ms", ("D", "R"), "both"),
    ("td", "Derivative Time (TD)", "미분 시간", (0, 32767), "", "×100 ms", ("D", "R"), "both"),
    ("ts", "Sampling Time (Ts)", "샘플링 시간은 스캔 시간보다 길고 출력 주기보다 짧아야 합니다.", (1, 3000), "100", "×10 ms", ("D", "R"), "both"),
    ("cycle", "Control Output Cycle", "제어 출력 주기", (1, 3000), "100", "×100 ms", ("D", "R"), "standard"),
    ("heat", "Heating Control Output Cycle", "가열 출력 주기", (1, 3000), "100", "×100 ms", ("D", "R"), "thermal"),
    ("cool", "Cooling Control Output Cycle", "냉각 출력 주기", (1, 3000), "100", "×100 ms", ("D", "R"), "thermal"),
    ("output", "Control Output", "제어 출력 주소", None, "", "", ("Y", "M"), "both"),
    ("output_c", "Control Output (for Cooling Control)", "냉각 출력 주소", None, "", "", ("Y", "M"), "thermal"),
    ("start", "PID Control Execution Command", "실행 지령 주소", None, "", "", ("X", "M", "SM"), "both"),
    ("tune", "To Use or Not to Use Auto-tuning", "자동 튜닝 사용 지령 주소", None, "", "", ("X", "M", "SM"), "both"),
    ("running", "PID Control Execution Status", "실행 상태 표시 주소", None, "", "", ("Y", "M"), "both"),
    ("tuning", "Auto-tuning Execution Status", "자동 튜닝 상태 표시 주소", None, "", "", ("Y", "M"), "both"),
    ("alarm", "PID Control Function Error Display", "오류 상태 표시 주소", None, "", "", ("Y", "M"), "both"),
    ("error", "PID Control Function Error Code", "오류 코드 저장 주소", None, "", "", ("D", "R"), "both"),
)

_APPLICATION = (
    ("sensitivity", "Adjustment Sensitivity (Dead Band)", "2위치 제어 조정 감도", (0, 32760), "10", "", ("D", "R"), "both"),
    ("overlap", "Overlap/Dead Band", "중첩 영역 또는 불감대. FX5U 펌웨어 1.290 이상에서 지원합니다.", (-32768, 32767), "0", "", ("D", "R"), "thermal"),
    ("upper", "Upper Output Limit", "출력 상한", (1, 1000), "1000", "×0.1%", ("D", "R"), "standard"),
    ("lower", "Lower Output Limit", "출력 하한", (0, 999), "0", "×0.1%", ("D", "R"), "standard"),
    ("upper_h", "Heating Upper Output Limit", "가열 출력 상한", (0, 1000), "1000", "×0.1%", ("D", "R"), "thermal"),
    ("upper_c", "Cooling Upper Output Limit", "냉각 출력 상한", (0, 1000), "1000", "×0.1%", ("D", "R"), "thermal"),
    ("rate", "Output Variation Rate Limiter", "출력 변화율 제한", (0, 1000), "0", "×0.1%/s", ("D", "R"), "standard"),
    ("flag", "Temperature Rise Judgment Flag", "승온 완료 판정 플래그", None, "", "", ("Y", "M"), "both"),
    ("band", "Temperature Rise Completion Range", "승온 완료 판정 범위", (0, 32760), "", "", ("D", "R"), "both"),
    ("soak", "Temperature Rise Completion Soak Time", "승온 완료 유지 시간", (0, 32767), "", "s", ("D", "R"), "both"),
    ("ambient", "Ambient Temperature", "주위 온도", (-32768, 32767), "", "", ("D", "R"), "thermal"),
    ("response", "Control Response Parameter", "응답 특성. FX5U 펌웨어 1.320 이상에서 지원합니다.", {"0": "Normal", "1": "Fast"}, "0", "", ("X", "M", "SM"), "both"),
)


def page():
    fields = {}
    disable = {}
    for loop in range(1, 17):
        prefix = f"{loop}."
        off, standard, thermal = [], [], []
        for group, rows in enumerate((_BASIC, _APPLICATION), 1):
            for name, title, help_text, limits, initial, unit, devices, mode in rows:
                key = prefix + name
                shared = {"name": title, "help": help_text, "group": group, "loop": loop, "scale": 1, "places": 0, "node": key}
                choices = limits if isinstance(limits, dict) else {}
                span = [*limits, 1] if isinstance(limits, tuple) else []
                kind = "ComboUInt" if choices else "PIDNumber"
                fields[key] = dict(shared, type=kind, limits=span, initial=initial, locked=limits is None, choices=choices, unit=unit, column=1)
                fields[key + ".addr"] = dict(shared, type="PIDAddress", limits=devices, initial="", locked=not devices, unit="", column=2)
                for column in (key, key + ".addr"):
                    if name != "enable":
                        off.append(column)
                    if mode == "standard":
                        thermal.append(column)
                    elif mode == "thermal":
                        standard.append(column)
        disable[prefix + "enable"] = [("0", off)]
        disable[prefix + "mode"] = [("0", standard), ("1", thermal)]
    return {"groups": {"1": [1, "Basic Settings"], "2": [2, "Application Settings"]}, "fields": fields, "disable": disable, "units": []}


def address(text, kinds):
    match = re.fullmatch(r"(SD|SM|D|R|X|Y|M)([0-9]{1,6})", text.upper())
    if not match or match[1] not in kinds or match[1] in ("X", "Y") and not re.fullmatch("[0-7]+", match[2]):
        raise ValueError("허용 주소 " + ", ".join(kinds) + "  ·  X/Y는 8진수")
    kind, number = match[1], int(match[2])
    limits = {"D": 7999, "R": 32767, "M": 32767, "X": 1777, "Y": 1777}
    if kind in limits and number > limits[kind]:
        raise ValueError(f"{kind}0 ~ {kind}{limits[kind]} 범위의 주소를 입력하세요.")
    return kind + str(number)


def validate(settings, errors):
    used = {}
    for loop in range(1, 17):
        prefix = f"{loop}."

        def read(key):
            return settings.value("PID", prefix + key)

        def issue(key, message):
            errors["PID", prefix + key] = f"PID {loop}  ·  {message}"

        if read("enable") == "0":
            continue
        thermal = read("mode") == "1"
        for name, title, help_text, limits, initial, unit, devices, mode in _BASIC + _APPLICATION:
            if mode == "standard" and thermal or mode == "thermal" and not thermal:
                continue
            key = name + ".addr"
            text = read(key)
            if text and ("PID", prefix + key) not in errors:
                device = address(text, devices)
                if device in used:
                    issue(key, f"{text} 주소가 {used[device]}에 이미 지정되었습니다.")
                else:
                    used[device] = f"PID {loop} / {title}"
            if name in ("sv", "pv", "kp", "kph", "kpc", "ti", "td", "ts", "cycle", "heat", "cool", "start", "sensitivity", "overlap", "rate", "upper", "lower", "upper_h", "upper_c") and not read(name) and not text:
                issue(key if limits is None else name, f"{title} 설정이 필요합니다.")
        pairs = (("mvh", "output"), ("mvc", "output_c")) if thermal else (("mv", "output"),)
        for mv, signal in pairs:
            if not read(mv + ".addr") and not read(signal + ".addr"):
                issue(mv + ".addr", "출력값 또는 제어 출력 주소가 필요합니다.")
        if read("flag.addr"):
            for key in ("band", "soak"):
                if not read(key) and not read(key + ".addr"):
                    issue(key, "승온 완료 플래그를 사용하려면 판정 범위와 유지 시간이 필요합니다.")
        if any(p == "PID" and k.startswith(prefix) for p, k in errors):
            continue
        if not thermal and read("upper") and read("lower") and Decimal(read("upper")) <= Decimal(read("lower")):
            issue("upper", "출력 상한은 하한보다 커야 합니다.")
        for cycle in ("heat", "cool") if thermal else ("cycle",):
            if read("ts") and read(cycle) and Decimal(read("ts")) >= Decimal(read(cycle)) * 10:
                issue(cycle, "샘플링 시간은 출력 주기보다 짧아야 합니다.")
