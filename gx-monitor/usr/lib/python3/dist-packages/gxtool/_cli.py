"""One result document per invocation. No dependency on a desktop or PLC transport."""
import argparse
import json
import sys
from pathlib import Path

from gxst import check_grammar

from ._compiler import INELIGIBLE, VERSION, build, inspect_build, require_storage, simulate
from ._diff import diff
from ._files import Failure, parse_json, publish, revision
from ._plc import TARGETS, analyze, references, symbols, target
from ._project import Project, template


class Help(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Failure(2, "E_ARGUMENT", message, next_action=f"{self.prog} --help")

    def print_help(self):
        raise Help(self.format_help())


def parser():
    epilog = ("Offline v1 • R04CPU and FX5UCPU. Outputs go to a fresh --out directory when specified. "
              "Use --json before the command for one UTF-8 result. Exit 0 success, 2 syntax, 3 invalid project, "
              "4 unsupported, 5 conflict, 9 local error.")
    root = Parser(prog="gx", description="GX offline PLC toolchain", epilog=epilog, allow_abbrev=False)
    root.add_argument("--version", action="store_true", help="show tool and schema versions")
    root.add_argument("--project", type=Path, help="project folder or on-disk .gx3, .xml or .st source")
    root.add_argument("--json", action="store_true")
    commands = root.add_subparsers(dest="command", metavar="COMMAND")

    def command(group, name, summary, example, project):
        usage = "gx --project examples/two_axis --json " if project else "gx --json "
        cmd = group.add_parser(name, help=summary, description=summary, allow_abbrev=False,
                               epilog=f"Example: {usage}{example}\n{epilog}", formatter_class=argparse.RawDescriptionHelpFormatter)
        cmd.set_defaults(needs_project=project)
        return cmd

    def output(cmd):
        cmd.add_argument("--out", type=Path, required=True, help="new folder outside all input directories")

    def sub(name, summary, example, project):
        parent = command(commands, name, summary, example, project)
        return parent.add_subparsers(dest="action", required=True)

    command(commands, "capabilities", "List offline operations, prerequisites and limitations.", "capabilities", False)
    init = command(commands, "init", "Create an editable synthetic project.", "init --template two_axis --out work/demo", False)
    init.add_argument("--template", required=True, choices=["two_axis"])
    output(init)
    command(commands, "inspect", "Read the saved CPU, programs, axes and revision.", "inspect", True)
    output(command(commands, "export", "Export a project for review with provenance.", "export --out work/base", True))
    axis = sub("axis", "Resolve logical axes to controllers.", "axis list", True)
    command(axis, "list", "List all axis mappings.", "axis list", True)
    command(axis, "show", "Resolve an ID or module:number.", "axis show drive_right", True).add_argument("axis")
    plc = sub("plc", "Read the saved ST program schedule and bodies.", "plc list", True)
    command(plc, "list", "List ordered programs.", "plc list", True)
    command(plc, "show", "Show ST and declaration paths.", "plc show MAIN", True).add_argument("program")
    command(commands, "symbols", "Show declarations and storage spans.", "symbols --scope MAIN", True).add_argument("--scope")
    command(commands, "refs", "Find a C0 read or write by label or device.", "refs D7", True).add_argument("query")
    param = sub("param", "Inspect or edit desired parameters.", "param list motion drive_right", True)
    for action, summary, example in [
        ("list", "List catalog coverage and project values.", "list motion drive_right"),
        ("get", "Read one specified value.", "get servo drive_right PB09"),
        ("describe", "Locate a parameter, its owner and units.", "describe motion drive_right Pr.9"),
        ("set", "Save a typed edit to a new project.", "set motion drive_right Pr.9 1200 --unit ms --out work/candidate"),
    ]:
        cmd = command(param, action, summary, "param " + example, True)
        cmd.add_argument("domain", choices=["motion", "servo"])
        cmd.add_argument("axis")
        if action != "list":
            cmd.add_argument("id")
        if action == "set":
            cmd.add_argument("value", help="JSON number")
            cmd.add_argument("--unit", required=True)
            output(cmd)
    validate = command(commands, "validate", "Check the project or require verified target image support.", "validate --level project", True)
    validate.add_argument("--level", choices=["project", "target"], required=True)
    compare = command(commands, "diff", "Compare project fields and build impact.", "diff examples/two_axis work/candidate", False)
    compare.add_argument("left", type=Path)
    compare.add_argument("right", type=Path)
    profiles = sub("target", "Discover exact profiles and evidence.", "target list", False)
    command(profiles, "list", "List installed profiles.", "target list", False)
    command(profiles, "show", "Show one exact model.", "target show R04CPU", False).add_argument("target")
    output(command(commands, "source", "Collect source bytes and input hashes.", "source --out work/source", True))
    command(commands, "check", "Resolve ST types and bindings without code generation.", "check", True)
    compile_cmd = command(commands, "build", "Lower C0 to IR, FX5 code or request an image.",
                          "build --target FX5UCPU --emit code --out work/code", True)
    compile_cmd.epilog = compile_cmd.epilog.replace("examples/two_axis", "tests/fixtures/copy_i32_fx5u")
    compile_cmd.add_argument("--target", required=True)
    compile_cmd.add_argument("--emit", choices=["ir", "code", "image"], default="image")
    output(compile_cmd)
    artifact = sub("artifact", "Verify a build directory.", "artifact inspect work/code", False)
    command(artifact, "inspect", "Recompute hashes and decode available code.", "artifact inspect work/code", False).add_argument("build", type=Path)
    sim = command(commands, "simulate", "Run signed DINT vectors against IR or decoded FX5 instructions.",
                  "simulate --build work/code --engine target --case tests/fixtures/vectors.json --out work/run", False)
    sim.add_argument("--engine", choices=["ir", "target"], required=True)
    sim.add_argument("--build", type=Path, required=True)
    sim.add_argument("--case", type=Path, required=True)
    output(sim)
    return root


def capabilities(project):
    operations = {}
    for name in ("capabilities", "inspect", "axis list", "axis show", "plc list", "plc show", "symbols", "refs",
                 "param list", "param get", "param describe", "validate", "diff", "target list", "target show",
                 "check", "artifact inspect", "init", "export", "source", "param set", "build", "simulate"):
        creates = name in ("init", "export", "source", "param set", "build", "simulate")
        operations[name] = {"status": "available", "effect": "fresh_directory" if creates else "read_only"}
    for name in ("read_program", "restore_source", "transfer_program", "verify_active", "read", "write", "session",
                 "snapshot", "monitor", "trace", "plan", "preview", "verify", "recovery", "commission", "trial", "report"):
        operations[name] = {"status": "unsupported", "reason": "offline only"}
    operations["emit_ir"] = {"status": "available", "targets": list(TARGETS)}
    operations["emit_code"] = {"status": "available", "targets": ["FX5UCPU"], "requires": "stable non-overlapping D pairs"}
    operations["emit_image"] = {"status": "unverified", "reason": "verified program container required"}
    data = {
        "version": VERSION, "operations": operations, "profiles": [target(name) for name in TARGETS],
        "schema_directory": str(Path(__file__).resolve().parents[4] / "share/gx-monitor/schemas/v1"),
        "inputs": ["v1 project folder", "FX5U GX3 review", "IEC 61131-10 XML review", "UTF-8 ST review"],
        "requires": ["Linux", "Python >= 3.11", "source checkout: dpkg-deb and bundled GX Monitor 0.5.0 grammar"],
        "hardware_access": False,
    }
    try:
        data["grammar_sha256"] = check_grammar()
    except OSError as error:
        for name in ("refs", "validate", "check", "build", "emit_ir", "emit_code", "emit_image", "artifact inspect", "simulate"):
            operations[name].update(status="unavailable", reason=str(error))
    if project:
        data["project"] = project.inspect()
        if project.review:
            data["project_support"] = "source review only"
            for name in ("axis list", "axis show", "refs", "param list", "param get", "param describe",
                         "param set", "validate", "check", "build", "emit_ir", "emit_code", "emit_image"):
                operations[name] = {"status": "unavailable", "reason": "incomplete machine and schedule metadata"}
        elif "grammar_sha256" in data:
            try:
                data["project_support"] = target(project.model)
                for stage in ("emit_ir", "emit_code", "emit_image"):
                    operations[stage] = {"status": TARGETS[project.model][stage], "target": project.model}
                declarations, _ = analyze(project)
                require_storage(declarations)
            except Failure as error:
                for name in ("build", "emit_ir", "emit_code", "emit_image"):
                    operations[name].update(status="unavailable", reason=error.diagnostic)
    return data


def _read(args, project):
    cmd = args.command
    if cmd == "capabilities":
        return capabilities(project)
    if cmd == "inspect":
        return project.inspect()
    if cmd == "target":
        return target(args.target) if args.action == "show" else {"targets": [target(key) for key in TARGETS]}
    if cmd == "diff":
        return diff(Project(args.left), Project(args.right))
    if cmd == "artifact":
        return inspect_build(args.build)[0]
    if cmd == "axis":
        if project.review:
            raise Failure(4, "E_NO_MAPPING", "검토 사본에 장비 연결 정보가 없습니다.")
        return project.axis(args.axis) if args.action == "show" else {"axes": project.inspect()["axes"]}
    if cmd == "plc":
        return project.program(args.program) if args.action == "show" else {"programs": list(project.programs.values())}
    if cmd == "symbols":
        items = symbols(project)
        if args.scope:
            scope = None if args.scope == "global" else project.program(args.scope)["name"]
            items = [item for item in items if item["scope"] == scope]
        return {"symbols": items}
    if cmd == "refs":
        return references(project, args.query)
    if cmd == "param":
        if args.action == "list":
            entries, values = project.parameters(args.domain, args.axis)
            return {"parameters": list(entries.values()), "unknown": sorted(values.keys() - entries.keys())}
        item = project.parameter(args.domain, args.axis, args.id)
        if args.action == "get" and not item["specified"]:
            raise Failure(3, "E_UNSPECIFIED", "프로젝트에 이 값이 지정되지 않았습니다.", pointer=item["pointer"])
        return item
    if cmd in ("validate", "check"):
        declarations, ir = analyze(project)
        if cmd == "validate" and args.level == "target":
            _, _, diagnostics = build(project, project.model, "image")
            if diagnostics:
                diagnostic = diagnostics[0].copy()
                raise Failure(4, diagnostic.pop("code"), diagnostic.pop("message"), **diagnostic)
        return {**INELIGIBLE, "revision": project.revision, "valid": True, "program": ir["program"],
                "symbols": len(declarations), "operations": len(ir["operations"]),
                "unverified": [*project.omissions, "physical configuration", "firmware and activation"]}
    raise Failure(2, "E_ARGUMENT", "gx --help에서 명령을 선택하세요.")


def _write(args, project, result):
    cmd = args.command
    if cmd == "init":
        project = template()
    inputs = [project.path] if project else []
    if cmd == "build":
        data, files, diagnostics = build(project, args.target, args.emit)
        if diagnostics:
            result.update(status="partial", exit_code=4, diagnostics=diagnostics)
    elif cmd == "simulate":
        data, files = simulate(args.build, args.engine, args.case)
        inputs = [args.build, args.case]
    elif cmd == "param":
        item = project.parameter(args.domain, args.axis, args.id)
        value = parse_json(args.value.encode(), "VALUE")
        files = project.edit(item, value, args.unit)
        data = {**item, "specified": True, "value": value, "revision": revision(files), "baseline_revision": project.revision}
    elif cmd == "source":
        files = project.bundle()
        data = {**INELIGIBLE, "revision": project.revision}
    else:
        files = project.files if cmd == "init" else project.export()
        data = {"revision": revision(files), "example_only": project.example, "transfer_eligible": False}
    result["artifacts"] = publish(args.out, files, inputs)
    return data


def run(argv):
    result = {"schema_version": 1, "command": "gx", "status": "ok", "exit_code": 0,
              "hardware_access": False, "data": {}, "diagnostics": [], "artifacts": []}
    try:
        root = parser()
        args = root.parse_args(argv)
        if args.version:
            result.update(command="version", data={"version": VERSION, "schemas": [1]})
            return result
        if args.command is None:
            root.print_help()
        result["command"] = " ".join(filter(None, (args.command, getattr(args, "action", None))))
        if args.needs_project and args.project is None:
            raise Failure(2, "E_PROJECT_REQUIRED", "--project PATH를 명령 앞에 지정하세요.")
        if args.project is not None and not args.needs_project and args.command != "capabilities":
            raise Failure(2, "E_ARGUMENT", "이 명령에서는 --project를 제외하세요.")
        project = Project(args.project) if args.project else None
        result["data"] = _write(args, project, result) if hasattr(args, "out") else _read(args, project)
    except Help as help_text:
        result.update(command="help", data={"help": str(help_text)})
    except Failure as error:
        result.update(status="error", exit_code=error.exit_code, diagnostics=[error.diagnostic])
    except (UnicodeError, ValueError) as error:
        result.update(status="error", exit_code=3, diagnostics=[{"severity": "error", "code": "E_INPUT", "message": str(error)}])
    except OSError as error:
        result.update(status="error", exit_code=9, diagnostics=[{"severity": "error", "code": "E_IO", "message": str(error)}])
    except Exception as error:
        result.update(status="error", exit_code=9, diagnostics=[{"severity": "error", "code": "E_INTERNAL",
                      "message": f"{type(error).__name__} · {error}", "next_action": "Check local inputs and the installation."}])
    if result["status"] == "error" and result["command"] in ("build", "check", "source"):
        result["data"] = {**INELIGIBLE, "code_generated": False}
    return result


def _print_data(value, indent):
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, (list, dict)) and item:
                print(indent + key)
                _print_data(item, indent + "  ")
            else:
                print(f"{indent}{key}  {item}")
    elif isinstance(value, list):
        for item in value:
            _print_data(item, indent + "  ")
    else:
        print(indent + str(value))


def main(argv):
    result = run(argv)
    if "--json" in argv:
        sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False, allow_nan=False) + "\n").encode(errors="backslashreplace"))
    elif result["command"] == "help":
        print(result["data"]["help"], end="")
    else:
        _print_data(result["data"], "")
        for item in result["artifacts"]:
            print(item["path"], item["sha256"])
        for diagnostic in result["diagnostics"]:
            where = " ".join(str(diagnostic[key]) for key in ("path", "pointer", "line", "column") if key in diagnostic)
            print(diagnostic["code"], where, diagnostic["message"], file=sys.stderr)
            if "needed_evidence" in diagnostic:
                print(diagnostic["needed_evidence"], file=sys.stderr)
    return result["exit_code"]
