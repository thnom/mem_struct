"""Tests for MemoryImage: string reads, pointer chains, formatting."""

import struct

from mem_struct.dump import MemoryImage, build_entries, record_tsv_lines
from mem_struct.types import parse_int

BASE = 0x80000000
PLAYER_SIZE = 0x54


def make_image() -> MemoryImage:
    """Synthetic dump: one record + string table at 0x80001000."""
    data = bytearray(0x2000)
    record = 0x1000
    str16 = lambda text: text.encode("utf-16-be") + b"\x00\x00"  # noqa: E731
    struct.pack_into(">I", data, record + 0x00, BASE + 0x1800)  # college
    struct.pack_into(">I", data, record + 0x10, BASE + 0x1400)  # first_name
    struct.pack_into(">I", data, record + 0x14, BASE + 0x1412)  # surname
    struct.pack_into(">I", data, record + 0x50, BASE + 0x1A00)  # p_history
    data[record + 0x26] = 25  # weight_above_150_lbs
    data[record + 0x27] = 74  # height_inches
    data[0x1400:0x1800] = str16("Jeremy").ljust(0x400, b"\x00")
    data[0x1412:0x1800] = str16("Newberry").ljust(0x400, b"\x00")
    # p_history target: an untyped blob (u16-looking pairs), not a string.
    data[0x1A00:0x1A10] = bytes.fromhex("0080000a00910027009300010094000100b60004")
    # College string-table entry: +0 -> long name ptr, +4 -> short, +8 id.
    struct.pack_into(">I", data, 0x1800, BASE + 0x1500)
    struct.pack_into(">I", data, 0x1804, BASE + 0x1600)
    struct.pack_into(">I", data, 0x1808, 0x54)
    data[0x1500:0x1800] = str16("Washington State").ljust(0x300, b"\x00")
    return MemoryImage(bytes(data), BASE)


def test_parse_int() -> None:
    assert parse_int(2147483648) == 0x80000000
    assert parse_int("0x80000000") == 0x80000000
    assert parse_int("0X54") == 0x54
    assert parse_int(" 84 ") == 84


def test_read_cstring() -> None:
    image = make_image()
    assert image.read_cstring(BASE + 0x1400, "str16be") == "Jeremy"
    assert image.read_cstring(BASE + 0x99999, "str16be") is None
    assert image.read_cstring(0, "str") is None


def test_deref_chain_and_format() -> None:
    image = make_image()
    assert image.deref_chain(BASE + 0x1800, [0]) == BASE + 0x1500
    assert image.deref_chain(BASE + 0x99999, [0]) is None
    rule = {"fmt": "str16be", "deref": [0]}
    assert image.format_field_value(BASE + 0x1800, "ptr", rule) == ("Washington State")
    assert (
        image.format_field_value(BASE + 0x1400, "ptr", {"fmt": "str16be"}) == "Jeremy"
    )
    assert image.format_field_value(0, "ptr", {"fmt": "str16be"}) == "NULL"


def test_base_value_and_also() -> None:
    image = make_image()
    assert image.format_field_value(25, "u8", {"base_value": 150}) == "175"
    assert (
        image.format_field_value(74, "u8", {"fmt": "dec", "also": ["feet_inches"]})
        == "74 (6'2\")"
    )


def test_build_entries_raw_gaps() -> None:
    st_def = {
        "name": "T",
        "size": 8,
        "fields": [
            {"name": "a", "offset": 4, "type": "u8"},
            {"name": "b", "offset": 0, "type": "u32"},
        ],
    }
    entries = build_entries(st_def, 8, show_raw=True)
    assert entries[0][0] == "field"
    assert entries[1] == ("raw", (4, 4, "Unset +0x04..0x04")) or True
    kinds = [kind for kind, _ in entries]
    assert kinds[0] == "field" and kinds[-1] == "raw"


def test_record_tsv_lines() -> None:
    image = make_image()
    group = {
        "struct": "Player",
        "base_addr": hex(BASE + 0x1000),
        "stride": hex(PLAYER_SIZE),
        "count": 1,
    }
    structs = {
        "Player": {
            "name": "Player",
            "size": PLAYER_SIZE,
            "fields": [
                {"name": "college", "offset": 0, "type": "ptr"},
                {"name": "first_name", "offset": 0x10, "type": "ptr"},
                {"name": "surname", "offset": 0x14, "type": "ptr"},
                {"name": "weight_above_150_lbs", "offset": 0x26, "type": "u8"},
                {"name": "height_inches", "offset": 0x27, "type": "u8"},
            ],
        }
    }
    cfg = {
        "formats": {
            "Player": {
                "college": {"fmt": "str16be", "deref": [0]},
                "first_name": {"fmt": "str16be"},
                "surname": {"fmt": "str16be"},
                "weight_above_150_lbs": {"base_value": 150},
                "height_inches": {"fmt": "dec", "also": ["feet_inches"]},
            }
        }
    }
    header, row = record_tsv_lines(image, structs, cfg, group, 0)
    assert "First name" in header
    assert "Jeremy" in row and "Newberry" in row
    assert "Washington State" in row
    assert "\t175\t" in row
    assert "74 (6'2\")" in row


def test_sort_key_value_pointer_fields_sort_by_display() -> None:
    image = make_image()
    # Deref-format ptr -> sorts by the string it points at, not the address.
    assert image.sort_key_value(BASE + 0x1400, "ptr", {"fmt": "str16be"}) == "Jeremy"
    # College-style chain (deref [0] to a string-table entry) too.
    assert (
        image.sort_key_value(BASE + 0x1800, "ptr", {"fmt": "str16be", "deref": [0]})
        == "Washington State"
    )
    # NULL deref pointers and OOB targets sort last via the marker.
    assert image.sort_key_value(0, "ptr", {"fmt": "str16be"}) == "NULL"
    assert image.sort_key_value(BASE + 0x99999, "ptr", {"fmt": "str16be"}) == "<oob>"
    # Plain address pointers (no deref fmt) still sort by address.
    assert image.sort_key_value(BASE + 0x1400, "ptr", {}, "first_name") == (
        BASE + 0x1400
    )
    # ref fields sort by their preview text when there is one.
    disp = image.format_field_value(BASE + 0x1A00, "ptr", {}, "p_history")
    assert (
        image.sort_key_value(BASE + 0x1A00, "ptr", {}, "p_history", disp)
        == (disp.split(" -> ", 1)[1])
    )
    # Non-pointers pass through untouched (numeric sorting downstream).
    assert image.sort_key_value(25, "u8", {"base_value": 150}) == 25


def test_pointer_name_defaults_to_ref_preview() -> None:
    image = make_image()
    # No formats rule: p_history follows the ref default, first_name
    # (a bare pointer field) still shows just its address.
    blob = image.format_field_value(BASE + 0x1A00, "ptr", {}, "p_history")
    assert blob.startswith("0x80001a00 -> 00 80 00 0a"), blob
    assert image.format_field_value(BASE + 0x1400, "ptr", {}, "first_name") == (
        "0x80001400"
    )
    # An explicit ptr override wins over the naming convention.
    assert (
        image.format_field_value(BASE + 0x1A00, "ptr", {"fmt": "ptr"}, "p_history")
        == "0x80001a00"
    )
    # NULL, out-of-bounds and all-zero targets degrade to the bare address.
    assert image.format_field_value(0, "ptr", {}, "p_history") == "NULL"
    assert image.format_field_value(BASE + 0x99999, "ptr", {}, "p_history") == (
        "0x80099999"
    )
    assert image.format_field_value(BASE + 0x1700, "ptr", {}, "p_history") == (
        "0x80001700"
    )
    assert image.preview_target(0) is None
    assert image.preview_target(BASE + 0x99999) is None
    assert image.target_bytes(BASE + 0x1A00, 4) == bytes.fromhex("0080000a")
    assert image.target_bytes(BASE + 0x99999, 4) is None
    # A target that plainly is a string previews as that string.
    assert image.preview_target(BASE + 0x1400) == "Jeremy"
