"""Tests for label humanisation."""

import pytest

from mem_struct.labels import humanize_label, is_pointer_name


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("first_name", "First name"),
        ("firstName", "First name"),
        ("FirstName", "First name"),
        ("college", "College"),
        ("weight_above_150_lbs", "Weight above 150 lbs"),
        ("p_history", "History"),  # p_ pointer prefix is dropped
        ("pHistory", "History"),
        ("ptr_next", "Next"),
        ("NFLTeam", "NFL team"),
        ("field20_0x1d", "Field 20 0x1d"),
        ("years_pro", "Years pro"),
        ("", ""),
    ],
)
def test_humanize_label(name: str, expected: str) -> None:
    assert humanize_label(name) == expected


def test_is_pointer_name() -> None:
    for name in ("p_history", "ptr_next", "pHistory", "ptrNext"):
        assert is_pointer_name(name), name
    for name in ("pass_arm_strength", "pitch", "first_name", "college", ""):
        assert not is_pointer_name(name), name
