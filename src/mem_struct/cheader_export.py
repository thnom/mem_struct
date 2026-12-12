"""Export structs as a Ghidra-parseable C header (the way back in).

Ghidra imports data types via **File → Parse C Source…** (Data Type
Manager → Import ▸ C Header in newer versions), which parses a C
header into struct types. ``parse_c_header`` reads exactly that
format, so emitting it here closes the loop: discover a field's
offset/type in mem_struct, re-export, re-parse in Ghidra, and the
type is editable there; re-export from Ghidra and mem_struct picks
the change up on hot reload of ``Player.h``.

Types are emitted with Ghidra's own vocabulary (``byte``,
``pointer`` …) rather than ISO C (``uint8_t``), so the file parses
with Ghidra's default configuration without extra defines:
padding/gaps become explicit ``undefined pad_0xNN`` bytes (Ghidra
skips ``undefined`` on its side too, but keeping the bytes makes
offsets explicit and survives edits), and fixed-width types map to
``ushort``/``uint``/``ulong`` etc. per ``types.GHIDRA_TYPE_MAP``.
"""

from typing import Any, Dict, List

from mem_struct.types import BE_TYPES

# App type -> Ghidra C type name (inverse of GHIDRA_TYPE_MAP).
GHIDRA_C_TYPE: Dict[str, str] = {
    "u8": "byte",
    "i8": "char",
    "u16": "ushort",
    "i16": "short",
    "u32": "uint",
    "i32": "int",
    "u64": "ulong",
    "i64": "long",
    "f32": "float",
    "f64": "double",
    "ptr": "pointer",
    "ptr64": "pointer64",
}


def structs_to_c_header(structs: List[Dict[str, Any]]) -> str:
    """Render struct dicts (parser/project shape) as a C header.

    Offsets are preserved exactly: gaps between fields (and any
    tail padding up to ``size``) are emitted as ``undefined``
    single bytes named ``pad_<offset>``, which both parsers treat
    as 1-byte padding. Fields are emitted in offset order.
    """
    blocks = [
        "/* Exported by mem_struct -- import via Ghidra: File > Parse C Source... */"
    ]
    for st in structs:
        blocks.append(_struct_block(st))
    return "\n\n".join(blocks) + "\n"


def structs_map_to_c_header(structs_map: Dict[str, Any]) -> str:
    """Render a ``structs_map`` (name -> struct dict) as a C header."""
    return structs_to_c_header(list(structs_map.values()))


def _struct_block(st: Dict[str, Any]) -> str:
    name = st.get("name", "Unnamed")
    size = int(st.get("size", 0))
    fields = sorted(st.get("fields", []), key=lambda f: int(f.get("offset", 0)))
    lines = [f"struct {name} {{"]
    cursor = 0
    for f in fields:
        offset = int(f.get("offset", cursor))
        lines.extend(_pad_lines(cursor, offset))
        c_type = GHIDRA_C_TYPE.get(f.get("type", ""), "undefined")
        lines.append(f"    {c_type} {f.get('name', '_field')};")
        size_of = BE_TYPES.get(f.get("type", ""), (1, ""))[0]
        cursor = offset + size_of
    lines.extend(_pad_lines(cursor, size))
    lines.append("};")
    return "\n".join(lines)


def _pad_lines(start: int, end: int) -> List[str]:
    return [f"    undefined pad_0x{off:x};" for off in range(start, max(start, end))]
