"""Tests for byte conversions (used by the inspector pane)."""

import os
import struct

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from mem_struct.dump import MemoryImage  # noqa: E402
from mem_struct.inspector import byte_conversions, inspect_bytes  # noqa: E402

ROBBIE_GAP = bytes.fromhex("1805003e003e0477")


def test_single_byte_conversions() -> None:
    rows = dict(byte_conversions(None, bytes([0x05])))
    assert rows["u8"] == "5"
    assert rows["i8"] == "5"
    assert rows["char"] == "\\x05 (non-printable)"
    # No wider types for a 1-byte selection.
    assert "u16" not in rows
    assert "u32" not in rows
    assert "ptr" not in rows


def test_four_byte_conversions() -> None:
    rows = dict(byte_conversions(None, bytes.fromhex("0000004a")))
    assert rows["u32"] == "74 / 1241513984"
    assert rows["u16"] == "0"
    assert rows["ptr"].startswith("BE 0x0000004a")
    assert "f32" in rows


def test_inspect_bytes_report() -> None:
    image = MemoryImage(bytes(0x1000), 0x80000000)
    text = inspect_bytes(image, "raw gap", 0x80000010, ROBBIE_GAP)
    assert "Inspector — raw gap @ 0x80000010  (8 bytes)" in text
    assert "u16: 6149 / 1304" in text  # BE / LE on one row
    assert "u32: 402980926 / 1040188696" in text
    assert "ascii:" in text


def test_inspect_pointer_deref_in_conversions() -> None:
    base = 0x80000000
    data = bytearray(0x1000)
    data[0x100:0x110] = "Robbie".encode("utf-16-be") + b"\x00\x00"
    image = MemoryImage(bytes(data), base)
    rows = dict(byte_conversions(image, struct.pack(">I", base + 0x100)))
    assert 'str16="Robbie"' in rows["ptr"]


def test_inspect_empty() -> None:
    image = MemoryImage(b"", 0x80000000)
    assert inspect_bytes(image, "empty", 0, b"") == ("Inspector — empty: (no bytes)")
    assert byte_conversions(image, b"") == [("(no bytes)", "")]
