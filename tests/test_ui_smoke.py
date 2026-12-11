"""Headless smoke test for the main window (offscreen Qt)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="module")
def app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_window_builds_and_renders(app: QApplication) -> None:
    from mem_struct.ui.main_window import MemStructFormApp

    window = MemStructFormApp()
    window.show()
    app.processEvents()
    assert window.project.groups
    assert window.datasheet.rowCount() > 0
    # Zero-based C-style indexing: no "#" column, vertical header is 0..n-1.
    assert window.datasheet.verticalHeaderItem(0).text() == "0"
    assert window.record_counter_lbl.text().startswith("Record 0 of ")
    # Navigation re-renders without the PySide6 disconnect warning.
    window._go_to_record(1)
    app.processEvents()
    assert window.record_counter_lbl.text().startswith("Record 1 of ")
    window.close()
