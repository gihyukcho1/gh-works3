"""Local C0 compiler and independent inspection of its FX5 word-copy subset."""
from struct import unpack

from gxst import Operand, check_grammar, device, encode

from ._files import Failure, encoded, hashes, parse_json, read_tree, require, sha
from ._plc import analyze, target
from ._project import BUILD, HARDWARE


VERSION = "1.0.0-c0"
INELIGIBLE = {"compiled": False, "image_generated": False, "transfer_eligible": False}
FX5_EVIDENCE = "FX5UCPU 1.002C: OFFLINE.md, gxst/_encoder.py, fx5sim/_image.py"


def _moves(ir):
    for op in ir["operations"]:
        for source, destination in zip(op["source"]["devices"], op["destination"]["devices"], strict=True):
            yield device(source).value, device(destination).value


def _encode_fx5(ir):
    instructions = []
    for source, destination in _moves(ir):
        instructions.append((0, "LD", (Operand("SM", 400),)))
        instructions.append((0, "MOV", (Operand("D", source), Operand("D", destination))))
    instructions.append((0, "END", ()))
    segment = encode(instructions)
    code = segment.data[4:]
    if _decode_fx5(code) != list(_moves(ir)):
        raise Failure(9, "E_VERIFY_CODE", "FX5 명령을 다시 읽은 결과가 IR과 다릅니다.")
    lines = segment.listing.splitlines()
    for index, op in enumerate(ir["operations"]):
        span = op["span"]
        lines[index * 4] += f"    ; {span['path']}:{span['line']}:{span['column']}"
    return code, ("\n".join(lines) + "\n").encode()


def _decode_fx5(code):
    """Read raw words without using the emitter's opcode tables."""
    if not code or len(code) % 2 or len(code) > 128000:
        raise Failure(3, "E_CODE_LENGTH", "FX5 워드 길이를 확인하세요.")
    words = unpack(f"<{len(code) // 2}H", code)
    moves = []
    pos = 0
    while pos < len(words) - 1:
        if words[pos:pos + 2] != (0x8040, 400):
            raise Failure(3, "E_INSTRUCTION", f"{pos} 스텝에 LD SM400이 필요합니다.")
        pos += 2
        record = words[pos:pos + 5]
        if len(record) >= 4 and record[:2] == (0xC0AC, 9) and record[2] >> 11 == record[3] >> 11 == 9:
            pair = (record[2] & 2047, record[3] & 2047)
            pos += 4
        elif len(record) == 5 and record[:2] == (0xE0AC, 9) and record[3] == 9 and max(record[2], record[4]) < 8000:
            pair = (record[2], record[4])
            pos += 5
        else:
            raise Failure(3, "E_INSTRUCTION", f"{pos} 스텝의 MOV D 명령과 주소를 확인하세요.")
        moves.append(pair)
    if not moves or len(moves) % 2 or words[pos:] != (0xE03F,):
        raise Failure(3, "E_TERMINATOR", "DINT 워드 쌍 또는 END가 누락되었습니다.")
    return moves


def _diagnostics(profile, ir, emit):
    if emit == "ir":
        return []
    evidence = {
        "target": profile["model"], "operation": "copy_i32", **ir["operations"][0]["span"],
        "severity": "error",
    }
    if profile["emit_code"] != "available":
        return [{
            **evidence, "code": "E_TARGET_ENCODING_UNVERIFIED", "stage": "code", "field": "opcode_and_operands",
            "message": "R04CPU의 32비트 복사 명령 인코딩을 확인할 수 없습니다.",
            "needed_evidence": "R04CPU COPY_TEST instruction bytes with independently decoded D6 to D100 operands, width and END.",
        }]
    if emit == "image":
        return [{
            **evidence, "code": "E_TARGET_CONTAINER_UNVERIFIED", "stage": "image", "field": "section_directory_and_integrity",
            "message": "FX5UCPU 프로그램 컨테이너의 필수 섹션과 무결성 필드가 확인되지 않았습니다.",
            "needed_evidence": "A matching FX5UCPU COPY_TEST program file and independent section map with offsets, lengths and integrity fields.",
        }]
    return []


def _verification(profile, ir, code_generated):
    limitations = ["No program container", "No hardware verification"]
    if code_generated:
        limitations.append("Two sequential word moves require stable input during a scan")
        if any(2048 <= word <= 4095 for pair in _moves(ir) for word in pair):
            limitations.append("D2048..D4095 uses the long form. See OFFLINE.md for differences from GX Works3 1.002C.")
    return {"decoded_against_ir": code_generated, "target_execution": False, "bench_execution": False,
            "evidence": FX5_EVIDENCE if code_generated else profile["evidence"], "limitations": limitations}


def require_storage(symbols):
    for symbol in symbols:
        if symbol["storage"] != "device" or symbol["type"] != "DINT" or symbol["scope"] is not None:
            raise Failure(4, "E_STORAGE", "C0 빌드는 전역 DINT의 명시적 D 워드 쌍이 필요합니다.",
                          path=symbol["path"], pointer=symbol["pointer"], label=symbol["qualified_name"])


def build(project, model, emit):
    profile = target(model)
    if project.model != model:
        raise Failure(3, "E_TARGET_MISMATCH", "프로젝트 CPU와 대상 CPU가 다릅니다.", path=HARDWARE, target=model, actual=project.model)
    symbols, ir = analyze(project)
    require_storage(symbols)
    paths = [HARDWARE, BUILD, project.labels_path, *project.sources]
    inputs = hashes({name: project.files[name] for name in paths})
    recipe = {"compiler": VERSION, "grammar_sha256": check_grammar(), "target": profile, "inputs": inputs,
              "flags": {"optimize": False, "emit": emit}}
    diagnostics = _diagnostics(profile, ir, emit)
    code_generated = emit != "ir" and profile["emit_code"] == "available"
    status = {**INELIGIBLE, "code_generated": code_generated, "last_completed_stage": "code" if code_generated else "ir"}
    files = {
        "dependencies.json": encoded({"inputs": inputs, "compiled_parameters": []}),
        "symbols.json": encoded(symbols), "program.ir.json": encoded(ir), "diagnostics.json": encoded(diagnostics),
    }
    if code_generated:
        files["code.bin"], files["listing.txt"] = _encode_fx5(ir)
    files["verification.json"] = encoded(_verification(profile, ir, code_generated))
    report = {**status, "schema_version": 1, **recipe, "build_key": sha(encoded(recipe)), "project_revision": project.revision,
              "outputs": hashes(files)}
    files["build.json"] = encoded(report)
    return {**status, "build_key": report["build_key"], "target": model}, files, diagnostics


def _verify_ir(ir, profile, symbols, inputs):
    if (require(ir, "schema_version", int, "program.ir.json") != 1 or ir.get("execution") != "scan"
            or ir.get("end_program") is not True or ir.get("target") != profile["model"]):
        raise Failure(4, "E_IR_FORMAT", "IR의 버전, 대상 및 스캔 형식을 확인하세요.")
    operations = require(ir, "operations", list, "program.ir.json")
    if not operations:
        raise Failure(3, "E_IR_EMPTY", "IR에 실행할 연산이 필요합니다.")
    if not isinstance(symbols, list) or not symbols:
        raise Failure(3, "E_SYMBOLS", "빌드에 사용한 라벨이 필요합니다.", path="symbols.json")
    bindings = {}
    occupied = set()
    for symbol in symbols:
        name = require(symbol, "qualified_name", str, "symbols.json")
        pair = require(symbol, "devices", list, "symbols.json")
        if (name in bindings or symbol.get("type") != "DINT" or symbol.get("width_bits") != 32
                or symbol.get("storage") != "device" or symbol.get("class") != "global"
                or require(symbol, "path", str, "symbols.json") not in inputs
                or len(pair) != 2 or not all(isinstance(d, str) for d in pair) or occupied.intersection(pair)):
            raise Failure(5, "E_SYMBOLS", "라벨 할당 및 선언 경로를 확인하세요.", path="symbols.json")
        start = device(pair[0])
        if start.kind != "D" or pair != [str(start), f"D{start.value + 1}"] or start.value + 1 >= profile["d_words"]:
            raise Failure(3, "E_IR_BINDING", "D 워드 주소와 범위를 확인하세요.")
        bindings[name] = pair
        occupied.update(pair)
    for op in operations:
        if not isinstance(op, dict) or op.get("op") != "copy_i32" or op.get("width_bits") != 32 or op.get("signed") is not True:
            raise Failure(4, "E_IR_OPERATION", "지원하지 않는 IR 명령입니다.")
        span = require(op, "span", dict, "program.ir.json")
        if require(span, "path", str, "program.ir.json") not in inputs:
            raise Failure(5, "E_IR_SPAN", "빌드 입력에 없는 ST 본문입니다.")
        for field in ("line", "column", "end_line", "end_column"):
            if require(span, field, int, "program.ir.json") < 1:
                raise Failure(3, "E_IR_SPAN", "IR 소스 위치를 확인하세요.")
        for key in ("source", "destination"):
            operand = require(op, key, dict, "program.ir.json")
            label = require(operand, "name", str, "program.ir.json")
            pair = require(operand, "devices", list, "program.ir.json")
            if operand.get("storage") != "device" or operand.get("path") != span["path"] or bindings.get(label) != pair:
                raise Failure(5, "E_IR_BINDING", "IR과 라벨의 할당이 다릅니다.", label=label)


def inspect_build(path):
    if not (path / "build.json").is_file():
        raise Failure(3, "E_BUILD", "build.json이 있는 빌드 폴더가 필요합니다.")
    files = read_tree(path)
    manifest = parse_json(files.pop("build.json"), "build.json")
    if require(manifest, "schema_version", int, "build.json") != 1 or manifest.get("compiler") != VERSION:
        raise Failure(4, "E_BUILD_VERSION", "컴파일러 및 빌드 버전을 확인하세요.")
    recipe = {k: require(manifest, k, t, "build.json") for k, t in
              (("compiler", str), ("grammar_sha256", str), ("target", dict), ("inputs", dict), ("flags", dict))}
    profile = target(require(recipe["target"], "model", str, "build.json"))
    if recipe["target"] != profile or recipe["grammar_sha256"] != check_grammar() or sha(encoded(recipe)) != manifest.get("build_key"):
        raise Failure(5, "E_BUILD_KEY", "대상 프로파일 또는 빌드 키가 다릅니다.")
    emit = require(recipe["flags"], "emit", str, "build.json")
    if emit not in ("ir", "code", "image") or recipe["flags"].get("optimize") is not False:
        raise Failure(4, "E_BUILD_FLAGS", "빌드 옵션을 확인하세요.")
    has_code = emit != "ir" and profile["emit_code"] == "available"
    stage = "code" if has_code else "ir"
    expected = {"program.ir.json", "dependencies.json", "symbols.json", "diagnostics.json", "verification.json"}
    if has_code:
        expected.update(("code.bin", "listing.txt"))
    if files.keys() != expected or hashes(files) != manifest.get("outputs"):
        raise Failure(5, "E_ARTIFACT_HASH", "파일 목록 또는 SHA-256이 다릅니다. 새 폴더에 다시 빌드하세요.")
    status = {**INELIGIBLE, "last_completed_stage": stage, "code_generated": has_code}
    if any(manifest.get(key) != value or type(manifest[key]) is not type(value) for key, value in status.items()):
        raise Failure(5, "E_BUILD_STAGE", "빌드 상태와 산출물이 일치하지 않습니다.")
    ir = parse_json(files["program.ir.json"], "program.ir.json")
    _verify_ir(ir, profile, parse_json(files["symbols.json"], "symbols.json"), recipe["inputs"])
    moves = _decode_fx5(files["code.bin"]) if has_code else []
    if has_code and moves != list(_moves(ir)):
        raise Failure(5, "E_CODE_MISMATCH", "FX5 명령과 IR이 다릅니다.")
    verification = _verification(profile, ir, has_code)
    diagnostics = _diagnostics(profile, ir, emit)
    dependencies = {"inputs": recipe["inputs"], "compiled_parameters": []}
    for name, expected_data in [("verification.json", verification), ("diagnostics.json", diagnostics), ("dependencies.json", dependencies)]:
        if files[name] != encoded(expected_data):
            raise Failure(5, "E_BUILD_EVIDENCE", "빌드 메타데이터와 재검사 결과가 다릅니다.", path=name)
    data = {**status, "target": profile["model"], "build_key": manifest["build_key"], "hashes": hashes(files),
            "verification": verification, "diagnostics": diagnostics}
    return data, ir, moves


def simulate(build_dir, engine, case):
    report, ir, moves = inspect_build(build_dir)
    if engine == "target" and not moves:
        raise Failure(4, "E_NO_CODE", "대상 명령을 생성한 빌드가 필요합니다.")
    if len(ir["operations"]) != 1:
        raise Failure(4, "E_CASE", "입력 벡터 검사는 단일 복사 연산을 지원합니다.")
    if case.is_symlink() or not case.is_file():
        raise Failure(3, "E_CASE", "일반 JSON 파일로 테스트 벡터를 지정하세요.", path=str(case))
    spec = parse_json(case.read_bytes(), str(case))
    if require(spec, "schema_version", int, str(case)) != 1:
        raise Failure(4, "E_CASE_VERSION", "테스트 벡터 버전을 확인하세요.")
    inputs = require(spec, "inputs", list, str(case))
    if not inputs or any(type(n) is not int or not -(1 << 31) <= n < 1 << 31 for n in inputs):
        raise Failure(3, "E_VECTOR", "하나 이상의 부호 있는 32비트 정수가 필요합니다.")
    operation, = ir["operations"]
    src, dst = (device(operation[key]["devices"][0]).value for key in ("source", "destination"))
    memory = [i ^ 0xA55A for i in range(target(report["target"])["d_words"])]
    scans = []
    for index, value in enumerate(inputs, 1):
        memory[src:src + 2] = [value & 65535, (value >> 16) & 65535]
        before = memory.copy()
        if engine == "ir":
            memory[dst:dst + 2] = memory[src:src + 2]
        else:
            for a, b in moves:
                memory[b] = memory[a]
        expected = before.copy()
        expected[dst:dst + 2] = before[src:src + 2]
        if expected != memory:
            raise Failure(3, "E_SIM_RESULT", f"{index} 스캔의 메모리가 예상과 다릅니다.")
        raw = memory[dst] | memory[dst + 1] << 16
        scans.append({"scan": index, "input": value, "output": raw if raw < 2**31 else raw - 2**32,
                      "destination_words": memory[dst:dst + 2]})
    result = {"schema_version": 1, "engine": engine, "build_key": report["build_key"], "target": report["target"],
              "scans": len(scans), "non_destination_words_preserved": True, "hardware_execution": False}
    return result, {"simulation.json": encoded({**result, "results": scans})}
