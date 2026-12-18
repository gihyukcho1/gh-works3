"""Build a private .deb using the supplied GX Works3 1.002C syntax and parameter tables."""
import hashlib
import json
import shutil
import subprocess
import zlib
from io import BytesIO
from pathlib import Path
from struct import unpack
from tempfile import TemporaryDirectory

from gx_catalog import parameter_catalog


def gold_records(data):
    stream = BytesIO(data)

    def word():
        return unpack("<H", stream.read(2))[0]

    def string():
        start = stream.tell()
        while word():
            pass
        return data[start:stream.tell()-2].decode("utf-16-le", "surrogatepass")

    if string() != "GOLD Parser Tables/v1.0":
        raise ValueError("GOLD v1.0 테이블이 아닙니다.")
    while stream.tell() < len(data):
        if stream.read(1) != b"M":
            raise ValueError("문법 레코드 시작 오류")
        row = []
        for _ in range(word()):
            match stream.read(1):
                case b"E":
                    row.append(None)
                case b"b" | b"B":
                    row.append(stream.read(1)[0])
                case b"I":
                    row.append(word())
                case b"S":
                    row.append(string())
                case _:
                    raise ValueError("문법 테이블의 필드가 손상되었습니다.")
        yield chr(row[0]), row[1:]


def grammar(dll):
    signature = "GOLD Parser Tables/v1.0\0".encode("utf-16-le")
    offset = 0
    while True:
        start = dll.index(signature, offset)
        size = int.from_bytes(dll[start-4:start], "little")
        offset = start + size
        data = dll[start:offset]
        if hashlib.sha256(data).hexdigest() == "e6ba7caab08b4fc8bec709c71ef721fd8f476e87d8bc3f84231c1e7dacce90c3":
            break
    records = list(gold_records(data))
    sets = {row[0]: row[1] for kind, row in records if kind == "C"}
    symbols, lexer, rules, actions = [], [], [], []
    for kind, row in records:
        match kind:
            case "S":
                symbols.append(row[1])
            case "D":
                transitions = {c: row[j+1] for j in range(4, len(row), 3) for c in sets[row[j]]}
                lexer.append([row[2] if row[1] else None, transitions])
            case "R":
                rules.append([row[1], len(row)-3])
            case "L":
                actions.append({row[j]: row[j+1:j+3] for j in range(2, len(row), 4)})
    tables = [symbols, lexer, rules, actions]
    if list(map(len, tables)) != [301, 386, 327, 462]:
        raise ValueError("GX Works3 1.002C ST 문법 테이블이 불완전합니다.")
    return zlib.compress(json.dumps(tables, separators=(",", ":")).encode(), 9)


def build():
    cabinet = Path("GX Works3 (INSTALL)/Disk1/GXW3/data1.cab")
    translator = "Melco.GXW3.Utility.Managed.Translator.Parser.CommonTranslator.dll"
    with TemporaryDirectory() as temp:
        root = Path(temp)
        subprocess.run(["unshield", "-g", "GPPW3_Multi", "-d", temp, "x", cabinet, translator], check=True)
        package = root / "gx-monitor"
        shutil.copytree("gx-monitor", package, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        docs = package / "usr/share/gx-monitor"
        (docs / "parameters.z").write_bytes(parameter_catalog(cabinet.parent, root))
        (docs / "examples").mkdir()
        for name in ("Counter.st", "Counter.xml", "Counter.pcode", "Counter.fx5code"):
            shutil.copyfile(Path("examples") / name, docs / "examples" / name)
        shutil.copytree("examples/two_axis", docs / "examples/two_axis")
        for name in ("README.md", "OFFLINE.md", "gx-monitor-preview.png", "gx-parameters-preview.png", "gx-pid-preview.png", "gx-servo-preview.png", "gx-pins-preview.png"):
            shutil.copyfile(name, docs / name)
        parser = package / "usr/lib/python3/dist-packages/gxst/grammar.z"
        parser.write_bytes(grammar((root / "GPPW3_Multi" / translator).read_bytes()))
        for item in [package, *package.rglob("*")]:
            item.chmod(0o755 if item.is_dir() or item.parent.name == "bin" else 0o644)
        subprocess.run(["dpkg-deb", "--root-owner-group", "--build", package, "."], check=True)


if __name__ == "__main__":
    build()
