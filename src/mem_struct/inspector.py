"""Byte inspector: typed views of a raw byte range for exploration."""

import struct
from typing import Any, List

from mem_struct.dump import MemoryImage


def inspect_bytes(image: MemoryImage, title: str, addr: int, data: bytes) -> str:
    """Render every plausible interpretation of ``data`` as text.

    Per-byte rows (offset/hex/dec/char), u16/i16/u32/f32 views,
    pointer candidates with string dereference, and ASCII/UTF-16 views.
    """
    if not data:
        return f"Inspector — {title}: (no bytes)"
    lines: List[str] = [f"Inspector — {title} @ 0x{addr:08x}  ({len(data)} bytes)"]
    lines.extend(_byte_rows(addr, data))
    if len(data) >= 2:
        lines.append(_words_line("u16BE", ">H", 2, data))
        lines.append(_words_line("i16BE", ">h", 2, data))
    if len(data) >= 4:
        lines.append(_words_line("u32BE", ">I", 4, data))
        lines.append(_float_line(data))
        lines.append(_pointer_line(image, data))
    lines.append(f"  ascii: {_ascii_repr(data)}")
    if len(data) >= 2:
        lines.append(_str16_line(image, addr, len(data)))
    return "\n".join(lines)


def _byte_rows(addr: int, data: bytes) -> List[str]:
    rows = []
    for i, byte in enumerate(data):
        char = chr(byte) if 32 <= byte < 127 else "."
        rows.append(f"  +0x{i:02x} @0x{addr + i:08x}: {byte:02x}  {byte:3d}  {char}")
    return rows


def _words(fmt: str, size: int, data: bytes) -> List[Any]:
    return [
        struct.unpack_from(fmt, data, off)[0]
        for off in range(0, len(data) - size + 1, size)
    ]


def _words_line(label: str, fmt: str, size: int, data: bytes) -> str:
    values = ", ".join(str(v) for v in _words(fmt, size, data))
    hexes = ", ".join(
        f"0x{data[o : o + size].hex()}" for o in range(0, len(data) - size + 1, size)
    )
    return f"  {label}: {values} | {hexes}"


def _float_line(data: bytes) -> str:
    return "  f32BE: " + ", ".join(f"{v:.4f}" for v in _words(">f", 4, data))


def _pointer_line(image: MemoryImage, data: bytes) -> str:
    notes: List[str] = []
    for off in range(0, len(data) - 3, 4):
        value = struct.unpack_from(">I", data, off)[0]
        notes.append(f"+0x{off:02x}=" + _describe_pointer(image, value))
    return "  ptrs : " + "; ".join(notes)


def _describe_pointer(image: MemoryImage, value: int) -> str:
    if value == 0:
        return "NULL"
    note = ""
    text16 = image.read_cstring(value, "str16be", 32)
    if text16:
        note += f' str16="{text16}"'
    text_ascii = image.read_cstring(value, "str", 32)
    if text_ascii:
        note += f' ascii="{text_ascii}"'
    return f"0x{value:08x}{note}"


def _ascii_repr(data: bytes) -> str:
    return "".join(chr(b) if 32 <= b < 127 else "." for b in data)


def _str16_line(image: MemoryImage, addr: int, length: int) -> str:
    text = image.read_cstring(addr, "str16be", length // 2 + 1)
    printable = bool(text) and all(32 <= ord(c) < 127 for c in text)
    suffix = repr(text) if printable else "(not printable)"
    return f"  str16be(at addr): {suffix}"
