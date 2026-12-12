"""Byte conversions: what a run of raw bytes means as standard types.

Endianness is a single global choice (``endian``: ``">"`` big-endian,
``"<"`` little-endian), defaulting to big-endian -- the GameCube
dump is BE. Rows show ONE value in the chosen byte order rather than
both, so reading them is unambiguous. There is deliberately no
"hex" row — the caller is already looking at the hex.
"""

import math
import struct
from typing import List, Optional, Tuple

from mem_struct.dump import MemoryImage


def byte_conversions(
    image: Optional[MemoryImage],
    data: bytes,
    endian: str = ">",
) -> List[Tuple[str, str]]:
    """Interpret ``data`` as standard types in the given byte order.

    ``endian`` is a struct prefix: ``">"`` (big, the default) or
    ``"<"`` (little). A 1-byte selection (e.g. ``05``) yields only
    the 1-byte types; wider selections add u16, then u32/f32/ptr,
    then u64/f64. When ``data`` is longer than a type, its first
    bytes are used.
    """
    if not data:
        return [("(no bytes)", "")]
    rows: List[Tuple[str, str]] = [
        ("u8", str(data[0])),
        ("i8", str(struct.unpack(">b", data[:1])[0])),
        ("char", _char_repr(data[0])),
    ]
    if len(data) >= 2:
        rows.extend(_two_byte_rows(data, endian))
    if len(data) >= 4:
        rows.extend(_four_byte_rows(image, data, endian))
    if len(data) >= 8:
        rows.extend(_eight_byte_rows(data, endian))
    rows.append(("ascii", repr(_ascii_repr(data))))
    return rows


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
        f"  {label}: {value}" for label, value in byte_conversions(image, data, endian)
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
    return [
        ("u16", str(struct.unpack(f"{endian}H", data[:2])[0])),
        ("i16", str(struct.unpack(f"{endian}h", data[:2])[0])),
        ("str16", repr(_decode_str16(data, endian))),
    ]


def _four_byte_rows(
    image: Optional[MemoryImage], data: bytes, endian: str
) -> List[Tuple[str, str]]:
    return [
        ("u32", str(struct.unpack(f"{endian}I", data[:4])[0])),
        ("i32", str(struct.unpack(f"{endian}i", data[:4])[0])),
        (
            "float (f32)",
            _fmt_float(struct.unpack(f"{endian}f", data[:4])[0]),
        ),
        (
            "ptr",
            _describe_pointer(image, struct.unpack(f"{endian}I", data[:4])[0]),
        ),
    ]


def _eight_byte_rows(data: bytes, endian: str) -> List[Tuple[str, str]]:
    return [
        ("u64", str(struct.unpack(f"{endian}Q", data[:8])[0])),
        ("i64", str(struct.unpack(f"{endian}q", data[:8])[0])),
        (
            "double (f64)",
            _fmt_float(struct.unpack(f"{endian}d", data[:8])[0]),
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
