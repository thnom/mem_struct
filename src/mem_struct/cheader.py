"""Parser for Ghidra-exported C header struct definitions."""

import re
from typing import Any, Dict, List

from mem_struct.types import BE_TYPES, GHIDRA_TYPE_MAP

_STRUCT_RE = re.compile(r"struct\s+(\w+)\s*\{(.*?)\};", re.DOTALL)
_FIELD_RE = re.compile(r"(\w+(?:\s*\*)?)\s+(\w+)")
_OFFSET_HINT_RE = re.compile(r"_0x([0-9a-fA-F]+)$")


def parse_c_header(text: str) -> List[Dict[str, Any]]:
    """Parse Ghidra-style C headers into the app's struct dict format.

    Handles ``struct Name { ... };`` blocks. ``undefined`` fields
    (Ghidra padding) are skipped -- they become raw gaps in the UI due
    to offset jumps. Offsets are taken from field-name suffixes when
    present (e.g. ``field1_0x4``), otherwise computed sequentially
    from known field sizes.
    """
    structs: List[Dict[str, Any]] = []
    for match in _STRUCT_RE.finditer(text):
        structs.append(_parse_struct(match.group(1), match.group(2)))
    return structs


def _parse_struct(name: str, body: str) -> Dict[str, Any]:
    fields: List[Dict[str, Any]] = []
    cursor = 0
    for raw_line in body.split(";"):
        line = _clean_line(raw_line)
        if not line:
            continue
        match = _FIELD_RE.match(line)
        if not match:
            continue
        c_type = match.group(1).strip().replace("*", "").strip()
        field_name = match.group(2)
        app_type = GHIDRA_TYPE_MAP.get(c_type)
        if app_type is None or app_type == "undefined" or app_type not in BE_TYPES:
            cursor += 1  # padding / unknown tag: advance 1 byte, skip field
            continue
        size, _code = BE_TYPES[app_type]
        offset = _offset_hint(field_name, cursor)
        fields.append({"name": field_name, "offset": offset, "type": app_type})
        cursor = offset + size
    return {"name": name, "size": cursor, "fields": fields}


def _clean_line(raw: str) -> str:
    line = re.sub(r"//.*", "", raw).strip()
    return re.sub(r"\s*\[\s*\d+\s*\]", "", line)  # strip array dimensions


def _offset_hint(field_name: str, fallback: int) -> int:
    hint = _OFFSET_HINT_RE.search(field_name)
    return int(hint.group(1), 16) if hint else fallback
