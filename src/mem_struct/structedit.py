"""Editing struct definitions (Player.h) in-app.

The C header is the single source of truth for layout, so struct
edits are applied by mutating the in-memory struct dict (name /
offset / type per field), validating it, then re-exporting the whole
``structs_map`` through ``cheader_export`` and writing it back over
the header atomically. Export is lossless for our purposes: gaps
become ``undefined pad_0x..`` bytes and fields keep their offsets,
so Ghidra re-parses the result to the same layout.
"""

import re
import tempfile
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from mem_struct.cheader_export import structs_map_to_c_header
from mem_struct.types import BE_TYPES

_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_TYPE_LABELS = [
    "u8",
    "i8",
    "u16",
    "i16",
    "u32",
    "i32",
    "u64",
    "i64",
    "f32",
    "f64",
    "ptr",
    "ptr64",
]


def validate_struct(
    st: Dict[str, Any], stride: Optional[int] = None, ignore_index: int = -1
) -> List[str]:
    """Human-readable problems with one struct dict ([] = valid).

    Checks C-identifier field names, known types, non-negative
    offsets, overlaps between fields, and (when ``stride`` is given)
    fields running past the record size. ``ignore_index`` skips one
    field (used when checking a candidate against the others).
    """
    errors: List[str] = []
    fields = st.get("fields", [])
    spans: List[Tuple[int, int, str]] = []
    for i, f in enumerate(fields):
        name = str(f.get("name", ""))
        ftype = str(f.get("type", ""))
        try:
            off = int(f.get("offset", 0))
        except (TypeError, ValueError):
            errors.append(f"Field #{i}: offset {f.get('offset')!r} is not a number")
            continue
        if not _NAME_RE.match(name):
            errors.append(f"Field name {name!r} is not a valid C identifier")
        if ftype not in BE_TYPES:
            errors.append(f"Field {name or i}: unknown type {ftype!r}")
            continue
        if off < 0:
            errors.append(f"Field {name}: negative offset {off}")
            continue
        end = off + BE_TYPES[ftype][0]
        if stride is not None and end > stride:
            errors.append(
                f"Field {name} (+{off:#x}..{end:#x}) runs past stride {stride:#x}"
            )
        if i != ignore_index:
            spans.append((off, end, name or f"#{i}"))
    spans.sort()
    for (s1, e1, n1), (s2, _e2, n2) in zip(spans, spans[1:]):
        if s2 < e1:
            errors.append(f"Fields {n1} and {n2} overlap (+{s1:#x}..+{e1:#x})")
    return errors


def find_gap_at(
    st: Dict[str, Any], offset: int, size: int, stride: int
) -> Optional[Tuple[int, int]]:
    """(start, end) of the unclaimed range containing ``offset``.

    Returns None if the candidate field would overlap a defined
    field or run past ``stride`` -- i.e. there is no gap for it.
    """
    if offset < 0 or offset + size > stride:
        return None
    claimed = sorted(
        (int(f["offset"]), int(f["offset"]) + BE_TYPES[f["type"]][0])
        for f in st.get("fields", [])
        if f.get("type") in BE_TYPES
    )
    cursor = 0
    for start, end in claimed:
        if cursor < start and cursor <= offset and offset + size <= start:
            return cursor, start
        cursor = max(cursor, end)
    if cursor <= offset and offset + size <= stride:
        return cursor, stride
    return None


def sort_fields(st: Dict[str, Any]) -> None:
    st["fields"] = sorted(st.get("fields", []), key=lambda f: int(f["offset"]))


def struct_size(st: Dict[str, Any]) -> int:
    size = int(st.get("size", 0))
    for f in st.get("fields", []):
        if f.get("type") in BE_TYPES:
            size = max(size, int(f["offset"]) + BE_TYPES[f["type"]][0])
    return size


def save_structs_map(structs_map: Dict[str, Any], path: Path) -> Path:
    """Write all structs to ``path`` atomically; return the backup path.

    The previous header is copied to ``<name>.bak`` first (only when
    it exists and differs), then the new text goes to a temp file in
    the same directory which is renamed over the target.
    """
    path = Path(path)
    text = structs_map_to_c_header(structs_map)
    backup = path.with_name(path.name + ".bak")
    if path.exists() and path.read_text() != text:
        backup.write_text(path.read_text())
    elif not path.exists():
        backup = path  # no previous version to keep
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=path.name + ".", suffix=".tmp"
    )
    try:
        with open(fd, "w") as fh:
            fh.write(text)
        Path(tmp_name).replace(path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    return backup


def copy_structs_map(structs_map: Dict[str, Any]) -> Dict[str, Any]:
    return deepcopy(structs_map)
