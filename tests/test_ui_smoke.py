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
    dump.write_bytes(bytes(0x2000))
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
    # Navigation re-renders without the PySide6 disconnect warning.
    window._go_to_record(1)
    app.processEvents()
    assert window.record_counter_lbl.text().startswith("Record 1 of ")
    window.close()
