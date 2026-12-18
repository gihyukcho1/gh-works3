"""GX Works3 ST body syntax on the user-supplied GOLD tables."""
import json
import re
import zlib
from dataclasses import dataclass
from pathlib import Path


class STError(ValueError):
    def __init__(self, offset, message):
        super().__init__(message)
        self.offset = offset


@dataclass(slots=True)
class Node:
    kind: str
    offset: int
    text: str
    parts: list


_NAMES, _DFA, _RULES, _STATES = json.loads(zlib.decompress(Path(__file__).with_name("grammar.z").read_bytes()))
_SYMBOL = {name: i for i, name in enumerate(_NAMES)}
_STATES = [{int(key): action for key, action in state.items()} for state in _STATES]
_COMMENT = re.compile(r"//[^\r\n]*|\(\*.*?\*\)|/\*.*?\*/", re.S)
_TIME = re.compile(r"T(?:IME)?#|[+-]|[0-9]+(?:\.[0-9]+)?|MS|[DHMS_]", re.I)
_UNIT = {"D": "Days", "H": "Hours", "M": "Minutes", "S": "Seconds", "MS": "Milliseconds", "_": "Underscore"}


def _time_tokens(text, offset):
    pos = 0
    while pos < len(text):
        part = _TIME.match(text, pos)
        if part is None:
            raise STError(offset + pos, "시간 리터럴 형식을 확인하세요.")
        item = part[0].upper()
        if item[0].isdigit():
            name = "RealNumber" if "." in item else "IntLiteral"
        elif item in _UNIT:
            name = _UNIT[item]
        else:
            name = item
        yield Node(name, offset + pos, item, [])
        pos = part.end()


def _tokens(source):
    yield Node("ParseProgram", 0, "", [])
    start = 0
    while start < len(source):
        comment = _COMMENT.match(source, start)
        if comment:
            start = comment.end()
            continue
        if source.startswith(("(*", "/*"), start):
            raise STError(start, "블록 주석이 닫히지 않았습니다.")
        state, end = 0, start
        for pos in range(start, len(source)):
            char = source[pos]
            if ord(char) > 255 and (char.isidentifier() or source[start] in "'\""):
                char = "Q"
            transitions = _DFA[state][1]
            if char not in transitions:
                break
            state = transitions[char]
            if _DFA[state][0] is not None:
                kind = _NAMES[_DFA[state][0]]
                end = pos + 1
        if end == start:
            raise STError(start, f"인식할 수 없는 문자 {source[start]!r}")
        text = source[start:end]
        if kind == "TimeLiteral":
            yield from _time_tokens(text, start)
        elif kind in ("IdentifierDevice", "IdentifierIntDevice", "IdentifierRealDevice"):
            if re.fullmatch(r"[XY]\d*[89]\d*", text, re.I):
                raise STError(start, f"{text} · X/Y 번호는 8진수입니다.")
            if ".." in text or text.endswith(".") or text.endswith(":"):
                raise STError(start, f"이름 또는 디바이스 표기를 확인하세요. {text}")
            yield Node("Identifier", start, text, [])
        elif kind == "OpenStringLiteral":
            raise STError(start, "문자열이 닫히지 않았습니다.")
        elif kind != "UserWhitespace":
            yield Node(kind, start, text, [])
        start = end
    yield Node("EOF", len(source), "", [])


def _reduce(name, parts, offset):
    if name == "Statement List":
        block = parts[0] if len(parts) == 3 else Node(name, parts[0].offset, "", [])
        block.parts.append(parts[-2])
        return block
    if name == "Entry":
        return parts[1]
    if name == "Primary Exp" and len(parts) == 3:
        return parts[1]
    if len(parts) == 1:
        return parts[0]
    return Node(name, parts[0].offset if parts else offset, "", parts)


def parse(source):
    """Parse one GX Works3 program body and retain character offsets for GTK."""
    states, nodes = [0], []
    for token in _tokens(source):
        lookahead = _SYMBOL[token.kind]
        while True:
            actions = _STATES[states[-1]]
            if lookahead not in actions:
                expected = [_NAMES[s] for s in actions if s < 153]
                near = "소스 끝" if token.kind == "EOF" else repr(token.text[:30])
                hints = [s for s in (";", ":=", "THEN", "DO", "OF", "TO", ")", "]", "END_IF", "END_CASE", "END_FOR", "END_WHILE", "UNTIL", "END_REPEAT") if s in expected]
                if ";" in hints and token.kind in ("EOF", "ELSE", "END_IF", "ELSIF", "END_CASE", "END_FOR", "END_WHILE", "UNTIL", "Identifier"):
                    raise STError(token.offset, f"{near} 앞의 문장 끝에 세미콜론(;)이 필요합니다.")
                hint = " / ".join(hints) if hints else "식 또는 문장"
                raise STError(token.offset, f"{near} 앞의 구문을 확인하세요. 예상 항목 · {hint}")
            operation, index = actions[lookahead]
            if operation == 1:
                states.append(index)
                nodes.append(token)
                break
            if operation == 4:
                return nodes[0]
            if operation != 2:
                raise RuntimeError("ST 구문 분석 테이블의 동작이 올바르지 않습니다.")
            lhs, count = _RULES[index]
            parts = nodes[len(nodes)-count:]
            del nodes[len(nodes)-count:]
            del states[len(states)-count:]
            nodes.append(_reduce(_NAMES[lhs], parts, token.offset))
            goto, state = _STATES[states[-1]][lhs]
            if goto != 3:
                raise RuntimeError("ST 구문 분석 테이블의 전이 오류")
            states.append(state)
    raise RuntimeError("ST 종료 기호 처리 오류")
