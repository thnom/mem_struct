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
    # u16 anchors on the last two bytes of the range (00 4a), so it
    # still shows the whole-range tail value rather than a prefix.
    assert rows["u16"] == "74"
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
    # Whole-range conversions anchor wide types on the tail bytes:
    # u16 = 04 77, u32 = 3e 04 77 40 (last four of the 8-byte range).
    assert "u16: 1143" in text  # 0x0477 tail, big-endian, single value
    assert "u32: 4064375" in text  # 0x3e047740 tail
    assert "big-endian" in text
    text_le = inspect_bytes(image, "raw gap", 0x80000010, ROBBIE_GAP, "<")
    assert "u16: 30468" in text_le  # 0x7704 little-endian tail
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


def test_odd_length_selection_anchors_widest_type_on_tail() -> None:
    """Extending 00 08 -> 00 08 40 moves u16 onto 08 40 (2112), not frozen at 8."""
    rows = rows_dict(bytes.fromhex("000840"))
    assert rows["u16"] == "2112"  # 0x0840
    assert rows["i16"] == "2112"
    # Even lengths are unchanged: exact-width selections read whole range.
    assert rows_dict(bytes.fromhex("0008"))["u16"] == "8"
    # u8 still reads the first byte of the range.
    assert rows["u8"] == "0"
    # u32 is N/A until 4 bytes; at 5 bytes it anchors on the last four.
    assert rows_dict(bytes.fromhex("00084038"))["u32"] == "540728"
    five = rows_dict(bytes.fromhex("0008403839"))
    assert five["u32"] == str(0x08403839)
    assert five["u16"] == str(0x3839)


def test_ignored_bytes_note_flags_truncation() -> None:
    from mem_struct.inspector import (
        has_partial_rows,
        ignored_bytes_for,
        ignored_bytes_note,
    )

    # Exact widths: nothing ignored, no note.
    for hexd in ("05", "0008", "00084038", "1805003e003e0477"):
        assert ignored_bytes_note(bytes.fromhex(hexd)) == ""
        assert not has_partial_rows(bytes.fromhex(hexd))
    assert has_partial_rows(bytes.fromhex("000840"))
    # 3 bytes: the user's 00 08 40 case -> short hint only, details in tooltips.
    note = ignored_bytes_note(bytes.fromhex("000840"))
    assert note == "italic = partial read \u2014 hover a value for details"
    assert ignored_bytes_for("u16", bytes.fromhex("000840")) == (
        "Reads the last 2 byte(s) (08 40); bytes 0..0 (00) ignored."
    )
    assert "bytes 1..2" in ignored_bytes_for("u8", bytes.fromhex("000840"))
    # str16/ascii span the whole selection: never flagged.
    assert ignored_bytes_for("ascii", bytes.fromhex("000840")) == ""
    assert ignored_bytes_for("str16", bytes.fromhex("000840")) == ""
    # Unavailable (too-short) types get the N/A tooltip instead.
    assert ignored_bytes_for("u32", bytes.fromhex("0008")) == ""
