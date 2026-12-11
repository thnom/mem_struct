"""Tests for the byte inspector."""

import struct

from mem_struct.dump import MemoryImage
from mem_struct.inspector import inspect_bytes


def test_inspect_bytes_typed_views() -> None:
    data = bytes.fromhex("1805003e003e0477")
    image = MemoryImage(bytes(0x1000), 0x80000000)
    text = inspect_bytes(image, "raw gap", 0x80000010, data)
    assert "Inspector — raw gap @ 0x80000010  (8 bytes)" in text
    assert "u16BE: 6149, 62, 62, 1143" in text
    assert "u32BE: 402980926, 4064375" in text
    assert "f32BE:" in text
    assert "0x1805003e" in text  # hex view of first u32
    assert "ascii:" in text


def test_inspect_pointer_deref() -> None:
    base = 0x80000000
    data = bytearray(0x1000)
    data[0x100:0x110] = "Robbie".encode("utf-16-be") + b"\x00\x00"
    target = struct.pack(">I", base + 0x100)
    image = MemoryImage(bytes(data), base)
    text = inspect_bytes(image, "field", base, target)
    assert 'str16="Robbie"' in text


def test_inspect_empty() -> None:
    image = MemoryImage(b"", 0x80000000)
    assert inspect_bytes(image, "empty", 0, b"") == ("Inspector — empty: (no bytes)")
