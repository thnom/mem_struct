"""Datasheet sort keys: numeric/address/text ordering (pure logic)."""

from mem_struct.datasheet_sort import sort_key_for, sort_rows


def key(text, raw=None):
    return sort_key_for(text, raw)


def test_numbers_sort_numerically_not_lexically() -> None:
    vals = [("10", None), ("9", None), ("2", None), ("-5", None)]
    rows = [[(t, key(t, r))] for t, r in vals]
    assert [r[0][0] for r in sort_rows(rows, 0)] == ["-5", "2", "9", "10"]
    assert [r[0][0] for r in sort_rows(rows, 0, descending=True)] == [
        "10",
        "9",
        "2",
        "-5",
    ]


def test_addresses_and_raw_keys() -> None:
    assert key("0x00000010") < key("0x0000009a")
    # Underlying int wins over pretty text (e.g. base_value display).
    assert key("100 (x)", -3) < key("200 (y)", 5)
    assert key("ff 00", b"\xff\x00") > key("00 ff", b"\x00\xff")


def test_text_case_insensitive_and_oob_last() -> None:
    rows = [
        [("bob", key("bob"))],
        [("<oob>", key("<oob>"))],
        [("Alice", key("Alice"))],
        [("carol", key("carol"))],
    ]
    assert [r[0][0] for r in sort_rows(rows, 0)] == [
        "Alice",
        "bob",
        "carol",
        "<oob>",
    ]
    # Descending still keeps <oob> last.
    assert sort_rows(rows, 0, descending=True)[-1][0][0] == "<oob>"


def test_oob_marker_raw_key_sorts_last() -> None:
    # Pointer-to-string fields hand "<oob>" as the raw key for bad targets.
    assert key("0x80099999 <oob>", "<oob>")[0] == 2
    assert key("0x80017000 <empty>", "<oob>")[0] == 2
    assert key("Alice", "Alice")[0] == 0


def test_stable_for_equal_keys() -> None:
    rows = [[("a", key("x", 1))], [("b", key("y", 1))], [("c", key("z", 1))]]
    assert [r[0][0] for r in sort_rows(rows, 0)] == ["a", "b", "c"]
