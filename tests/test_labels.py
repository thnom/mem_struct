"""Tests for label humanisation."""

import pytest

from mem_struct.labels import humanize_label


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("first_name", "First name"),
        ("firstName", "First name"),
        ("FirstName", "First name"),
        ("college", "College"),
        ("weight_above_150_lbs", "Weight above 150 lbs"),
        ("p_history", "P history"),
        ("NFLTeam", "NFL team"),
        ("field20_0x1d", "Field 20 0x1d"),
        ("years_pro", "Years pro"),
        ("", ""),
    ],
)
def test_humanize_label(name: str, expected: str) -> None:
    assert humanize_label(name) == expected
