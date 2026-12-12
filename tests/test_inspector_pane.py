"""Headless tests for the docked inspector pane."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from mem_struct.dump import MemoryImage  # noqa: E402
from mem_struct.ui.inspector_pane import InspectorPane  # noqa: E402

GAP = bytes.fromhex("1805003e003e0477")
TWELVE = bytes.fromhex("1805003e003e047740380000")  # Robbie Tobeck's raw gap


@pytest.fixture(scope="module")
def app() -> QApplication:
    return QApplication.instance() or QApplication([])


def table_rows(pane: InspectorPane) -> dict:
    """label -> value reading both Type/Value pairs (cols 0-1 and 2-3)."""
    rows = {}
    for r in range(pane.table.rowCount()):
        for c0 in (0, 2):
            label = pane.table.item(r, c0)
            if label is not None and label.text():
                rows[label.text()] = pane.table.item(r, c0 + 1).text()
    return rows


def table_position(pane: InspectorPane, label: str):
    for r in range(pane.table.rowCount()):
        for c0 in (0, 2):
            item = pane.table.item(r, c0)
            if item is not None and item.text() == label:
                return r, c0
    return None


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
    # Wider types stay listed, greyed + N/A (not popped in/out).
    assert rows["u32"] == "N/A"
    assert rows["float (f32)"] == "N/A"
    assert rows["double (f64)"] == "N/A"
    assert pane.table.columnCount() == 4
    assert pane.table.rowCount() == 7  # 14 types in 2 pairs: no scrolling
    # Column-major: 8th type (i32) starts the right-hand pair at row 0.
    assert table_position(pane, "i32") == (0, 2) or table_position(pane, "u32") == (
        6,
        0,
    )
    # Float value cell is greyed (placeholder colour) with a tooltip.
    for r in range(pane.table.rowCount()):
        for c0 in (0, 2):
            if pane.table.item(r, c0).text() == "float (f32)":
                val = pane.table.item(r, c0 + 1)
                assert val.text() == "N/A"
                assert "Needs at least 4 byte" in val.toolTip()
                assert (
                    val.foreground().color() == pane.palette().placeholderText().color()
                )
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
    # Big-endian by default: a single value, no dual readout.
    assert table_rows(pane)["u32"] == "402980926"
    assert "/" not in table_rows(pane)["u32"]

    pane.set_data("other", 0x80000020, b"\x05")
    assert pane.selected_bytes() == b"\x05"
    assert table_rows(pane)["u32"] == "N/A"
    pane.close()


def test_eight_byte_selection_is_compact(app: QApplication) -> None:
    pane = make_pane()
    pane.set_data("gap", 0x80000010, GAP)
    pane._anchor = 0
    pane._shift_held = lambda: True  # type: ignore[method-assign]
    pane._on_cell_clicked(7)
    rows = table_rows(pane)
    # All 14 types always present (1+2+4+8-byte groups + ascii);
    # shown as 7 physical rows x two Type/Value pairs, so no scrolling.
    assert pane.table.rowCount() == 7 and pane.table.columnCount() == 4
    assert "N/A" not in rows.values()
    assert set(rows) == {
        "u8",
        "i8",
        "char",
        "u16",
        "i16",
        "str16",
        "u32",
        "i32",
        "float (f32)",
        "ptr",
        "u64",
        "i64",
        "double (f64)",
        "ascii",
    }
    pane.close()


def test_bytes_sit_on_one_row_when_pane_is_wide_enough(
    app: QApplication,
) -> None:
    pane = make_pane()
    pane.resize(420, 400)
    pane.set_data("Unset +0x04..0x10", 0x8047B7A8, TWELVE)
    app.processEvents()
    rows = {pane._grid.getItemPosition(i)[0] for i in range(pane._grid.count())}
    assert rows == {0}
    assert [c.text() for c in pane._cells] == [
        "18",
        "05",
        "00",
        "3e",
        "00",
        "3e",
        "04",
        "77",
        "40",
        "38",
        "00",
        "00",
    ]
    assert pane.required_width() <= pane.width()
    pane.close()


def test_grid_rewraps_on_resize(app: QApplication) -> None:
    pane = make_pane()
    pane.show()
    pane.resize(140, 400)
    pane.set_data("gap", 0x80000010, TWELVE)
    app.processEvents()
    narrow = {pane._grid.getItemPosition(i)[0] for i in range(pane._grid.count())}
    assert len(narrow) > 1

    pane.resize(420, 400)
    app.processEvents()
    app.processEvents()  # let deleted narrow cells clear
    wide = {pane._grid.getItemPosition(i)[0] for i in range(pane._grid.count())}
    assert wide == {0}
    pane.close()


def test_pane_endian_toggle_switches_values(app: QApplication) -> None:
    pane = make_pane()
    pane.set_data("gap", 0x80000018, GAP)
    pane._select(0, 3)  # >=2 bytes so u16/str16 rows appear
    assert pane.endian == ">"
    assert table_rows(pane)["u16"] == "62"  # tail bytes 00 3e, big-endian
    # Toggle via the LE button: values flip, buttons + signal follow.
    seen = []
    pane.endian_changed.connect(seen.append)
    pane.btn_endian_le.click()
    app.processEvents()
    assert pane.endian == "<"
    assert pane.btn_endian_le.isChecked() and not pane.btn_endian_be.isChecked()
    assert table_rows(pane)["u16"] == "15872"  # 0x3e00 little-endian tail
    assert seen == ["<"]
    pane.btn_endian_be.click()
    app.processEvents()
    assert table_rows(pane)["u16"] == "62"
    pane.close()


def test_pane_set_endian_programmatic(app: QApplication) -> None:
    pane = make_pane()
    pane.set_data("gap", 0x80000018, GAP)
    pane._select(0, 3)
    pane.set_endian("<", emit=False)
    assert pane.endian == "<"
    assert pane.btn_endian_le.isChecked()
    assert table_rows(pane)["u16"] == "15872"  # LE tail 00 3e -> 0x3e00
    pane.close()


def test_byte_cell_selection_is_yellow_not_blue(app: QApplication) -> None:
    from mem_struct.ui.theme import SELECT_BG, SELECT_FG

    pane = make_pane()
    pane.set_data("gap", 0x80000010, GAP)
    pane._on_cell_clicked(0)
    sheet = pane._cells[0].styleSheet()
    assert SELECT_BG in sheet and SELECT_FG in sheet
    assert "#1f3a5f" not in sheet
    pane._on_cell_clicked(1)
    assert SELECT_BG in pane._cells[1].styleSheet()
    assert SELECT_BG not in pane._cells[0].styleSheet()
    pane.close()


def test_two_bytes_sit_adjacent_not_stretched(app: QApplication) -> None:
    """Short ranges pack left: no huge gap between the byte cells."""
    pane = make_pane()
    pane.resize(420, 400)
    pane.show()
    pane.set_data("u16", 0x80000010, bytes.fromhex("1805"))
    app.processEvents()
    assert len(pane._cells) == 2
    left1 = pane._cells[1].geometry().left()
    right0 = pane._cells[0].geometry().right()
    # Adjacent: cell 1 starts one spacing after cell 0 ends, well
    # inside the pane instead of being pushed to the pane's right edge.
    assert left1 - right0 == 3  # 2px spacing + 1 inclusive px
    assert left1 < pane.width() // 2
    pane.close()


def test_long_range_wraps_compactly_left_aligned(app: QApplication) -> None:
    """Longer ranges wrap to the next row, still packed left."""
    pane = make_pane()
    pane.resize(200, 400)
    pane.show()
    pane.set_data("gap", 0x80000010, TWELVE)
    app.processEvents()
    rows = {}
    for i, cell in enumerate(pane._cells):
        rows.setdefault(cell.geometry().top(), []).append(i)
    assert len(rows) > 1
    for idxs in rows.values():
        lefts = [pane._cells[i].geometry().left() for i in idxs]
        # strictly increasing, first cell hugs the left margin
        assert lefts == sorted(lefts) and len(set(lefts)) == len(lefts)
        assert pane._cells[idxs[0]].geometry().left() < 20
    pane.close()


def test_partial_read_flagged_in_tooltip_and_note(app: QApplication) -> None:
    """00 08 40: partial values are italic with a tooltip; short hint shown."""
    pane = make_pane()
    pane.show()  # isVisible() is False for never-shown widgets
    pane.set_data("gap", 0x80000010, bytes.fromhex("00084038"))
    app.processEvents()
    pane._anchor = 0
    pane._shift_held = lambda: True  # type: ignore[method-assign]
    pane._on_cell_clicked(2)  # select 00 08 40
    assert pane._ignored_lbl.isVisible()
    assert (
        pane._ignored_lbl.text()
        == "italic = partial read \u2014 hover a value for details"
    )
    cell = None
    for r in range(pane.table.rowCount()):
        for c0 in (0, 2):
            item = pane.table.item(r, c0)
            if item is not None and item.text() == "u16":
                cell = pane.table.item(r, c0 + 1)
    assert cell is not None and cell.text() == "2112"
    assert "08 40" in cell.toolTip() and "bytes 0..0 (00) ignored" in cell.toolTip()
    assert cell.font().italic()
    # Exact-width selection: no note (hidden), no italic/tooltip on u16.
    pane._on_cell_clicked(1)
    assert pane._ignored_lbl.text() == "" and not pane._ignored_lbl.isVisible()
    pane.close()


def test_conversion_cells_values_only_selectable(app: QApplication) -> None:
    """Inspector: i8 caption not selectable, its value (-108-ish) is."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QTableWidget

    pane = make_pane()
    pane.show()
    pane.set_data("gap", 0x80000010, GAP)
    app.processEvents()
    assert pane.table.selectionMode() != QTableWidget.SelectionMode.NoSelection
    for r in range(pane.table.rowCount()):
        for c in range(pane.table.columnCount()):
            item = pane.table.item(r, c)
            if item is None or not item.text():
                continue
            selectable_flag = bool(item.flags() & Qt.ItemFlag.ItemIsSelectable)
            if c in (0, 2):  # type captions: u8, i8, ...
                assert not selectable_flag, (r, c, item.text())
            else:  # values only
                assert selectable_flag, (r, c, item.text())
    pane.close()
