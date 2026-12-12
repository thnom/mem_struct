"""Tests for byte conversions (used by the inspector pane)."""

import os
import struct

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from mem_struct.dump import MemoryImage  # noqa: E402
from mem_struct.inspector import (  # noqa: E402
    CONVERSION_TYPES,
    UNAVAILABLE,
    byte_conversions,
    inspect_bytes,
)


def rows_dict(data, endian=">"):
    """label -> value (available) over the always-full 14-row list."""
    return {label: v for label, v, _a in byte_conversions(None, data, endian)}


def avail_dict(data, endian=">"):
    return {label: a for label, _v, a in byte_conversions(None, data, endian)}


ROBBIE_GAP = bytes.fromhex("1805003e003e0477")


def test_single_byte_conversions() -> None:
    rows = rows_dict(bytes([0x05]))
    avail = avail_dict(bytes([0x05]))
    assert rows["u8"] == "5"
    assert rows["i8"] == "5"
    assert rows["char"] == "\\x05 (non-printable)"
    # Every type is always listed; wider ones are greyed out as N/A.
    assert [label for label, _n in CONVERSION_TYPES] == list(rows)
    assert len(rows) == 14
    for label in ("u16", "u32", "float (f32)", "ptr", "double (f64)"):
        assert rows[label] == UNAVAILABLE
        assert not avail[label]
    assert avail["u8"] and avail["ascii"]


def test_four_byte_conversions() -> None:
    data = bytes.fromhex("0000004a")
    rows = rows_dict(data)  # default: big-endian
    assert rows["u32"] == "74"
    assert rows["u16"] == "0"
    assert rows["ptr"] == "0x0000004a"
    assert "float (f32)" in rows
    assert rows["double (f64)"] == UNAVAILABLE  # needs 8 bytes
    # Little-endian: single values in the other byte order, no duals.
    rows_le = rows_dict(data, "<")
    assert rows_le["u32"] == "1241513984"
    assert rows_le["ptr"] == "0x4a000000"
    assert "/" not in rows_le["u32"]


def test_endian_is_a_single_value_not_a_pair() -> None:
    data = bytes.fromhex("1805")  # BE u16 = 0x1805, LE = 0x0518
    assert rows_dict(data)["u16"] == "6149"
    assert rows_dict(data, "<")["u16"] == "1304"
    assert "/" not in rows_dict(data)["u16"]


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
    rows = {
        label: v
        for label, v, _a in byte_conversions(image, struct.pack(">I", base + 0x100))
    }
    assert 'str16="Robbie"' in rows["ptr"]


def test_inspect_empty() -> None:
    image = MemoryImage(b"", 0x80000000)
    assert inspect_bytes(image, "empty", 0, b"") == ("Inspector — empty: (no bytes)")
    rows = byte_conversions(image, b"")
    assert len(rows) == len(CONVERSION_TYPES)
    assert rows[0][1] == "(no bytes)"
    assert all(v == UNAVAILABLE and not a for _l, v, a in rows[1:])
    assert all(not a for _l, _v, a in rows)


def test_float_and_double_rows_exact_and_labelled() -> None:
    # float (f32): label spells it out; whole values keep ".0".
    rows = rows_dict(struct.pack(">f", 1.0))
    assert rows["float (f32)"] == "1.0"
    assert rows["u32"] == "1065353216"  # same bytes as an integer
    # double (f64): full precision round-trips (no %.6g truncation).
    pi = 3.141592653589793
    rows = rows_dict(struct.pack(">d", pi))
    assert rows["double (f64)"] == repr(pi)
    assert rows["double (f64)"] != "3.14159"
    # f32 precision: unpacked value reprs exactly and re-packs equal.
    bits = struct.pack(">f", 0.1)
    text = rows_dict(bits)["float (f32)"]
    assert struct.pack(">f", float(text)) == bits
    # Special values.
    rows = rows_dict(struct.pack(">f", float("inf")))
    assert rows["float (f32)"] == "inf"
    rows = rows_dict(struct.pack(">d", float("nan")))
    assert rows["double (f64)"] == "nan"
    rows = rows_dict(struct.pack(">f", -0.0))
    assert rows["float (f32)"] == "-0.0"
