"""Read unprotected FX5U parameters and ST programs and save source-only working copies."""
import re
import sqlite3
from contextlib import closing
from copy import copy
from io import BytesIO
from struct import unpack_from
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from ._encoder import DIRECT, device
from ._parser import parse


def _database(archive, name):
    connection = sqlite3.connect(":memory:")
    connection.deserialize(archive.read(name))
    connection.execute("PRAGMA trusted_schema=OFF")
    connection.execute("PRAGMA query_only=ON")
    return connection


def _bindings(archive):
    query = """
        SELECT n.ColumnStrValue, l.LabelTypeID, r.BitCount, t.ColumnIntValue, c.ColumnStrValue,
               d.MELSECDevice, d.ManualSet, d.InitialValue, d.UseBit, d.BaseRegister, a.RowID
        FROM RowTbl r JOIN LabelTbl l USING (LabelID)
        JOIN ColumnDataTbl n USING (LabelID, RowID)
        LEFT JOIN ColumnDataTbl t ON t.LabelID=r.LabelID AND t.RowID=r.RowID AND t.ColumnID=3
        LEFT JOIN ColumnDataTbl c ON c.LabelID=r.LabelID AND c.RowID=r.RowID AND c.ColumnID=1
        LEFT JOIN DeviceAssignTbl d USING (LabelID, RowID)
        LEFT JOIN ArrayInfoTbl a USING (LabelID, RowID)
        WHERE n.ColumnID=2 AND l.LabelTypeID IN (5121,5122) AND n.ColumnStrValue<>''
    """
    labels = {}
    with closing(_database(archive, "LabelData.db")) as connection:
        for row in connection.execute(query):
            name, group, count, type_id, storage, addr, manual, init, bit, base, array = row
            key = name.upper()
            if key in labels or group != 5122 or storage != "VAR_GLOBAL" or str(count) != "1" or manual != 1 or init or bit or base or array is not None:
                labels[key] = None
                continue
            if not addr or not DIRECT.fullmatch(addr):
                labels[key] = None
                continue
            arg = device(addr)
            labels[key] = str(arg) if type_id == (1 if arg.bit else 2) else None
    return labels


def _qpg_title(data):
    # FX5U QPG 0x0204 has a section directory at byte 512.
    if len(data) < 524 or data[:4] != b"\x00\x01\x04\x02" or data[26:28] != b"\x10\x02":
        raise ValueError("지원하지 않는 FX5U 이전 빌드 헤더입니다.")
    code, size = unpack_from("<II", data, 8)
    marker, length, fixed, extra = unpack_from("<IIHH", data, 512)
    end = 524 + 12 * (fixed + extra)
    if marker != 0xFFFFFFFF or size != len(data) or not end <= code == length + 524 <= size:
        raise ValueError("이전 빌드의 QPG 섹션 크기가 잘못되었습니다.")
    entries = [unpack_from("<III", data, i) for i in range(524, end, 12)]
    records = [(512 + offset, size) for tag, offset, size in entries if tag == 0x10006]
    if len(records) != 1:
        raise ValueError("이전 빌드의 프로그램 이름 레코드를 식별할 수 없습니다.")
    start, size = records[0]
    if start < end or size < 8 or start + size > code:
        raise ValueError("이전 빌드의 프로그램 이름 위치가 잘못되었습니다.")
    length, = unpack_from("<H", data, start + 4)
    if length % 2 or not 4 <= length <= size - 4:
        raise ValueError("이전 빌드의 프로그램 이름 길이가 잘못되었습니다.")
    title = data[start + 6:start + 4 + length].decode("utf-16le")
    if not title.isprintable() or not title.strip():
        raise ValueError("이전 빌드의 프로그램 이름이 잘못되었습니다.")
    return title


def _build_titles(archive, blocks):
    titles = {}
    for path in archive.namelist():
        if not re.fullmatch(r"ConvertData[\\/][0-9]+[\\/]PouLinkOrder\.info", path):
            continue
        links = archive.read(path).decode("ascii").splitlines()
        if len(links) != 1 or not links[0].isdecimal():
            continue
        steps = links[0] + "_StepInfo.db"
        if steps not in archive.namelist():
            continue
        with closing(_database(archive, steps)) as db:
            rows = db.execute("SELECT BodyID, BlockID FROM T_Block").fetchall()
        if len(rows) != 1:
            continue
        body, block = rows[0]
        if not isinstance(body, int) or not isinstance(block, str):
            raise ValueError(f"이전 빌드의 ST 식별자 오류 · {steps}")
        key = f"ST_{body & 0xFFFFFFFFFFFFFFFF:016x}"
        if key not in blocks or blocks[key] != "_guid/" + block.strip("{}").lower():
            continue
        if key in titles:
            raise ValueError(f"여러 빌드에 연결된 ST 본문입니다. {key}")
        titles[key] = _qpg_title(archive.read(path.removesuffix("PouLinkOrder.info") + "Program.qpg"))
    return titles


class UnsupportedGXProject(ValueError):
    pass


def _project_files(archive):
    names = archive.namelist()
    if len(names) != len(set(names)) or any(entry.flag_bits & 1 for entry in archive.infolist()):
        raise ValueError("암호화되거나 중복된 항목이 있는 GX3 파일은 지원하지 않습니다.")
    config = archive.read("Config.xml").decode("utf-8-sig")
    if "<!DOCTYPE" in config or "\0" in config:
        raise ValueError("유효하지 않은 GX3 프로젝트 설정입니다.")
    settings = ET.fromstring(config).findall("./Config")
    if len(settings) != 1:
        raise ValueError("GX3 프로젝트 설정이 하나 필요합니다.")
    cpu = settings[0].attrib
    if cpu["Unit"] != "FX5U" or cpu["UnitId"] != "528":
        raise UnsupportedGXProject(f"FX5UCPU 프로젝트만 가져올 수 있습니다. {cpu['Unit']} (ID {cpu['UnitId']})")
    if cpu["Keyword"] or ("ArchiveType" in cpu and cpu["ArchiveType"] != "0"):
        raise UnsupportedGXProject("보호되지 않은 일반 GX3 프로젝트만 지원합니다.")
    return names


def _read_nodes(data, wanted, results):
    offset = 0
    while offset < len(data):
        if len(data) - offset < 8:
            raise ValueError("잘린 GX3 파라미터 레코드입니다.")
        length, node = unpack_from("<II", data, offset)
        end = offset + length
        if length < 8 or end > len(data):
            raise ValueError(f"GX3 파라미터 길이 오류입니다. {node}")
        offset += 8
        if node in wanted:
            if node in results:
                raise ValueError(f"동일한 GX3 파라미터가 여러 곳에 있습니다. {node}")
            parts = []
            while offset < end:
                if end - offset < 12:
                    raise ValueError(f"잘린 GX3 파라미터 속성입니다. {node}")
                kind, index, size = unpack_from("<iII", data, offset)
                offset += 12
                if size > end - offset or kind not in (1, -1):
                    raise ValueError(f"GX3 파라미터 속성을 해석할 수 없습니다. {node}")
                if kind == 1:
                    if index != len(parts) + 1:
                        raise ValueError(f"GX3 파라미터 값의 순서가 올바르지 않습니다. {node}")
                    parts.append(data[offset:offset + size])
                offset += size
            results[node] = parts
        offset = end


def parameter_records(data, wanted):
    """Read selected source nodes of an unprotected FX5U project."""
    results = {}
    try:
        with ZipFile(BytesIO(data)) as archive:
            for name in _project_files(archive):
                if re.fullmatch(r"[0-9a-f]{16}\.w3pa", name, re.I):
                    _read_nodes(archive.read(name), wanted, results)
    except (KeyError, BadZipFile, ET.ParseError, NotImplementedError) as error:
        raise ValueError(f"GX3 파라미터를 읽을 수 없습니다. {error}") from error
    missing = wanted - results.keys()
    if missing:
        raise ValueError(f"현재 설정표에 필요한 항목 {len(missing)}개가 이 GX3에 없습니다. 버전과 모듈 구성을 확인하세요.")
    return results


class GXProject:
    def __init__(self, data):
        self.data = data
        self.files = {}
        self.sources = {}
        try:
            with ZipFile(BytesIO(data)) as archive:
                names = _project_files(archive)
                blocks = {}
                for name in sorted(names):
                    match = re.fullmatch(r"([0-9a-f]{16})_STDB\.db", name, re.I)
                    if match:
                        with closing(_database(archive, name)) as db:
                            rows = db.execute("SELECT pos, data, id FROM StBlocks ORDER BY pos").fetchall()
                        if not rows or len({pos for pos, source, block in rows}) != len(rows) or any(not isinstance(source, str) or "\0" in source or not isinstance(block, str) for pos, source, block in rows):
                            raise ValueError(f"본문 순서 또는 내용 오류 · {name}")
                        key = "ST_" + match[1].lower()
                        if key in self.files:
                            raise ValueError(f"ST 본문 식별자가 중복됩니다. {key}")
                        if len(rows) == 1:
                            blocks[key] = rows[0][2].lower()
                        self.files[key] = name
                        self.sources[key] = "\n".join(source for pos, source, block in rows)
                if not self.sources:
                    raise ValueError("이 FX5U 프로젝트에는 읽을 수 있는 ST 본문이 없습니다.")
                self.labels = _bindings(archive)
                self.build_titles = _build_titles(archive, blocks)
        except (KeyError, BadZipFile, sqlite3.Error, ET.ParseError, NotImplementedError) as error:
            raise ValueError(f"GX3 프로젝트를 읽을 수 없습니다. {error}") from error

    def source_copy(self, name, source):
        """Create a new source archive. Never reuse compiled data from the old program."""
        if name not in self.sources or source == self.sources[name]:
            raise ValueError("선택한 GX3 본문에 저장할 변경이 없습니다.")
        if not source.strip() or "\0" in source:
            raise ValueError("비어 있거나 유효하지 않은 ST 본문입니다.")
        parse(source)
        body = self.files[name]
        output = BytesIO()
        try:
            with ZipFile(BytesIO(self.data)) as original, ZipFile(output, "w") as result:
                with closing(_database(original, body)) as db:
                    rows = db.execute("SELECT id, pos FROM StBlocks").fetchall()
                    if len(rows) != 1 or db.execute("SELECT 1 FROM sqlite_master WHERE type='trigger'").fetchone():
                        raise ValueError("트리거가 없는 단일 ST 블록만 사본에 반영할 수 있습니다.")
                    db.execute("PRAGMA query_only=OFF")
                    changed = db.execute("UPDATE StBlocks SET data=? WHERE id=?", (source, rows[0][0]))
                    if changed.rowcount != 1:
                        raise ValueError("선택한 ST 블록을 갱신하지 못했습니다.")
                    db.commit()
                    if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                        raise ValueError("수정된 ST 데이터베이스 검사에 실패했습니다.")
                    updated = db.serialize()

                result.comment = original.comment
                for entry in original.infolist():
                    path = entry.filename.replace("\\", "/").casefold()
                    if path.startswith("convertdata/") or path.endswith(("_mildb.db", "_stepinfo.db")):
                        continue
                    if path.endswith((".qpg", ".pcode", ".prg", ".pfb")):
                        raise ValueError(f"별도 변환 파일이 포함된 프로젝트는 지원하지 않습니다. {entry.filename}")
                    data = updated if entry.filename == body else original.read(entry)
                    result.writestr(copy(entry), data)
        except (BadZipFile, sqlite3.Error, NotImplementedError) as error:
            raise ValueError(f"GX3 소스 사본 생성에 실패했습니다. {error}") from error
        data = output.getvalue()
        check = GXProject(data)
        if check.sources != {**self.sources, name: source} or check.labels != self.labels:
            raise ValueError("사본을 다시 읽은 결과가 편집한 ST 또는 원래 라벨과 다릅니다.")
        return data
