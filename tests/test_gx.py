"""Exercise the checkout entry point in a fresh folder without a display or device I/O."""
import hashlib
import importlib
import json
import os
import random
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples/two_axis"
R = ROOT / "tests/fixtures/copy_i32"
F = ROOT / "tests/fixtures/copy_i32_fx5u"
CASE = ROOT / "tests/fixtures/vectors.json"


def snapshot(directory):
    return {file.relative_to(directory).as_posix(): file.read_bytes() for file in directory.rglob("*") if file.is_file()}


def edit(path, transform):
    obj = json.loads(path.read_text())
    transform(obj)
    path.write_text(json.dumps(obj), encoding="utf-8")


class Offline(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.env = {**os.environ, "PYTHONPATH": str(self.work), "PYTHONDONTWRITEBYTECODE": "1"}
        for key in ("DISPLAY", "WAYLAND_DISPLAY"):
            self.env.pop(key, None)
        (self.work / "sitecustomize.py").write_text("""
import os, sys
def deny(event, args):
    if event.startswith("socket.") or (event == "open" and str(args[0]).startswith("/dev/") and args[0] != "/dev/null"):
        os._exit(88)
sys.addaudithook(deny)
os.write(2, b"offline guard active")
""")

    def invoke(self, expected, *args):
        result = subprocess.run([ROOT / "gx", "--json", *args], env=self.env, cwd=self.work, capture_output=True, timeout=12)
        self.assertIn(b"offline guard active", result.stderr)
        self.assertEqual(result.returncode, expected, (args, result.stderr, result.stdout[:900]))
        doc = json.loads(result.stdout.decode("utf-8"))
        self.assertEqual(doc["schema_version"], 1)
        self.assertEqual(doc["exit_code"], expected)
        self.assertFalse(doc["hardware_access"])
        self.assertEqual(doc["status"] == "ok", expected == 0)
        if expected:
            self.assertTrue(doc["diagnostics"][0]["code"].startswith("E_"))
        for item in doc["artifacts"]:
            payload = (self.work / item["path"]).read_bytes()
            self.assertEqual(len(payload), item["size"])
            self.assertEqual(hashlib.sha256(payload).hexdigest(), item["sha256"])
        return doc

    def gx(self, *args):
        return self.invoke(0, *args)["data"]

    def test_discovery_and_failure_envelopes(self):
        self.assertEqual(self.gx("--version")["schemas"], [1])
        self.assertIn("capabilities", self.gx("--help")["help"])
        capabilities = self.gx("capabilities")
        self.assertEqual(capabilities["operations"]["transfer_program"]["status"], "unsupported")
        self.assertTrue((Path(capabilities["schema_directory"]) / "result.schema.json").is_file())
        self.assertEqual(self.gx("--project", DEMO, "capabilities")["operations"]["build"]["reason"]["code"], "E_STORAGE")
        self.assertEqual(self.gx("--project", F, "capabilities")["operations"]["emit_code"]["status"], "available")
        self.assertEqual({t["family"] for t in self.gx("target", "list")["targets"]}, {"iQ-R", "iQ-F"})
        self.assertEqual(self.gx("target", "show", "R04CPU")["emit_code"], "unverified")
        self.invoke(2, "inspect")
        self.invoke(2, "session", "open")
        self.invoke(4, "target", "show", "R08CPU")
        self.invoke(9, "--project", "does-not-exist", "inspect")

    def test_walkthrough(self):
        before = snapshot(DEMO)
        self.gx("init", "--template", "two_axis", "--out", "base")
        self.assertEqual(snapshot(self.work / "base"), before)
        base = ("--project", "base")
        self.assertTrue(self.gx(*base, "inspect")["example_only"])
        axis = self.gx(*base, "axis", "show", "drive_right")
        self.assertEqual((axis["motion_module"], axis["axis_no"], axis["amplifier"]["id"]), ("motion0", 2, "amp_right"))
        self.assertEqual(axis, self.gx(*base, "axis", "show", "motion0:2"))
        motion = self.gx(*base, "param", "describe", "motion", "drive_right", "Pr.9")
        self.assertEqual((motion["unit"], motion["owner"], motion["value"]), ("ms", "motion0", 1000))
        servo = self.gx(*base, "param", "get", "servo", "drive_right", "PB09")
        self.assertEqual((servo["value"], servo["unit"]), (823, "rad/s"))
        self.assertFalse(servo["catalog_range_complete"])
        refs = self.gx(*base, "refs", "D7")
        self.assertEqual(refs["symbols"][0]["devices"], ["D6", "D7"])
        ref, = refs["references"]
        self.assertEqual((ref["path"], ref["line"], ref["access"], ref["name"]), ("plc/MAIN.st", 2, "read", "dRightCommand"))
        self.gx(*base, "param", "set", "motion", "drive_right", "Pr.9", "1200", "--unit", "ms", "--out", "candidate")
        self.invoke(5, *base, "export", "--out", "candidate")
        self.assertEqual(snapshot(self.work / "base"), before)
        after = snapshot(self.work / "candidate")
        self.assertEqual({k for k in after if after[k] != before[k]}, {"motion.json"})
        self.assertEqual(json.loads(after["motion.json"])["modules"]["motion0"]["axes"]["drive_left"]["Pr.9"], 1000)
        self.assertEqual(self.gx("--project", "candidate", "param", "get", "servo", "drive_right", "PB09")["value"], 823)
        self.gx("--project", "candidate", "validate", "--level", "project")
        change, = self.gx("diff", "base", "candidate")["changes"]
        self.assertEqual(change["pointer"], "/modules/motion0/axes/drive_right/Pr.9")
        self.assertEqual((change["old"], change["new"], change["unit"]), (1000, 1200, "ms"))
        self.assertIs(change["requires_program_build"], False)
        self.assertFalse(self.gx("--project", "candidate", "source", "--out", "source")["compiled"])
        bundle = snapshot(self.work / "source")
        self.assertEqual(json.loads(bundle.pop("source.json"))["inputs"], {k: hashlib.sha256(v).hexdigest() for k,v in after.items()})
        self.assertEqual(bundle, after)
        (self.work / "candidate/plc/MAIN.st").write_text("dCommandCopy := dRightCommand + 1;")
        changed = self.gx("diff", "base", "candidate")
        self.assertTrue(changed["requires_program_build"])
        self.assertIn("motion.json", changed["impact_unknown"])

    def test_native_xml_export_and_catalog_lock(self):
        original = ROOT / "examples/Counter.xml"
        for folder in ("one", "two"):
            self.gx("--project", original, "export", "--out", folder)
        self.assertEqual(snapshot(self.work / "one"), snapshot(self.work / "two"))
        self.assertEqual((self.work / "one/preserved/original.xml").read_bytes(), original.read_bytes())
        items = self.gx("--project", "one", "symbols")["symbols"]
        self.assertEqual({s["name"]: s["device"] for s in items}["QTY"], "D100")
        self.assertIn("Qty := Qty + 1;", self.gx("--project", "one", "plc", "show", "Counter")["source"])
        self.invoke(4, "--project", "one", "check")
        (self.work / "one/preserved/original.xml").write_bytes(b"stale")
        self.invoke(5, "--project", "one", "inspect")
        self.gx("--project", DEMO, "export", "--out", "locked")
        catalog = self.work / "locked/catalog.json"
        catalog.write_bytes(catalog.read_bytes() + b" ")
        self.invoke(5, "--project", "locked", "inspect")

    def test_synthetic_gx3_review(self):
        # Minimal tables consumed by the FX5U reader, without compiled records.
        def database(sql):
            with closing(sqlite3.connect(":memory:")) as connection:
                connection.executescript(sql)
                return connection.serialize()

        path = self.work / "fixture.gx3"
        with ZipFile(path, "w") as archive:
            archive.writestr("Config.xml", '<Project><Config Unit="FX5U" UnitId="528" Keyword=""/></Project>')
            archive.writestr("0000000000000001_STDB.db", database("""
                CREATE TABLE StBlocks(pos, data, id);
                INSERT INTO StBlocks VALUES (2, 'D6 := Qty;', 'second'), (1, 'Qty := D2;', 'first');
            """))
            archive.writestr("LabelData.db", database("""
                CREATE TABLE RowTbl(LabelID, RowID, BitCount);
                CREATE TABLE LabelTbl(LabelID, LabelTypeID);
                CREATE TABLE ColumnDataTbl(LabelID, RowID, ColumnID, ColumnIntValue, ColumnStrValue);
                CREATE TABLE DeviceAssignTbl(LabelID, RowID, MELSECDevice, ManualSet, InitialValue, UseBit, BaseRegister);
                CREATE TABLE ArrayInfoTbl(LabelID, RowID);
                INSERT INTO RowTbl VALUES (1, 1, 1), (1, 2, 1);
                INSERT INTO LabelTbl VALUES (1, 5122);
                INSERT INTO ColumnDataTbl VALUES
                    (1, 1, 1, NULL, 'VAR_GLOBAL'), (1, 1, 2, NULL, 'Qty'), (1, 1, 3, 2, NULL),
                    (1, 2, 2, NULL, 'Unassigned');
                INSERT INTO DeviceAssignTbl VALUES (1, 1, 'D100', 1, 0, 0, 0);
            """))
            archive.writestr("opaque.bin", bytes(range(256)))
        before = path.read_bytes()
        self.gx("--project", path, "export", "--out", "review")
        source = self.gx("--project", "review", "plc", "show", "ST_0000000000000001")
        self.assertEqual(source["source"], "Qty := D2;\nD6 := Qty;")
        info = self.gx("--project", "review", "inspect")
        self.assertEqual(info["cpu"]["model"], "FX5UCPU")
        self.assertEqual(info["provenance"]["unresolved_labels"], ["UNASSIGNED"])
        self.assertEqual(self.gx("--project", "review", "symbols")["symbols"][0]["device"], "D100")
        self.assertEqual((self.work / "review/preserved/original.gx3").read_bytes(), before)
        self.assertEqual(path.read_bytes(), before)
        self.invoke(4, "--project", "review", "build", "--target", "FX5UCPU", "--out", "bad")

    def test_unverified_native_format(self):
        with ZipFile(self.work / "other.gx3", "w") as archive:
            archive.writestr("Config.xml", '<Project><Config Unit="R04CPU" UnitId="unverified" Keyword=""/></Project>')
        result = self.invoke(4, "--project", "other.gx3", "export", "--out", "review")
        self.assertEqual(result["diagnostics"][0]["code"], "E_GX3_UNSUPPORTED")
        self.assertFalse((self.work / "review").exists())
        with ZipFile(self.work / "locked.gx3", "w") as archive:
            archive.writestr("Config.xml", '<Project><Config Unit="FX5U" UnitId="528" Keyword="locked"/></Project>')
        self.invoke(4, "--project", "locked.gx3", "inspect")

    def test_units_types_missing_and_unknown_data(self):
        project = shutil.copytree(DEMO, self.work / "base")
        for domain, name, raw, unit, code in [
            ("motion", "Pr.9", "1", "s", 3), ("motion", "Pr.9", "true", "ms", 3),
            ("motion", "Pr.9", "1.5", "ms", 3), ("motion", "Pr.9", "NaN", "ms", 2),
            ("servo", "Pr.9", "1", "ms", 3), ("servo", "PB09", "1e500", "rad/s", 2),
            ("servo", "PB08", "1e-900", "rad/s", 2), ("servo", "PB08", "1.1234567890123456789", "rad/s", 2),
        ]:
            with self.subTest(raw=raw, unit=unit, domain=domain):
                self.invoke(code, "--project", project, "param", "set", domain, "drive_right", name, raw, "--unit", unit, "--out", "reject")
        self.assertFalse((self.work / "reject").exists())
        self.invoke(3, "--project", project, "axis", "show", "2")
        edit(project / "servo.json", lambda doc: doc["amplifiers"]["amp_right"].pop("PB09"))
        self.invoke(3, "--project", project, "param", "get", "servo", "drive_right", "PB09")
        edit(project / "catalog.json", lambda doc: doc["MR-J4-700B4"]["PB09"].update(max=900))
        edit(project / "servo.json", lambda doc: doc["amplifiers"]["amp_right"].update(extra=5))
        write = ("--project", project, "param", "set", "servo", "drive_right", "PB09")
        self.invoke(3, *write, "901", "--unit", "rad/s", "--out", "reject")
        self.gx(*write, "0", "--unit", "rad/s", "--out", "new")
        right = json.loads((self.work / "new/servo.json").read_bytes())["amplifiers"]["amp_right"]
        self.assertEqual((right["PB09"], right["extra"]), (0, 5))

    def test_amplifier_binding_and_build_impact(self):
        base = shutil.copytree(DEMO, self.work / "base")
        edit(base / "catalog.json", lambda doc: doc["MR-J4-700B4"]["PB09"].update(min=20, max=65535))
        command = ("--project", base, "param", "set", "servo", "drive_right", "PB09")
        for value in ("19", "65536"):
            self.invoke(3, *command, value, "--unit", "rad/s", "--out", "bad")
        result = self.gx(*command, "900", "--unit", "rad/s", "--out", "edited")
        self.assertTrue(result["catalog_range_complete"])
        self.assertEqual(result["owner"], "amp_right")
        self.assertEqual(self.gx("--project", "edited", "param", "get", "servo", "drive_left", "PB09")["value"], 823)
        change, = self.gx("diff", base, "edited")["changes"]
        self.assertEqual((change["pointer"], change["requires_program_build"]), ("/amplifiers/amp_right/PB09", False))
        def swap(hardware):
            left, right = hardware["axes"]
            left["amplifier"], right["amplifier"] = right["amplifier"], left["amplifier"]
        edit(self.work / "edited/hardware.json", swap)
        result = self.gx("diff", base, "edited")
        self.assertTrue(result["topology_changed"])
        self.assertIn("servo.json", result["impact_unknown"])
        self.assertIsNone(result["requires_program_build"])

    def test_conflicts_and_paths(self):
        base = shutil.copytree(DEMO, self.work / "base")
        export = ("--project", base, "export", "--out")
        self.invoke(5, *export, base / "nested")
        self.invoke(5, *export, base)
        (self.work / "link").symlink_to(base, target_is_directory=True)
        self.invoke(3, *export, "link/escape")
        (base / "external").symlink_to(CASE)
        self.invoke(3, *export, "bad")
        self.assertFalse((self.work / "bad").exists())

    def test_bad_project(self):
        for index, (name, change, expected) in enumerate([
            ("hardware.json", lambda x: x["axes"][1].update(axis_no=1), 3),
            ("hardware.json", lambda x: x["axes"][0]["amplifier"].update(channel=1), 4),
            ("hardware.json", lambda x: x["axes"][0].update(id="DRIVE_RIGHT"), 3),
            ("plc/build.json", lambda x: x["programs"][0].update(body="../outside.st"), 3),
            ("plc/build.json", lambda x: x["programs"][0].update(execution="event"), 4),
            ("plc/labels.json", lambda x: x["globals"].append({"name":"bad", "type":"INT", "device":"D7"}), 3),
            ("plc/labels.json", lambda x: x["globals"][0].update(device="D1023"), 3),
            ("plc/labels.json", lambda x: x["locals"]["MAIN"][0].update(name="DRIGHTCOMMAND"), 3),
        ]):
            with self.subTest(index=index):
                project = shutil.copytree(DEMO, self.work / str(index))
                edit(project / name, change)
                self.invoke(expected, "--project", project, "validate", "--level", "project")
        (project / "hardware.json").write_text('{"cpu":1,"cpu":2}')
        self.invoke(2, "--project", project, "inspect")

    def test_reserved_names(self):
        project = shutil.copytree(F, self.work / "test")
        for name in ("D7", "X0", "sm400", "M0", "K1", "W7", "SD0", "HFF", "TC1"):
            with self.subTest(name=name):
                for file in ("plc/labels.json", "plc/COPY_TEST.st"):
                    (project / file).write_text((F / file).read_text().replace("dInput", name))
                result = self.invoke(3, "--project", project, "build", "--target", "FX5UCPU", "--emit", "code", "--out", "bad")
                self.assertEqual(result["diagnostics"][0]["code"], "E_LABEL_NAME")
                self.assertFalse((self.work / "bad").exists())

    def test_st_diagnostics(self):
        project = shutil.copytree(F, self.work / "test")
        for source, expected in [
            ("dOutput := dInput", 3), ("dOutput := other;", 3), ("dOutput := dInput + 1;", 4),
            ("dOutput := dInput; WHILE TRUE DO dOutput := dInput; END_WHILE;", 4), ("dOutput := @;", 3),
        ]:
            with self.subTest(source=source):
                (project / "plc/COPY_TEST.st").write_text("(* header *)\n" + source)
                result = self.invoke(expected, "--project", project, "build", "--target", "FX5UCPU", "--out", "bad")
                self.assertEqual(result["diagnostics"][0]["line"], 2)
                self.assertFalse((self.work / "bad").exists())

    def test_ir_and_missing_formats(self):
        for project, model in [(R, "R04CPU"), (F, "FX5UCPU")]:
            self.gx("--project", project, "check")
            self.invoke(4, "--project", project, "validate", "--level", "target")
            command = ("--project", project, "build", "--target", model)
            self.gx(*command, "--emit", "ir", "--out", model)
            ir = json.loads((self.work / model / "program.ir.json").read_bytes())
            op, = ir["operations"]
            self.assertEqual(op["source"]["devices"], ["D6", "D7"])
            self.assertEqual(op["destination"]["devices"], ["D100", "D101"])
            self.assertEqual((op["op"], ir["execution"], ir["end_program"]), ("copy_i32", "scan", True))
            self.gx("simulate", "--build", model, "--case", CASE, "--engine", "ir", "--out", model + "-ir")
            for emit in ("code", "image"):
                if project == F and emit == "code":
                    continue
                directory = model + "-" + emit
                result = self.invoke(4, *command, "--emit", emit, "--out", directory)
                diagnostic, = result["diagnostics"]
                self.assertIn("needed_evidence", diagnostic)
                self.assertEqual(diagnostic["code"], "E_TARGET_ENCODING_UNVERIFIED" if project == R else "E_TARGET_CONTAINER_UNVERIFIED")
                self.assertFalse((self.work / directory / "program.bin").exists())
                info = self.gx("artifact", "inspect", directory)
                self.assertFalse(info["compiled"] or info["transfer_eligible"] or info["image_generated"])
                self.assertEqual(info["code_generated"], project == F)
        self.invoke(3, "--project", F, "build", "--target", "R04CPU", "--out", "bad")
        self.invoke(4, "simulate", "--build", "R04CPU", "--case", CASE, "--engine", "target", "--out", "bad")

    def test_unverified_image_and_rewritten_claims(self):
        self.invoke(4, "--project", F, "build", "--target", "FX5UCPU", "--out", "partial")
        path = self.work / "partial/verification.json"
        edit(path, lambda doc: doc.update(bench_execution=True))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        edit(path.with_name("build.json"), lambda doc: doc["outputs"].update({"verification.json": digest}))
        result = self.invoke(5, "artifact", "inspect", "partial")
        self.assertEqual(result["diagnostics"][0]["code"], "E_BUILD_EVIDENCE")
        symbols = path.with_name("symbols.json")
        edit(symbols, lambda data: data[0].update(devices=["D7", "D8"]))
        digest = hashlib.sha256(symbols.read_bytes()).hexdigest()
        edit(path.with_name("build.json"), lambda doc: doc["outputs"].update({"symbols.json": digest}))
        result = self.invoke(5, "artifact", "inspect", "partial")
        self.assertEqual(result["diagnostics"][0]["code"], "E_IR_BINDING")

    def test_code_and_vectors(self):
        for folder in ("first", "second"):
            self.gx("--project", F, "build", "--target", "FX5UCPU", "--emit", "code", "--out", folder)
        self.assertEqual(snapshot(self.work / "first"), snapshot(self.work / "second"))
        code = self.work / "first/code.bin"
        self.assertEqual(code.read_bytes().hex(), "40809001acc009000648644840809001acc00900074865483fe0")
        for engine in ("ir", "target"):
            self.gx("simulate", "--build", "first", "--engine", engine, "--case", CASE, "--out", engine)
            result = json.loads((self.work / engine / "simulation.json").read_bytes())
            self.assertEqual([r["output"] for r in result["results"]], json.loads(CASE.read_bytes())["inputs"])
            self.assertEqual(result["results"][-1]["destination_words"], [0x5678, 0x1234])
            self.assertTrue(result["non_destination_words_preserved"])
        code.write_bytes(code.read_bytes()[:-2])
        self.invoke(5, "artifact", "inspect", "first")
        self.invoke(5, "simulate", "--build", "first", "--engine", "target", "--case", CASE, "--out", "bad")

    def test_fx5_decoder_and_memory_boundaries(self):
        package = self.work / "simulator"
        subprocess.run(["dpkg-deb", "-x", ROOT / "fx5u-sim_0.1.1_all.deb", package], check=True)
        sys.path.insert(0, str(package / "usr/lib/fx5u-sim"))
        self.addCleanup(sys.path.pop, 0)
        sim = importlib.import_module("fx5sim")
        project = shutil.copytree(F, self.work / "copy")
        rng = random.Random(528)
        inputs = json.loads(CASE.read_bytes())["inputs"] + [rng.randrange(-2**31, 2**31) for _ in range(64)]
        for src, dst in [(6, 100), (0, 7998), (7998, 0), (2047, 32), (4095, 2048)]:
            with self.subTest(src=src, dst=dst):
                labels = json.loads((F / "plc/labels.json").read_bytes())
                labels["globals"][0]["device"] = f"D{src}"
                labels["globals"][1]["device"] = f"D{dst}"
                (project / "plc/labels.json").write_text(json.dumps(labels))
                folder = self.work / f"code-{src}"
                self.gx("--project", project, "build", "--target", "FX5UCPU", "--emit", "code", "--out", folder)
                info = self.gx("artifact", "inspect", folder)
                extended = any(2047 <= n <= 4095 for n in (src, dst))
                self.assertEqual(any("D2048" in line for line in info["verification"]["limitations"]), extended)
                code = (folder / "code.bin").read_bytes()
                binary = self.work / "copy.fx5code"
                binary.write_bytes(struct.pack("<I", len(code) // 2) + code)
                cpu = sim.CPU(sim.Program(binary), sim.Profile(None))
                for index in range(8000):
                    cpu.write(sim.device(f"D{index}"), index ^ 0xA55A)
                for value in inputs:
                    pair = struct.unpack("<HH", struct.pack("<i", value))
                    cpu.write(sim.device(f"D{src}"), pair[0])
                    cpu.write(sim.device(f"D{src+1}"), pair[1])
                    expected = cpu.memory["D"][:]
                    expected[dst], expected[dst + 1] = pair
                    cpu.step()
                    self.assertEqual(cpu.memory["D"], expected)

    def test_other_addresses_and_statement_order(self):
        project = shutil.copytree(F, self.work / "unseen")
        def new_addresses(doc):
            doc["globals"][0]["device"] = "D30"
            doc["globals"][1]["device"] = "D4020"
        edit(project / "plc/labels.json", new_addresses)
        path = project / "plc/COPY_TEST.st"
        path.write_text("dOutput := dInput;\ndInput := dOutput;\n")
        command = ("--project", project, "build", "--target", "FX5UCPU", "--emit", "code", "--out")
        self.gx(*command, "left")
        path.write_text("dInput := dOutput;\ndOutput := dInput;\n")
        self.gx(*command, "right")
        self.assertNotEqual((self.work / "left/code.bin").read_bytes(), (self.work / "right/code.bin").read_bytes())
        text = (self.work / "right/listing.txt").read_text()
        self.assertLess(text.index("MOV D4021 D31"), text.index("MOV D30 D4020"))
        self.assertTrue(self.gx("artifact", "inspect", "right")["verification"]["decoded_against_ir"])


if __name__ == "__main__":
    unittest.main()
