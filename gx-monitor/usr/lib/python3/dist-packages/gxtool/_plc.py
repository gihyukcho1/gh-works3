"""C0 declarations, storage spans and scan-ordered ST lowering."""
from gxst import Operand, STError, device, parse, reserved_label

from ._files import Failure, require
from ._project import BUILD, HARDWARE


TARGETS = {
    "R04CPU": {
        "family": "iQ-R", "profile": "R04CPU-c0-fixture-v1", "model": "R04CPU",
        "d_words": 1024, "memory_rule": "D0..D1023 synthetic test window only",
        "revision": "unverified", "evidence": "GX_CODEX_TOOLCHAIN.md sections 6 and 10 (synthetic)",
        "emit_ir": "available", "emit_code": "unverified", "emit_image": "unverified",
        "instruction_set": "unverified", "container": "unverified", "word_order": "IR low word first",
    },
    "FX5UCPU": {
        "family": "iQ-F", "profile": "FX5UCPU-1.002C-c0-v1", "model": "FX5UCPU",
        "d_words": 8000, "memory_rule": "D0..D7999 default FX5UCPU allocation",
        "revision": "GX Works3 1.002C, CPU ID 528, firmware unverified", "evidence": "OFFLINE.md (FX5U instruction segments)",
        "emit_ir": "available", "emit_code": "available", "emit_image": "unverified",
        "instruction_set": "FX5 LD SM400, MOV D D, END", "container": "unverified",
        "word_order": "low word first, little-endian words",
    },
}


def target(model):
    if model not in TARGETS:
        raise Failure(4, "E_TARGET", "대상 목록에서 정확한 CPU 모델을 선택하세요.", target=model, path=HARDWARE)
    return {**TARGETS[model], "subset": "one scan program, non-overlapping DINT copies, explicit D pairs",
            "transfer_eligible": False, "hardware_verified": False}


def _span(path, source, node):
    return {"path": path, "line": source.count("\n", 0, node.offset) + 1,
            "column": node.offset - source.rfind("\n", 0, node.offset)}


def _binding(address, kind, model, location):
    if not isinstance(address, str):
        raise Failure(3, "E_BINDING", "문자열 주소를 지정하세요.", **location)
    try:
        start = device(address)
    except ValueError as error:
        raise Failure(3, "E_BINDING", str(error), **location) from error
    if (kind == "BOOL") != start.bit:
        raise Failure(3, "E_BINDING_TYPE", f"{kind}와 {address}의 폭이 다릅니다.", **location)
    if kind == "DINT" and start.kind != "D":
        raise Failure(4, "E_STORAGE", "DINT는 연속된 D 워드만 지원합니다.", **location)
    width = 2 if kind == "DINT" else 1
    if start.kind == "D" and model in TARGETS and start.value + width > TARGETS[model]["d_words"]:
        raise Failure(3, "E_DEVICE_RANGE", f"{model} 프로파일의 연속 D 주소 범위를 확인하세요.", **location)
    return [str(Operand(start.kind, start.value + i)) for i in range(width)]


def symbols(project):
    path = project.labels_path
    globals_ = require(project.labels, "globals", list, path)
    locals_ = require(project.labels, "locals", dict, path)
    if set(locals_) != {p["name"] for p in project.programs.values()}:
        raise Failure(3, "E_SCOPE", "locals의 프로그램 이름을 build.json과 맞추세요.", path=path)
    result = []
    occupied = {}
    qualified = set()
    groups = [(None, globals_, "/globals")]
    groups.extend((name, require(locals_, name, list, path), f"/locals/{name}") for name in locals_)
    for scope, declarations, prefix in groups:
        for index, entry in enumerate(declarations):
            location = {"path": path, "pointer": f"{prefix}/{index}"}
            name = require(entry, "name", str, path)
            kind = require(entry, "type", str, path)
            full = f"{scope}.{name}" if scope else name
            if not name.isidentifier() or full.casefold() in qualified or name.casefold() in qualified:
                raise Failure(3, "E_DUPLICATE_LABEL", f"라벨 이름이 모호하거나 중복됩니다. {full}", **location)
            if not project.review and reserved_label(name):
                raise Failure(3, "E_LABEL_NAME", f"직접 주소 또는 상수와 겹치는 라벨입니다. {name}", **location)
            qualified.add(full.casefold())
            if kind not in ("DINT", "INT", "BOOL"):
                raise Failure(4, "E_TYPE", f"지원하지 않는 라벨 자료형입니다. {kind}", **location)
            if "device" in entry:
                addresses = _binding(entry["device"], kind, project.model, location)
            elif scope:
                addresses = []
            else:
                raise Failure(3, "E_BINDING", f"{name}의 전역 주소를 지정하세요.", **location)
            for address in addresses:
                if address in occupied and not project.review:
                    raise Failure(3, "E_OVERLAP", f"{address} · {occupied[address]} 및 {full}의 주소가 겹칩니다.", **location)
                occupied[address] = full
            result.append({**entry, **location, "qualified_name": full, "scope": scope, "class": "local" if scope else "global",
                           "width_bits": {"DINT": 32, "INT": 16, "BOOL": 1}[kind], "devices": addresses,
                           "storage": "device" if addresses else "unallocated", "lifetime": "unspecified"})
    return result


def analyze(project):
    if project.review:
        raise Failure(4, "E_REVIEW_ONLY", "검토 사본에 실행 순서와 CPU 설정이 필요합니다.", path=BUILD)
    profile = target(project.model)
    if len(project.programs) != 1:
        raise Failure(4, "E_SCHEDULE", "C0에는 scan 프로그램 하나가 필요합니다.", path=BUILD)
    entry, = project.programs.values()
    if entry["execution"] != "scan" or entry["language"] != "ST":
        raise Failure(4, "E_SCHEDULE", "C0은 ST scan 프로그램만 지원합니다.", path=BUILD)
    if set(project.build) - {"cpu_id", "labels", "programs"} or set(entry) - {"name", "language", "execution", "body"}:
        raise Failure(4, "E_BUILD_INPUT", "추가 스케줄과 빌드 의존성은 해석할 수 없습니다.", path=BUILD)
    declarations = symbols(project)
    if set(project.labels) - {"globals", "locals"}:
        raise Failure(4, "E_DECLARATION", "추가 선언 구역은 지원하지 않습니다.", path=project.labels_path)
    for group in [project.labels["globals"], *project.labels["locals"].values()]:
        for label in group:
            if set(label) - {"name", "type", "device", "comment"}:
                raise Failure(4, "E_DECLARATION", "추가 저장 규칙이나 초기값이 있는 라벨입니다.", path=project.labels_path, label=label["name"])
    bindings = {s["name"].casefold(): s for s in declarations}
    program = project.program(entry["name"])
    path, text = program["path"], program["source"]
    try:
        root = parse(text)
    except STError as error:
        raise Failure(3, "E_ST_SYNTAX", str(error), **_span(path, text, error)) from error
    if root.kind != "Statement List" or not root.parts:
        raise Failure(3, "E_EMPTY", "대입문이 필요합니다.", path=path, line=1, column=1)
    operations = []
    for node in root.parts:
        span = _span(path, text, node)
        if node.kind != "Assignment":
            raise Failure(4, "E_STATEMENT", "C0은 DINT 대입문만 지원합니다.", **span)
        left, _, right = node.parts
        operands = []
        for token in (left, right):
            location = _span(path, text, token)
            if token.kind != "Identifier":
                raise Failure(4, "E_EXPRESSION", "선언된 DINT 라벨을 사용하세요.", **location)
            symbol = bindings.get(token.text.casefold())
            if symbol is None:
                raise Failure(3, "E_UNBOUND", f"{token.text} 선언을 확인하세요.", **location)
            if symbol["type"] != "DINT":
                raise Failure(3, "E_TYPE_MISMATCH", f"{token.text}에 DINT가 필요합니다.", **location)
            operands.append({"name": symbol["qualified_name"], "devices": symbol["devices"],
                             "storage": symbol["storage"], **location})
        destination, source = operands
        span.update(end_line=source["line"], end_column=source["column"] + len(right.text))
        operations.append({"op": "copy_i32", "width_bits": 32, "signed": True,
                           "source": source, "destination": destination, "span": span})
    ir = {"schema_version": 1, "program": program["name"], "execution": "scan", "target": profile["model"],
          "operations": operations, "end_program": True}
    return declarations, ir


def references(project, query):
    declarations, ir = analyze(project)
    needle = query.casefold()
    matches = [s for s in declarations if needle in (s["name"].casefold(), s["qualified_name"].casefold())
               or query.upper() in s["devices"]]
    if not matches:
        raise Failure(3, "E_REFERENCE", "라벨 또는 할당된 디바이스를 확인하세요.", query=query)
    names = {s["qualified_name"] for s in matches}
    refs = []
    for operation in ir["operations"]:
        for key, access in (("source", "read"), ("destination", "write")):
            operand = operation[key]
            if operand["name"] in names:
                refs.append({**operand, "program": ir["program"], "access": access, "width_bits": 32})
    return {"query": query, "symbols": matches, "references": refs, "unresolved": []}
