"""Tests for exporting structs back to a Ghidra-parseable C header."""

from mem_struct.cheader import parse_c_header
from mem_struct.cheader_export import (
    structs_map_to_c_header,
    structs_to_c_header,
)


def _player():
    return {
        "name": "Player",
        "size": 0x58,
        "fields": [
            {"name": "college", "offset": 0x00, "type": "ptr"},
            {"name": "first_name", "offset": 0x10, "type": "ptr"},
            {"name": "weight_above_150_lbs", "offset": 0x26, "type": "u8"},
            {"name": "p_history", "offset": 0x50, "type": "ptr"},
        ],
    }


def test_export_preserves_offsets_and_types() -> None:
    header = structs_to_c_header([_player()])
    # Ghidra vocabulary, not ISO C fixed-width names.
    assert "pointer college;" in header
    assert "byte weight_above_150_lbs;" in header
    # Gaps/tail padding are explicit 1-byte undefined pads.
    assert "undefined pad_0x4;" in header
    assert "undefined pad_0x57;" in header  # tail padding to size
    # Round-trip through our own parser lands at identical offsets.
    reparsed = parse_c_header(header)[0]
    by_name = {f["name"]: f for f in reparsed["fields"]}
    assert reparsed["size"] == 0x58
    assert by_name["college"]["offset"] == 0x00
    assert by_name["first_name"]["offset"] == 0x10
    assert by_name["weight_above_150_lbs"]["offset"] == 0x26
    assert by_name["p_history"]["offset"] == 0x50
    assert by_name["p_history"]["type"] == "ptr"


def test_export_from_structs_map_and_unknown_type() -> None:
    smap = {
        "Odd": {
            "name": "Odd",
            "size": 3,
            "fields": [{"name": "mystery", "offset": 1, "type": "weird"}],
        }
    }
    header = structs_map_to_c_header(smap)
    assert "struct Odd {" in header
    assert "undefined mystery;" in header  # unknown -> padding byte
    assert parse_c_header(header)[0]["size"] == 3
