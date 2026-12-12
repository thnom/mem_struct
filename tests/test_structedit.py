"""Struct definition validation + header write-back (no Qt)."""

from mem_struct.cheader import parse_c_header
from mem_struct.cheader_export import structs_map_to_c_header
from mem_struct.structedit import find_gap_at, save_structs_map, validate_struct


def _player():
    return {
        "name": "Player",
        "size": 0x54,
        "fields": [
            {"name": "college", "offset": 0x00, "type": "ptr"},
            {"name": "weight", "offset": 0x26, "type": "u8"},
            {"name": "p_history", "offset": 0x50, "type": "ptr"},
        ],
    }


def test_validate_ok_overlap_and_past_stride() -> None:
    assert validate_struct(_player(), stride=0x54) == []
    bad = _player()
    bad["fields"].append({"name": "clash", "offset": 0x25, "type": "u32"})
    errs = validate_struct(bad, stride=0x54)
    assert any("overlap" in e for e in errs)
    past = _player()
    past["fields"].append({"name": "tail", "offset": 0x53, "type": "u32"})
    assert any("past stride" in e for e in validate_struct(past, stride=0x54))
    bad_name = _player()
    bad_name["fields"][0]["name"] = "not a name!"
    assert any("C identifier" in e for e in validate_struct(bad_name))
    bad_type = _player()
    bad_type["fields"][0]["type"] = "nope"
    assert any("unknown type" in e for e in validate_struct(bad_type))


def test_find_gap_at() -> None:
    st = _player()
    assert find_gap_at(st, 0x10, 2, 0x54) == (4, 0x26)
    assert find_gap_at(st, 0x26, 1, 0x54) is None  # occupied by weight
    assert find_gap_at(st, 0x53, 4, 0x54) is None  # past stride


def test_save_round_trip_through_parser_and_bak(tmp_path) -> None:
    header = tmp_path / "Player.h"
    header.write_text(structs_map_to_c_header({"Player": _player()}))
    before = header.read_text()
    edited = _player()
    edited["fields"].append({"name": "mystery", "offset": 0x10, "type": "u16"})
    edited["fields"][1]["name"] = "weight_above_150_lbs"
    backup = save_structs_map({"Player": edited}, header)
    assert backup.read_text() == before
    parsed = parse_c_header(header.read_text())
    assert parsed and parsed[0]["name"] == "Player"
    by_name = {f["name"]: f for f in parsed[0]["fields"]}
    assert by_name["mystery"] == {"name": "mystery", "offset": 0x10, "type": "u16"}
    assert by_name["weight_above_150_lbs"]["offset"] == 0x26
    assert validate_struct(parsed[0], stride=0x54) == []
