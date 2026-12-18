"""Compare project fields by logical owner and normalized source path."""
from ._files import Failure, parse_json, sha
from ._plc import analyze
from ._project import BUILD, CATALOG, HARDWARE


_MISSING = object()


def _fields(left, right, pointer):
    if isinstance(left, dict) and isinstance(right, dict):
        for key in sorted(left.keys() | right.keys()):
            step = key.replace("~", "~0").replace("/", "~1")
            yield from _fields(left.get(key, _MISSING), right.get(key, _MISSING), f"{pointer}/{step}")
    elif isinstance(left, list) and isinstance(right, list):
        for index in range(max(len(left), len(right))):
            a = left[index] if index < len(left) else _MISSING
            b = right[index] if index < len(right) else _MISSING
            yield from _fields(a, b, f"{pointer}/{index}")
    elif type(left) is not type(right) or left != right:
        change = {"pointer": pointer}
        if left is not _MISSING:
            change["old"] = left
        if right is not _MISSING:
            change["new"] = right
        yield change


def _primary(project, name):
    if name not in project.files:
        return _MISSING
    data = project.files[name]
    if name in project.sources:
        return project.sources[name]
    if not name.endswith(".json") or name.startswith("preserved/"):
        return {"sha256": sha(data)}
    obj = parse_json(data, name)
    if name == HARDWARE and not project.review:
        obj["axes"] = project.axes
        obj["motion_modules"] = project.modules
    return obj


def diff(left, right):
    changes = []
    unknown = set()
    metadata = {}
    for project in (left, right):
        for axis in project.axes:
            for domain in project.settings:
                entries, _ = project.parameters(domain, axis)
                for item in entries.values():
                    metadata[item["file"], item["pointer"]] = item
    topology = left.cpu != right.cpu or left.axes != right.axes or left.modules != right.modules
    catalog_changed = left.files.get(CATALOG) != right.files.get(CATALOG)
    # Only the resolved C0 subset is known to have no compiled parameters.
    independent = not topology and not catalog_changed
    if independent and any(left.settings.get(key) != right.settings.get(key) for key in ("motion", "servo")):
        try:
            analyze(left)
            analyze(right)
        except Failure:
            independent = False
    for name in sorted(left.files.keys() | right.files.keys()):
        if left.files.get(name) == right.files.get(name):
            continue
        for change in _fields(_primary(left, name), _primary(right, name), ""):
            change.update(file=name, layer="project")
            key = name, change["pointer"]
            if key in metadata and independent:
                item = metadata[key]
                change.update({field: item[field] for field in ("domain", "axis", "axis_no", "owner", "unit")})
                change["requires_program_build"] = False
            elif name == BUILD or name.startswith("plc/") or name == HARDWARE and change["pointer"].startswith("/cpu"):
                change["requires_program_build"] = True
            else:
                unknown.add(name)
                change["requires_program_build"] = None
            changes.append(change)
    return {
        "left_revision": left.revision, "right_revision": right.revision, "changes": changes,
        "topology_changed": topology, "impact_unknown": sorted(unknown),
        "requires_program_build": any(c["requires_program_build"] for c in changes) or (None if unknown else False),
    }
