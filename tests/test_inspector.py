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
    data = bytes.fromhex("0000004a")
    rows = dict(byte_conversions(None, data))  # default: big-endian
    assert rows["u32"] == "74"
    assert rows["u16"] == "0"
    assert rows["ptr"] == "0x0000004a"
    assert "f32" in rows
    # Little-endian: single values in the other byte order, no duals.
    rows_le = dict(byte_conversions(None, data, "<"))
    assert rows_le["u32"] == "1241513984"
    assert rows_le["ptr"] == "0x4a000000"
    assert "/" not in rows_le["u32"]


def test_endian_is_a_single_value_not_a_pair() -> None:
    data = bytes.fromhex("1805")  # BE u16 = 0x1805, LE = 0x0518
    assert dict(byte_conversions(None, data))["u16"] == "6149"
    assert dict(byte_conversions(None, data, "<"))["u16"] == "1304"
    assert "/" not in dict(byte_conversions(None, data))["u16"]


def test_inspect_bytes_report() -> None:
    image = MemoryImage(bytes(0x1000), 0x80000000)
    text = inspect_bytes(image, "raw gap", 0x80000010, ROBBIE_GAP)
    assert "Inspector — raw gap @ 0x80000010  (8 bytes, big-endian)" in text
    assert "u16: 6149" in text  # big-endian by default, single value
    assert "u32: 402980926" in text
    assert "big-endian" in text
    text_le = inspect_bytes(image, "raw gap", 0x80000010, ROBBIE_GAP, "<")
    assert "u16: 1304" in text_le
    assert "little-endian" in text_le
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
