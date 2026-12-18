"""Run regression checks on the .deb without installing it or connecting to a PLC."""
import importlib
import json
import socket
import struct
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


class SimulatorChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = Path(__file__).resolve().parent
        metadata = (source / "DEBIAN/control").read_text(encoding="utf-8")
        version = next(line.split()[1] for line in metadata.splitlines() if line.startswith("Version:"))
        archive = source.parent / f"fx5u-sim_{version}_all.deb"
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        subprocess.run(["dpkg-deb", "--extract", archive, cls.root], check=True)
        cls.examples = cls.root / "usr/share/fx5u-sim/examples"
        sys.path.insert(0, str(cls.root / "usr/lib/fx5u-sim"))
        cls.addClassCleanup(sys.path.pop, 0)
        cls.sim = importlib.import_module("fx5sim")

    def program(self, text):
        path = self.root / "test.st"
        path.write_text(text, encoding="utf-8")
        return self.sim.CPU(self.sim.Program(path), self.sim.Profile(self.examples / "Move.gxparam"))

    def read(self, cpu, names):
        return [cpu.read(self.sim.device(address)) for address in names.split()]

    def write(self, cpu, **values):
        for address, value in values.items():
            cpu.write(self.sim.device(address), value)

    def scan(self, cpu, count):
        for _ in range(count):
            cpu.step()

    def test_counter_sources(self):
        for suffix in ("st", "xml", "fx5code"):
            with self.subTest(suffix=suffix):
                cpu = self.sim.CPU(self.sim.Program(self.examples / f"Counter.{suffix}"), self.sim.Profile(None))
                self.write(cpu, X10=1, Y10=1, D101=3)
                self.scan(cpu, 2)
                self.assertEqual(self.read(cpu, "D100 M0 M15"), [2, 0, 0])
                cpu.step()
                self.write(cpu, X7=1)
                cpu.step()
                self.assertEqual(self.read(cpu, "D100 M0 M15 SD420"), [3, 1, 1, 4])

    def test_counter_latch_reset_and_timer(self):
        cpu = self.program("OUT_C(X0, C0, D10); RST(X1, C0); OUT_C(X0, C1, K0); OUT_T(X0, T0, K1); OUT_T(X0, ST0, K1);")
        self.write(cpu, X0=1, D10=1)
        self.scan(cpu, 5)
        self.write(cpu, D10=5, X0=0)
        cpu.step()
        self.write(cpu, X0=1)
        self.scan(cpu, 5)
        self.assertEqual(self.read(cpu, "CN0 CS0 CN1 CS1 TS0 STS0"), [1, 1, 1, 1, 0, 1])
        self.write(cpu, X1=1)
        self.scan(cpu, 5)
        self.assertEqual(self.read(cpu, "CN0 CS0 TS0"), [0, 0, 1])

    def test_invalid_instructions(self):
        path = self.root / "bad.fx5code"
        for words in ((0xE03F,), (0xE029, 0xE03F), (0x8000, 1, 0xE03F), (0xE012,)):
            path.write_bytes(struct.pack(f"<I{len(words)}H", len(words), *words))
            with self.assertRaises(ValueError):
                self.sim.Program(path)

    def test_scan_rollback(self):
        cpu = self.program("D2 := D2 + 1; WHILE X0 DO D3 := 7; END_WHILE;")
        cpu.step()
        self.write(cpu, X0=1)
        with self.assertRaisesRegex(ValueError, "100,000"):
            cpu.step()
        self.assertEqual(self.read(cpu, "D2 D3 SD420"), [1, 0, 1])
        cpu.reset(cpu.program, cpu.profile)
        self.assertFalse(cpu.fault)

    def test_one_pulse_each_direction(self):
        for target in (1, -1):
            cpu = self.program(f"DRVI(X0, {target}, 1, K1, M0);")
            self.write(cpu, X0=1)
            cpu.step()
            self.scan(cpu, 100)
            self.assertEqual(self.read(cpu, "SD5500 SM5516 M0"), [0, 1, 0])
            cpu.step()
            self.assertEqual(self.read(cpu, "SD5500 SM5516 M0"), [target & 65535, 0, 1])

    def test_no_drift_at_constant_speed(self):
        # 40,000 pps, a 40 ms ramp and then 400 full pulses per 10 ms scan.
        cpu = self.program("DDRVA(X0, 5000000, 40000, K1, M1);")
        cpu.reset(cpu.program, self.sim.Profile(self.axis_file({1101: 1, 1205: 100000, 1213: 100})))
        self.write(cpu, X0=1)
        self.scan(cpu, 5)
        for scan in range(1, 10001):
            cpu.step()
            self.assertEqual(cpu.axes[1].position, 800 + scan * 400)

    def axis_file(self, entries):
        path = self.root / "test.gxparam"
        config = json.loads((self.examples / "Move.gxparam").read_text(encoding="utf-8"))
        config["changes"] = [["HighSpeedIO21001", str(key), str(value)] for key, value in entries.items()]
        path.write_text(json.dumps(config), encoding="utf-8")
        return path

    def test_four_independent_axes(self):
        cpu = self.program("DRVA(X0, 100, 500, K1, M0); DRVI(X0, -200, 600, K2, M2); DDRVA(X0, -70000, 80000, K3, M4); DDRVI(X0, 76000, 60000, K4, M6);")
        cpu.reset(cpu.program, self.sim.Profile(self.axis_file({1101: 1, 1102: 1, 1103: 1, 1104: 1})))
        # When restarted at the same absolute targets, only the two relative axes emit pulses.
        for expected, active in (([100, -200, -70000, 76000], [1, 1, 1, 1]), ([100, -400, -70000, 152000], [0, 1, 0, 1])):
            self.write(cpu, X0=1)
            cpu.step()
            self.assertEqual(self.read(cpu, "SM5516 SM5517 SM5518 SM5519"), active)
            self.scan(cpu, 160)
            self.assertEqual([axis.position for axis in cpu.axes.values()], expected)
            self.assertEqual(self.read(cpu, "M0 M1 M2 M3 M4 M5 M6 M7"), [1, 0, 1, 0, 1, 0, 1, 0])
            self.write(cpu, X0=0)
            cpu.step()

    def test_change_while_moving(self):
        cpu = self.program("DRVA(X0,D200,D201,K1,M100);")
        self.write(cpu, X0=1, D200=4000, D201=1000)
        self.scan(cpu, 101)
        self.write(cpu, D200=2500, D201=500)
        self.scan(cpu, 30)
        self.assertEqual(self.read(cpu, "SD5504 SM5516"), [500, 1])
        self.scan(cpu, 340)
        self.assertEqual(self.read(cpu, "SD5500 M100 M101"), [2500, 1, 0])

    def test_reverse_and_restart_relative_to_origin(self):
        cpu = self.program("DRVI(X0,D10,1000,K1,M20);")
        self.write(cpu, X0=1, D10=500)
        self.scan(cpu, 110)
        self.write(cpu, X0=0)
        cpu.step()
        self.write(cpu, X0=1, D10=4000)
        self.scan(cpu, 101)
        self.write(cpu, D10=-750)
        self.scan(cpu, 31)
        self.assertEqual(self.read(cpu, "SM5500 SM5516 M20"), [1, 0, 0])
        self.scan(cpu, 250)
        self.assertEqual(cpu.axes[1].position, -250)
        self.assertEqual(self.read(cpu, "M20 M21"), [1, 0])

    def test_busy_axis_and_interruption(self):
        cpu = self.program("DRVA(X0,4000,D20,K1,M0); DRVA(X1,200,100,K1,M2);")
        self.write(cpu, X0=1, D20=1000)
        self.scan(cpu, 100)
        self.write(cpu, X1=1)
        cpu.step()
        self.assertEqual(self.read(cpu, "M2 M3 SM8329 SM5516"), [0, 1, 1, 1])
        cpu.step()
        self.assertEqual(self.read(cpu, "M3 SM8329"), [1, 0])
        self.write(cpu, D20=0)
        self.scan(cpu, 31)
        self.assertEqual(self.read(cpu, "M0 M1 SM8329 SM5516"), [0, 1, 1, 0])
        self.assertTrue(0 < cpu.axes[1].position < 4000)

    def test_slmp_word_pair_and_rejected_write(self):
        cpu = self.program("M0 := X0;")
        with patch.object(self.sim.LocalLink, "endpoint", ("127.0.0.1", 0)):
            link = self.sim.LocalLink(cpu)
        self.addCleanup(link.close)
        with socket.create_connection(link.server_address, timeout=3) as sock, sock.makefile("rb") as stream:
            def request(command, kind, number, value):
                body = struct.pack("<HHH3sBH", 16, command, 0, number.to_bytes(3, "little"), kind, 2) + value
                sock.sendall(bytes.fromhex("50 00 00 ff ff 03 00") + struct.pack("<H", len(body)) + body)
                self.assertEqual(stream.read(7), bytes.fromhex("d0 00 00 ff ff 03 00"))
                length, = struct.unpack("<H", stream.read(2))
                return stream.read(length)

            pair = struct.pack("<i", -70000)
            self.assertEqual(request(0x1401, 0xA8, 200, pair), b"\0\0")
            self.assertEqual(request(0x0401, 0xA8, 200, b""), b"\0\0" + pair)
            self.assertNotEqual(request(0x1401, 0xA8, 7999, pair), b"\0\0")
            self.assertNotEqual(request(0x1401, 0xA9, 5500, pair), b"\0\0")
            self.assertEqual(self.read(cpu, "D7999 SD5500"), [0, 0])


if __name__ == "__main__":
    unittest.main()
