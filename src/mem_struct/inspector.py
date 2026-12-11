"""Byte conversions: what a run of raw bytes means as standard types."""

import struct
from typing import List, Optional, Tuple

from mem_struct.dump import MemoryImage


def byte_conversions(
    image: Optional[MemoryImage], data: bytes
) -> List[Tuple[str, str]]:
    """Interpret ``data`` as the standard types it is long enough for.

    Returns (label, value) rows. A 1-byte selection (e.g. ``05``) yields
    only the 1-byte types; a 4-byte selection additionally yields the
    32-bit ints/floats and pointer candidates. When ``data`` is longer
    than a type, its first bytes are used and the label says so.
    """
    if not data:
        return [("hex", "(no bytes)")]
    rows: List[Tuple[str, str]] = [("hex", _hex(data))]
    rows.append(("u8", str(data[0]) if len(data) == 1 else _first(data, 1)))
    rows.append(("i8", str(struct.unpack(">b", data[:1])[0])))
    rows.append(("char", _char_repr(data[0])))
    if len(data) >= 2:
        rows.extend(_two_byte_rows(data))
    if len(data) >= 4:
        rows.extend(_four_byte_rows(image, data))
    if len(data) >= 8:
        rows.extend(_eight_byte_rows(data))
    rows.append(("ascii", repr(_ascii_repr(data))))
    return rows


def inspect_bytes(image: MemoryImage, title: str, addr: int, data: bytes) -> str:
    """Plain-text report for a byte range (used for copy-out).

    The interactive equivalent is the inspector window, which shows
    ``byte_conversions`` for just the currently selected bytes.
    """
    if not data:
        return f"Inspector — {title}: (no bytes)"
    lines = [f"Inspector — {title} @ 0x{addr:08x}  ({len(data)} bytes)"]
    lines.extend(_byte_rows(addr, data))
    lines.append("Conversions (whole range):")
    lines.extend(
        f"  {label}: {value}" for label, value in byte_conversions(image, data)
    )
    return "\n".join(lines)


def _hex(data: bytes) -> str:
    return data.hex(" ")


def _first(data: bytes, size: int) -> str:
    return f"(see bytes 0..{size - 1}: {data[:size].hex()})"


def _char_repr(byte: int) -> str:
    return f"{chr(byte)!r}" if 32 <= byte < 127 else f"\\x{byte:02x} (non-printable)"


def _two_byte_rows(data: bytes) -> List[Tuple[str, str]]:
    be = struct.unpack(">H", data[:2])[0]
    le = struct.unpack("<H", data[:2])[0]
    return [
        ("u16 BE", str(be)),
        ("u16 LE", str(le)),
        ("i16 BE", str(struct.unpack(">h", data[:2])[0])),
        ("i16 LE", str(struct.unpack("<h", data[:2])[0])),
        ("str16BE", repr(_decode_str16(data, ">"))),
        ("str16LE", repr(_decode_str16(data, "<"))),
    ]


def _four_byte_rows(image: Optional[MemoryImage], data: bytes) -> List[Tuple[str, str]]:
    rows = [
        ("u32 BE", str(struct.unpack(">I", data[:4])[0])),
        ("u32 LE", str(struct.unpack("<I", data[:4])[0])),
        ("i32 BE", str(struct.unpack(">i", data[:4])[0])),
        ("i32 LE", str(struct.unpack("<i", data[:4])[0])),
        ("f32 BE", f"{struct.unpack('>f', data[:4])[0]:.6g}"),
        ("f32 LE", f"{struct.unpack('<f', data[:4])[0]:.6g}"),
    ]
    be_ptr = struct.unpack(">I", data[:4])[0]
    le_ptr = struct.unpack("<I", data[:4])[0]
    rows.append(("ptr BE", _describe_pointer(image, be_ptr)))
    rows.append(("ptr LE", _describe_pointer(image, le_ptr)))
    return rows


def _eight_byte_rows(data: bytes) -> List[Tuple[str, str]]:
    return [
        ("u64 BE", str(struct.unpack(">Q", data[:8])[0])),
        ("u64 LE", str(struct.unpack("<Q", data[:8])[0])),
        ("i64 BE", str(struct.unpack(">q", data[:8])[0])),
        ("f64 BE", f"{struct.unpack('>d', data[:8])[0]:.6g}"),
        ("f64 LE", f"{struct.unpack('<d', data[:8])[0]:.6g}"),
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
