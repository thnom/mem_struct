"""Struct Editor dialog: define/rename/retype fields of one struct.

Edits a copy of the struct dict in a table (offset, name, type);
Save validates (identifiers, overlaps, fits the record stride) and
writes the whole structs map back over the C header via
``structedit.save_structs_map``. Cancel discards everything -- the
main window's in-memory structs are untouched until a save.
"""

from typing import Any, Dict, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from mem_struct.structedit import (
    _TYPE_LABELS,
    copy_structs_map,
    find_gap_at,
    save_structs_map,
    sort_fields,
    struct_size,
    validate_struct,
)
from mem_struct.types import BE_TYPES, parse_int
from mem_struct.ui.theme import apply_selection_palette


class StructEditorDialog(QDialog):
    """Table editor for one struct; ``structs_map`` is copied, not aliased."""

    def __init__(
        self,
        parent,
        structs_map: Dict[str, Any],
        struct_name: str,
        stride: Optional[int] = None,
        header_path: Optional[Any] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Edit Struct — {struct_name}")
        self.resize(560, 520)
        self._structs_map = copy_structs_map(structs_map)
        self._struct_name = struct_name
        self._stride = stride
        self._header_path = header_path
        st = self._structs_map.get(struct_name, {"name": struct_name, "fields": []})
        self._fields = [dict(f) for f in st.get("fields", [])]
        sort_fields({"fields": self._fields})  # no-op guard, keep simple below
        self._fields.sort(key=lambda f: int(f.get("offset", 0)))

        layout = QVBoxLayout(self)
        intro = QLabel(
            f"Fields of <b>{struct_name}</b> — offset is hex from the record start.\n"
            "Double-click a cell to edit. Save writes the C header "
            "(previous version kept as .bak); Ghidra picks the same "
            "layout up via Parse C Source / Export C Header."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Offset", "Name", "Type", "Bytes"])
        self.table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.table.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        apply_selection_palette(self.table)
        layout.addWidget(self.table, stretch=1)
        for f in self._fields:
            self._append_row(f)

        size_row = QHBoxLayout()
        size_row.addWidget(QLabel("Struct size:"))
        self.size_spin = QSpinBox()
        self.size_spin.setDisplayIntegerBase(16)
        self.size_spin.setRange(0, 0x100000)
        self.size_spin.setSpecialValueText("0x0")
        fallback = stride or struct_size(st)
        self.size_spin.setValue(max(int(st.get("size", fallback)), fallback))
        size_row.addWidget(self.size_spin)
        size_row.addWidget(QLabel("(hex; keep = record stride)"))
        size_row.addStretch()
        layout.addLayout(size_row)

        btn_row = QHBoxLayout()
        self.btn_add = QPushButton("Add Field")
        self.btn_add.clicked.connect(lambda: self.add_field())
        self.btn_prev_gap = QPushButton("Add Field in First Gap")
        self.btn_prev_gap.clicked.connect(self.add_field_in_first_gap)
        self.btn_remove = QPushButton("Remove Field")
        self.btn_remove.clicked.connect(self.remove_selected)
        btn_row.addWidget(self.btn_add)
        btn_row.addWidget(self.btn_prev_gap)
        btn_row.addWidget(self.btn_remove)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        self.error_lbl = QLabel("")
        self.error_lbl.setStyleSheet("color: #b3261e;")
        self.error_lbl.setWordWrap(True)
        layout.addWidget(self.error_lbl)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.save_and_accept)
        buttons.rejected.connect(self.reject)
        self.accepted_structs = None  # set by save_and_accept on a real save
        layout.addWidget(buttons)

    # -- table helpers -----------------------------------------------------
    def _row_for_offset(self, offset: int) -> int:
        """Row index where a field at ``offset`` belongs (offset order)."""
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            try:
                existing = int(item.text(), 0) if item else 0
            except ValueError:
                existing = 0
            if existing > offset:
                return row
        return self.table.rowCount()

    def _append_row(self, f: Dict[str, Any]) -> int:
        row = self._row_for_offset(int(f.get("offset", 0)))
        self.table.insertRow(row)
        off_item = QTableWidgetItem(f"0x{int(f.get('offset', 0)):x}")
        self.table.setItem(row, 0, off_item)
        name_item = QTableWidgetItem(str(f.get("name", "")))
        self.table.setItem(row, 1, name_item)
        combo = QComboBox()
        combo.addItems(_TYPE_LABELS)
        ftype = str(f.get("type", "u8"))
        combo.setCurrentText(ftype if ftype in _TYPE_LABELS else "u8")
        self.table.setCellWidget(row, 2, combo)
        size = BE_TYPES.get(ftype, (1, ""))[0]
        size_item = QTableWidgetItem(str(size))
        size_item.setFlags(size_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.table.setItem(row, 3, size_item)
        combo.currentTextChanged.connect(
            lambda t, c=combo: self._refresh_size_for_combo(c, t)
        )
        return row

    def _refresh_size_for_combo(self, combo: QComboBox, ftype: str) -> None:
        row = self._row_of_combo(combo)
        if row < 0:
            return
        item = self.table.item(row, 3)
        if item is not None:
            item.setText(str(BE_TYPES.get(ftype, (1, ""))[0]))

    def _row_of_combo(self, combo: QComboBox) -> int:
        for row in range(self.table.rowCount()):
            if self.table.cellWidget(row, 2) is combo:
                return row
        return -1

    def select_field(self, name: str) -> None:
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 1)
            if item is not None and item.text() == name:
                self.table.selectRow(row)
                self.table.setCurrentCell(row, 1)
                return

    def add_field(
        self, name: str = "", offset: Optional[int] = None, ftype: str = "u8"
    ) -> int:
        if offset is None:
            offset = self._next_free_offset()
        row = self._append_row({"name": name, "offset": offset, "type": ftype})
        self.table.selectRow(row)
        self.table.setCurrentCell(row, 1)
        # Show in place: the row was inserted at its offset among its
        # neighbours, so scroll it into view rather than leaving the
        # view parked at the bottom where appended rows used to land.
        self.table.scrollToItem(
            self.table.item(row, 1), QAbstractItemView.ScrollHint.EnsureVisible
        )
        self.table.setFocus()
        self.table.editItem(self.table.item(row, 1))
        return row

    def add_field_in_first_gap(self) -> None:
        cand = {
            "name": self._struct_name,
            "size": self.size_spin.value(),
            "fields": self.collect_fields(),
        }
        size = BE_TYPES["u8"][0]
        stride = self._stride or int(cand["size"])
        claimed_end = 0
        spans = sorted(
            (int(f["offset"]), int(f["offset"]) + BE_TYPES[f["type"]][0])
            for f in cand["fields"]
            if f["type"] in BE_TYPES
        )
        gap = None
        for start, end in spans:
            if start > claimed_end:
                gap = claimed_end
                break
            claimed_end = max(claimed_end, end)
        if gap is None and claimed_end < stride:
            gap = claimed_end
        if gap is None:
            QMessageBox.information(self, "No gap", "No free gap of >= 1 byte.")
            return
        if find_gap_at(cand, gap, size, stride) is None:
            QMessageBox.information(self, "No gap", "No free gap of >= 1 byte.")
            return
        self.add_field("", gap, "u8")

    def _next_free_offset(self) -> int:
        fields = self.collect_fields()
        end = 0
        for f in fields:
            if f["type"] in BE_TYPES:
                end = max(end, int(f["offset"]) + BE_TYPES[f["type"]][0])
        return end

    def remove_selected(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)

    def collect_fields(self) -> list:
        fields = []
        for row in range(self.table.rowCount()):
            off_text = (
                self.table.item(row, 0).text() if self.table.item(row, 0) else "0"
            )
            name_item = self.table.item(row, 1)
            combo = self.table.cellWidget(row, 2)
            try:
                offset = parse_int(off_text.strip() or "0")
            except (TypeError, ValueError):
                offset = -1  # validate_struct reports it
            fields.append(
                {
                    "name": name_item.text().strip() if name_item else "",
                    "offset": offset,
                    "type": combo.currentText() if combo else "u8",
                }
            )
        fields.sort(key=lambda f: int(f["offset"]) if int(f["offset"]) >= 0 else 0)
        return fields

    def save_and_accept(self) -> None:
        fields = self.collect_fields()
        st = {
            "name": self._struct_name,
            "size": self.size_spin.value(),
            "fields": fields,
        }
        errors = validate_struct(st, stride=self._stride)
        end = struct_size(st)
        if st["size"] and end > st["size"]:
            errors.append(
                f"Struct size 0x{st['size']:x} is smaller than its last field (ends 0x{end:x})"
            )
        if errors:
            self.error_lbl.setText("\n".join(errors))
            return
        # Keep the header's declared size at least the record stride so
        # trailing raw gaps survive the round-trip.
        st["size"] = max(st["size"], end, self._stride or 0)
        if self._header_path is None:
            self.error_lbl.setText("No C header path known — cannot save.")
            return
        self._structs_map[self._struct_name] = st
        try:
            save_structs_map(self._structs_map, self._header_path)
        except OSError as exc:
            self.error_lbl.setText(f"Could not write header: {exc}")
            return
        self.accepted_structs = self._structs_map
        self.accept()
