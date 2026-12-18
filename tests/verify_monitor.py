"""Run against rebuilt desktop packages. The only TCP peer is a new loopback simulator."""
import json
import runpy
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
executable = shutil.which("gx-monitor")
if not executable:
    raise SystemExit("새로 빌드한 gx-monitor와 fx5u-sim을 준비하고 gx-monitor 경로를 PATH에 추가하세요.")
MONITOR = Path(executable).resolve()
LIB = MONITOR.parents[1] / "lib"
sys.path[:0] = [str(LIB / "python3/dist-packages"), str(LIB / "fx5u-sim")]
app = SimpleNamespace(**runpy.run_path(str(MONITOR), run_name="gx_monitor_verify"))

import fx5sim
from gxst import compile_source
from gxstudio import ReviewWindow

MODEL = "FX5U-32MT/ES (0x4A29)"
POSITION = "HighSpeedIO21001"


class Desktop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = app.Gtk.Application()
        if not cls.application.register():
            raise RuntimeError("GTK application registration failed")
        cls.monitor = app.Monitor(cls.application)
        cls.addClassCleanup(cls.monitor.window.destroy)
        cls.monitor.open_parameters(None)
        cls.settings = cls.monitor.parameters.data
        cls.initial = cls.settings.encode()

    def setUp(self):
        self.settings.load(self.initial)

    def test_editor_and_review(self):
        examples = ROOT / "examples"
        editor = self.monitor.editor
        editor.load_source(app.Gio.File.new_for_path(str(examples / "Counter.xml")))
        self.assertEqual((editor.labels["QTY"], editor.labels["INSENSOR"]), ("D100", "X10"))
        for source, labels in [(editor.project.source, editor.labels), ((examples / "Counter.st").read_text(), {})]:
            segment = compile_source(source, labels)
            self.assertEqual(segment.data, (examples / "Counter.fx5code").read_bytes())
            self.assertEqual(segment.pcode, (examples / "Counter.pcode").read_bytes())
        window = ReviewWindow(self.monitor.window)
        self.addCleanup(window.destroy)

        def content(index):
            buffer = window.tabs.get_nth_page(index).get_child().get_buffer()
            return buffer.get_text(*buffer.get_bounds(), True)

        base = examples / "two_axis"
        window.load(base, False)
        self.assertIn("823 rad/s", content(0))
        self.assertIn("D6, D7", content(1))
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder) / "candidate"
            subprocess.run([ROOT / "gx", "--project", base, "param", "set", "motion", "drive_right", "Pr.9", "1200", "--unit", "ms", "--out", copy], check=True, stdout=subprocess.PIPE)
            window.load(copy, True)
            self.assertIn("1000 ms  →  1200 ms", content(2))
            self.assertIn("1건", content(2))
        window.load(ROOT / "tests/fixtures/copy_i32_fx5u", False)
        self.assertEqual(window.tabs.get_n_pages(), 2)
        self.assertIn("FX5UCPU", content(0))
        self.assertIn("D100, D101", content(1))

    def test_all_servo_catalog_limits(self):
        data = self.settings
        fields = {(page, key): field for page, spec in data.servo.items() for key, field in spec["fields"].items()}
        self.assertEqual((len(data.servo), len(fields)), (25, 2821))
        for side in (0, 1):
            for (page, key), field in fields.items():
                data.change(page, key, field["limits"][0][side])
            saved = data.encode()
            data.load(saved)
            self.assertEqual(data.encode(), saved)
            for (page, key), field in fields.items():
                for pair in field["limits"][1:]:
                    data.change(page, key, pair[side])
            self.assertFalse(data.problems())
        for (page, key), field in fields.items():
            invalid = "ZZZZ"
            if field["type"] == "Dec":
                invalid = str(max(Decimal(hi) for _, hi in field["limits"]) + 1)
            data.change(page, key, invalid)
        self.assertEqual(set(data.problems()), set(fields))
        with self.assertRaises(ValueError):
            data.encode()

    def test_servo_modes_precision_and_rejected_import(self):
        data = self.settings
        model = "MR-J4-B"
        self.assertEqual(data.state(model)[0]["PB09"], "PA08")
        data.change(model, "PA08", "0003")
        self.assertNotIn("PB09", data.state(model)[0])
        data.change(model, "PB09", "901")
        self.assertEqual(data.value("MR-J4-A", "PB09"), "823")
        saved = data.encode()
        data.load(saved)
        self.assertEqual(data.value(model, "PB09"), "901")
        for key, value in [("PB09", "19"), ("PB09", "65536"), ("PB09", "20.000000000000000000000000001"), ("PB08", "37.01"), ("PA08", "ffff")]:
            doc = json.loads(self.initial)
            doc["changes"] = [[model, key, value]]
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                data.load(json.dumps(doc).encode())
            self.assertEqual(data.encode(), saved)
        data.change(POSITION, "1205", "100.000000000000000000000000001")
        self.assertIn((POSITION, "1205"), data.problems())

    def test_positioning_round_trip(self):
        data = self.settings
        for i in range(4):
            for offset, value in [(1101, 1), (1205, 150000), (1209, 200), (1213, 1200), (1217, 800)]:
                data.change(POSITION, str(offset + i), str(value))
            self.assertEqual(data.watch(POSITION, str(1205 + i)), f"SD{5516 + i * 40}:DINT")
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "four.gxparam"
            file.write_bytes(data.encode())
            profile = fx5sim.Profile(file)
            for axis in profile.axes.values():
                self.assertEqual((axis.maximum, axis.bias, axis.acceleration, axis.deceleration), (150000, 200, 1200, 800))
        data.change(POSITION, "1209", "150001")
        self.assertIn((POSITION, "1209"), data.problems())
        data.change(POSITION, "1101", "2")
        self.assertTrue(any("중복" in msg for msg in data.problems().values()))

    def test_pid_limits_and_address_aliases(self):
        data = self.settings
        for i in range(1, 17):
            for key, value in [("enable", "1"), ("sv", "1"), ("pv.addr", f"D{i}"), ("mv.addr", f"D{i+100}"),
                               ("kp", "10"), ("ti", "2"), ("td", "0"), ("start.addr", f"M{i}")]:
                data.change("PID", f"{i}.{key}", value)
        self.assertFalse(data.problems())
        data.change("PID", "16.pv.addr", "D0001")
        self.assertIn(("PID", "16.pv.addr"), data.problems())
        data.change("PID", "1.upper", "5")
        data.change("PID", "1.lower", "5")
        data.change("PID", "2.ts", "1000")
        data.change("PID", "3.start.addr", "X8")
        self.assertTrue({("PID", "1.upper"), ("PID", "2.cycle"), ("PID", "3.start.addr")} <= data.problems().keys())


class ScriptedSocket:
    """One reply per request, split into single bytes to exercise framing."""
    def __init__(self, replies):
        self.replies = iter(replies)
        self.requests = []
        self.buffer = bytearray()

    def sendall(self, frame):
        self.requests.append(frame)
        self.buffer.extend(next(self.replies))

    def recv(self, size):
        if not self.buffer:
            return b""
        return bytes([self.buffer.pop(0)])


def reply(data):
    return bytes.fromhex("d0 00 00 ff ff 03 00") + struct.pack("<HH", len(data) + 2, 0) + data


class Communication(unittest.TestCase):
    def test_loopback_read_write(self):
        cpu = fx5sim.CPU(fx5sim.Program(ROOT / "examples/Counter.st"), fx5sim.Profile(None))
        with patch.object(fx5sim.LocalLink, "endpoint", ("127.0.0.1", 0)):
            link = fx5sim.LocalLink(cpu)
        self.addCleanup(link.close)
        self.assertEqual(link.server_address[0], "127.0.0.1")
        with socket.create_connection(link.server_address, timeout=3) as sock:
            self.assertEqual(app.read_model(sock), MODEL)
            for address, value in [("D7998:DINT", -2147483648), ("D7998:DINT", 2147483647), ("D7997", 65535), ("M7679", 1), ("M7679", 0)]:
                target = app.watch_device(address)
                before, = app.read_devices(sock, target, app.width(target))
                change = app.Change(target, before, value)
                self.assertIn("재조회 일치", app.write_once(sock, MODEL, change, threading.Event()))
                self.assertEqual(app.read_devices(sock, target, app.width(target))[0], value)
            self.assertEqual(app.read_devices(sock, app.watch_device("D7997"), 3), (65535, 65535, 32767))

    def test_lost_write_response_and_stale_readback(self):
        identity = reply(b"FX5U-32MT/ES".ljust(16) + struct.pack("<H", 0x4A29))
        old = reply(struct.pack("<i", 1))
        change = app.Change(app.watch_device("D6:DINT"), 1, -70000)
        for replies, message, count in [
            ([identity, old, b""], "결과 미확인", 1),
            ([identity, old, reply(b""), b""], "재조회 실패", 1),
            ([identity, old, reply(b""), old], "재조회 불일치", 1),
            ([identity, old, reply(b"")[:-2] + b"\x56\xc0"], "거부", 1),
            ([identity, reply(struct.pack("<i", 65537))], "바뀌어", 0),
            ([reply(b"FX5U-64MT/ES".ljust(16) + struct.pack("<H", 0x4A2B))], "CPU 정보", 0),
            ([identity, old], "취소", 0),
        ]:
            sock = ScriptedSocket(replies)
            stop = threading.Event()
            if message == "취소":
                stop.set()
            with self.subTest(reason=message), self.assertRaisesRegex(ValueError, message):
                app.write_once(sock, MODEL, change, stop)
            writes = [frame for frame in sock.requests if frame[11:13] == b"\x01\x14"]
            self.assertEqual(len(writes), count)
            if writes:
                self.assertEqual(writes[0][15:], b"\x06\x00\x00\xa8\x02\x00" + struct.pack("<i", -70000))

    def test_invalid_frames_and_ranges(self):
        for address in ("D7999:DINT", "D0:DINT,D1", "D1-D65", "M0,M0", "X8", "X7-Y10"):
            with self.subTest(address=address), self.assertRaises(ValueError):
                app.parse_ranges(address)
        for name in ("D8000", "M7680", "X0", "Y0", "SD5516:DINT"):
            self.assertFalse(app.writable(MODEL, app.watch_device(name)))
        for response in (reply(b"\x11"), reply(b"\x20"), reply(b"\x00\x00"), b"\x00" * 11):
            with self.assertRaises(ValueError):
                app.read_devices(ScriptedSocket([response]), app.watch_device("M0"), 1)


if __name__ == "__main__":
    unittest.main()
