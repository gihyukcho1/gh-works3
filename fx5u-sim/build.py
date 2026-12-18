"""Build a standalone simulator with a private copy of the GX Monitor 0.5.0 ST front end."""
import json
import shutil
import subprocess
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory


def build():
    src = Path(__file__).resolve().parent
    reference = src.parent / "gx-monitor_0.5.0_all.deb"
    with TemporaryDirectory() as folder:
        tmp = Path(folder)
        archive = tmp / "reference"
        subprocess.run(["dpkg-deb", "--extract", reference, archive], check=True)
        pkg = tmp / "fx5u-sim"
        for name in ("DEBIAN", "usr"):
            shutil.copytree(src / name, pkg / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        core = pkg / "usr/lib/fx5u-sim/fx5sim"
        modules = archive / "usr/lib/python3/dist-packages/gxst"
        for name in ("_compiler.py", "_encoder.py", "_gx3.py", "_parser.py", "_xml.py", "grammar.z"):
            shutil.copyfile(modules / name, core / name)
        share = pkg / "usr/share/fx5u-sim"
        assets = archive / "usr/share/gx-monitor"
        for name in ("st.lang", "gx-dark.xml", "examples/Counter.st", "examples/Counter.xml", "examples/Counter.fx5code"):
            shutil.copyfile(assets / name, share / name)
        catalog = json.loads(zlib.decompress((assets / "parameters.z").read_bytes()))
        fields = catalog["FX5UCPU"]["HighSpeedIO21001"]["fields"]
        defaults = {key: f["initial"] for key, f in fields.items() if f["group"] == 1 and f["type"] != "Title"}
        if len(defaults) != 128:
            raise ValueError("FX5U 위치결정 기본표가 일치하지 않습니다.")
        (core / "axis.json").write_text(json.dumps(defaults), encoding="utf-8")
        shutil.copyfile(src / "README.md", share / "README.md")
        for item in [pkg, *pkg.rglob("*")]:
            item.chmod(0o755 if item.is_dir() or item.parent.name == "bin" else 0o644)
        subprocess.run(["dpkg-deb", "--root-owner-group", "--build", pkg, src.parent], check=True)


if __name__ == "__main__":
    build()
