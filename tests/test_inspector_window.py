"""Headless tests for the popup inspector window."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from mem_struct.dump import MemoryImage  # noqa: E402
from mem_struct.ui.inspector_window import InspectorWindow  # noqa: E402

GAP = bytes.fromhex("1805003e003e0477")


@pytest.fixture(scope="module")
def app() -> QApplication:
    return QApplication.instance() or QApplication([])


def table_rows(window: InspectorWindow) -> dict:
    rows = {}
    for r in range(window.table.rowCount()):
        rows[window.table.item(r, 0).text()] = window.table.item(r, 1).text()
    return rows


def test_single_byte_selection_shows_only_byte_types(
    app: QApplication,
) -> None:
    window = InspectorWindow(
        MemoryImage(bytes(0x1000), 0x80000000), "gap", 0x80000010, GAP
    )
    window._on_cell_clicked(1)  # byte 0x05
    assert window.selected_range == (1, 1)
    assert window.selected_bytes() == b"\x05"
    rows = table_rows(window)
    assert rows["u8"] == "5"
    assert "u32 BE" not in rows
    assert "Selected +0x01..+0x01" in window.selection_lbl.text()
    window.close()


def test_range_selection_and_retarget(app: QApplication) -> None:
    window = InspectorWindow(
        MemoryImage(bytes(0x1000), 0x80000000), "gap", 0x80000010, GAP
    )
    window._anchor = 0
    # Simulate shift-click on byte 3 without needing a real modifier state.
    window._shift_held = lambda: True  # type: ignore[method-assign]
    window._on_cell_clicked(3)
    assert window.selected_range == (0, 3)
    assert window.selected_bytes() == GAP[:4]
    rows = table_rows(window)
    assert rows["u32 BE"] == "402980926"

    window.set_data("other", 0x80000020, b"\x05")
    assert window.selected_bytes() == b"\x05"
    assert "u32 BE" not in table_rows(window)
    window.close()
