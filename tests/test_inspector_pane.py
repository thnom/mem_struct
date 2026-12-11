"""Headless tests for the docked inspector pane."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from mem_struct.dump import MemoryImage  # noqa: E402
from mem_struct.ui.inspector_pane import InspectorPane  # noqa: E402

GAP = bytes.fromhex("1805003e003e0477")


@pytest.fixture(scope="module")
def app() -> QApplication:
    return QApplication.instance() or QApplication([])


def table_rows(pane: InspectorPane) -> dict:
    rows = {}
    for r in range(pane.table.rowCount()):
        rows[pane.table.item(r, 0).text()] = pane.table.item(r, 1).text()
    return rows


def make_pane() -> InspectorPane:
    return InspectorPane(MemoryImage(bytes(0x1000), 0x80000000))


def test_single_byte_selection_shows_only_byte_types(
    app: QApplication,
) -> None:
    pane = make_pane()
    pane.set_data("gap", 0x80000010, GAP)
    pane._on_cell_clicked(1)  # byte 0x05
    assert pane.selected_range == (1, 1)
    assert pane.selected_bytes() == b"\x05"
    rows = table_rows(pane)
    assert rows["u8"] == "5"
    assert "hex" not in rows  # the hex is what's selected; no row needed
    assert "u32" not in rows
    assert "+0x01..+0x01" in pane.selection_lbl.text()
    pane.close()


def test_range_selection_and_retarget(app: QApplication) -> None:
    pane = make_pane()
    pane.set_data("gap", 0x80000010, GAP)
    pane._anchor = 0
    # Simulate shift-click on byte 3 without needing a real modifier state.
    pane._shift_held = lambda: True  # type: ignore[method-assign]
    pane._on_cell_clicked(3)
    assert pane.selected_range == (0, 3)
    assert pane.selected_bytes() == GAP[:4]
    # BE / LE combined into one row.
    assert table_rows(pane)["u32"] == "402980926 / 1040188696"

    pane.set_data("other", 0x80000020, b"\x05")
    assert pane.selected_bytes() == b"\x05"
    assert "u32" not in table_rows(pane)
    pane.close()


def test_eight_byte_selection_is_compact(app: QApplication) -> None:
    pane = make_pane()
    pane.set_data("gap", 0x80000010, GAP)
    pane._anchor = 0
    pane._shift_held = lambda: True  # type: ignore[method-assign]
    pane._on_cell_clicked(7)
    rows = table_rows(pane)
    # 1-byte(3) + 2-byte(3) + 4-byte(4) + 8-byte(3) + ascii(1) = 14 rows,
    # no horizontal scrolling needed because BE/LE share a row.
    assert set(rows) == {
        "u8",
        "i8",
        "char",
        "u16",
        "i16",
        "str16",
        "u32",
        "i32",
        "f32",
        "ptr",
        "u64",
        "i64",
        "f64",
        "ascii",
    }
    pane.close()
