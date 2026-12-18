"""Strict UTF-8 inputs, content identities and fresh local outputs."""
import ctypes
import errno
import hashlib
import json
import math
import os
import tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path, PurePosixPath


class Failure(Exception):
    def __init__(self, exit_code, code, message, **details):
        super().__init__(message)
        self.exit_code = exit_code
        self.diagnostic = {"severity": "error", "code": code, "message": message, **details}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2) + "\n").encode()


def _pairs(items):
    seen = set()
    for key, _ in items:
        if key.casefold() in seen:
            raise ValueError(f"중복 키 또는 대소문자 충돌 · {key}")
        seen.add(key.casefold())
    return dict(items)


def _number(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"유한한 수가 필요합니다 · {text}")
    try:
        if Decimal(str(value)) != Decimal(text):
            raise ValueError(f"저장할 때 값이 바뀌는 숫자입니다 · {text}")
    except InvalidOperation as error:
        raise ValueError(f"표현할 수 없는 숫자입니다 · {text}") from error
    return value


def parse_json(raw, path):
    try:
        result = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_number, parse_float=_number)
        json.dumps(result, ensure_ascii=False).encode()
        return result
    except json.JSONDecodeError as error:
        raise Failure(2, "E_JSON", error.msg, path=path, line=error.lineno, column=error.colno) from error
    except (ValueError, RecursionError) as error:
        raise Failure(2, "E_JSON", f"JSON 입력을 확인하세요. {error}", path=path) from error


def require(obj, key, kind, path):
    if not isinstance(obj, dict) or key not in obj or type(obj[key]) is not kind or kind is str and not obj[key].strip():
        raise Failure(3, "E_SCHEMA", f"{key} 필드에 {kind.__name__} 값이 필요합니다.", path=path, field=key)
    return obj[key]


def relative(name):
    path = PurePosixPath(name)
    if not path.parts or path.is_absolute() or ".." in path.parts or str(path) != name or "\\" in name or "\0" in name:
        raise Failure(3, "E_PATH", "프로젝트 안의 정규화된 상대 경로를 지정하세요.", path=name)
    return name


def read_tree(root):
    if root.is_symlink() or not root.is_dir():
        raise Failure(3, "E_DIRECTORY", "일반 디렉터리를 지정하세요.", path=str(root))
    files = {}
    seen = set()

    def visit(folder):
        for item in sorted(folder.iterdir()):
            if item.name == ".git":
                continue
            name = relative(item.relative_to(root).as_posix())
            if item.is_symlink() or name.casefold() in seen:
                raise Failure(3, "E_PATH", "심볼릭 링크 또는 대소문자가 겹치는 경로입니다.", path=name)
            seen.add(name.casefold())
            if item.is_dir():
                visit(item)
            elif item.is_file():
                files[name] = item.read_bytes()
            else:
                raise Failure(3, "E_PATH", "일반 파일만 지원합니다.", path=name)

    visit(root)
    return files


def hashes(files):
    return {name: sha(files[name]) for name in sorted(files)}


def revision(files):
    return sha(encoded(hashes(files)))


def publish(output, files, inputs):
    """Linux renameat2 prevents concurrent publishers from replacing an empty directory."""
    dest = Path(output).absolute()
    if dest.is_symlink() or dest.exists():
        raise Failure(5, "E_OUTPUT_EXISTS", "새 출력 경로를 사용하세요.", path=str(output))
    if any(p.is_symlink() for p in dest.parents) or ".." in dest.parts:
        raise Failure(3, "E_OUTPUT_PATH", "출력 경로에 링크나 상위 경로를 사용할 수 없습니다.", path=str(output))
    if any(dest.is_relative_to(path.resolve()) for path in inputs):
        raise Failure(5, "E_OUTPUT_OVERLAP", "입력 폴더 밖에 결과를 저장하세요.", path=str(output))
    dest.parent.mkdir(parents=True, exist_ok=True)
    artifacts = []
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".gx-") as temp:
        for name, data in sorted(files.items()):
            path = Path(temp) / relative(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            artifacts.append({"path": str(Path(output) / name), "size": len(data), "sha256": sha(data)})
        if read_tree(Path(temp)) != files:
            raise Failure(9, "E_OUTPUT_VERIFY", "출력 파일을 다시 읽은 결과가 원본과 다릅니다.")
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.renameat2(-100, os.fsencode(temp), -100, os.fsencode(dest), 1):
            code = ctypes.get_errno()
            if code in (errno.EEXIST, errno.ENOTEMPTY):
                raise Failure(5, "E_OUTPUT_EXISTS", "다른 작업이 경로를 사용 중입니다.", path=str(output))
            raise OSError(code, os.strerror(code), str(output))
    return artifacts
