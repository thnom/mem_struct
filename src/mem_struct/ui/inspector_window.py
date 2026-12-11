"""Popup byte inspector: click bytes, see them as standard types."""

from typing import List, Optional, Tuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mem_struct.dump import MemoryImage
from mem_struct.inspector import byte_conversions, inspect_bytes

COLUMNS = 8
MONOSPACE = "font-family: monospace;"


class InspectorWindow(QDialog):
    """Window-in-window over a byte range.

    Each byte is a clickable cell: click selects one byte, shift-click
    extends the selection to a range. The table below always shows the
    standard-type conversions for exactly the selected bytes, so
    selecting ``05`` shows just the 1-byte interpretations.
    """

    def __init__(
        self,
        image: MemoryImage,
        title: str,
        addr: int,
        data: bytes,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._image = image
        self._title = title
        self._addr = addr
        self._data = bytes(data)
        self._anchor: Optional[int] = None
        self._selected: Tuple[int, int] = (0, 0)  # inclusive byte indices
        self.setWindowTitle(f"Inspector — {title} @ 0x{addr:08x}")
        self.setMinimumSize(420, 320)
        self.resize(560, 420)
        self._build_ui()
        self._select(0, 0)

    # -- construction ------------------------------------------------------

    def _build_ui(self) -> None:
        layout = self.layout()
        if layout is None:
            layout = QVBoxLayout(self)
        layout.addWidget(self._build_byte_grid())
        layout.addWidget(self._build_selection_label())
        layout.addWidget(self._build_conversions_table(), stretch=1)
        layout.addWidget(self._build_context_text())
        layout.addLayout(self._build_buttons())

    def _build_byte_grid(self) -> QWidget:
        grid = QGridLayout()
        self._cells: List[QPushButton] = []
        for i, byte in enumerate(self._data):
            cell = QPushButton(f"{byte:02x}")
            cell.setFixedSize(42, 28)
            cell.setStyleSheet(MONOSPACE)
            cell.clicked.connect(
                lambda _checked=False, idx=i: self._on_cell_clicked(idx)
            )
            grid.addWidget(cell, i // COLUMNS, i % COLUMNS)
            self._cells.append(cell)
        if not self._data:
            grid.addWidget(QLabel("(no bytes)"), 0, 0)
        box = QWidget()
        box.setLayout(grid)
        return box

    def _build_selection_label(self) -> QLabel:
        self.selection_lbl = QLabel()
        self.selection_lbl.setStyleSheet(MONOSPACE)
        return self.selection_lbl

    def _build_conversions_table(self) -> QTableWidget:
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Type", "Value (selected bytes)"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        return self.table

    def _build_context_text(self) -> QPlainTextEdit:
        self.context_edit = QPlainTextEdit(
            inspect_bytes(self._image, self._title, self._addr, self._data)
        )
        self.context_edit.setReadOnly(True)
        self.context_edit.setMaximumHeight(110)
        self.context_edit.setFont(QFont("Monospace", 10))
        return self.context_edit

    def _build_buttons(self) -> QHBoxLayout:
        row = QHBoxLayout()
        for label, handler in (
            ("Copy conversions", self._copy_conversions),
            ("Copy hex (selected)", self._copy_hex),
        ):
            btn = QPushButton(label)
            btn.clicked.connect(handler)
            row.addWidget(btn)
        row.addStretch()
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        row.addWidget(close)
        return row

    def set_data(self, title: str, addr: int, data: bytes) -> None:
        """Re-target this window at a new field/range (keeps it open)."""
        self._title, self._addr, self._data = title, addr, bytes(data)
        self.setWindowTitle(f"Inspector — {title} @ 0x{addr:08x}")
        for child in list(self.children()):
            if isinstance(child, QWidget):
                child.deleteLater()
        self._build_ui()
        self._select(0, 0)

    # -- selection ---------------------------------------------------------

    def _on_cell_clicked(self, idx: int) -> None:
        start, end = self._selected
        if self._shift_held() and self._anchor is not None:
            self._select(min(self._anchor, idx), max(self._anchor, idx))
        else:
            self._anchor = idx
            self._select(idx, idx)

    def _shift_held(self) -> bool:
        mods = QGuiApplication.keyboardModifiers()
        return bool(mods & Qt.KeyboardModifier.ShiftModifier)

    def _select(self, start: int, end: int) -> None:
        if not self._data:
            return
        self._selected = (start, end)
        for i, cell in enumerate(self._cells):
            selected = start <= i <= end
            cell.setStyleSheet(
                MONOSPACE
                + (" background-color: #1f3a5f; color: #ffffff;" if selected else "")
            )
        data = self._data[start : end + 1]
        self.selection_lbl.setText(
            f"Selected +0x{start:02x}..+0x{end:02x} "
            f"@ 0x{self._addr + start:08x} ({len(data)} bytes): {data.hex(' ')}"
        )
        self._refresh_table(data)

    def _refresh_table(self, data: bytes) -> None:
        rows = byte_conversions(self._image, data)
        self.table.setRowCount(len(rows))
        for r, (label, value) in enumerate(rows):
            self.table.setItem(r, 0, QTableWidgetItem(label))
            self.table.setItem(r, 1, QTableWidgetItem(value))

    # -- copy --------------------------------------------------------------

    def _copy_conversions(self) -> None:
        start, end = self._selected
        text = "\n".join(
            f"{label}: {value}"
            for label, value in byte_conversions(
                self._image, self._data[start : end + 1]
            )
        )
        self._copy(text)

    def _copy_hex(self) -> None:
        start, end = self._selected
        self._copy(self._data[start : end + 1].hex(" "))

    def _copy(self, text: str) -> None:
        QApplication.clipboard().setText(text)

    # -- accessors (for tests) ---------------------------------------------

    @property
    def selected_range(self) -> Tuple[int, int]:
        return self._selected

    def selected_bytes(self) -> bytes:
        start, end = self._selected
        return self._data[start : end + 1]
