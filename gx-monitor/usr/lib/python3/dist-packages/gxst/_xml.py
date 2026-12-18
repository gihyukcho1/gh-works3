"""One IEC 61131-10 ST program, preserving unrelated XML nodes on save."""
import re
from datetime import datetime, timezone
from xml.dom import minidom
from xml.parsers.expat import ExpatError
from xml.etree import ElementTree as ET

from ._encoder import DIRECT, device
from ._parser import STError, parse


_RESERVED = re.compile(r"(?:[XYK]|(?:ST|T|C)[SCN]?)[0-9]+|H[0-9A-F]+|" + DIRECT.pattern)
_NS = "www.iec.ch/public/TC65SC65BWG7TF10"
_XSI = "http://www.w3.org/2001/XMLSchema-instance"


def reserved_label(name):
    return _RESERVED.fullmatch(name.upper()) is not None


def export_program(name, source, labels):
    if not name.isidentifier():
        raise ValueError("파일 이름에 프로그램 이름을 사용하세요. 예) Main.xml")
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    root = ET.Element("Project", {"xmlns": _NS, "xmlns:xsi": _XSI, "schemaVersion": "1.0"})
    ET.SubElement(root, "FileHeader", companyName="GX Monitor", productName="GX Monitor", productVersion="0.4.0")
    ET.SubElement(root, "ContentHeader", name=name, creationDateTime=stamp)
    namespace = ET.SubElement(ET.SubElement(root, "Types"), "GlobalNamespace")
    program = ET.SubElement(namespace, "Program", name=name)
    direct = [(label, address) for label, address in labels.items() if address is not None]
    if direct:
        group = ET.SubElement(program, "GlobalVars")
        for label, address in direct:
            variable = ET.SubElement(group, "Variable", name=label)
            ET.SubElement(ET.SubElement(variable, "Type"), "TypeName").text = "BOOL" if device(address).bit else "INT"
            ET.SubElement(variable, "Address", address=address)
    content = ET.SubElement(ET.SubElement(program, "MainBody"), "BodyContent", {"xsi:type": "ST"})
    ET.SubElement(content, "ST").text = source
    ET.SubElement(root, "Instances")
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _children(parent, name):
    return [node for node in parent.childNodes if node.namespaceURI == _NS and node.localName == name]


def _one(parent, name):
    found = _children(parent, name)
    if len(found) != 1:
        raise ValueError(f"IEC 61131-10의 {name} 요소가 하나 필요합니다.")
    return found[0]


def _text(node):
    if any(child.nodeType not in (node.TEXT_NODE, node.CDATA_SECTION_NODE) for child in node.childNodes):
        raise ValueError(f"{node.localName}에 일반 텍스트 또는 CDATA만 허용됩니다.")
    return "".join(child.data for child in node.childNodes)


def _binding(group, variable):
    if group.localName != "GlobalVars" or group.getAttribute("constant") in ("true", "1"):
        return None
    locations = _children(variable, "Address")
    if len(locations) != 1 or _children(variable, "InitialValue"):
        return None
    loc = locations[0]
    if loc.getAttribute("notYetFixed") in ("true", "1") or loc.hasAttribute("location") or loc.hasAttribute("size"):
        return None
    types = _children(_one(variable, "Type"), "TypeName")
    if len(types) != 1:
        return None
    text = loc.getAttribute("address").upper()
    if not DIRECT.fullmatch(text):
        return None
    arg = device(text)
    if _text(types[0]).strip().upper() != ("BOOL" if arg.bit else "INT"):
        return None
    return str(arg)


class XMLProgram:
    def __init__(self, text):
        if "<!DOCTYPE" in text or "\0" in text:
            raise ValueError("DTD가 없는 UTF-8 XML만 지원합니다.")
        try:
            self.doc = minidom.parseString(text)
        except ExpatError as error:
            raise ValueError(f"XML 구문 오류 · {error}") from error
        root = self.doc.documentElement
        if root.localName != "Project" or root.namespaceURI != _NS:
            raise ValueError("IEC 61131-10 프로젝트가 아닙니다.")
        namespace = _one(_one(root, "Types"), "GlobalNamespace")
        program = _one(namespace, "Program")
        if len(namespace.getElementsByTagNameNS(_NS, "Program")) != 1:
            raise ValueError("하나의 ST 프로그램이 있는 파일만 편집할 수 있습니다.")
        body = _one(_one(program, "MainBody"), "BodyContent")
        if body.getAttributeNS(_XSI, "type").split(":")[-1] != "ST":
            raise ValueError("ST 프로그램 본문이 필요합니다.")
        self.body = _one(body, "ST")
        self.source = _text(self.body)
        self.labels = {}
        self.program = program
        self.variables = {}
        groups = [program]
        for config in _children(_one(root, "Instances"), "Configuration"):
            groups.extend([config, *_children(config, "Resource")])
        for owner in groups:
            for kind in ("GlobalVars", "Vars", "TempVars", "ExternalVars", "AccessVars"):
                for group in _children(owner, kind):
                    for variable in _children(group, "Variable"):
                        name = variable.getAttribute("name").upper()
                        if not name or name in self.labels:
                            raise ValueError(f"이름이 없거나 중복된 라벨 · {name!r}")
                        self.labels[name] = _binding(group, variable)
                        self.variables[name] = variable

    def bind(self, text):
        direct = {}
        for number, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            name, sep, address = line.partition("=")
            name = name.strip()
            key = name.upper()
            address = address.strip().upper()
            if not sep or not name.isidentifier() or reserved_label(name) or not DIRECT.fullmatch(address):
                raise ValueError(f"{number}행 · 라벨과 직접 주소를 확인하세요. 예) Qty = D100")
            if key in direct or (key in self.labels and self.labels[key] is None):
                raise ValueError(f"{number}행 · 이미 선언된 이름입니다. {name}")
            try:
                parse(name + " := TRUE;")
            except STError as error:
                raise ValueError(f"{number}행 · ST 라벨로 사용할 수 없는 이름입니다. {name}") from error
            direct[key] = (name, device(address))

        # Apply only after the entire list is valid. Preserve all non-editable declarations.
        for key in list(self.labels):
            if self.labels[key] is not None and key not in direct:
                variable = self.variables.pop(key)
                variable.parentNode.removeChild(variable)
                del self.labels[key]
        group = None
        for key, (name, arg) in direct.items():
            typename = "BOOL" if arg.bit else "INT"
            if key in self.variables:
                variable = self.variables[key]
                _one(variable, "Address").setAttribute("address", str(arg))
                type_name = _one(_one(variable, "Type"), "TypeName")
                while type_name.firstChild:
                    type_name.removeChild(type_name.firstChild)
                type_name.appendChild(self.doc.createTextNode(typename))
            else:
                if group is None:
                    group = self.element("GlobalVars")
                    after = ("Parameters", "ExternalVars", "Vars", "TempVars", "MainBody")
                    following = next(node for node in self.program.childNodes if node.namespaceURI == _NS and node.localName in after)
                    self.program.insertBefore(group, following)
                variable = group.appendChild(self.element("Variable"))
                variable.setAttribute("name", name)
                variable.appendChild(self.element("Type")).appendChild(self.element("TypeName")).appendChild(self.doc.createTextNode(typename))
                variable.appendChild(self.element("Address")).setAttribute("address", str(arg))
                self.variables[key] = variable
            self.labels[key] = str(arg)

    def element(self, name):
        tag = f"{self.program.prefix}:{name}" if self.program.prefix else name
        return self.doc.createElementNS(_NS, tag)

    def serialize(self, source):
        while self.body.firstChild:
            self.body.removeChild(self.body.firstChild)
        self.body.appendChild(self.doc.createTextNode(source))
        return self.doc.toxml(encoding="utf-8")
