"""Docked byte inspector pane: click bytes, see them as standard types."""

from typing import List, Optional, Tuple

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mem_struct.dump import MemoryImage
from mem_struct.inspector import (
    CONVERSION_TYPES,
    byte_conversions,
    ignored_bytes_for,
    ignored_bytes_note,
)
from mem_struct.ui.theme import (
    SELECT_STYLESHEET,
    apply_selection_palette,
    mono_font,
    selectable,
)

CELL_W = 28  # px per byte cell ("18", "05", …) plus 2px grid spacing
CELL_H = 24
MIN_COLUMNS = 2
CELL_SPACING = 2
MONOSPACE = "font-family: Menlo, Consolas, monospace; font-size: 11px;"


class InspectorPane(QGroupBox):
    """Docked pane over a byte range (field, raw gap, any bytes).

    Each byte is a clickable cell in a compact left-aligned grid that
    packs cells adjacently (never stretched apart): click selects one
    byte, shift-click extends the selection to a range. The compact
    conversions table below shows every standard type in two
    side-by-side key/value columns (down the left pair, then the
    right) for exactly the selected bytes, in the pane's chosen
    byte order (big-endian by default; toggle BE/LE in the pane
    header or the View menu). Types the selection is too short for
    stay listed, greyed out as N/A -- e.g. selecting ``05`` still
    shows float/double -- so the table never scrolls or reshapes.
    """

    # Emitted by the ✕ button only (not by external setVisible calls), so
    # the owner can sync its collapse toggle without a feedback loop.
    closed = Signal()
    # Emitted (">"/"<") when the BE/LE toggle changes, so the owner can
    # mirror it in the View menu.
    endian_changed = Signal(str)

    def __init__(
        self,
        image: MemoryImage,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__("Inspector", parent)
        self._image = image
        self._title = ""
        self._addr = 0
        self._data: bytes = b""
        self._anchor: Optional[int] = None
        self._selected: Tuple[int, int] = (0, 0)  # inclusive byte indices
        self._endian: str = ">"  # struct prefix: ">" big- / "<" little-endian
        self._cells: List[QPushButton] = []
        self._columns = 1
        self.setMinimumWidth(248)
        self._build_ui()

    # -- construction ------------------------------------------------------

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.addLayout(self._build_title_row())
        layout.addWidget(self._build_byte_grid())
        layout.addWidget(self._build_selection_label())
        layout.addWidget(self._build_conversions_table(), stretch=1)
        self._ignored_lbl = QLabel("")
        self._ignored_lbl.setWordWrap(True)
        self._ignored_lbl.setStyleSheet(MONOSPACE + " color: #8b949e; font-size: 10px;")
        selectable(self._ignored_lbl)
        layout.addWidget(self._ignored_lbl)
        layout.addLayout(self._build_buttons())

    def _build_title_row(self) -> QHBoxLayout:
        """Title label plus a compact BE/LE toggle (global byte order)."""
        self.title_lbl = QLabel("Click a field or raw/unset row to explore its bytes")
        self.title_lbl.setWordWrap(True)
        selectable(self.title_lbl)
        row = QHBoxLayout()
        row.addWidget(self.title_lbl, stretch=1)
        self._endian_group = QButtonGroup(self)
        self._endian_group.setExclusive(True)
        self.btn_endian_be = QPushButton("BE")
        self.btn_endian_be.setCheckable(True)
        self.btn_endian_be.setChecked(True)
        self.btn_endian_be.setToolTip("Big-endian conversions")
        self.btn_endian_le = QPushButton("LE")
        self.btn_endian_le.setCheckable(True)
        self.btn_endian_le.setToolTip("Little-endian conversions")
        for btn in (self.btn_endian_be, self.btn_endian_le):
            btn.setFixedSize(30, 22)
            self._endian_group.addButton(btn)
            row.addWidget(btn)
        self._endian_group.buttonClicked.connect(self._on_endian_button)
        return row

    def _on_endian_button(self, button) -> None:
        self.set_endian(">" if button is self.btn_endian_be else "<")

    def set_endian(self, endian: str, *, emit: bool = True) -> None:
        """Set the conversion byte order (">" big / "<" little)."""
        self._endian = endian
        be = self.btn_endian_be if endian == ">" else self.btn_endian_le
        for btn in (self.btn_endian_be, self.btn_endian_le):
            btn.blockSignals(True)
            btn.setChecked(btn is be)
            btn.blockSignals(False)
        if self._data:
            start, end = self._selected
            self._select(start, end)
        if emit:
            self.endian_changed.emit(endian)

    @property
    def endian(self) -> str:
        return self._endian

    def _build_byte_grid(self) -> QWidget:
        self._grid = QGridLayout()
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(CELL_SPACING)
        # Left-aligned, fixed-size cells: columns must not stretch to
        # fill the pane (that left a huge gap between e.g. two bytes),
        # and a trailing stretch row/column absorbs the slack instead.
        self._grid.setColumnStretch(0, 0)
        self._grid.setRowStretch(0, 0)
        box = QWidget()
        box.setLayout(self._grid)
        top = QVBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.addWidget(box)
        top.addStretch(1)  # slack stays below the byte rows, not between cells
        wrap = QWidget()
        wrap.setLayout(top)
        return wrap

    def _fit_columns(self) -> int:
        """How many byte cells fit on one row at the pane's current width."""
        margins = self.layout().contentsMargins()
        available = self.width() - margins.left() - margins.right()
        return max(MIN_COLUMNS, available // (CELL_W + CELL_SPACING))

    def required_width(self) -> int:
        """Pane width that keeps the current bytes on a single row."""
        margins = self.layout().contentsMargins()
        cells = max(1, len(self._data))
        # +slack covers the splitter handle / rounding when Qt allocates sizes
        return margins.left() + margins.right() + cells * (CELL_W + CELL_SPACING) + 6

    def _build_selection_label(self) -> QLabel:
        self.selection_lbl = QLabel()
        self.selection_lbl.setStyleSheet(MONOSPACE)
        self.selection_lbl.setWordWrap(True)
        return selectable(self.selection_lbl)

    def _build_conversions_table(self) -> QTableWidget:
        """Two Type/Value pairs side by side (4 cols), column-major."""
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Type", "Value", "Type", "Value"])
        self.table.horizontalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        for col in (0, 2):
            self.table.horizontalHeader().setSectionResizeMode(
                col, QHeaderView.ResizeMode.ResizeToContents
            )
        for col in (1, 3):
            self.table.horizontalHeader().setSectionResizeMode(
                col, QHeaderView.ResizeMode.Stretch
            )
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(20)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        # Conversion cells are selectable/copyable, like the main
        # grid's label/value cells.
        self.table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectItems)
        apply_selection_palette(self.table)
        self.table.setFont(mono_font(10))
        return self.table

    def _build_buttons(self) -> QHBoxLayout:
        row = QHBoxLayout()
        for label, handler in (
            ("Copy conversions", self._copy_conversions),
            ("Copy hex", self._copy_hex),
        ):
            btn = QPushButton(label)
            btn.clicked.connect(handler)
            row.addWidget(btn)
        hide = QPushButton("✕")
        hide.setToolTip("Hide inspector pane")
        hide.clicked.connect(self.hide)
        hide.clicked.connect(self.closed.emit)
        row.addWidget(hide)
        return row

    # -- retargeting -------------------------------------------------------

    def set_data(self, title: str, addr: int, data: bytes) -> None:
        """Point the pane at a new field/range, selecting its first byte."""
        self._title, self._addr, self._data = title, addr, bytes(data)
        self._anchor = None
        self.title_lbl.setText(f"{title} @ 0x{addr:08x}")
        self._rebuild_grid()
        self._select(0, 0)

    def show_data(self, title: str, addr: int, data: bytes) -> None:
        """Retarget and make the pane visible."""
        self.set_data(title, addr, data)
        self.show()

    def _rebuild_grid(self) -> None:
        while self._grid.count():
            item = self._grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._columns = self._fit_columns()
        self._cells = []
        for i, byte in enumerate(self._data):
            cell = QPushButton(f"{byte:02x}")
            cell.setFixedSize(CELL_W, CELL_H)
            cell.setStyleSheet(MONOSPACE)
            cell.clicked.connect(
                lambda _checked=False, idx=i: self._on_cell_clicked(idx)
            )
            # AlignLeft keeps the cell hugging its grid slot so no
            # extra space opens between adjacent byte buttons.
            self._grid.addWidget(
                cell,
                i // self._columns,
                i % self._columns,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
            )
            self._cells.append(cell)
        if not self._data:
            self._grid.addWidget(QLabel("(no bytes)"), 0, 0)
        self._grid.setColumnStretch(self._columns, 1)
        self._grid.setRowStretch(
            (len(self._data) - 1) // self._columns + 1 if self._data else 1, 1
        )

    def refresh_grid(self) -> None:
        """Rebuild the byte grid at the pane's current width, keeping selection."""
        if self._data:
            start, end = self._selected
            self._rebuild_grid()
            self._select(start, end)

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt override)
        super().resizeEvent(event)
        if self._data and self._fit_columns() != self._columns:
            start, end = self._selected
            self._rebuild_grid()
            self._select(start, end)

    # -- selection ---------------------------------------------------------

    def _on_cell_clicked(self, idx: int) -> None:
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
            self.selection_lbl.setText("(no bytes)")
            self._refresh_table(b"")
            return
        self._selected = (start, end)
        for i, cell in enumerate(self._cells):
            selected = start <= i <= end
            cell.setStyleSheet(
                MONOSPACE + (" " + SELECT_STYLESHEET if selected else "")
            )
        count = end - start + 1
        noun = "byte" if count == 1 else "bytes"
        self.selection_lbl.setText(
            f"+0x{start:02x}..+0x{end:02x} @ 0x{self._addr + start:08x}"
            f" · {count} {noun}" + ("" if start == end else " (shift-click to extend)")
        )
        self._refresh_table(self._data[start : end + 1])

    def _refresh_table(self, data: bytes) -> None:
        rows = byte_conversions(self._image, data, self._endian)
        n_rows = (len(rows) + 1) // 2  # two Type/Value pairs across
        self.table.setRowCount(n_rows)
        needed = dict(CONVERSION_TYPES)
        grey = self.palette().placeholderText().color()
        for i, (label, value, available) in enumerate(rows):
            # Column-major: down the left pair column, then the right.
            pair, r = divmod(i, n_rows) if n_rows else (0, 0)
            label_item = QTableWidgetItem(label)
            value_item = QTableWidgetItem(value)
            for item in (label_item, value_item):
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsSelectable)
            if not available and data:
                for item in (label_item, value_item):
                    item.setForeground(QColor(grey))
                value_item.setToolTip(
                    f"Needs at least {needed.get(label, '?')} byte(s); "
                    f"{len(data)} selected"
                )
            elif available and data:
                note = ignored_bytes_for(label, data)
                if note:
                    # Partial read: italic signals "not the whole
                    # selection"; the detail lives in the tooltip.
                    font = value_item.font()
                    font.setItalic(True)
                    value_item.setFont(font)
                    value_item.setToolTip(note)
            self.table.setItem(r, pair * 2, label_item)
            self.table.setItem(r, pair * 2 + 1, value_item)
        for col in (0, 2):
            self.table.resizeColumnToContents(col)
        self._ignored_lbl.setText(ignored_bytes_note(data) if data else "")
        self._ignored_lbl.setVisible(bool(data) and ignored_bytes_note(data) != "")

    # -- copy --------------------------------------------------------------

    def _copy_conversions(self) -> None:
        start, end = self._selected
        text = "\n".join(
            f"{label}: {value}"
            for label, value, _avail in byte_conversions(
                self._image, self._data[start : end + 1], self._endian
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
