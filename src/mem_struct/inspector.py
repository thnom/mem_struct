"""Byte conversions: what a run of raw bytes means as standard types.

Endianness is a single global choice (``endian``: ``">"`` big-endian,
``"<"`` little-endian), defaulting to big-endian -- the GameCube
dump is BE. Rows show ONE value in the chosen byte order rather than
both, so reading them is unambiguous. There is deliberately no
"hex" row — the caller is already looking at the hex.

Every type is always listed, in a stable order. Types the selected
bytes are too short for report ``("N/A", False)`` so the UI can grey
them out instead of types popping in and out of existence as the
selection grows.
"""

import math
import struct
from typing import List, Optional, Tuple

from mem_struct.dump import MemoryImage

# (label, bytes needed); order is the display order.
CONVERSION_TYPES: List[Tuple[str, int]] = [
    ("u8", 1),
    ("i8", 1),
    ("char", 1),
    ("u16", 2),
    ("i16", 2),
    ("str16", 2),
    ("u32", 4),
    ("i32", 4),
    ("float (f32)", 4),
    ("ptr", 4),
    ("u64", 8),
    ("i64", 8),
    ("double (f64)", 8),
    ("ascii", 1),
]

UNAVAILABLE = "N/A"

# Types whose value covers only part of a longer selection, anchored
# as documented in byte_conversions (u8/char on the first byte, the
# wide types on the last 2/4/8 bytes). str16/ascii span the whole run.
_PARTIAL_TYPES = {
    "u8",
    "i8",
    "char",
    "u16",
    "i16",
    "u32",
    "i32",
    "float (f32)",
    "ptr",
    "u64",
    "i64",
    "double (f64)",
}


def ignored_bytes_note(data: bytes) -> str:
    """One-line explanation when a selection is longer than a type.

    Returns "" at exact widths (1/2/4/8 bytes). Otherwise it names
    the bytes each family drops, e.g. for 3 bytes ``00 08 40``:
    u8 reads the first byte, u16 the last two, and the first byte is
    unused by the wide types -- flagging the implicit truncation
    instead of leaving it silent (the ``00 08 40`` -> u16=8 trap).
    """
    n = len(data)
    if n in (0, 1, 2, 4, 8):
        return ""
    parts = []
    if n > 1:
        parts.append(f"u8/i8/char read byte 0 only; bytes 1..{n - 1} ignored")
    if n > 2:
        parts.append(f"u16/i16 read bytes {n - 2}..{n - 1}; bytes 0..{n - 3} ignored")
    if n > 4:
        parts.append(
            f"u32/i32/float/ptr read the last 4 bytes; bytes 0..{n - 5} ignored"
        )
    if n > 8:
        parts.append(f"u64/i64/double read the last 8 bytes; bytes 0..{n - 9} ignored")
    return (
        "Partial read: " + "; ".join(parts) + " (str16/ascii use the whole selection)."
    )


def ignored_bytes_for(label: str, data: bytes) -> str:
    """Tooltip text for one row whose value ignores part of ``data``."""
    n = len(data)
    size = dict(CONVERSION_TYPES).get(label)
    if size is None or n <= size or label not in _PARTIAL_TYPES:
        return ""
    if size == 1:
        return (
            f"Reads byte 0 only (0x{data[0]:02x}); "
            f"bytes 1..{n - 1} of the {n}-byte selection ({data[1:].hex(' ')}) ignored."
        )
    return (
        f"Reads the last {size} byte(s) ({data[-size:].hex(' ')}); "
        f"bytes 0..{n - size - 1} ({data[: n - size].hex(' ')}) ignored."
    )


def byte_conversions(
    image: Optional[MemoryImage],
    data: bytes,
    endian: str = ">",
) -> List[Tuple[str, str, bool]]:
    """Interpret ``data`` as standard types in the given byte order.

    ``endian`` is a struct prefix: ``">"`` (big, the default) or
    ``"<"`` (little). Returns one ``(label, value, available)`` per
    entry in ``CONVERSION_TYPES``, always in the same order. Types
    needing more bytes than ``data`` has get ``("N/A", False)`` --
    e.g. a 1-byte selection (``05``) still lists float/double,
    greyed out. When ``data`` is longer than a type, its **last**
    bytes are used: the widest type that fits is anchored on the end
    of the selection, so extending a selection by one byte moves
    that type onto the new byte (``00 08`` -> ``00 08 40`` keeps
    u16 = 8 -> 0x0840), and every row describes the selected range
    itself rather than a frozen prefix of it. Types narrower than
    the selection keep reading from the start of the range.
    """
    if not data:
        return [
            (label, "(no bytes)" if i == 0 else UNAVAILABLE, False)
            for i, (label, _n) in enumerate(CONVERSION_TYPES)
        ]
    values = _available_values(image, data, endian)
    return [
        (label, values[label], True) if label in values else (label, UNAVAILABLE, False)
        for label, _n in CONVERSION_TYPES
    ]


def _available_values(image: Optional[MemoryImage], data: bytes, endian: str) -> dict:
    """Label -> text for exactly the types ``data`` is long enough for."""
    values = {
        "u8": str(data[0]),
        "i8": str(struct.unpack(">b", data[:1])[0]),
        "char": _char_repr(data[0]),
        "ascii": repr(_ascii_repr(data)),
    }
    if len(data) >= 2:
        values.update(dict(_two_byte_rows(data, endian)))
    if len(data) >= 4:
        values.update(dict(_four_byte_rows(image, data, endian)))
    if len(data) >= 8:
        values.update(dict(_eight_byte_rows(data, endian)))
    return values


def inspect_bytes(
    image: MemoryImage, title: str, addr: int, data: bytes, endian: str = ">"
) -> str:
    """Plain-text report for copy-out (context menu "Copy inspector text").

    The interactive inspector pane shows ``byte_conversions`` for just
    the currently selected bytes instead.
    """
    if not data:
        return f"Inspector — {title}: (no bytes)"
    order = "big-endian" if endian == ">" else "little-endian"
    lines = [f"Inspector — {title} @ 0x{addr:08x}  ({len(data)} bytes, {order})"]
    lines.extend(_byte_rows(addr, data))
    lines.append("Conversions (whole range):")
    lines.extend(
        f"  {label}: {value}"
        for label, value, _avail in byte_conversions(image, data, endian)
    )
    return "\n".join(lines)


def _char_repr(byte: int) -> str:
    return f"{chr(byte)!r}" if 32 <= byte < 127 else f"\\x{byte:02x} (non-printable)"


def _fmt_float(value: float) -> str:
    """Shortest round-trip float text: exact value, no %g data loss.

    ``repr`` already gives the shortest string that round-trips
    (pi -> '3.141592653589793', 100.5 -> '100.5'); whole values get
    a trailing '.0' so a float row never looks like an integer
    ('1.0', not '1'). inf/nan/-inf pass through, signed zeros keep
    their sign ('-0.0'). Scientific notation is left as repr makes it.
    """
    if math.isnan(value):
        return "nan"
    if math.isinf(value):
        return "inf" if value > 0 else "-inf"
    text = repr(value)
    if "e" not in text and "." not in text:
        text += ".0"
    return text


def _two_byte_rows(data: bytes, endian: str) -> List[Tuple[str, str]]:
    # Anchored on the last 2 bytes, so an odd-length selection's u16
    # covers the byte that was just added (see byte_conversions).
    tail = data[-2:]
    return [
        ("u16", str(struct.unpack(f"{endian}H", tail)[0])),
        ("i16", str(struct.unpack(f"{endian}h", tail)[0])),
        ("str16", repr(_decode_str16(data, endian))),
    ]


def _four_byte_rows(
    image: Optional[MemoryImage], data: bytes, endian: str
) -> List[Tuple[str, str]]:
    tail = data[-4:]
    return [
        ("u32", str(struct.unpack(f"{endian}I", tail)[0])),
        ("i32", str(struct.unpack(f"{endian}i", tail)[0])),
        (
            "float (f32)",
            _fmt_float(struct.unpack(f"{endian}f", tail)[0]),
        ),
        (
            "ptr",
            _describe_pointer(image, struct.unpack(f"{endian}I", tail)[0]),
        ),
    ]


def _eight_byte_rows(data: bytes, endian: str) -> List[Tuple[str, str]]:
    tail = data[-8:]
    return [
        ("u64", str(struct.unpack(f"{endian}Q", tail)[0])),
        ("i64", str(struct.unpack(f"{endian}q", tail)[0])),
        (
            "double (f64)",
            _fmt_float(struct.unpack(f"{endian}d", tail)[0]),
        ),
    ]


def _decode_str16(data: bytes, endian: str) -> str:
    text = "".join(
        chr(u) if 32 <= u < 127 else "�"
        for u in struct.unpack(f"{endian}{len(data) // 2}H", data[: len(data) // 2 * 2])
    )
    return text.rstrip("\x00")


def _byte_rows(addr: int, data: bytes) -> List[str]:
    rows = []
    for i, byte in enumerate(data):
        char = chr(byte) if 32 <= byte < 127 else "."
        rows.append(f"  +0x{i:02x} @0x{addr + i:08x}: {byte:02x}  {byte:3d}  {char}")
    return rows


def _describe_pointer(image: Optional[MemoryImage], value: int) -> str:
    if value == 0:
        return "NULL"
    text = f"0x{value:08x}"
    if image is None:
        return text
    for fmt, label in (("str16be", "str16"), ("str", "ascii")):
        found = image.read_cstring(value, fmt, 32)
        if found:
            text += f' {label}="{found}"'
    return text


def _ascii_repr(data: bytes) -> str:
    return "".join(chr(b) if 32 <= b < 127 else "." for b in data)
