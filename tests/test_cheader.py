"""Tests for the Ghidra C header parser."""

from mem_struct.cheader import parse_c_header

HEADER = """
typedef struct Player Player, *PPlayer;
struct Player {
    pointer college;
    undefined pad4_0x4;
    undefined pad5_0x5;
    undefined pad6_0x6;
    undefined pad7_0x7;
    undefined pad8_0x8;
    undefined pad9_0x9;
    undefined pad10_0xa;
    undefined pad11_0xb;
    undefined pad12_0xc;
    undefined pad13_0xd;
    undefined pad14_0xe;
    undefined pad15_0xf;
    pointer first_name;
    pointer surname;
    undefined pad24_0x18;
    undefined pad25_0x19;
    undefined pad26_0x1a;
    undefined pad27_0x1b;
    undefined pad28_0x1c;
    undefined pad29_0x1d;
    undefined pad30_0x1e;
    undefined pad31_0x1f;
    undefined pad32_0x20;
    undefined pad33_0x21;
    undefined pad34_0x22;
    undefined pad35_0x23;
    undefined pad36_0x24;
    undefined pad37_0x25;
    byte weight_above_150_lbs;
    byte height_inches;
    undefined gap40_0x28;
    undefined gap41_0x29;
    byte years_pro;
    undefined tail43_0x2b;
    undefined tail44_0x2c;
    undefined tail45_0x2d;
    undefined tail46_0x2e;
    undefined tail47_0x2f;
    undefined tail48_0x30;
    undefined tail49_0x31;
    undefined tail50_0x32;
    undefined tail51_0x33;
    undefined tail52_0x34;
    undefined tail53_0x35;
    undefined tail54_0x36;
    undefined tail55_0x37;
    undefined tail56_0x38;
    undefined tail57_0x39;
    undefined tail58_0x3a;
    undefined tail59_0x3b;
    undefined tail60_0x3c;
    undefined tail61_0x3d;
    undefined tail62_0x3e;
    undefined tail63_0x3f;
    undefined tail64_0x40;
    undefined tail65_0x41;
    undefined tail66_0x42;
    undefined tail67_0x43;
    undefined tail68_0x44;
    undefined tail69_0x45;
    undefined tail70_0x46;
    undefined tail71_0x47;
    undefined tail72_0x48;
    undefined tail73_0x49;
    undefined tail74_0x4a;
    undefined tail75_0x4b;
    undefined tail76_0x4c;
    undefined tail77_0x4d;
    undefined tail78_0x4e;
    undefined tail79_0x4f;
    pointer p_history;
};
"""


def test_parses_player_struct() -> None:
    structs = parse_c_header(HEADER)
    assert len(structs) == 1
    player = structs[0]
    assert player["name"] == "Player"
    assert player["size"] == 0x54


def test_offsets_from_suffixes_and_types() -> None:
    fields = {f["name"]: f for f in parse_c_header(HEADER)[0]["fields"]}
    assert fields["college"] == {
        "name": "college",
        "offset": 0,
        "type": "ptr",
    }
    assert fields["first_name"]["offset"] == 0x10
    assert fields["surname"]["offset"] == 0x14
    assert fields["weight_above_150_lbs"]["offset"] == 0x26
    assert fields["height_inches"] == {
        "name": "height_inches",
        "offset": 0x27,
        "type": "u8",
    }
    assert fields["p_history"]["offset"] == 0x50


def test_undefined_padding_is_skipped() -> None:
    names = [f["name"] for f in parse_c_header(HEADER)[0]["fields"]]
    assert not any(name.startswith("field") for name in names)


def test_empty_and_garbage_text() -> None:
    assert parse_c_header("") == []
    assert parse_c_header("int main(void) { return 0; }") == []
