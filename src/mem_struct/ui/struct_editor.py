"""Struct Editor dialog: define/rename/retype fields of one struct.

Edits a copy of the struct dict in a table (offset, name, type);
Save validates (identifiers, overlaps, fits the record stride) and
writes the whole structs map back over the C header via
``structedit.save_structs_map``. Cancel discards everything -- the
main window's in-memory structs are untouched until a save.

Optional Testing mode: with the checkbox on, every edit live-previews
in the main window (form + datasheet re-render from a trial copy of
the struct) without touching the header file or the committed
in-memory structs. The dialog goes modeless so the main window stays
interactive; turning Testing off -- or cancelling/closing -- reverts
the preview instantly. Only Save commits (writes the header).
"""

from copy import deepcopy
from typing import Any, Dict, Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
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
    cascade_past,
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
    """Table editor for one struct; ``structs_map`` is copied, not aliased.

    Signals (testing mode / lifecycle):
      ``preview_changed(structs_map)`` -- trial structs map to show in
        the main window right now (already a private copy).
      ``preview_cleared()`` -- drop the trial preview (back to the
        committed structs).
      ``closed()`` -- the dialog finished (rejected or saved or just
        closed), exactly once; the main window reverts any preview
        and releases its editor reference.
    """

    preview_changed = Signal(dict)
    preview_cleared = Signal()
    closed = Signal()
    parked = Signal()  # hidden while testing; main window keeps preview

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
        self._testing = False
        self._closed_emitted = False
        self.preview_committed = False
        # Offset edits commit on editingFinished (not per keystroke);
        # defer the cascade a tick so the editor's own commit lands
        # first (it emits itemChanged before being fully applied).
        self._cascade_timer = QTimer(self)
        self._cascade_timer.setSingleShot(True)
        self._cascade_timer.timeout.connect(self._run_pending_cascade)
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
            "layout up via Parse C Source / Export C Header.\n"
            "Tick <b>Testing mode</b> to preview edits live in the main "
            "window without saving — nothing is written until Save; "
            "untick (or Cancel) and the preview reverts."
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
        # Whole rows, multiple at a time (Ctrl/Shift-click) so Remove can
        # delete several fields at once.
        self.table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        apply_selection_palette(self.table)
        self.table.selectionModel().selectionChanged.connect(
            lambda *_a: self._sync_remove_button()
        )
        # Live testing preview: any cell edit re-emits the trial struct.
        # Offset edits cascade forward past overlaps, same as widening.
        self.table.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self.table, stretch=1)

        testing_row = QHBoxLayout()
        self.testing_chk = QCheckBox("Testing mode")
        self.testing_chk.setToolTip(
            "Preview these edits live in the main window (form + datasheet) "
            "without writing the C header. The dump is never modified either "
            "way. Untick or Cancel to revert the preview; Save commits."
        )
        self.testing_chk.toggled.connect(self.set_testing)
        self._testing_lbl = QLabel("")
        self._testing_lbl.setStyleSheet("color: #8b949e;")
        testing_row.addWidget(self.testing_chk)
        testing_row.addWidget(self._testing_lbl)
        testing_row.addStretch()
        layout.addLayout(testing_row)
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
        self.size_spin.valueChanged.connect(lambda _v: self._emit_preview())
        size_row.addWidget(QLabel("(hex; keep = record stride)"))
        size_row.addStretch()
        layout.addLayout(size_row)

        btn_row = QHBoxLayout()
        self.btn_add = QPushButton("Add Field")
        self.btn_add.clicked.connect(lambda: self.add_field())
        self.btn_prev_gap = QPushButton("Add Field in First Gap")
        self.btn_prev_gap.clicked.connect(self.add_field_in_first_gap)
        self.btn_remove = QPushButton("Remove Field")
        self.btn_remove.setToolTip("Delete the selected field(s)")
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

    # -- testing (live preview, no commit) --------------------------------
    @property
    def testing(self) -> bool:
        return self._testing

    def set_testing(self, on: bool) -> None:
        """Toggle the live preview. Unchecking reverts the main window."""
        self._testing = bool(on)
        # Always sync the checkbox and let its toggled signal drive the
        # main window's chrome, whether called by the user or in code.
        if self.testing_chk.isChecked() != on:
            self.testing_chk.setChecked(on)  # emits toggled -> sync
        if not on:
            self._testing_lbl.setText("")
            self.preview_cleared.emit()
            return
        # The dialog is always modeless (see main window), so the main
        # window stays interactive while a trial layout is applied --
        # the user can navigate records and inspect it.
        self.show()
        self.raise_()
        self._testing_lbl.setText("— previewing unsaved changes in the main window")
        self._emit_preview()

    def collect_trial_structs(self) -> Dict[str, Any]:
        """Trial structs map: committed map with this struct replaced.

        Unlike collect_fields(), the trial struct is sanitised for
        live rendering only: fields with bad offsets/types that would
        crash the form are dropped (they still show as validation
        errors on Save), and the size is clamped to at least the
        stride so trailing raw gaps survive a preview. Nothing here
        is written to disk.
        """
        fields = [
            f
            for f in self.collect_fields()
            if f["type"] in BE_TYPES
            and isinstance(f["offset"], int)
            and f["offset"] >= 0
        ]
        size = max(self.size_spin.value(), self._stride or 0)
        st = {"name": self._struct_name, "size": size, "fields": fields}
        trial = copy_structs_map(self._structs_map)
        trial[self._struct_name] = st
        return trial

    def _emit_preview(self) -> None:
        if not self._testing:
            return
        self.preview_changed.emit(deepcopy(self.collect_trial_structs()))

    def _emit_closed_once(self) -> None:
        if not self._closed_emitted:
            self._closed_emitted = True
            self.closed.emit()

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
            lambda t, c=combo: (
                self._refresh_size_for_combo(c, t),
                self._emit_preview(),
            )[1]
        )
        return row

    def _refresh_size_for_combo(self, combo: QComboBox, ftype: str) -> None:
        row = self._row_of_combo(combo)
        if row < 0:
            return
        item = self.table.item(row, 3)
        if item is not None:
            item.setText(str(BE_TYPES.get(ftype, (1, ""))[0]))
        # A wider type may now swallow the next field(s): push them on.
        self._cascade_past_offset_row(row)

    def _pending_cascade_row_value(self) -> int:
        return getattr(self, "_pending_cascade_row", -1)

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        """Offset/name edits: schedule a cascade, then preview."""
        if item.column() == 0:  # offset cell
            # Track the row (not the name): freshly added gap fields
            # have no name yet, and several can share "" -- name-based
            # matching would conflate them. Defer one tick: a delegate
            # editor commits its text via itemChanged while still
            # editing, so collecting fields can lag a beat.
            self._pending_cascade_row = item.row()
            self._cascade_timer.start(0)
        self._emit_preview()

    def _run_pending_cascade(self) -> None:
        row = self._pending_cascade_row_value()
        if 0 <= row < self.table.rowCount():
            self._cascade_past_row(row)
            self._emit_preview()
        self._pending_cascade_row = -1

    def _cascade_past_offset_row(self, row: int) -> None:
        """Cascade after the field currently in table ``row`` (type edits)."""
        self._cascade_past_row(row)

    def _cascade_past_field(self, edited_name: str) -> None:
        """Back-compat wrapper: cascade the first row named ``edited_name``."""
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 1)
            if item is not None and item.text().strip() == edited_name:
                self._cascade_past_row(r)
                return

    def _cascade_past_row(self, edited_row: int) -> None:
        """Push fields after table ``edited_row`` forward past overlaps.

        Identity is the table row, carried through the cascade on
        each field dict as ``_row``, so duplicate/blank names (the
        state of freshly added gap fields) can never smear one
        field's new offset onto another. Changed offsets are patched
        into their own row's cell in place (safe from inside the type
        combo's own signal); if the cascade reordered fields, the
        table is rebuilt offset-sorted with the edited row re-selected.
        """
        fields = self._fields_in_table_order()
        if not (0 <= edited_row < len(fields)):
            return
        edited = next((f for f in fields if f["_row"] == edited_row), None)
        if edited is None:
            return
        try:
            int(edited["offset"])
        except (TypeError, ValueError):
            return
        st = {"name": self._struct_name, "fields": fields}
        # cascade_past offset-sorts in place; find the edited field's
        # index in that order (by identity, not name).
        sorted_fields = sorted(
            fields, key=lambda f: int(f["offset"]) if int(f["offset"]) >= 0 else 0
        )
        edited_idx = next(i for i, f in enumerate(sorted_fields) if f is edited)
        changed = cascade_past(st, edited_idx)
        if not changed:
            return
        order_changed = [f["_row"] for f in st["fields"]] != list(
            range(len(st["fields"]))
        )
        self.table.blockSignals(True)
        try:
            if order_changed:
                clean = [
                    {k: v for k, v in f.items() if k != "_row"} for f in st["fields"]
                ]
                self._rebuild_table(
                    clean,
                    select_row=edited_row,
                    row_order=[f["_row"] for f in st["fields"]],
                )
            else:
                for f in changed:
                    item = self.table.item(f["_row"], 0)
                    if item is not None:
                        item.setText(f"0x{int(f['offset']):x}")
        finally:
            self.table.blockSignals(False)
        self._sync_remove_button()

    def _fields_in_table_order(self) -> list:
        """One field dict per table row, in row order, tagged ``_row``."""
        fields = []
        for row in range(self.table.rowCount()):
            off_item = self.table.item(row, 0)
            off_text = off_item.text() if off_item else "0"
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
                    "_row": row,
                }
            )
        return fields

    def _table_names(self) -> list:
        names = []
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 1)
            names.append(item.text().strip() if item else "")
        return names

    def _rebuild_table(
        self, fields: list, select_row: int = -1, row_order: list = None
    ) -> None:
        """Replace rows with offset-sorted ``fields``; re-select by row."""
        current = self.table.currentRow()
        self.table.blockSignals(True)
        try:
            while self.table.rowCount() > 0:
                self.table.removeRow(0)
            for f in fields:
                self._append_row(f)
        finally:
            self.table.blockSignals(False)
        if row_order and select_row >= 0 and select_row in row_order:
            target = row_order.index(select_row)
        else:
            target = current
        if 0 <= target < self.table.rowCount():
            self.table.selectRow(target)
            self.table.setCurrentCell(target, 1)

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
        self.table.blockSignals(True)
        row = self._append_row({"name": name, "offset": offset, "type": ftype})
        self.table.blockSignals(False)
        self.table.selectRow(row)
        self.table.setCurrentCell(row, 1)
        self._sync_remove_button()
        self._emit_preview()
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

    def _selected_rows(self) -> list:
        """Sorted row indices in the current selection (current row too)."""
        model = self.table.selectionModel()
        rows = {idx.row() for idx in model.selectedRows()} if model else set()
        if self.table.currentRow() >= 0:
            rows.add(self.table.currentRow())
        return sorted(rows)

    def _sync_remove_button(self) -> None:
        """'Remove Field' / 'Remove Fields (N)' follows the selection."""
        n = len(self._selected_rows())
        label = {0: "Remove Field", 1: "Remove Field"}.get(n) or f"Remove Fields ({n})"
        if self.btn_remove.text() != label:
            self.btn_remove.setText(label)
        self.btn_remove.setEnabled(n > 0)

    def remove_selected(self) -> None:
        """Delete every selected row (falling back to the current row)."""
        rows = self._selected_rows()
        if not rows:
            return
        # Bottom-up so earlier removals don't shift later indices.
        for row in sorted(rows, reverse=True):
            if 0 <= row < self.table.rowCount():
                self.table.removeRow(row)
        self._sync_remove_button()
        self._emit_preview()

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

    def validated_collect(self) -> Optional[Dict[str, Any]]:
        """One validated trial struct, or None (errors shown in dialog)."""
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
        self.error_lbl.setText("\n".join(errors))
        if errors:
            return None
        # Keep the header's declared size at least the record stride so
        # trailing raw gaps survive the round-trip.
        st["size"] = max(st["size"], end, self._stride or 0)
        return st

    def commit_validated(self, st: Dict[str, Any]) -> Dict[str, Any]:
        """Write an already-validated struct to the header; return the map."""
        if self._header_path is None:
            raise OSError("No C header path known — cannot save.")
        committed = copy_structs_map(self._structs_map)
        committed[self._struct_name] = st
        save_structs_map(committed, self._header_path)
        self._structs_map = committed
        self.accepted_structs = committed
        return committed

    def save_and_accept(self) -> None:
        st = self.validated_collect()
        if st is None:
            return
        try:
            self.commit_validated(st)
        except OSError as exc:
            self.error_lbl.setText(f"Could not write header: {exc}")
            return
        self.accept()

    # -- dialog lifecycle --------------------------------------------------
    # accept()/reject() route through done(). On a committed Save the
    # main window drops its trial snapshot *before* accept() would
    # emit closed, so the closed handler must not revert it; every
    # other exit (Cancel, window close, Esc) reverts any preview.
    # _emit_closed_once() keeps signals single-shot across paths.
    def done(self, result: int) -> None:
        was_testing = self._testing
        self._testing = False
        if result == int(QDialog.DialogCode.Accepted):
            self.preview_committed = True
        elif was_testing:
            self.preview_cleared.emit()
        super().done(result)
        self._emit_closed_once()

    def reject(self) -> None:
        # done(Rejected) via super().reject() emits preview_cleared
        # there; don't double-emit here.
        super().reject()
        self._emit_closed_once()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        if self._testing and not self._closed_emitted:
            self.parked.emit()

    def closeEvent(self, event) -> None:
        # Closing the modeless dialog without Save/Cancel reverts too.
        # Hiding (parked while testing) is not closing: the main window
        # keeps the preview live and reverts only on untick/Discard.
        if self._testing:
            self._testing = False
            self.preview_cleared.emit()
        super().closeEvent(event)
        self._emit_closed_once()
