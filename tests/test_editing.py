"""Direct-edit parsing + dump write-back (no Qt)."""

import struct

import pytest

from mem_struct.dump import MemoryImage
from mem_struct.editing import (
    EditError,
    edit_prefill,
    is_editable,
    parse_field_bytes,
    parse_raw_bytes,
    save_image,
)


def test_parse_ints_hex_dec_and_ranges() -> None:
    assert parse_field_bytes("0xff", "u8", {}) == b"\xff"
    assert parse_field_bytes("255", "u8", {}) == b"\xff"
    # hex-formatted fields accept bare hex
    assert parse_field_bytes("ff", "u16", {"fmt": "hex"}) == b"\x00\xff"
    assert parse_field_bytes("-1", "i8", {"fmt": "dec"}) == b"\xff"
    with pytest.raises(EditError, match="out of range"):
        parse_field_bytes("256", "u8", {})
    with pytest.raises(EditError, match="out of range"):
        parse_field_bytes("-1", "u16", {"fmt": "dec"})
    with pytest.raises(EditError):
        parse_field_bytes("abc", "u32", {"fmt": "dec"})
    with pytest.raises(EditError):
        parse_field_bytes("", "u32", {})


def test_parse_base_value_round_trip() -> None:
    rule = {"base_value": 150}
    # displayed 200 lbs -> stored 50
    assert parse_field_bytes("200", "u8", rule) == bytes([50])
    text, _hint = edit_prefill(None, 50, "u8", rule, "weight")
    assert text == "200"
    # below the base would underflow the stored byte
    with pytest.raises(EditError, match="out of range"):
        parse_field_bytes("149", "u8", rule)


def test_parse_floats_and_pointers() -> None:
    assert struct.unpack(">f", parse_field_bytes("1.5", "f32", {}))[0] == 1.5
    assert struct.unpack(">d", parse_field_bytes("-2.25", "f64", {}))[0] == -2.25
    # hex bits for float fields
    assert parse_field_bytes("0x3fc00000", "f32", {}) == bytes.fromhex("3fc00000")
    with pytest.raises(EditError):
        parse_field_bytes("1e999", "f32", {})
    assert parse_field_bytes("0x80001000", "ptr", {}) == bytes.fromhex("80001000")
    assert parse_field_bytes("NULL", "ptr", {}) == b"\x00\x00\x00\x00"
    with pytest.raises(EditError):
        parse_field_bytes("", "ptr", {})


def test_editable_pointer_rules() -> None:
    assert is_editable("ptr", {"fmt": "ref"}, "p_history")
    assert is_editable("ptr", {}, "college")
    assert not is_editable("ptr", {"fmt": "str16be", "deref": [0]}, "college")
    assert not is_editable("ptr", {"deref": [0]}, "college")
    assert is_editable("u8", {"base_value": 150}, "weight")


def test_parse_raw_bytes() -> None:
    assert parse_raw_bytes("ff 00 10", 3) == b"\xff\x00\x10"
    assert parse_raw_bytes("0xff,0", 2) == b"\xff\x00"
    with pytest.raises(EditError, match="exactly 2"):
        parse_raw_bytes("ff", 2)
    with pytest.raises(EditError, match="out of range"):
        parse_raw_bytes("300", 1)


def test_write_bytes_and_save_with_backup(tmp_path) -> None:
    path = tmp_path / "dump.raw"
    path.write_bytes(bytes(8))
    image = MemoryImage(bytes(8), 0x80000000)
    old = image.write_bytes(0x80000002, b"AB")
    assert old == b"\x00\x00" and image.dirty
    with pytest.raises(ValueError, match="outside"):
        image.write_bytes(0x80000007, b"AB")
    backup = save_image(image, path)
    assert backup is not None and backup.read_bytes() == bytes(8)
    assert path.read_bytes()[2:4] == b"AB"
    assert not image.dirty
    # saving again with no changes makes no new backup content change
    assert save_image(image, path) is None
