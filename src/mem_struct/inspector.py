"""Byte conversions: what a run of raw bytes means as standard types.

Rows combine big- and little-endian into one line ("u16: 6149 / 1304")
so a full 8-byte selection fits in a single compact table. There is
deliberately no "hex" row — the caller is already looking at the hex.
"""

import struct
from typing import List, Optional, Tuple

from mem_struct.dump import MemoryImage


def byte_conversions(
    image: Optional[MemoryImage], data: bytes
) -> List[Tuple[str, str]]:
    """Interpret ``data`` as the standard types it is long enough for.

    A 1-byte selection (e.g. ``05``) yields only the 1-byte types;
    wider selections add u16, then u32/f32/ptr, then u64/f64. When
    ``data`` is longer than a type, its first bytes are used.
    """
    if not data:
        return [("(no bytes)", "")]
    rows: List[Tuple[str, str]] = [
        ("u8", str(data[0])),
        ("i8", str(struct.unpack(">b", data[:1])[0])),
        ("char", _char_repr(data[0])),
    ]
    if len(data) >= 2:
        rows.extend(_two_byte_rows(data))
    if len(data) >= 4:
        rows.extend(_four_byte_rows(image, data))
    if len(data) >= 8:
        rows.extend(_eight_byte_rows(data))
    rows.append(("ascii", repr(_ascii_repr(data))))
    return rows


def inspect_bytes(image: MemoryImage, title: str, addr: int, data: bytes) -> str:
    """Plain-text report for copy-out (context menu "Copy inspector text").

    The interactive inspector pane shows ``byte_conversions`` for just
    the currently selected bytes instead.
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


def _char_repr(byte: int) -> str:
    return f"{chr(byte)!r}" if 32 <= byte < 127 else f"\\x{byte:02x} (non-printable)"


def _pair(be: object, le: object) -> str:
    """'BE / LE' in one cell; identical values collapse to one."""
    return str(be) if be == le else f"{be} / {le}"


def _two_byte_rows(data: bytes) -> List[Tuple[str, str]]:
    return [
        (
            "u16",
            _pair(
                struct.unpack(">H", data[:2])[0],
                struct.unpack("<H", data[:2])[0],
            ),
        ),
        (
            "i16",
            _pair(
                struct.unpack(">h", data[:2])[0],
                struct.unpack("<h", data[:2])[0],
            ),
        ),
        (
            "str16",
            f"BE {_decode_str16(data, '>')!r} / LE {_decode_str16(data, '<')!r}",
        ),
    ]


def _four_byte_rows(image: Optional[MemoryImage], data: bytes) -> List[Tuple[str, str]]:
    return [
        (
            "u32",
            _pair(
                struct.unpack(">I", data[:4])[0],
                struct.unpack("<I", data[:4])[0],
            ),
        ),
        (
            "i32",
            _pair(
                struct.unpack(">i", data[:4])[0],
                struct.unpack("<i", data[:4])[0],
            ),
        ),
        (
            "f32",
            _pair(
                f"{struct.unpack('>f', data[:4])[0]:.6g}",
                f"{struct.unpack('<f', data[:4])[0]:.6g}",
            ),
        ),
        (
            "ptr",
            "BE "
            + _describe_pointer(image, struct.unpack(">I", data[:4])[0])
            + "\nLE "
            + _describe_pointer(image, struct.unpack("<I", data[:4])[0]),
        ),
    ]


def _eight_byte_rows(data: bytes) -> List[Tuple[str, str]]:
    return [
        (
            "u64",
            _pair(
                struct.unpack(">Q", data[:8])[0],
                struct.unpack("<Q", data[:8])[0],
            ),
        ),
        (
            "i64",
            _pair(
                struct.unpack(">q", data[:8])[0],
                struct.unpack("<q", data[:8])[0],
            ),
        ),
        (
            "f64",
            _pair(
                f"{struct.unpack('>d', data[:8])[0]:.6g}",
                f"{struct.unpack('<d', data[:8])[0]:.6g}",
            ),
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
