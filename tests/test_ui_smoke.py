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
    # Three Description/Value pairs across (6 columns), all label
    # columns sharing one width.
    assert window.grid_table.columnCount() == 6
    assert window.grid_table.columnWidth(0) == window.grid_table.columnWidth(2)
    assert window.grid_table.columnWidth(2) == window.grid_table.columnWidth(4)
    assert window.grid_table.columnWidth(0) >= 120
    assert window.grid_table.verticalHeader().defaultSectionSize() <= 24
    entry_count = len(window._form_entries)
    rows_n = (entry_count + 2) // 3
    assert window.grid_table.rowCount() == rows_n
    # Column-major fill: down the first pair column, then the next two
    # -- item order in _grid_rows is logical field order.
    positions = {}
    for idx, (_k, _pay, vitem) in enumerate(window._grid_rows):
        positions[idx] = (vitem.row(), vitem.column())
    assert positions[0] == (0, 1)
    if entry_count > 2:
        assert positions[1] == (1, 1)  # straight down the left column
        assert positions[2] == (2, 1) if rows_n > 2 else positions[2] == (0, 3)
    if entry_count > rows_n:
        assert positions[rows_n] == (0, 3)  # wraps to top of middle column
    if entry_count > 2 * rows_n:
        assert positions[2 * rows_n] == (0, 5)  # then top of right column
    # Click routing follows the same column-major mapping.
    for idx, (r, c) in positions.items():
        assert window._grid_index(r, c) == idx
    # Alternating-row shading: odd physical rows carry a background
    # brush on both cells; even rows are plain (selection still wins).
    from PySide6.QtWidgets import QTableWidgetItem as _Item

    plain = _Item("x").background()  # Qt's default (unshaded) brush

    def _shaded(item) -> bool:
        brush = item.background()
        return brush.color() != plain.color()

    if rows_n > 1:
        assert not _shaded(window.grid_table.item(0, 1))
        assert _shaded(window.grid_table.item(1, 1))
        assert _shaded(window.grid_table.item(1, 0))  # label cell too
        # ...and the shade differs from an even row's value cell
        assert (
            window.grid_table.item(1, 1).background().color()
            != window.grid_table.item(0, 1).background().color()
        )
        if rows_n > 2:
            assert not _shaded(window.grid_table.item(2, 1))
    window._set_view_mode("list")
    app.processEvents()
    assert window.scroll.isVisible() and not window.grid_table.isVisible()
    assert len(window._form_rows) == entry_count
    # Selection is yellow now (not blue), for fields AND [RAW] gaps:
    # clicking a raw gap highlights it (previously _focus_hex cleared
    # the selection, so gaps never highlighted).
    import mem_struct.ui.main_window as _mw

    window._set_view_mode("grid")
    app.processEvents()

    # NOTE: re-rendering replaces grid items, so always re-fetch them
    # from the table instead of holding references across clicks.
    def _live_item(kind_want, pred):
        for k2, pay2, _it in list(window._grid_rows):
            if k2 == kind_want and pred(pay2):
                return pay2, window.grid_table.item(_it.row(), _it.column())
        raise AssertionError("entry not found")

    raw_pay0 = next(pay for k, pay, _i in window._grid_rows if k == "raw")
    _pay, raw_item = _live_item("raw", lambda p: p[0] == raw_pay0[0])
    window._on_grid_item_clicked(raw_item)
    app.processEvents()
    assert window._selected_key == f"raw:{raw_pay0[0]}:{raw_pay0[1]}"
    _pay, raw_item = _live_item("raw", lambda p: p[0] == raw_pay0[0])
    assert raw_item.background().color().name() == _mw.SELECT_BG.lower()
    assert raw_item.foreground().color().name() == _mw.SELECT_FG.lower()
    # Only that gap is selected; other raw gaps are not yellow.
    for k2, pay2, it2 in list(window._grid_rows):
        if k2 == "raw" and pay2[0] != raw_pay0[0]:
            live = window.grid_table.item(it2.row(), it2.column())
            assert live.background().color().name() != _mw.SELECT_BG.lower()
    # Clicking a field moves the yellow highlight to the field.
    f_name0 = next(pay["name"] for k, pay, _i in window._grid_rows if k == "field")
    _pay, f_item = _live_item("field", lambda p: p["name"] == f_name0)
    window._on_grid_item_clicked(f_item)
    app.processEvents()
    assert window._selected_key == f"field:{f_name0}"
    _pay, f_item = _live_item("field", lambda p: p["name"] == f_name0)
    assert f_item.background().color().name() == _mw.SELECT_BG.lower()
    _pay, raw_item = _live_item("raw", lambda p: p[0] == raw_pay0[0])
    assert raw_item.background().color().name() != _mw.SELECT_BG.lower()
    # List view: selected raw button carries the yellow stylesheet too.
    window._set_view_mode("list")
    app.processEvents()
    _rk, r_pay, _r_btn = next(x for x in window._form_rows if x[0] == "raw")
    _rk, r_pay, r_btn = next(x for x in window._form_rows if x[0] == "raw")
    window._select_raw(r_pay[0], r_pay[1], r_pay[2], 0x80000004, "00")
    app.processEvents()
    _rk, r_pay, r_btn = next(x for x in window._form_rows if x[0] == "raw")
    assert _mw.SELECT_BG in r_btn.styleSheet()
    window._set_view_mode("grid")
    app.processEvents()
    # No top toolbar and nothing but text in the bottom strip: the
    # Load actions / Hex view live in the native macOS menu bar
    # (top of screen, outside the window on macOS).
    assert not hasattr(window, "top_bar")
    from PySide6.QtWidgets import QPushButton as _PB

    assert not any(isinstance(w, _PB) for w in window.statusBar().children()), (
        "status bar should be text-only (no buttons)"
    )
    assert window.status_label.parent() is window.statusBar()
    menu_texts = [a.text() for a in window.menuBar().actions()] + [
        a.text() for a in window.findChildren(type(window.act_show_hex))
    ]
    for label in ("File", "View", "Memory"):
        assert label in menu_texts, label
    action_texts = " | ".join(menu_texts)
    for label in ("Structs JSON", "C Header", "Project JSON", "RAM Dump"):
        assert label in action_texts, label
    assert window.act_show_hex.isCheckable()
    assert window.act_show_hex.text() == "Hex View"
    assert "0x80000000" in window.act_mem_base.text()
    # Global inspector byte order: BE by default, exclusive menu radios.
    assert window.act_endian_be.isChecked() and not window.act_endian_le.isChecked()
    assert "Big-Endian" in window.act_endian_be.text()
    assert "Little-Endian" in window.act_endian_le.text()
    window.act_endian_le.trigger()
    app.processEvents()
    assert window._endian == "<" and window._inspector.endian == "<"
    assert window.act_endian_le.isChecked() and not window.act_endian_be.isChecked()
    assert window._inspector.btn_endian_le.isChecked()
    window.act_endian_be.trigger()
    app.processEvents()
    assert window._endian == ">" and window._inspector.endian == ">"
    # The clicks above opened the inspector; hide it to restore the
    # initial state asserted below.
    window._toggle_inspector(False)
    app.processEvents()
    # File menu can open the project JSON for editing (hot-reloads on
    # save) and create boilerplate if none exists.
    from PySide6.QtWidgets import QMessageBox as _MB

    import mem_struct.ui.main_window as _mw2

    file_texts = " | ".join(
        a.text() for a in window.findChildren(type(window.act_show_hex))
    )
    assert "Open Project JSON" in file_texts
    assert "New Project JSON" in file_texts
    # Point the app at a not-yet-existing project file in tmp_path.
    missing = tmp_path / "fresh" / "project.json"
    orig_default = _mw2.DEFAULT_PROJECT
    _mw2.DEFAULT_PROJECT = missing
    opened = []
    orig_open = _mw2.QDesktopServices.openUrl
    _mw2.QDesktopServices.openUrl = staticmethod(
        lambda url: opened.append(url.toLocalFile()) or True
    )
    orig_question = _MB.question
    _MB.question = staticmethod(lambda *a, **kw: _MB.StandardButton.Yes)
    try:
        assert not missing.exists()
        assert window.ensure_project_json() is True
        assert missing.exists()
        created = json.loads(missing.read_text())
        assert created["mem_base"] == "0x80000000"
        assert "dump_path" in created and "groups" in created
        # Open now just launches the (stubbed) editor on that path.
        window.open_project_json()
        app.processEvents()
        assert opened == [str(missing)]
        # Existing file: ensure is a no-op and does not clobber edits.
        missing.write_text('{"mem_base": "0x80001000", "groups": []}')
        assert window.ensure_project_json() is True
        assert json.loads(missing.read_text())["mem_base"] == "0x80001000"
    finally:
        _mw2.QDesktopServices.openUrl = orig_open
        _MB.question = orig_question
        _mw2.DEFAULT_PROJECT = orig_default
    # Zero top padding on the main layout frees vertical space.
    assert window.centralWidget().layout().contentsMargins().top() == 0
    # Left pane: Memory Groups + inspector stacked in one vertical
    # splitter; either section, or the whole pane, collapses in one press.
    assert window._inspector.parent() is window._left_split
    assert window._groups_box.parent() is window._left_split
    assert not window._inspector.isVisible()  # hidden until a field is clicked
    assert not window.btn_inspector_toggle.isChecked()
    window.btn_groups_toggle.click()
    app.processEvents()
    assert not window._groups_box.isVisible()
    window.btn_groups_toggle.click()
    app.processEvents()
    assert window._groups_box.isVisible()
    # Sentinel sizes (collapse uses stored sizes, so also valid headless):
    # collapse -> form gets nearly everything; expand restores the pane.
    left_width = window._h_split.sizes()[0] or 340
    window._toggle_left_pane()
    app.processEvents()
    assert window._h_split.sizes()[0] == 0
    assert not window.act_left_pane.isChecked()
    window.act_left_pane.trigger()  # reachable even when collapsed
    app.processEvents()
    assert window._h_split.sizes()[0] == left_width or window._h_split.sizes()[0] > 40
    # Clicking a field opens the inspector in the lower left section
    # and keeps Memory Groups visible above it.
    window._show_inspector("test", 0x80000010, b"\x18\x05\x00\x3e")
    app.processEvents()
    assert window._inspector.isVisible()
    assert window.btn_inspector_toggle.isChecked()
    assert window.act_inspector.isChecked()
    assert window._groups_box.isVisible()
    sizes = window._left_split.sizes()
    assert sizes[0] > 0 and sizes[1] > 0  # vertically separated, both shown
    # The pane's own ✕ hides it and syncs the left-bar toggle.
    window._inspector.closed.emit()
    window._toggle_inspector(False)
    app.processEvents()
    assert not window._inspector.isVisible()
    assert not window.btn_inspector_toggle.isChecked()
    # Datasheet collapsible via the View menu (the macOS menu bar):
    # hiding it gives the form the full column height, and the menu
    # check-state tracks it; bringing it back restores the split.
    assert window.act_datasheet.isCheckable()
    assert window.act_datasheet.text() == "Datasheet"
    assert window.act_datasheet.isChecked()
    assert window._datasheet_box.isVisible()
    assert window._v_split.sizes()[1] > 0
    total_h = sum(window._v_split.sizes())
    window.act_datasheet.trigger()  # uncheck -> hide
    app.processEvents()
    assert not window.act_datasheet.isChecked()
    assert not window._datasheet_box.isVisible()
    assert window._v_split.sizes()[1] == 0
    # Form took the height (total may differ by the splitter handle width).
    assert window._v_split.sizes()[0] >= total_h - window._v_split.handleWidth() - 8
    window.act_datasheet.trigger()  # check -> show again
    app.processEvents()
    assert window.act_datasheet.isChecked()
    assert window._datasheet_box.isVisible()
    assert window._v_split.sizes()[1] > 0
    # Programmatic toggle stays in sync too (idempotent menu sync).
    window._toggle_datasheet(False)
    app.processEvents()
    assert not window._datasheet_box.isVisible()
    assert not window.act_datasheet.isChecked()
    window._toggle_datasheet(True)
    app.processEvents()
    assert window._datasheet_box.isVisible()
    assert window.act_datasheet.isChecked()
    # Navigation re-renders without the PySide6 disconnect warning.
    window._go_to_record(1)
    app.processEvents()
    assert window.record_counter_lbl.text().startswith("Record 1 of ")
    window.close()


def test_all_selections_are_yellow(app: QApplication, tmp_path: Path) -> None:
    """Inspector bytes, Memory Groups tree and datasheet share SELECT_BG."""
    import mem_struct.ui.main_window as mw
    from mem_struct.ui.theme import SELECT_BG, SELECT_FG

    assert SELECT_BG == "#ccc295"
    seed_project(tmp_path)
    original = mw.DEFAULT_PROJECT
    mw.DEFAULT_PROJECT = tmp_path / "project.json"
    try:
        window = mw.MemStructFormApp()
    finally:
        mw.DEFAULT_PROJECT = original
    from PySide6.QtGui import QPalette

    for widget in (window.sidebar_tree, window.datasheet):
        pal = widget.palette()
        hl = pal.brush(QPalette.ColorGroup.Active, QPalette.ColorRole.Highlight).color()
        fg = pal.brush(
            QPalette.ColorGroup.Active, QPalette.ColorRole.HighlightedText
        ).color()
        assert hl.name() == SELECT_BG.lower(), widget.objectName()
        assert fg.name() == SELECT_FG.lower(), widget.objectName()
    # Inspector byte cells use the same colours via stylesheet.
    pane = window._inspector
    pane.set_data("gap", 0x80000010, bytes.fromhex("1805"))
    pane._on_cell_clicked(0)
    assert SELECT_BG in pane._cells[0].styleSheet()
    assert "#1f3a5f" not in pane._cells[0].styleSheet()
    window.close()


def test_raw_gaps_toggle_visible_and_synced(app: QApplication, tmp_path: Path) -> None:
    """Header 'Raw gaps' checkbox + View menu item are one control."""
    import mem_struct.ui.main_window as mw

    seed_project(tmp_path)
    original = mw.DEFAULT_PROJECT
    mw.DEFAULT_PROJECT = tmp_path / "project.json"
    try:
        window = mw.MemStructFormApp()
    finally:
        mw.DEFAULT_PROJECT = original
    raw_count = lambda: sum(  # noqa: E731
        1 for kind, _p in window._form_entries if kind == "raw"
    )
    assert window.show_raw_chk.isChecked()
    assert window.act_show_raw.isChecked()
    assert raw_count() > 0  # unknown/unset ranges show by default
    # Turning the visible checkbox off hides gaps and unchecks the menu.
    window.show_raw_chk.setChecked(False)
    app.processEvents()
    assert not window.act_show_raw.isChecked()
    assert raw_count() == 0
    # The menu item drives the checkbox too.
    window.act_show_raw.trigger()
    app.processEvents()
    assert window.show_raw_chk.isChecked()
    assert raw_count() > 0
    window.close()


def test_struct_editor_defines_field_in_gap(app: QApplication, tmp_path: Path) -> None:
    """Opened on a [RAW] gap, the editor saves a new field to the header."""
    import mem_struct.ui.main_window as mw
    from mem_struct.cheader import parse_c_header
    from mem_struct.ui.struct_editor import StructEditorDialog

    seed_project(tmp_path)
    header = tmp_path / "Player.h"
    header.write_text(
        "struct Player {\n    pointer college;\n    undefined pad_0x4;\n"
        "    undefined pad_0x5;\n    byte weight;\n};\n"
    )
    # point the loader at our header by monkeypatching the constant the
    # dialog/window use via _load_defaults path
    original_const = mw.DEFAULT_STRUCT_HEADER
    mw.DEFAULT_STRUCT_HEADER = header
    original_proj = mw.DEFAULT_PROJECT
    mw.DEFAULT_PROJECT = tmp_path / "project.json"
    try:
        window = mw.MemStructFormApp()
    finally:
        mw.DEFAULT_STRUCT_HEADER = original_const
        mw.DEFAULT_PROJECT = original_proj
    # _load_defaults used the patched constants during construction
    assert window._header_path == header
    fields_before = list(window.project.structs_map["Player"]["fields"])
    raw = next(p for k, p in window._form_entries if k == "raw")
    dialog = StructEditorDialog(
        window, window.project.structs_map, "Player", stride=0x54, header_path=header
    )
    dialog.add_field("mystery_u16", raw[0], "u16")
    app.processEvents()
    dialog.save_and_accept()
    app.processEvents()
    assert dialog.result() == dialog.DialogCode.Accepted
    parsed = parse_c_header(header.read_text())
    names = {f["name"] for f in parsed[0]["fields"]}
    assert "mystery_u16" in names
    assert (tmp_path / "Player.h.bak").exists()
    assert {f["name"] for f in fields_before} <= names
    window.close()


def _testing_window(tmp_path: Path):
    """Window + header paths for struct-testing tests (seeded dump)."""
    import mem_struct.ui.main_window as mw

    seed_project(tmp_path)
    header = tmp_path / "Player.h"
    header.write_text(
        "struct Player {\n    pointer college;\n    pointer first_name;\n"
        "    byte weight;\n};\n"
    )
    original_const = mw.DEFAULT_STRUCT_HEADER
    mw.DEFAULT_STRUCT_HEADER = header
    original_proj = mw.DEFAULT_PROJECT
    mw.DEFAULT_PROJECT = tmp_path / "project.json"
    try:
        window = mw.MemStructFormApp()
    finally:
        mw.DEFAULT_STRUCT_HEADER = original_const
        mw.DEFAULT_PROJECT = original_proj
    assert window._header_path == header
    return window, header


def col_names(window) -> list:
    return [
        window.datasheet.horizontalHeaderItem(c).text()
        for c in range(window.datasheet.columnCount())
    ]


def test_struct_testing_previews_without_writing_then_reverts(
    app: QApplication, tmp_path: Path
) -> None:
    """Testing mode: trial layout in form+datasheet, header untouched."""
    window, header = _testing_window(tmp_path)
    window.show()
    app.processEvents()
    before = header.read_text()
    assert "Mystery" not in col_names(window)

    window.edit_struct_definition()
    app.processEvents()
    dialog = window._struct_editor
    assert dialog is not None and not dialog.isModal()
    row = dialog.add_field("mystery", 0x1C, "u16")
    app.processEvents()
    # Not testing yet: no preview, committed structs unchanged.
    assert "Mystery" not in [
        f["name"] for f in window.project.structs_map["Player"]["fields"]
    ]

    dialog.set_testing(True)
    app.processEvents()
    # Preview applied live; header file + committed snapshot separate.
    assert window._trial_structs is not None
    assert "mystery" in [
        dict(f)["name"] for f in window.project.structs_map["Player"]["fields"]
    ]
    assert "Mystery" in col_names(window)
    assert header.read_text() == before
    assert "TESTING" in window.form_title_lbl.text()
    assert window.btn_edit_struct.text().startswith("Testing")

    # Editing a cell while testing re-previews immediately (rename).
    dialog.table.item(row, 1).setText("mystery2")
    app.processEvents()
    assert "Mystery 2" in col_names(window)
    # Removing the field re-previews the gap back.
    dialog.table.selectRow(row)
    dialog.remove_selected()
    app.processEvents()
    assert "Mystery 2" not in col_names(window)

    # Untick reverts to the committed structs, header still untouched.
    dialog.set_testing(False)
    app.processEvents()
    assert window._trial_structs is None
    assert "TESTING" not in window.form_title_lbl.text()
    assert [f["name"] for f in window.project.structs_map["Player"]["fields"]] == [
        "college",
        "first_name",
        "weight",
    ]
    assert header.read_text() == before

    # Close (X) with testing on also reverts; no header write.
    dialog.set_testing(True)
    dialog.add_field("nope", 0x20, "u8")
    app.processEvents()
    assert "Nope" in col_names(window)
    dialog.close()
    app.processEvents()
    assert window._trial_structs is None and window._struct_editor is None
    assert "Nope" not in col_names(window)
    assert header.read_text() == before
    window.close()


def test_struct_testing_save_commits_and_keeps_preview(
    app: QApplication, tmp_path: Path
) -> None:
    """Save from Testing writes the header and keeps the new layout (no revert)."""
    from mem_struct.cheader import parse_c_header

    window, header = _testing_window(tmp_path)
    window.show()
    app.processEvents()
    window.edit_struct_definition()
    app.processEvents()
    dialog = window._struct_editor
    dialog.set_testing(True)
    dialog.add_field("kept_field", 0x1C, "u8")
    app.processEvents()
    assert "Kept field" in col_names(window)

    dialog.save_and_accept()
    app.processEvents()
    assert window._struct_editor is None and window._trial_structs is None
    parsed = parse_c_header(header.read_text())
    names = {f["name"] for f in parsed[0]["fields"]}
    assert "kept_field" in names
    assert "weight" in names  # originals survive the round-trip
    assert "Kept field" in col_names(window)
    assert "TESTING" not in window.form_title_lbl.text()
    window.close()


def _parked_testing_dialog(window):
    """Open the editor, tick Testing, add a field, then hide (park) it."""
    window.edit_struct_definition()
    dialog = window._struct_editor
    dialog.set_testing(True)
    dialog.add_field("parked_field", 0x1C, "u8")
    dialog.hide()
    return dialog


def test_struct_testing_parked_editor_switch_in_main_window(
    app: QApplication, tmp_path: Path
) -> None:
    """Hiding the editor while testing parks it; main switch reverts/commits."""

    window, header = _testing_window(tmp_path)
    window.show()
    app.processEvents()
    before = header.read_text()

    dialog = _parked_testing_dialog(window)
    app.processEvents()
    # Parked: editor hidden (not closed), preview live, main switch shown.
    assert not dialog.isVisible()
    assert window._struct_editor is dialog and window._trial_structs is not None
    assert "Parked field" in col_names(window)
    assert header.read_text() == before
    assert window.testing_bar.isVisible() and window.testing_chk.isChecked()

    # Re-opening re-shows the same editor (no second dialog, no prompt).
    window.edit_struct_definition()
    app.processEvents()
    assert window._struct_editor is dialog and dialog.isVisible()
    assert not window.testing_bar.isVisible()

    # Park again, then untick the main-window switch -> revert.
    dialog.hide()
    app.processEvents()
    assert window.testing_bar.isVisible()
    window.testing_chk.setChecked(False)
    app.processEvents()
    assert window._trial_structs is None
    assert "Parked field" not in col_names(window)
    assert header.read_text() == before
    # Editor still parked/open but no longer testing; close normally.
    dialog.close()
    app.processEvents()
    window.close()


def test_struct_testing_parked_commit_from_main_window(
    app: QApplication, tmp_path: Path
) -> None:
    """Main-window Commit validates + writes the parked trial header."""
    from mem_struct.cheader import parse_c_header

    window, header = _testing_window(tmp_path)
    window.show()
    app.processEvents()

    _parked_testing_dialog(window)
    app.processEvents()
    assert "Parked field" in col_names(window)

    window.btn_commit_testing.click()
    app.processEvents()
    assert window._trial_structs is None and window._struct_editor is None
    parsed = parse_c_header(header.read_text())
    names = {f["name"] for f in parsed[0]["fields"]}
    assert "parked_field" in names and "weight" in names
    assert "Parked field" in col_names(window)
    assert not window.testing_bar.isVisible()
    assert "TESTING" not in window.form_title_lbl.text()
    window.close()


def test_struct_testing_parked_discard_from_main_window(
    app: QApplication, tmp_path: Path
) -> None:
    """Main-window Discard reverts the parked preview, header untouched."""
    window, header = _testing_window(tmp_path)
    window.show()
    app.processEvents()
    before = header.read_text()

    _parked_testing_dialog(window)
    app.processEvents()
    assert "Parked field" in col_names(window)

    window.btn_discard_testing.click()
    app.processEvents()
    assert window._trial_structs is None
    assert "Parked field" not in col_names(window)
    assert header.read_text() == before
    assert not window.testing_bar.isVisible()
    window.close()


def test_struct_editor_widening_field_cascades_following_fields(
    app: QApplication, tmp_path: Path
) -> None:
    """a@0x4 widened u8->u32 pushes b@0x5 to 0x8 (and offset edits cascade)."""
    from mem_struct.ui.struct_editor import StructEditorDialog

    header = tmp_path / "Player.h"
    header.write_text("struct Player {\n    pointer college;\n    byte weight;\n};\n")
    dialog = StructEditorDialog(
        None,
        {
            "Player": {
                "name": "Player",
                "size": 0x54,
                "fields": [
                    {"name": "college", "offset": 0, "type": "ptr"},
                    {"name": "a", "offset": 0x4, "type": "u8"},
                    {"name": "b", "offset": 0x5, "type": "u8"},
                    {"name": "c", "offset": 0x6, "type": "u8"},
                ],
            }
        },
        "Player",
        stride=0x54,
        header_path=header,
    )
    dialog.show()
    app.processEvents()

    def offsets():
        return {f["name"]: f["offset"] for f in dialog.collect_fields()}

    assert offsets() == {"college": 0, "a": 0x4, "b": 0x5, "c": 0x6}
    # Widen a (row 1) to u32: b must move to 0x8, c cascades to 0x9.
    dialog.table.cellWidget(1, 2).setCurrentText("u32")
    app.processEvents()
    assert offsets() == {"college": 0, "a": 0x4, "b": 0x8, "c": 0x9}
    assert dialog.table.item(2, 0).text() == "0x8"
    assert dialog.table.item(3, 0).text() == "0x9"
    assert dialog.validated_collect() is not None  # no overlap errors

    # Narrowing back does NOT pull fields back (forward-only cascade).
    dialog.table.cellWidget(1, 2).setCurrentText("u8")
    app.processEvents()
    assert offsets()["b"] == 0x8

    # Manual offset edit into a neighbour also cascades forward.
    dialog.table.item(2, 0).setText("0x4")  # b onto a -> pushed to 0x5
    app.processEvents()
    assert offsets()["b"] == 0x5
    dialog.close()


def test_struct_editor_widening_unnamed_gap_fields_cascades_by_row(
    app: QApplication, tmp_path: Path
) -> None:
    """New gap fields are unnamed (both ''); widening the 0x4 one to i16
    must move only its neighbour to 0x6 -- not smear 0x6 onto both."""
    from mem_struct.ui.struct_editor import StructEditorDialog

    dialog = StructEditorDialog(
        None,
        {
            "Player": {
                "name": "Player",
                "size": 0x54,
                "fields": [
                    {"name": "college", "offset": 0, "type": "ptr"},
                    {"name": "", "offset": 0x4, "type": "u8"},
                    {"name": "", "offset": 0x5, "type": "u8"},
                ],
            }
        },
        "Player",
        stride=0x54,
        header_path=tmp_path / "Player.h",
    )
    dialog.show()
    app.processEvents()
    # Row 1 is the 0x4 field; widen it to i16 (2 bytes).
    dialog.table.cellWidget(1, 2).setCurrentText("i16")
    app.processEvents()
    assert dialog.table.item(1, 0).text() == "0x4"
    assert dialog.table.item(2, 0).text() == "0x6"
    assert [f["offset"] for f in dialog.collect_fields() if f["offset"] >= 0] == [
        0,
        0x4,
        0x6,
    ]
    dialog.close()


def test_edit_struct_button_refocuses_open_editor(
    app: QApplication, tmp_path: Path
) -> None:
    """Re-clicking Edit Struct raises the existing editor (no error/second)."""
    window, _header = _testing_window(tmp_path)
    window.show()
    app.processEvents()
    window.edit_struct_definition()
    app.processEvents()
    dialog = window._struct_editor
    assert dialog is not None and dialog.isVisible()

    # Buried under the main window (hidden here) -> button brings it front.
    dialog.hide()
    app.processEvents()
    assert not dialog.isVisible()
    window.edit_struct_definition()
    app.processEvents()
    assert window._struct_editor is dialog and dialog.isVisible()

    # Same via the header button itself.
    dialog.hide()
    app.processEvents()
    window.btn_edit_struct.click()
    app.processEvents()
    assert window._struct_editor is dialog and dialog.isVisible()
    dialog.close()
    app.processEvents()
    window.close()


def test_struct_editor_remove_multiple_selected_fields(
    app: QApplication, tmp_path: Path
) -> None:
    """Multi-select delete: button pluralises and removes all selected rows."""
    from mem_struct.ui.struct_editor import StructEditorDialog

    header = tmp_path / "Player.h"
    header.write_text("struct Player {\n    pointer college;\n    byte weight;\n};\n")
    dialog = StructEditorDialog(
        None,
        {
            "Player": {
                "name": "Player",
                "size": 0x54,
                "fields": [
                    {"name": "college", "offset": 0, "type": "ptr"},
                    {"name": "weight", "offset": 0x26, "type": "u8"},
                    {"name": "height", "offset": 0x27, "type": "u8"},
                    {"name": "speed", "offset": 0x2C, "type": "u8"},
                ],
            }
        },
        "Player",
        stride=0x54,
        header_path=header,
    )
    dialog.show()
    app.processEvents()
    assert dialog.btn_remove.text() == "Remove Field"

    # Select two non-adjacent rows (Ctrl-click semantics via model).
    selection = dialog.table.selectionModel()
    assert selection is not None
    dialog.table.selectRow(1)
    selection.select(
        dialog.table.model().index(3, 0),
        selection.SelectionFlag.Toggle | selection.SelectionFlag.Rows,
    )
    app.processEvents()
    assert dialog._selected_rows() == [1, 3]
    assert dialog.btn_remove.text() == "Remove Fields (2)"
    assert dialog.btn_remove.isEnabled()

    dialog.remove_selected()
    app.processEvents()
    assert [f["name"] for f in dialog.collect_fields()] == ["college", "height"]
    assert dialog.btn_remove.text() == "Remove Field"
    # Single-row fallback still works (current row only).
    dialog.table.selectRow(0)
    dialog.remove_selected()
    app.processEvents()
    assert [f["name"] for f in dialog.collect_fields()] == ["height"]
    dialog.close()


def test_add_field_inserts_in_place_and_scrolls(
    app: QApplication, tmp_path: Path
) -> None:
    """A field added in a mid-struct gap lands between its neighbours."""
    from mem_struct.ui.struct_editor import StructEditorDialog

    header = tmp_path / "Player.h"
    header.write_text("struct Player {\n    pointer college;\n    byte weight;\n};\n")
    dialog = StructEditorDialog(
        None,
        {
            "Player": {
                "name": "Player",
                "size": 0x54,
                "fields": [
                    {"name": "college", "offset": 0, "type": "ptr"},
                    {"name": "weight", "offset": 0x26, "type": "u8"},
                ],
            }
        },
        "Player",
        stride=0x54,
        header_path=header,
    )
    gap_row = dialog.add_field("mystery", 0x10, "u16")
    app.processEvents()
    # Inserted at its offset (between college and weight), not appended.
    assert gap_row == 1
    names = [dialog.table.item(r, 1).text() for r in range(dialog.table.rowCount())]
    assert names == ["college", "mystery", "weight"]
    # collect_fields stays offset-sorted regardless of insertion order.
    fields = dialog.collect_fields()
    assert [f["name"] for f in fields] == ["college", "mystery", "weight"]
    # Type change on the inserted row updates its Bytes cell in place.
    combo = dialog.table.cellWidget(gap_row, 2)
    combo.setCurrentText("u32")
    app.processEvents()
    assert dialog.table.item(gap_row, 3).text() == "4"
    dialog.close()


def test_informative_labels_are_selectable_consistently(
    app: QApplication, tmp_path: Path
) -> None:
    """Titles/addresses/record bytes select in grid header AND inspector alike."""
    from PySide6.QtCore import Qt

    import mem_struct.ui.main_window as mw

    seed_project(tmp_path)
    original = mw.DEFAULT_PROJECT
    mw.DEFAULT_PROJECT = tmp_path / "project.json"
    try:
        window = mw.MemStructFormApp()
    finally:
        mw.DEFAULT_PROJECT = original
    window.show()
    app.processEvents()

    def selectable(widget) -> bool:
        return bool(
            widget.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse
        )

    # Main window header + status + record detail lines.
    for widget in (
        window.form_title_lbl,
        window.form_addr_lbl,
        window.record_raw_lbl,
        window.field_hex_focus_lbl,
        window.status_label,
    ):
        assert selectable(widget), type(widget).__name__
    # Inspector pane: title, selection line and the partial hint.
    pane = window._inspector
    assert selectable(pane.title_lbl)
    assert selectable(pane.selection_lbl)
    assert selectable(pane._ignored_lbl)
    # List-view field labels (built on demand) are selectable too.
    window._set_view_mode("list")
    app.processEvents()
    from PySide6.QtWidgets import QFormLayout, QLabel

    found = []
    for i in range(window.fields_form_layout.rowCount()):
        item = window.fields_form_layout.itemAt(i, QFormLayout.ItemRole.LabelRole)
        lbl = item.widget() if item else None
        if isinstance(lbl, QLabel):
            found.append(selectable(lbl))
    # List-view row captions ('First name:') stay unselectable, like grid labels.
    assert found and not any(found)
    window.close()


def test_grid_cells_selectable_like_inspector(
    app: QApplication, tmp_path: Path
) -> None:
    """Main grid label/value cells are selectable/copyable (click still selects field)."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QTableWidget

    import mem_struct.ui.main_window as mw

    seed_project(tmp_path)
    original = mw.DEFAULT_PROJECT
    mw.DEFAULT_PROJECT = tmp_path / "project.json"
    try:
        window = mw.MemStructFormApp()
    finally:
        mw.DEFAULT_PROJECT = original
    window.show()
    app.processEvents()
    assert window.grid_table.selectionMode() != QTableWidget.SelectionMode.NoSelection
    for r in range(window.grid_table.rowCount()):
        for c in range(window.grid_table.columnCount()):
            item = window.grid_table.item(r, c)
            if item is None or not item.text():
                continue
            flag = bool(item.flags() & Qt.ItemFlag.ItemIsSelectable)
            if c % 2 == 0:  # label captions
                assert not flag, (r, c, item.text())
            else:  # values
                assert flag, (r, c, item.text())
    # Field click behaviour (yellow highlight via _selected_key) still works.
    _kind, pay, vitem = next(x for x in window._grid_rows if x[0] == "field")
    window._on_grid_item_clicked(window.grid_table.item(vitem.row(), vitem.column()))
    app.processEvents()
    assert window._selected_key == f"field:{pay['name']}"
    window.close()


def test_datasheet_sort_keeps_array_index(app: QApplication, tmp_path: Path) -> None:
    """Sorting permutes rows; vertical header + selection keep true index."""
    # 3 records with distinct weights (stored byte + base 150 via fmt).
    import json as _json
    import struct as _struct

    import mem_struct.ui.main_window as mw

    dump = tmp_path / "dump.raw"
    data = bytearray(0x2000)
    for i, stored in enumerate((180, 20, 90)):
        _struct.pack_into(">B", data, 0x26 + i * 0x54, stored)
    dump.write_bytes(bytes(data))
    cfg = {
        "mem_base": "0x80000000",
        "dump_path": str(dump),
        "groups": [
            {
                "category": "T",
                "title": "A<Player>[3]",
                "struct": "Player",
                "base_addr": "0x80000000",
                "count": 3,
                "stride": "0x54",
            }
        ],
        "formats": {"Player": {"weight_above_150_lbs": {"base_value": 150}}},
    }
    (tmp_path / "project.json").write_text(_json.dumps(cfg))
    original = mw.DEFAULT_PROJECT
    mw.DEFAULT_PROJECT = tmp_path / "project.json"
    try:
        window = mw.MemStructFormApp()
    finally:
        mw.DEFAULT_PROJECT = original
    window.show()
    app.processEvents()

    def col_text(col_name):
        cols = [
            window.datasheet.horizontalHeaderItem(c).text()
            for c in range(window.datasheet.columnCount())
        ]
        c = cols.index(col_name)
        return [window.datasheet.item(r, c).text() for r in range(3)]

    def vheader():
        return [window.datasheet.verticalHeaderItem(r).text() for r in range(3)]

    assert vheader() == ["0", "1", "2"]
    # No sort arrow until a column is sorted.
    header = window.datasheet.horizontalHeader()
    assert header.isSortIndicatorShown() and header.sortIndicatorSection() == -1
    weight_col = next(
        c
        for c in range(window.datasheet.columnCount())
        if window.datasheet.horizontalHeaderItem(c).text() == "Weight above 150 lbs"
    )
    # Ascending by displayed weight (170, 240, 330): records 1, 2, 0.
    window._on_datasheet_header_clicked(weight_col)
    app.processEvents()
    from PySide6.QtCore import Qt as _Qt

    assert header.sortIndicatorSection() == weight_col
    assert header.sortIndicatorOrder() == _Qt.SortOrder.AscendingOrder
    assert window._datasheet_order == [1, 2, 0]
    assert vheader() == ["1", "2", "0"]
    assert col_text("Weight above 150 lbs") == ["170", "240", "330"]
    # Current record (0) still selected, now at visual row 2.
    assert window.record_idx == 0
    assert window.datasheet.selectionModel().selectedRows()[0].row() == 2
    # Clicking visual row 0 loads record 1 (its header number), not row 0.
    window.datasheet.selectRow(0)
    app.processEvents()
    assert window.record_idx == 1
    # Descending, then unsort back to array order.
    window._on_datasheet_header_clicked(weight_col)
    app.processEvents()
    assert header.sortIndicatorSection() == weight_col
    assert header.sortIndicatorOrder() == _Qt.SortOrder.DescendingOrder
    assert window._datasheet_order == [0, 2, 1]
    window._on_datasheet_header_clicked(weight_col)
    app.processEvents()
    assert header.sortIndicatorSection() == -1
    assert window._datasheet_order == [0, 1, 2] and vheader() == ["0", "1", "2"]
    window.close()


def test_datasheet_sort_pointer_string_column(
    app: QApplication, tmp_path: Path
) -> None:
    """first_name is a ptr to a str16be: sort by the string, not the address."""
    import json as _json
    import struct as _struct

    import mem_struct.ui.main_window as mw

    dump = tmp_path / "dump.raw"
    data = bytearray(0x2000)
    str16 = lambda text: text.encode("utf-16-be") + b"\x00\x00"  # noqa: E731
    # Addresses in reverse alphabetical order, so address-sorting and
    # name-sorting disagree: rec0=Zoe@low, rec1=Alice@high, rec2=Manny@mid.
    names = [(0x1000, "Zoe"), (0x1400, "Alice"), (0x1200, "Manny")]
    for i, (off, name) in enumerate(names):
        _struct.pack_into(">I", data, 0x10 + i * 0x54, 0x80000000 + off)
        data[off : off + 64] = str16(name).ljust(64, b"\x00")
    dump.write_bytes(bytes(data))
    cfg = {
        "mem_base": "0x80000000",
        "dump_path": str(dump),
        "groups": [
            {
                "category": "T",
                "title": "A<Player>[3]",
                "struct": "Player",
                "base_addr": "0x80000000",
                "count": 3,
                "stride": "0x54",
            }
        ],
        "formats": {"Player": {"first_name": {"fmt": "str16be"}}},
    }
    (tmp_path / "project.json").write_text(_json.dumps(cfg))
    original = mw.DEFAULT_PROJECT
    mw.DEFAULT_PROJECT = tmp_path / "project.json"
    try:
        window = mw.MemStructFormApp()
    finally:
        mw.DEFAULT_PROJECT = original
    window.show()
    app.processEvents()

    cols = [
        window.datasheet.horizontalHeaderItem(c).text()
        for c in range(window.datasheet.columnCount())
    ]
    name_col = cols.index("First name")
    assert [window.datasheet.item(r, name_col).text() for r in range(3)] == [
        "Zoe",
        "Alice",
        "Manny",
    ]
    window._on_datasheet_header_clicked(name_col)
    app.processEvents()
    # By string: Alice(1), Manny(2), Zoe(0) -- NOT by address (0, 2, 1).
    assert window._datasheet_order == [1, 2, 0]
    assert [window.datasheet.item(r, name_col).text() for r in range(3)] == [
        "Alice",
        "Manny",
        "Zoe",
    ]
    # Descending reverses names; third click restores array order.
    window._on_datasheet_header_clicked(name_col)
    app.processEvents()
    assert window._datasheet_order == [0, 2, 1]
    window._on_datasheet_header_clicked(name_col)
    app.processEvents()
    assert window._datasheet_order == [0, 1, 2]
    window.close()
