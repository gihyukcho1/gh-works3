"""Read a single disk revision. Axis identities come only from hardware.json."""
import re
from copy import deepcopy
from pathlib import Path

from gxst import GXProject, UnsupportedGXProject, XMLProgram, device

from ._files import Failure, encoded, hashes, parse_json, read_tree, relative, require, revision, sha


HARDWARE = "hardware.json"
BUILD = "plc/build.json"
CATALOG = "catalog.json"
MANIFEST = "manifest.json"


def _unique(records, path):
    items = {}
    names = set()
    for record in records:
        name = require(record, "id", str, path)
        if name.casefold() in names or any(c in name for c in "/~:\\") or name.isdecimal():
            raise Failure(3, "E_ID", f"중복되거나 모호한 ID입니다. {name}", path=path)
        names.add(name.casefold())
        items[name] = record
    return items


def _native(path):
    raw = path.read_bytes()
    ext = path.suffix.lower()
    if ext == ".gx3":
        try:
            project = GXProject(raw)
        except UnsupportedGXProject as error:
            raise Failure(4, "E_GX3_UNSUPPORTED", str(error), path=str(path)) from error
        sources, labels, model = project.sources, project.labels, "FX5UCPU"
    elif ext == ".xml":
        project = XMLProgram(raw.decode("utf-8-sig"))
        sources = {project.program.getAttribute("name"): project.source}
        labels, model = project.labels, "unknown"
    elif ext == ".st":
        if b"\0" in raw:
            raise Failure(3, "E_ST_TEXT", "UTF-8 ST 텍스트 파일을 지정하세요.", path=str(path))
        sources = {"MAIN": raw.decode("utf-8-sig")}
        labels, model = {}, "unknown"
    else:
        raise Failure(4, "E_FORMAT", "FX5U GX3, IEC XML, ST 또는 프로젝트 폴더를 선택하세요.")
    files = {"preserved/original" + ext: raw}
    programs = []
    for name, source in sources.items():
        if not name.isidentifier():
            raise Failure(3, "E_PROGRAM", "유효한 프로그램 이름이 필요합니다.", path=str(path))
        body = f"{name}.st"
        files["plc/" + body] = source.encode()
        programs.append({"name": name, "body": body, "language": "ST", "execution": "unknown"})
    declarations = [{"name": name, "device": address, "type": "BOOL" if device(address).bit else "INT"}
                    for name, address in labels.items() if address is not None]
    files[HARDWARE] = encoded({"schema_version": 1, "cpu": {"id": "cpu0", "model": model}})
    files[BUILD] = encoded({"cpu_id": "cpu0", "programs": programs, "labels": "labels.json"})
    files["plc/labels.json"] = encoded({"globals": declarations, "locals": {name: [] for name in sources}})
    unsupported = ["execution order and class", "motion and amplifier bindings", "compiled data"]
    if model == "unknown":
        unsupported.append("CPU identity")
    files[MANIFEST] = encoded({
        "schema_version": 1, "project_id": sha(raw), "original_sha256": sha(raw),
        "source_format": ext[1:], "review_only": True,
        "object_paths": {name: f"plc/{name}.st" for name in sources},
        "unsupported": unsupported, "unresolved_labels": sorted(key for key, value in labels.items() if value is None),
    })
    return files


def template():
    usr = Path(__file__).resolve().parents[4]
    examples = usr.parent.parent / "examples" if usr.parent.name == "gx-monitor" else usr / "share/gx-monitor/examples"
    return Project(examples / "two_axis")


class Project:
    def __init__(self, path):
        self.path = path
        if path.is_symlink():
            raise Failure(3, "E_PATH", "프로젝트의 실제 경로를 지정하세요.", path=str(path))
        if path.is_dir() and not (path / HARDWARE).is_file():
            raise Failure(3, "E_MISSING_INPUT", "hardware.json이 있는 폴더를 지정하세요.", path=HARDWARE)
        if not path.is_dir() and not path.is_file():
            raise Failure(9, "E_IO", "원본 파일이나 프로젝트 폴더의 경로를 확인하세요.", path=str(path))
        self.files = read_tree(path) if path.is_dir() else _native(path)
        self.revision = revision(self.files)
        self.hardware = self.json(HARDWARE)
        if require(self.hardware, "schema_version", int, HARDWARE) != 1:
            raise Failure(4, "E_SCHEMA_VERSION", "hardware.json은 버전 1만 지원합니다.", path=HARDWARE)
        self.example = self.hardware.get("example_only") is True
        if "example_only" in self.hardware:
            require(self.hardware, "example_only", bool, HARDWARE)
        self.manifest = self.json(MANIFEST) if MANIFEST in self.files else None
        if self.manifest is None and not self.example:
            raise Failure(3, "E_MANIFEST", "일반 프로젝트에는 manifest.json이 필요합니다.", path=MANIFEST)
        if self.manifest is not None:
            if require(self.manifest, "schema_version", int, MANIFEST) != 1:
                raise Failure(4, "E_SCHEMA_VERSION", "manifest.json의 버전을 확인하세요.", path=MANIFEST)
            for field in ("project_id", "original_sha256", "source_format"):
                require(self.manifest, field, str, MANIFEST)
            if "review_only" in self.manifest:
                require(self.manifest, "review_only", bool, MANIFEST)
            unsupported = require(self.manifest, "unsupported", list, MANIFEST)
            if not re.fullmatch("[0-9a-f]{64}", self.manifest["original_sha256"]) or not all(isinstance(x, str) for x in unsupported):
                raise Failure(3, "E_MANIFEST", "원본 SHA-256과 미지원 항목 설명을 확인하세요.", path=MANIFEST)
            for ref in require(self.manifest, "object_paths", dict, MANIFEST):
                value = require(self.manifest["object_paths"], ref, str, MANIFEST)
                self.raw(relative(value))
        self.review = self.manifest is not None and self.manifest.get("review_only") is True
        self.cpu = require(self.hardware, "cpu", dict, HARDWARE)
        self.model = require(self.cpu, "model", str, HARDWARE)
        self.build = self.json(BUILD)
        if require(self.build, "cpu_id", str, BUILD) != require(self.cpu, "id", str, HARDWARE):
            raise Failure(3, "E_CPU_ID", "build.json의 CPU 참조가 hardware.json과 다릅니다.", path=BUILD)
        self.labels_path = "plc/" + relative(require(self.build, "labels", str, BUILD))
        self.labels = self.json(self.labels_path)
        self.programs = {}
        self.sources = {}
        paths = {BUILD.casefold(), self.labels_path.casefold()}
        for program in require(self.build, "programs", list, BUILD):
            name = require(program, "name", str, BUILD)
            body = "plc/" + relative(require(program, "body", str, BUILD))
            require(program, "execution", str, BUILD)
            require(program, "language", str, BUILD)
            if not name.isidentifier() or name.casefold() in self.programs or body.casefold() in paths:
                raise Failure(3, "E_PROGRAM", f"프로그램 이름과 본문 경로를 확인하세요. {name}", path=BUILD)
            paths.add(body.casefold())
            self.programs[name.casefold()] = program
            self.sources[body] = self.raw(body).decode("utf-8-sig")
        if not self.programs:
            raise Failure(3, "E_PROGRAM", "프로그램이 필요합니다.", path=BUILD)
        self.axes = {}
        self.modules = {}
        self.settings = {}
        self.omissions = list(self.manifest["unsupported"]) if self.manifest else []
        if self.review:
            original = relative("preserved/original." + self.manifest["source_format"])
            if sha(self.raw(original)) != self.manifest["original_sha256"]:
                raise Failure(5, "E_ORIGINAL_HASH", "보존한 원본과 manifest.json의 SHA-256이 다릅니다.", path=original)
            return
        self.catalog = self.json(CATALOG)
        if self.manifest is not None:
            if require(self.manifest, "catalog_sha256", str, MANIFEST) != sha(self.files[CATALOG]):
                raise Failure(5, "E_CATALOG_STALE", "잠긴 카탈로그와 파일의 SHA-256이 다릅니다.", path=CATALOG)
            require(self.manifest, "catalog_version", str, MANIFEST)
        self._hardware()
        self._parameters()

    def raw(self, name):
        if name not in self.files:
            raise Failure(3, "E_MISSING_INPUT", "필수 입력 파일을 복구하세요.", path=name)
        return self.files[name]

    def json(self, name):
        value = parse_json(self.raw(name), name)
        if not isinstance(value, dict):
            raise Failure(3, "E_SCHEMA", "JSON 객체가 필요합니다.", path=name)
        return value

    def _hardware(self):
        modules = require(self.hardware, "motion_modules", list, HARDWARE)
        axes = require(self.hardware, "axes", list, HARDWARE)
        self.modules = _unique(modules, HARDWARE)
        self.axes = _unique(axes, HARDWARE)
        amps = [require(axis, "amplifier", dict, HARDWARE) for axis in axes]
        _unique([self.cpu, *modules, *axes, *amps], HARDWARE)
        for item in [*modules, *amps]:
            require(item, "model", str, HARDWARE)
        slots = set()
        for name, axis in self.axes.items():
            module = require(axis, "motion_module", str, HARDWARE)
            number = require(axis, "axis_no", int, HARDWARE)
            require(require(axis, "motor", dict, HARDWARE), "model", str, HARDWARE)
            if module not in self.modules or number < 1 or (module, number) in slots:
                raise Failure(3, "E_AXIS_MAP", f"{name} 축과 모듈의 연결이 중복되거나 잘못되었습니다.", path=HARDWARE)
            if self.modules[module]["model"] == "RD77MS4" and number > 4:
                raise Failure(3, "E_AXIS_RANGE", f"RD77MS4 축 번호는 1~4입니다. {name}", path=HARDWARE)
            if any(k in axis["amplifier"] or k in axis for k in ("channels", "channel")):
                raise Failure(4, "E_CHANNEL", "버전 1에서는 단일 축 앰프만 지원합니다.", path=HARDWARE)
            slots.add((module, number))

    def axis(self, name):
        if name.isdecimal():
            raise Failure(3, "E_AXIS_AMBIGUOUS", "축 ID 또는 모듈:축번호 형식을 지정하세요.", axis=name)
        for axis in self.axes.values():
            if name in (axis["id"], f"{axis['motion_module']}:{axis['axis_no']}"):
                return {**axis, "module": self.modules[axis["motion_module"]], "evidence": HARDWARE}
        raise Failure(3, "E_AXIS", "hardware.json에서 축 ID를 확인하세요.", axis=name)

    def _parameters(self):
        for domain in ("motion", "servo"):
            path = domain + ".json"
            doc = self.json(path)
            if require(doc, "domain", str, path) != domain:
                raise Failure(3, "E_DOMAIN", "파라미터 도메인이 파일과 다릅니다.", path=path)
            self.settings[domain] = doc
        modules = require(self.settings["motion"], "modules", dict, "motion.json")
        amps = require(self.settings["servo"], "amplifiers", dict, "servo.json")
        if modules.keys() != self.modules.keys() or amps.keys() != {a["amplifier"]["id"] for a in self.axes.values()}:
            raise Failure(3, "E_OWNER", "파라미터의 모듈과 앰프 ID를 hardware.json과 대조하세요.")
        for module, data in modules.items():
            axes = require(data, "axes", dict, "motion.json")
            if axes.keys() != {k for k, a in self.axes.items() if a["motion_module"] == module}:
                raise Failure(3, "E_AXIS_MAP", "motion.json의 축 소유자가 hardware.json과 다릅니다.", owner=module)
            if require(data, "common", dict, "motion.json"):
                self.omissions.append(f"{module} common fields preserved without model validation")
        for name in self.axes:
            for domain in self.settings:
                details, values = self.parameters(domain, name)
                incomplete = []
                for key, value in values.items():
                    if key not in details:
                        self.omissions.append(f"{domain}/{name}/{key} · unknown parameter preserved")
                    else:
                        _check_value(details[key], value)
                        if not details[key]["catalog_range_complete"]:
                            incomplete.append(key)
                if incomplete:
                    notice = f"{domain}/{name} · 카탈로그 범위 미확인 · {', '.join(sorted(incomplete))}"
                    if notice not in self.omissions:
                        self.omissions.append(notice)

    def parameters(self, domain, name):
        axis = self.axis(name)
        name = axis["id"]
        if domain == "motion":
            owner = axis["module"]
            axes = self.settings[domain]["modules"][owner["id"]]["axes"]
            values = require(axes, name, dict, "motion.json")
            prefix = f"/modules/{owner['id']}/axes/{name}"
        elif domain == "servo":
            owner = axis["amplifier"]
            values = require(self.settings[domain]["amplifiers"], owner["id"], dict, "servo.json")
            prefix = f"/amplifiers/{owner['id']}"
            if "channels" in values or "common" in values:
                raise Failure(4, "E_CHANNEL", "다채널 앰프 설정은 지원 범위를 벗어납니다.")
        else:
            raise Failure(3, "E_DOMAIN", "motion 또는 servo를 지정하세요.")
        entries = require(self.catalog, owner["model"], dict, CATALOG)
        details = {}
        for key, entry in entries.items():
            if not isinstance(entry, dict) or "/" in key or "~" in key:
                raise Failure(3, "E_CATALOG", f"카탈로그 항목을 확인하세요. {key}", path=CATALOG)
            for field in ("unit", "name", "type"):
                require(entry, field, str, CATALOG)
            if entry["type"] not in ("integer", "number") or "domain" in entry and entry["domain"] != domain:
                raise Failure(4, "E_CATALOG", f"지원하지 않는 형식 또는 도메인입니다. {key}", path=CATALOG)
            for field in ("min", "max"):
                if field in entry and type(entry[field]) not in (int, float):
                    raise Failure(3, "E_CATALOG", "카탈로그 범위의 숫자 형식을 확인하세요.", path=CATALOG)
            if "min" in entry and "max" in entry and entry["min"] > entry["max"]:
                raise Failure(3, "E_CATALOG", "카탈로그 최솟값이 최댓값보다 큽니다.", path=CATALOG)
            details[key] = {
                **entry, "domain": domain, "axis": name, "axis_no": axis["axis_no"], "id": key,
                "owner": owner["id"], "model": owner["model"], "file": domain + ".json",
                "pointer": f"{prefix}/{key}", "layer": "project", "specified": key in values,
                "catalog_range_complete": "min" in entry and "max" in entry,
                "writable_layers": ["project"], "route": "unknown", "evidence": CATALOG,
            }
            if key in values:
                details[key]["value"] = values[key]
        return details, values

    def parameter(self, domain, name, key):
        details, _ = self.parameters(domain, name)
        if key not in details:
            raise Failure(3, "E_PARAMETER", "이 모델과 도메인의 카탈로그에 없는 ID입니다.", parameter=key)
        return details[key]

    def edit(self, item, value, unit):
        if unit != item["unit"]:
            raise Failure(3, "E_UNIT", f"단위는 {item['unit']}여야 합니다.", pointer=item["pointer"])
        _check_value(item, value)
        result = deepcopy(self.settings[item["domain"]])
        record = result
        for part in item["pointer"].split("/")[1:-1]:
            record = record[part]
        record[item["id"]] = value
        return {**self.files, item["file"]: encoded(result)}

    def program(self, name):
        if name.casefold() not in self.programs:
            raise Failure(3, "E_PROGRAM", f"프로그램 이름을 확인하세요. {name}", path=BUILD)
        entry = self.programs[name.casefold()]
        body = "plc/" + entry["body"]
        return {**entry, "path": body, "source": self.sources[body], "labels": self.labels_path}

    def inspect(self):
        info = {
            "revision": self.revision, "example_only": self.example, "review_only": self.review,
            "source_format": self.manifest["source_format"] if self.manifest else "example_project",
            "cpu": self.cpu, "programs": list(self.programs.values()),
            "axes": [self.axis(name) for name in self.axes], "unsupported": self.omissions,
            "transfer_eligible": False,
        }
        if self.manifest:
            info["provenance"] = self.manifest
        return info

    def export(self):
        if self.manifest:
            return self.files
        manifest = {
            "schema_version": 1, "project_id": self.revision, "original_sha256": self.revision,
            "source_format": "example_project", "catalog_sha256": sha(self.files[CATALOG]),
            "catalog_version": "fixture-v1", "unsupported": self.omissions,
            "object_paths": {p["name"]: "plc/" + p["body"] for p in self.programs.values()},
        }
        return {**self.files, MANIFEST: encoded(manifest)}

    def bundle(self):
        if "source.json" in self.files:
            raise Failure(5, "E_SOURCE_CONFLICT", "source.json 경로가 이미 사용 중입니다.")
        manifest = {"schema_version": 1, "compiled": False, "image_generated": False,
                    "transfer_eligible": False, "revision": self.revision, "inputs": hashes(self.files)}
        return {**self.files, "source.json": encoded(manifest)}


def _check_value(item, value):
    if type(value) not in (int, float) or item["type"] == "integer" and type(value) is not int:
        raise Failure(3, "E_PARAMETER_TYPE", f"{item['type']} 형식의 JSON 숫자를 사용하세요.", pointer=item["pointer"])
    if "min" in item and value < item["min"] or "max" in item and value > item["max"]:
        raise Failure(3, "E_RANGE", "카탈로그의 설정 범위를 확인하세요.", pointer=item["pointer"])
