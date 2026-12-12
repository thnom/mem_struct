"""Sorting keys for datasheet cells (pure logic, no Qt).

A cell's display text is pretty-printed (``0x0000004a``, ``6'2"``,
``200 (84)``...), so sorting by that text would be wrong (`"10" < "9"`).
Instead each cell carries a hidden key: numbers sort numerically,
addresses by value, raw hex by bytes, everything else
case-insensitively by text. Keys are shaped so cross-kind compares
never raise: ``(rank, payload)`` with rank 0 = present sortables,
1 = missing, 2 = out-of-bounds markers (always last, both ways).
"""

from typing import Any, Optional, Tuple

Key = Tuple[int, Any]

MISSING = "<oob>"


def sort_key_for(value_text: str, raw_key: Optional[Any]) -> Key:
    """Sort key for one datasheet cell.

    ``raw_key`` is the underlying sortable value when known: an int
    for numeric/address columns, bytes for raw-hex columns, or None
    to derive from the display text (numbers, 0x-prefixed hex).
    """
    if value_text == MISSING or raw_key == MISSING or value_text.endswith(MISSING):
        return (2, (9, 0.0, ""))
    candidate = raw_key if raw_key is not None else _parse_text_number(value_text)
    if isinstance(candidate, bool):  # guard: bool is an int subclass
        candidate = int(candidate)
    if isinstance(candidate, (int, float)):
        return (0, (1, float(candidate), ""))
    if isinstance(candidate, (bytes, bytearray)):
        return (0, (2, bytes(candidate), ""))
    if isinstance(candidate, str):
        return (0, (3, 0.0, candidate.casefold()))
    # No usable raw value: fall back to the display text itself.
    return (0, (3, 0.0, value_text.casefold()))


def _parse_text_number(text: str) -> Optional[Any]:
    cleaned = text.strip().replace(",", "")
    if not cleaned:
        return None
    lowered = cleaned.lower()
    if lowered in ("null", "none"):
        return 0
    try:
        if lowered.startswith("0x"):
            return int(cleaned, 16)
        if lowered.lstrip("-").isdigit():
            return int(cleaned, 10)
        return float(cleaned)
    except ValueError:
        return None


def sort_rows(rows: list, column: int, descending: bool = False) -> list:
    """Return ``rows`` (lists of cells) sorted stably by ``column``.

    Each row is a list of ``(display_text, sort_key)`` pairs; Python's
    sort is stable, and descending keeps missing/oob rows last by
    sorting present keys reversed within their rank.
    """
    present = [r for r in rows if r[column][1][0] == 0]
    rest = [r for r in rows if r[column][1][0] != 0]
    present.sort(key=lambda r: r[column][1], reverse=descending)
    return present + rest
