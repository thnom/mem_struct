"""Headless smoke test for the main window (offscreen Qt).

Seeds the window with a temporary project so the test does not depend
on the developer's gitignored data/project.json (absent on CI).
"""

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="module")
def app() -> QApplication:
    return QApplication.instance() or QApplication([])


def seed_project(tmp_path: Path) -> dict:
    """Write a minimal project.json + dump and return its groups."""
    dump = tmp_path / "dump.raw"
    data = bytearray(0x2000)
    # Record 0's p_history points at an untyped blob at 0x80001800.
    import struct as _struct

    _struct.pack_into(">I", data, 0x50, 0x80001800)
    data[0x1800:0x1810] = bytes.fromhex("0080000a00910027009300010094000100b60004")
    dump.write_bytes(bytes(data))
    groups = [
        {
            "category": "Test",
            "title": "Array<Player>[2] @ 0x80000000",
            "struct": "Player",
            "base_addr": "0x80000000",
            "count": 2,
            "stride": "0x54",
        }
    ]
    cfg = {"mem_base": "0x80000000", "dump_path": str(dump), "groups": groups}
    (tmp_path / "project.json").write_text(json.dumps(cfg))
    return cfg


def test_window_builds_and_renders(app: QApplication, tmp_path: Path) -> None:
    import mem_struct.ui.main_window as mw
    from mem_struct.ui.main_window import MemStructFormApp

    cfg = seed_project(tmp_path)
    original = mw.DEFAULT_PROJECT
    mw.DEFAULT_PROJECT = tmp_path / "project.json"
    try:
        window = MemStructFormApp()
    finally:
        mw.DEFAULT_PROJECT = original

    window.show()
    app.processEvents()
    assert window.project.groups == cfg["groups"]
    assert window.datasheet.rowCount() == 2
    # Zero-based C-style indexing: no "#" column, vertical header is 0..n-1.
    assert window.datasheet.verticalHeaderItem(0).text() == "0"
    assert window.record_counter_lbl.text().startswith("Record 0 of ")
    # Collapsible header: detail rows hidden by default; chevron expands.
    assert not window.record_raw_lbl.isVisible()
    assert not window.field_hex_focus_lbl.isVisible()
    window.btn_header_toggle.click()
    app.processEvents()
    assert window.record_raw_lbl.isVisible()
    assert window.field_hex_focus_lbl.isVisible()
    window._set_header_expanded(False)
    app.processEvents()
    assert not window.record_raw_lbl.isVisible()
    # List/Grid are icon-only toggle buttons with tooltips.
    assert (
        window.btn_view_list.text() == "" and not window.btn_view_list.icon().isNull()
    )
    assert (
        window.btn_view_grid.text() == "" and not window.btn_view_grid.icon().isNull()
    )
    assert window.btn_view_list.isCheckable() and window.btn_view_grid.isCheckable()
    assert "List view" in window.btn_view_list.toolTip()
    assert "Grid view" in window.btn_view_grid.toolTip()
    # p_history (p_ convention) defaults to a ref preview of its target;
    # its label drops the prefix; clicking Inspect-target bytes opens the pane.
    from mem_struct.formatting import field_label

    assert field_label({}, "p_history") == "History"
    payload = next(
        pay
        for kind, pay, _item in window._grid_rows
        if kind == "field" and pay["name"] == "p_history"
    )
    target = window._pointer_target("field", payload)
    assert target is not None
    title, addr, blob = target
    assert addr == 0x80001800 and blob[:4] == bytes.fromhex("0080000a")
    headers = [
        window.datasheet.horizontalHeaderItem(c).text()
        for c in range(window.datasheet.columnCount())
    ]
    assert "History" in headers
    # Grid view is the default: compact table, label/value pairs side by
    # side, consistent column widths, dense row height.
    assert window._view_mode == "grid"
    assert window.btn_view_grid.isChecked() and not window.btn_view_list.isChecked()
    assert window.grid_table.isVisible() and not window.scroll.isVisible()
    assert window.grid_table.columnCount() == 4
    assert window.grid_table.columnWidth(0) == window.grid_table.columnWidth(2)
    assert window.grid_table.columnWidth(0) >= 120
    assert window.grid_table.verticalHeader().defaultSectionSize() <= 24
    entry_count = len(window._form_entries)
    assert window.grid_table.rowCount() == (entry_count + 1) // 2
    window._set_view_mode("list")
    app.processEvents()
    assert window.scroll.isVisible() and not window.grid_table.isVisible()
    assert len(window._form_rows) == entry_count
    # Navigation re-renders without the PySide6 disconnect warning.
    window._go_to_record(1)
    app.processEvents()
    assert window.record_counter_lbl.text().startswith("Record 1 of ")
    window.close()
