"""Tests for field formatting rules and derived values."""

from mem_struct.formatting import (
    REF_FORMATS,
    default_fmt_for_type,
    derived_value,
    field_label,
    field_rule,
    format_value,
)


def test_default_fmt_for_type() -> None:
    assert default_fmt_for_type("ptr") == "ptr"
    # The p_/ptr_ naming convention defaults a pointer to "ref":
    # preview the target rather than showing a bare address.
    assert default_fmt_for_type("ptr", "p_history") == "ref"
    assert default_fmt_for_type("ptr", "ptr_next") == "ref"
    assert default_fmt_for_type("ptr", "pHistory") == "ref"
    assert default_fmt_for_type("ptr", "first_name") == "ptr"
    assert default_fmt_for_type("ptr64", "p_history") == "ref"
    assert "ref" in REF_FORMATS
    assert default_fmt_for_type("u8") == "dec"
    assert default_fmt_for_type("i8") == "dec"
    assert default_fmt_for_type("f32") == "float"
    assert default_fmt_for_type("u16") == "hex"


def test_format_value() -> None:
    assert format_value(0, "ptr", "ptr") == "NULL"
    assert format_value(0x809BB6E4, "ptr", "ptr") == "0x809bb6e4"
    assert format_value(74, "u8", None) == "74"
    assert format_value(0x1A2B, "u16", None) == "0x1a2b"
    assert format_value(1.5, "f32", "float") == "1.5000"


def test_derived_value() -> None:
    assert derived_value(74, "feet_inches") == "6'2\""
    assert derived_value(76, "feet_inches") == "6'4\""
    assert derived_value(26, "hex") == "0x1a"
    assert derived_value(26, "dec") == "26"
    assert derived_value(26, "unknown") is None
    assert derived_value("nope", "dec") is None


def test_field_rule_and_label() -> None:
    fmt_map = {
        "first_name": {"fmt": "str16be"},
        "surname": "str16be",
        "college": {"label": "College (team)"},
    }
    assert field_rule(fmt_map, "first_name") == {"fmt": "str16be"}
    assert field_rule(fmt_map, "surname") == {"fmt": "str16be"}
    assert field_rule(fmt_map, "missing") == {}
    assert field_label(fmt_map, "first_name") == "First name"
    assert field_label(fmt_map, "college") == "College (team)"
