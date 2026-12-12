"""Parsing values typed in the UI back into raw field values, and saving.

Pure logic (no Qt): the main window turns text from an edit dialog into
bytes via :func:`parse_field_bytes`, applies them through
``MemoryImage.write_bytes`` and persists with :func:`save_image`.
"""

import math
import re
import struct
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from mem_struct.dump import MemoryImage
from mem_struct.formatting import DEREF_FORMATS, default_fmt_for_type
from mem_struct.types import BE_TYPES, parse_int

_INT_RANGES = {
    "u8": (0, 0xFF),
    "i8": (-0x80, 0x7F),
    "u16": (0, 0xFFFF),
    "i16": (-0x8000, 0x7FFF),
    "u32": (0, 0xFFFFFFFF),
    "i32": (-0x80000000, 0x7FFFFFFF),
    "u64": (0, 0xFFFFFFFFFFFFFFFF),
    "i64": (-0x8000000000000000, 0x7FFFFFFFFFFFFFFF),
    "ptr": (0, 0xFFFFFFFF),
    "ptr64": (0, 0xFFFFFFFFFFFFFFFF),
}
_HEX_RE = re.compile(r"^(?:0x)?[0-9a-fA-F]+$")


class EditError(ValueError):
    """User input that cannot be stored in the field."""


def is_editable(f_type: str, rule: Dict[str, Any], field_name: str = "") -> bool:
    """False for pointer fields whose display chases to a string target.

    Those values live elsewhere in the dump (editing the text would mean
    rewriting a string table entry), so they stay read-only; the raw
    address behind a ``ref``/``ptr`` field is still editable.
    """
    fmt = rule.get("fmt") or default_fmt_for_type(f_type, field_name)
    if f_type in ("ptr", "ptr64") and (rule.get("deref") or fmt in DEREF_FORMATS):
        return False
    return f_type in BE_TYPES


def edit_prefill(
    image: MemoryImage,
    raw_val: Any,
    f_type: str,
    rule: Dict[str, Any],
    field_name: str = "",
) -> Tuple[str, str]:
    """(text to show in the edit dialog, hint) for one field value.

    Prefill is in the field's *displayed* units: base_value is already
    applied by the formatter, so we re-apply it here and subtract it
    again on parse. Hex-formatted integers show ``0x..``.
    """
    fmt = rule.get("fmt") or default_fmt_for_type(f_type, field_name)
    if f_type in ("ptr", "ptr64"):
        hint = "Address, hex (0x..) or decimal; 0 = NULL"
        return ("" if raw_val == 0 else f"0x{int(raw_val):x}"), hint
    value = raw_val
    base = rule.get("base_value")
    if base is not None and f_type not in ("f32", "f64"):
        try:
            value = raw_val + parse_int(base)
        except (TypeError, ValueError):
            pass
    if f_type in ("f32", "f64"):
        return repr(float(value)), "Floating point, e.g. 1.5"
    if fmt == "dec":
        return str(int(value)), "Decimal integer"
    width = BE_TYPES[f_type][0] * 2
    return f"0x{int(value) & ((1 << (8 * BE_TYPES[f_type][0])) - 1):0{width}x}", (
        "Hexadecimal integer (0x..)"
    )


def parse_field_bytes(
    text: str, f_type: str, rule: Dict[str, Any], field_name: str = ""
) -> bytes:
    """Parse dialog text into big-endian bytes for a field.

    Raises :class:`EditError` with a user-facing message on bad input,
    out-of-range values, or non-finite floats for f32/f64 fields whose
    ``fmt`` is not hex (hex float input is accepted as raw bits).
    """
    if f_type not in BE_TYPES:
        raise EditError(f"Unknown field type {f_type!r}")
    fmt = rule.get("fmt") or default_fmt_for_type(f_type, field_name)
    cleaned = text.strip().replace(",", "").replace(" ", "")
    if not cleaned:
        raise EditError("Empty value")
    size, code = BE_TYPES[f_type]
    if f_type in ("f32", "f64"):
        return _pack_float(cleaned, f_type, fmt, code)
    low, high = _INT_RANGES[f_type]
    value = _parse_int(cleaned, fmt, f_type)
    if f_type not in ("ptr", "ptr64"):
        base = rule.get("base_value")
        if base is not None:
            try:
                value -= parse_int(base)
            except (TypeError, ValueError):
                pass
    if not low <= value <= high:
        raise EditError(f"Value {value} out of range for {f_type} ({low}..{high})")
    return struct.pack(f">{code}", value)


def _pack_float(text: str, f_type: str, fmt: str, code: str) -> bytes:
    if text.lower() in ("null", "none"):
        text = "0"
    if _HEX_RE.match(text) and text.lower().startswith("0x"):
        bits = int(text, 16)
        max_bits = (1 << (8 * BE_TYPES[f_type][0])) - 1
        if bits > max_bits:
            raise EditError(f"Hex bits out of range for {f_type}")
        return struct.pack(f">{'I' if f_type == 'f32' else 'Q'}", bits)
    try:
        value = float(text)
    except ValueError:
        raise EditError(f"Not a number: {text!r}") from None
    if math.isfinite(value) is False and text.lower() not in (
        "inf",
        "+inf",
        "-inf",
        "infinity",
        "+infinity",
        "-infinity",
        "nan",
    ):
        raise EditError(f"Not a number: {text!r}")
    try:
        return struct.pack(f">{code}", value)
    except (OverflowError, struct.error) as exc:
        raise EditError(f"Value out of range for {f_type}: {text!r}") from exc


def _parse_int(text: str, fmt: str, f_type: str) -> int:
    lowered = text.lower()
    if lowered in ("null", "none") and f_type in ("ptr", "ptr64"):
        return 0
    try:
        if lowered.startswith("0x"):
            return int(text, 16)
        if lowered.startswith("-0x"):
            return -int(text[1:], 16)
        if fmt == "hex":
            if not _HEX_RE.match(text):
                raise ValueError
            return int(text, 16)
        return int(text, 10)
    except ValueError:
        kind = "a hexadecimal" if fmt == "hex" or "0x" in lowered else "a decimal"
        raise EditError(f"Enter {kind} integer, got {text!r}") from None


def parse_raw_bytes(text: str, expected_len: int) -> bytes:
    """Parse hex/dec/space-separated bytes for a [RAW] gap edit."""
    cleaned = text.strip()
    if not cleaned:
        raise EditError("Empty value")
    parts = cleaned.replace(",", " ").split()
    values = []
    for part in parts:
        try:
            # Prefill is hex, so bare tokens are hex too ("ff", "10" -> 0x10).
            num = int(part, 16)
        except ValueError:
            raise EditError(f"Bad byte: {part!r} (use hex like ff)") from None
        if not 0 <= num <= 255:
            raise EditError(f"Byte out of range: {part!r}")
        values.append(num)
    if len(values) != expected_len:
        raise EditError(
            f"Need exactly {expected_len} byte(s) for this gap, got {len(values)}"
        )
    return bytes(values)


def save_image(
    image: MemoryImage, path: Path, *, backup: bool = True
) -> Optional[Path]:
    """Write the dump back to ``path`` atomically; return backup path.

    The previous file is copied to ``<name>.bak`` first (only when it
    exists and differs), then the new bytes go to a temp file in the
    same directory which is renamed over the target, so a crash
    mid-write cannot truncate the dump.
    """
    path = Path(path)
    data = bytes(image.data)
    backup_path: Optional[Path] = None
    if backup and path.exists() and path.read_bytes() != data:
        backup_path = path.with_name(path.name + ".bak")
        backup_path.write_bytes(path.read_bytes())
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=path.name + ".", suffix=".tmp"
    )
    try:
        with open(fd, "wb") as fh:
            fh.write(data)
        Path(tmp_name).replace(path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    image.dirty = False
    return backup_path
