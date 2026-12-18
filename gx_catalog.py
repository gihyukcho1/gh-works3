"""Extract FX5U form definitions from the supplied GX Works3 1.002C media."""
import hashlib
import json
import sqlite3
import subprocess
import zlib
from collections import defaultdict
from contextlib import closing
from decimal import Decimal
from struct import unpack_from
from xml.etree import ElementTree as ET


_RESOURCE = "Melco.GXW3.HardwareInfo.Native.ParameterData.Impl_RC2.dll"
_DATABASE_HASH = "5c6c412dea0756fa390879b290cd6c3b82cfac8049c774de0bce43b9df1008a4"
_RESOURCE_HASH = "ba3225b8107bc912f3af6c3841f0f781b636c1bdaa3908babff27361f6373c70"
_CPU_PAGES = ("0", "MemoryCard", "EthernetPort")
_CHANNEL_PAGES = ("HighSpeedIO", "HighSpeedIO11001", "HighSpeedIO12001", "HighSpeedIO13001", "HighSpeedIO21001", "HighSpeedIO22001", "InputAnswerTime", "AnalogInput", "AnalogOutput")


def _verified(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"GX Works3 1.002C 파일을 확인하세요. {path.name}")
    return data


def _strings(data):
    # Fixed offsets apply only to the hash-checked 1.002C English resource.
    # The directory points at arrays of UTF-16 strings in .rdata.
    groups = unpack_from("<90I", data, 345308)
    arrays = unpack_from("<91I", data, 347648 + 4510 * 4)
    offsets = [(addr - 0x10056000) // 4 for addr in arrays] + [4510]
    strings = {1: ""}
    for number, start, end in zip(groups, offsets[1:-1], offsets[2:], strict=True):
        for idx in range(start, end):
            pointer, = unpack_from("<I", data, 347648 + idx * 4)
            pos = 3584 + pointer - 0x10002000
            stop = pos
            while data[stop:stop + 2] != b"\x00\x00":
                stop += 2
            strings[number + idx - start] = data[pos:stop].decode("utf-16le").strip()
    return strings


def _ranges(db):
    limits = {}
    for tag in ("Integer", "UInteger", "TimeSpan", "Text"):
        query = "SELECT * FROM Attr" + tag + "Tbl WHERE lpUnitKindStr='szBlank'"
        if tag in ("UInteger", "TimeSpan"):
            query += " AND CPUID IN ('0','FX5UCPU')"
        for entry in db.execute(query):
            node = entry["NodeID"]
            if tag == "Text":
                limits[node] = [entry["MinTextNum"], entry["MaxTextNum"], entry["lpExcludingChars"]]
            elif entry["SettingMode"] == 0:
                limits[node] = [int(entry["MinValue"]), int(entry["MaxValue"]), int(entry["PrecisionValue"])]
    return limits


def _ids(text):
    return [] if text is None else text.split(",")


def _relations(db, unit, labels):
    disabled = defaultdict(list)
    for row in db.execute("SELECT * FROM ParamWndinfoRowctrlTbl WHERE CPUID='FX5UCPU' AND NetWorkUnitID=?", (unit,)):
        ids = _ids(row["dwInvalidItemIDList"])
        if ids:
            disabled[str(row["dwItemID"])].append([str(row["dwSelectItemID"]), ids])
    units = []
    for row in db.execute("SELECT * FROM ParamWndinfoUnitStrCtrlTbl WHERE CPUID='FX5UCPU' AND NetWorkUnitID=?", (unit,)):
        units.append([_ids(row["dwItemIDList"]), _ids(row["dwSelectItemIDList"]), labels[row["szUnitStr"]], _ids(row["dwChangeUnitItemIDList"])])
    return disabled, units


def _conditions(db, unit, fields):
    multi = []
    for row in db.execute("SELECT * FROM ParamWndinfoMultiRowctrlTbl WHERE CPUID='FX5UCPU' AND NetWorkUnitID=?", (unit,)):
        targets = _ids(row["dwInvalidItemIDList"])
        if targets:
            multi.append([_ids(row["dwItemIDList"]), _ids(row["dwSelectItemIDList"]), targets])
    ids = {field["node"]: key for key, field in fields.items()}
    ranges = defaultdict(list)
    for control, option, target, low, high in db.execute("SELECT NodeID, dwSelectItemID, CheckNodeID, MinValue, MaxValue FROM ParamIntegerRangeCtrlTbl"):
        if target in ids and control != target:
            ranges[ids[target]].append([ids[control], str(option), low, high])
    return multi, ranges


def _cpu_pages(db, labels, channel):
    node_ids = {name: number for number, name in db.execute("SELECT * FROM NodeIDTbl")}
    addresses = defaultdict(list)
    for node, name, low, high, octal in db.execute("SELECT dwNodeID,szDeviceName,dwDeviceNumMinValue,dwDeviceNumMaxValue,bOctFlg FROM ParamDeviceRangeTbl"):
        addresses[node].append([name, low, high, bool(octal)])
    suffix = "Channel" if channel else "SimpleItem"
    combos = "ParamWndinfoChannelComboTbl" if channel else "ParamWndinfoComboTbl"
    options = defaultdict(dict)
    for key, value, title in db.execute(f"SELECT orderID,dwItemID,szItemName FROM {combos} ORDER BY ID"):
        options[key][str(value)] = labels[title]
    ranges = _ranges(db)
    pages = {}
    for unit in _CHANNEL_PAGES if channel else _CPU_PAGES:
        groups = {}
        for group, category, text in db.execute("SELECT wGroupID,wCategoryID,szItemName FROM ParamWndinfoGroupTbl WHERE CPUID='FX5UCPU' AND UnitKindID=? ORDER BY ID", (unit,)):
            groups[str(category)] = [group, labels[text]]
        disabled, units = _relations(db, unit, labels)
        fields = {}
        for row in db.execute(f"SELECT * FROM ParamWndinfo{suffix}Tbl WHERE CPUID='FX5UCPU' AND NetWorkUnitID=? ORDER BY ID", (unit,)):
            key = str(row["dwItemID"])
            kind = row["wItemType"].removeprefix("TypeItem_")
            node = row["dwNodeID"]
            default = row["szDefaultValue"]
            scale = int(row["dbItemUnit"])
            choices = options[row["ComboRelationID"]] if kind.startswith("Combo") else {}
            locked = bool(row["bReadOnly"]) or kind in ("Link", "ServiceLink", "OpenLink", "Total", "Title")
            limits = []
            if kind in ("Integer", "UInteger", "TimeSpan", "String") and not locked:
                limits = ranges[node]
            if kind.startswith("Combo") and (len(choices) != row["wComboListSize"] or default not in choices):
                raise ValueError(f"선택지 불일치 {unit} {key}")
            if default is None or (kind == "IPAdress" and default.strip() == ". . ."):
                default = ""
            elif scale != 1:
                default = format(Decimal(default) / scale, "f")
            fields[key] = {
                "name": labels[row["szItemName"]], "help": labels[row["szDescription"]], "node": node, "type": kind,
                "group": row["wGroupID"], "category": str(row["wCategoryID"]), "level": row["wItemLevel"],
                "column": row["wParallelIndex"] if channel else 1, "locked": locked, "initial": default, "scale": scale,
                "places": row["wItemDecPlace"], "unit": labels[row["szItemUnitStr"]], "choices": choices, "limits": limits,
            }
            if node in node_ids:
                fields[key]["id"] = node_ids[node]
                if kind == "String" and node_ids[node] in addresses:
                    fields[key]["devices"] = addresses[node_ids[node]]
        multi, bounds = _conditions(db, unit, fields)
        pages[unit] = {"groups": groups, "fields": fields, "disable": disabled, "units": units, "multi": multi, "bounds": bounds}
    return pages


def _gain_modes(amp, fields):
    if "PA08" not in fields:
        return {}
    modes = {}
    for detail in amp.findall("ParameterDetails/ParameterDetail"):
        if detail.findtext("Number") == "PA08":
            for item in detail.findall("DetailValues/DetailValue"):
                value = item.attrib["Value"].replace("@", "0")
                modes[value] = value + "  " + item.attrib["Text"]
    if not modes or fields["PA08"]["initial"] not in modes:
        raise ValueError("PA08 게인 조정 모드 목록이 불완전합니다.")
    fields["PA08"].update(type="ComboMode", choices=modes)
    disabled = defaultdict(list)
    for row in amp.findall("ParameterDisableConditions/ParameterDisableCondition"):
        key = row.attrib["Number"]
        if key not in fields:
            continue
        for rule in row.findall("DisableConditions"):
            if set(rule.attrib["Mask"]) != {"1"} or len(rule) != 1 or rule[0].attrib["Number"] != "PA08":
                continue
            for bounds in rule[0].findall("DisableRanges/Range"):
                low, high = bounds.findtext("Min"), bounds.findtext("Max")
                for value in modes:
                    if all(a <= x <= b for a, x, b in zip(low, value, high, strict=True)):
                        disabled[value].append(key)
    return {"PA08": list(disabled.items())}


def _amplifiers(folder):
    models = {}
    for file in sorted(folder.glob("MR-*.xml")):
        amp = ET.parse(file).find("Amp/ParameterRelatedInfo")
        if amp is None:
            continue
        groups = {g.attrib["ID"]: g.find("Name").text for g in amp.findall("ParameterGroups/ParameterGroup") if g.find("IsPublic").text == "True"}
        warnings = {p.attrib["Number"] for p in amp.findall("ParameterDangerousInfos/*/*") if "Number" in p.attrib}
        fields = {}
        for param in amp.findall("Parameters/Parameter"):
            key = param.attrib["Number"]
            name = param.findtext("Name")
            symbol = param.findtext("Symbol")
            if key[:2] not in groups or not name or not symbol or "manufacturer" in name.lower():
                continue
            kinds = {r.attrib["Type"] for r in param.findall("Ranges/Range")}
            if kinds not in ({"Dec"}, {"Hex"}):
                raise ValueError(f"지원하지 않는 앰프 값 형식 {file.stem} {key}")
            limits = [[r.find("Min").text, r.find("Max").text] for r in param.findall("Ranges/Range")]
            fields[key] = {
                "name": name.strip(), "symbol": symbol.strip(), "unit": param.findtext("Units").strip(), "type": kinds.pop(),
                "initial": param.find("InitValue").text, "limits": limits, "locked": False,
                "caution": key in warnings, "details": [],
            }
        for detail in amp.findall("ParameterDetails/ParameterDetail"):
            key = detail.findtext("Number")
            values = {v.attrib["Value"]: v.attrib["Text"] for v in detail.findall("DetailValues/DetailValue")}
            if key in fields and values and detail.findtext("Name"):
                fields[key]["details"].append([detail.findtext("Name"), values])
        if fields:
            models[file.stem] = {"groups": {k: name for k, name in groups.items() if any(p.startswith(k) for p in fields)}, "fields": fields, "disable": _gain_modes(amp, fields)}
    return models


def parameter_catalog(media, directory):
    cab = media / "data1.cab"
    servo = media / "SUPPORT/PMC/MRC2/data1.cab"
    _verified(servo, "2b6953cb19e91ab97012fe075ac588a9790bc78147c794f2e8097e0f9f60b466")
    _verified(servo.with_name("data2.cab"), "a65cff17fc68012535a083e839c15773a17d3409ac682b55586d39d7737bf23c")
    subprocess.run(["unshield", "-g", "GPPW3_Multi", "-d", directory, "x", cab, "ParameterDB.db"], check=True)
    subprocess.run(["unshield", "-g", "GPPW3_en-US", "-d", directory, "x", cab, _RESOURCE], check=True)
    subprocess.run(["unshield", "-d", directory, "x", servo, "MR-*.xml"], check=True, stdout=subprocess.DEVNULL)
    resources = directory / "GPPW3_en-US/Service/Native/en-US" / _RESOURCE
    labels = _strings(_verified(resources, _RESOURCE_HASH))
    database = directory / "GPPW3_Multi/Service/Native/ParameterDB.db"
    _verified(database, _DATABASE_HASH)
    with closing(sqlite3.connect(database.as_uri() + "?immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        pages = _cpu_pages(db, labels, False) | _cpu_pages(db, labels, True)
    folder, = directory.glob("*/MRC2/dat/en__1")
    models = _amplifiers(folder)
    if len(pages["HighSpeedIO21001"]["fields"]) != 4536 or "MR-J4-A" not in models or "MR-JE-A" not in models:
        raise ValueError("GX Works3 설치본에서 축 및 서보 설정을 확인하지 못했습니다.")
    catalog = {"FX5UCPU": pages, "servo": models}
    return zlib.compress(json.dumps(catalog, separators=(",", ":"), ensure_ascii=False).encode(), 9)
