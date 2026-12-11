"""Field display formatting: per-field rules, defaults, derived views."""

import struct
from typing import Any, Dict, Optional

from mem_struct.labels import humanize_label, is_pointer_name
from mem_struct.types import BE_TYPES

# Format names meaning "treat this field as a pointer and show the string
# it points at in the dump" (resolved against mem_base at render time).
DEREF_FORMATS = {
    "str",
    "ascii",
    "str16",
    "str16be",
    "str16le",
    "utf16be",
    "utf16le",
}

# ``fmt`` values meaning "follow the pointer and preview what is there".
# Unlike DEREF_FORMATS these do not assume a string: the target may be a
# struct/blob that has no type defined yet (see MemoryImage.preview_target).
REF_FORMATS = {"ref", "target"}


def field_rule(fmt_map: Dict[str, Any], f_name: str) -> Dict[str, Any]:
    """Normalise a per-field override.

    Accepts ``{"fmt": ..., "label": ..., ...}`` or a bare fmt string.
    """
    rule = fmt_map.get(f_name, {})
    if isinstance(rule, str):
        return {"fmt": rule}
    return rule if isinstance(rule, dict) else {}


def field_label(fmt_map: Dict[str, Any], f_name: str) -> str:
    """Explicit label override wins; otherwise humanise the C name."""
    return field_rule(fmt_map, f_name).get("label") or humanize_label(f_name)


def default_fmt_for_type(field_type: str, field_name: str = "") -> str:
    """Sensible display format derived solely from the field type/name.

    This makes per-field ``formats`` in project.json unnecessary in the
    common case -- they remain an override mechanism only. A pointer
    field following the ``p_`` naming convention (``p_history``) defaults
    to ``"ref"``: show a preview of the target, not just its address.
    """
    if field_type in ("f32", "f64"):
        return "float"
    if field_type in ("ptr", "ptr64"):
        return "ref" if is_pointer_name(field_name) else "ptr"
    if field_type in ("u8", "i8"):
        return "dec"
    return "hex"


def derived_value(raw_val: Any, kind: str) -> Optional[str]:
    """Render an alternate view of a numeric value (``"also": [...]``).

    Kinds: ``"feet_inches"`` (total inches -> 6'2"), ``"hex"``, ``"dec"``.
    Returns None for unknown kinds / non-numeric input (skipped).
    """
    try:
        num = float(raw_val)
    except (TypeError, ValueError):
        return None
    if kind == "feet_inches":
        feet, inches = divmod(int(round(num)), 12)
        return f"{feet}'{inches}\""
    if kind == "hex":
        return f"0x{int(num):x}"
    if kind == "dec":
        return str(int(num)) if num.is_integer() else str(num)
    return None


def format_value(raw_val: Any, field_type: str, fmt: Optional[str]) -> str:
    """Format a single unpacked value (no pointer chasing)."""
    chosen = fmt if fmt else default_fmt_for_type(field_type)
    if field_type == "f32":
        return _format_f32(raw_val, chosen)
    if field_type == "f64":
        return _format_f64(raw_val, chosen)
    if chosen == "dec":
        return str(raw_val)
    if field_type in ("ptr", "ptr64") and chosen == "ptr":
        if raw_val == 0:
            return "NULL"
        width = BE_TYPES[field_type][0] * 2
        return f"0x{raw_val:0{width}x}"
    width = BE_TYPES[field_type][0] * 2
    return f"0x{raw_val:0{width}x}"


def _format_f32(raw_val: Any, chosen: str) -> str:
    if chosen == "float":
        return f"{raw_val:.4f}"
    bits = struct.unpack(">I", struct.pack(">f", raw_val))[0]
    return f"0x{bits:08x}"


def _format_f64(raw_val: Any, chosen: str) -> str:
    if chosen == "float":
        return f"{raw_val:.4f}"
    bits = struct.unpack(">Q", struct.pack(">d", raw_val))[0]
    return f"0x{bits:016x}"
