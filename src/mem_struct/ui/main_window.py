"""Main window: sidebar + access form + datasheet for memory records."""

import json
import struct
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QFileSystemWatcher, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QBrush,
    QColor,
    QDesktopServices,
    QFont,
    QIcon,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mem_struct.cheader import parse_c_header
from mem_struct.cheader_export import structs_map_to_c_header
from mem_struct.datasheet_sort import sort_key_for, sort_rows
from mem_struct.dump import build_entries, record_tsv_lines
from mem_struct.formatting import DEREF_FORMATS, field_label, field_rule
from mem_struct.inspector import inspect_bytes
from mem_struct.project import Project, load_project
from mem_struct.structedit import copy_structs_map
from mem_struct.types import BE_TYPES, parse_hex_int, parse_int
from mem_struct.ui.inspector_pane import InspectorPane
from mem_struct.ui.struct_editor import StructEditorDialog
from mem_struct.ui.theme import (  # noqa: F401  (re-exported for tests/callers)
    SELECT_BG,
    SELECT_BG_QCOLOR,
    SELECT_FG,
    SELECT_FG_QCOLOR,
    apply_selection_palette,
    mono_font,
    selectable,
    selectable_items,
)


def _default_data_dir() -> Path:
    candidates = [
        Path(__file__).resolve().parents[3] / "data",
        Path.cwd() / "data",
        Path(__file__).resolve().parent / "data",
    ]
    return next((c for c in candidates if c.exists()), candidates[0])


DATA_DIR = _default_data_dir()
DEFAULT_STRUCT_HEADER = DATA_DIR / "Player.h"
DEFAULT_PROJECT = DATA_DIR / "project.json"
DEFAULT_DUMP = DATA_DIR / "demo.raw"

# Grid view lays fields out as N side-by-side Description/Value pairs,
# filled column-major (down one pair-column, then the next).
GRID_PAIRS = 3


def _list_icon() -> QIcon:
    """Three-line list glyph for the List-view toggle."""
    pixmap = QPixmap(18, 18)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setPen(QPen(QColor("#444444"), 2))
    for y in (5, 9, 13):
        painter.drawLine(3, y, 15, y)
    painter.end()
    return QIcon(pixmap)


def _grid_icon() -> QIcon:
    """Four-cell grid glyph for the Grid-view toggle."""
    pixmap = QPixmap(18, 18)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setPen(QPen(QColor("#444444"), 1.5))
    for x in (3, 10):
        for y in (3, 10):
            painter.drawRect(x, y, 5, 5)
    painter.end()
    return QIcon(pixmap)


class MemStructFormApp(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("mem_struct — Grouped Sidebar, Access Form & Datasheet")
        # Freely resizable: ignore children's packed minimum-size hints
        # (wide datasheet, long status text) instead of inheriting them.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setMinimumSize(320, 240)
        self.resize(1380, 780)

        self.active_group_idx: int = 0
        self.record_idx: int = 0
        self.selected_field_name: Optional[str] = None
        # Unified selection key: "field:<name>" or "raw:<start>:<end>"
        # (offsets within the record). Lets [RAW] gaps highlight too.
        self._selected_key: Optional[str] = None
        self._endian: str = ">"  # inspector conversions: ">" BE / "<" LE
        self._syncing_selection: bool = False
        # Datasheet sort: (column, descending) or None = array order.
        # _datasheet_order maps visual row -> record (array) index, so
        # the vertical header always shows the true array index.
        self._datasheet_sort: Optional[Tuple[int, bool]] = None
        self._datasheet_order: List[int] = []
        self._view_mode: str = "grid"  # "list" or "grid" (grid is the default)
        self._header_expanded: bool = False  # record-details header starts collapsed
        self._form_signature: Optional[Tuple[Any, ...]] = None
        self._form_entries: List[Tuple[str, Any]] = []
        self._list_signature: Optional[Tuple[Any, ...]] = None
        self._form_rows: List[Tuple[str, Any, QPushButton]] = []
        self._grid_rows: List[Tuple[str, Any, Any]] = []  # (kind, payload, value item)
        self._connected_buttons: set = set()
        self._header_path: Path = DEFAULT_STRUCT_HEADER
        # Struct-editor testing preview: while the editor dialog is in
        # Testing mode, project.structs_map holds a trial copy and this
        # holds the committed one to restore on untick/Cancel/close.
        # (The header file is never written for a preview.)
        self._trial_structs: Optional[Dict[str, Any]] = None
        self._struct_editor: Optional[StructEditorDialog] = None
        self._struct_editor_hidden: bool = False  # parked, preview kept

        self.project: Project
        self._inspector: Optional[InspectorPane] = None
        self._left_collapsed: bool = False
        self._datasheet_collapsed: bool = False
        self._load_defaults()

        self._build_ui()
        self._apply_left_split_sizes()
        self._populate_sidebar()
        self._select_group(0, record_idx=0)
        self._setup_hot_reload()

    # -- default loading / hot reload ------------------------------------

    def _load_defaults(self) -> None:
        """(Re)load project.json + its dump + Player.h (see project.py)."""
        self._header_path = DEFAULT_STRUCT_HEADER
        self.project = load_project(
            DEFAULT_PROJECT, DEFAULT_STRUCT_HEADER, DEFAULT_DUMP
        )

    def _setup_hot_reload(self) -> None:
        """Watch the default data files; reload (debounced) when they change."""
        self._watcher = QFileSystemWatcher(self)
        self._watcher.fileChanged.connect(lambda _p: self._schedule_reload())
        self._reload_timer = QTimer(self)
        self._reload_timer.setSingleShot(True)
        self._reload_timer.setInterval(250)
        self._reload_timer.timeout.connect(self._hot_reload)
        self._refresh_watched_files()

    def _watched_paths(self) -> List[str]:
        paths = [DEFAULT_PROJECT, DEFAULT_STRUCT_HEADER]
        dump = self.project.dump_path
        if dump is not None and Path(dump).exists():
            paths.append(Path(dump))
        return [str(p) for p in paths if Path(p).exists()]

    def _refresh_watched_files(self) -> None:
        """Re-apply the watch list (e.g. after dump_path changes). QFileSystemWatcher
        drops watches on replaced files, so re-add anything missing each reload."""
        want = set(self._watched_paths())
        have = set(self._watcher.files())
        for p in want - have:
            self._watcher.addPath(p)

    def _in_struct_testing(self) -> bool:
        return self._trial_structs is not None

    def _schedule_reload(self) -> None:
        # A testing preview must not be clobbered by a stray reload
        # (the header changes only on Save, which suppresses reloads
        # itself; project.json/dump edits can wait until it ends).
        if self._saving_header() or self._in_struct_testing():
            return
        # Editors often save non-atomically / emit several events; debounce.
        self._reload_timer.start()

    def _hot_reload(self) -> None:
        """Reload defaults from disk, preserving the current selection if possible."""
        if self._saving_header() or self._in_struct_testing():
            return
        prev_group, prev_record = self.active_group_idx, self.record_idx
        prev_title = None
        if self.project.groups and 0 <= prev_group < len(self.project.groups):
            prev_title = self.project.groups[prev_group].get("title")
        try:
            self._load_defaults()
        except Exception as exc:  # e.g. half-written JSON during save
            self.status_label.setText(f"Hot-reload failed: {exc}")
            self._reload_timer.start()  # retry once the save settles
            return

        self._refresh_watched_files()
        self._form_signature = None  # force form rows to rebuild with new labels/fmts
        self._update_mem_base_action()

        # Restore selection: prefer the same group title, else same index.
        self._populate_sidebar()
        restored = False
        if prev_title is not None:
            for i, g in enumerate(self.project.groups):
                if g.get("title") == prev_title:
                    self._select_group(i, record_idx=prev_record)
                    restored = True
                    break
        if not restored and self.project.groups:
            self._select_group(
                max(0, min(prev_group, len(self.project.groups) - 1)),
                record_idx=prev_record,
            )
        elif not self.project.groups:
            self._render_all(rebuild_table=True)
        dump_name = Path(self.project.dump_source).name
        self.status_label.setText(f"Reloaded project.json + {dump_name}")

    def _build_ui(self) -> None:
        root = QWidget()
        root.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setCentralWidget(root)
        main_layout = QVBoxLayout(root)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        app_font = self.font()
        app_font.setPointSize(11)
        self.setFont(app_font)
        h_split, v_split = self._build_splits()
        main_layout.addWidget(h_split, stretch=1)
        form_outer = self._build_form_panel(v_split)
        self._build_nav_bar(form_outer)
        self._build_datasheet_panel(v_split)
        self._build_menu_bar()
        self._build_status_bar()

    def _build_menu_bar(self) -> None:
        """Native macOS menu bar (top of screen, outside the window).

        Load actions under File, view toggles under View, Mem Base under
        Memory. On macOS Qt puts this in the system menu bar, so it
        costs no window height at all -- unlike a bottom status strip.
        """
        bar = self.menuBar()

        def act(
            menu,
            label: str,
            handler,
            *,
            checkable: bool = False,
            checked: bool = False,
            shortcut: str = "",
        ) -> QAction:
            a = QAction(label, self)
            a.setCheckable(checkable)
            a.setChecked(checked)
            if shortcut:
                a.setShortcut(shortcut)
            a.triggered.connect(handler)
            menu.addAction(a)
            return a

        file_menu = bar.addMenu("File")
        act(
            file_menu,
            "Open Project JSON\u2026",
            self.open_project_json,
            shortcut=QKeySequence.StandardKey.Open,
        )
        act(file_menu, "New Project JSON", self.new_project_json)
        file_menu.addSeparator()
        act(file_menu, "Load Structs JSON\u2026", self.load_structs_json)
        act(file_menu, "Load C Header\u2026", self.load_c_header)
        act(file_menu, "Edit Struct Definition\u2026", self.edit_struct_definition)
        act(file_menu, "Export C Header (for Ghidra)\u2026", self.export_c_header)
        act(file_menu, "Load Project JSON\u2026", self.load_project_json)
        act(
            file_menu,
            "Reload Defaults",
            self._hot_reload,
            shortcut=QKeySequence.StandardKey.Refresh,
        )
        file_menu.addSeparator()
        act(file_menu, "Load RAM Dump\u2026", self.load_dump_file)

        view_menu = bar.addMenu("View")
        self._build_view_menu(view_menu, act)

        mem_menu = bar.addMenu("Memory")
        self.act_mem_base = act(mem_menu, "Set Mem Base\u2026", self.apply_mem_base)
        self._update_mem_base_action()

    def _build_view_menu(self, view_menu, act) -> None:
        self.act_show_raw = act(
            view_menu,
            "Raw Gaps",
            lambda _checked=False: self._set_show_raw(self.act_show_raw.isChecked()),
            checkable=True,
            checked=True,
        )
        self.act_show_raw.setToolTip("Show unset/raw gaps")
        self.act_show_hex = act(
            view_menu,
            "Hex View",
            lambda _c=False: self._render_form_only(),
            checkable=True,
            checked=False,
        )
        self.act_show_hex.setToolTip(
            "Pretty values (dereferenced strings, feet/inches...) by "
            "default; show raw field bytes instead"
        )
        view_menu.addSeparator()
        self.act_left_pane = act(
            view_menu,
            "Show Left Pane",
            self._toggle_left_pane,
            checkable=True,
            checked=True,
        )
        self.act_left_pane.setToolTip("Show/Hide Memory Groups + Inspector pane")
        self.act_groups = act(
            view_menu,
            "Memory Groups",
            self._toggle_groups,
            checkable=True,
            checked=True,
        )
        self.act_inspector = act(
            view_menu,
            "Inspector",
            self._toggle_inspector,
            checkable=True,
            checked=False,
        )
        self.act_datasheet = act(
            view_menu,
            "Datasheet",
            self._toggle_datasheet,
            checkable=True,
            checked=True,
        )
        self.act_datasheet.setToolTip("Show/Hide the datasheet table below the form")
        view_menu.addSeparator()
        endian_group = QActionGroup(self)
        endian_group.setExclusive(True)
        self.act_endian_be = act(
            view_menu,
            "Big-Endian (Inspector)",
            lambda _c=False: self._set_endian(">"),
            checkable=True,
            checked=True,
        )
        self.act_endian_le = act(
            view_menu,
            "Little-Endian (Inspector)",
            lambda _c=False: self._set_endian("<"),
            checkable=True,
            checked=False,
        )
        endian_group.addAction(self.act_endian_be)
        endian_group.addAction(self.act_endian_le)
        self.act_endian_be.setToolTip("Inspector conversions in big-endian byte order")
        self.act_endian_le.setToolTip(
            "Inspector conversions in little-endian byte order"
        )

    def _update_mem_base_action(self) -> None:
        if hasattr(self, "act_mem_base"):
            self.act_mem_base.setText(
                f"Set Mem Base\u2026 (0x{self.project.mem_base:08x})"
            )

    def _sync_menu_check(self, action: QAction, checked: bool) -> None:
        """setChecked without re-triggering the handler (avoids loops)."""
        action.blockSignals(True)
        action.setChecked(checked)
        action.blockSignals(False)

    def _set_show_raw(self, show: bool) -> None:
        """Show/hide unset (unknown) byte ranges, syncing menu + checkbox.

        Single entry point for both controls so they can never drift:
        whichever the user toggles, the other is updated (signals
        blocked) and the form/datasheet re-render with/without gaps.
        """
        self.act_show_raw.blockSignals(True)
        self.act_show_raw.setChecked(show)
        self.act_show_raw.blockSignals(False)
        if hasattr(self, "show_raw_chk"):
            chk = self.show_raw_chk
            chk.blockSignals(True)
            chk.setChecked(show)
            chk.blockSignals(False)
        self._render_all(rebuild_table=True)

    def _build_status_bar(self) -> None:
        """Slim text-only status strip (no buttons/widgets)."""
        bar = self.statusBar()
        bar.setStyleSheet("QStatusBar { padding: 1px 4px; }")
        self.status_label = selectable(
            QLabel(
                f"{Path(self.project.dump_source).name} ({len(self.project.image.data)} bytes)"
            )
        )
        self.status_label.setStyleSheet("color: #8b949e;")
        self.status_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
        )
        self.status_label.setToolTip(
            f"{self.project.dump_source}\nEditing project.json / Player.h reloads automatically"
        )
        bar.addWidget(self.status_label, stretch=1)

    def _build_splits(self) -> Tuple[QSplitter, QSplitter]:
        """Horizontal: left pane | form+datasheet.

        The left pane is one vertical splitter holding Memory Groups on
        top and the byte inspector below it, sharing the pane width.
        Either section collapses via its group-box check via a small
        toggle in the left-pane header.
        """
        h_split = QSplitter(Qt.Orientation.Horizontal)
        self._h_split = h_split
        h_split.setObjectName("hSplitter")
        # Collapsible so the left pane can shrink to 0 (its minimum size
        # would otherwise floor it at ~210px); the View menu's
        # 'Show Left Pane' action is the always-reachable way back.
        h_split.setChildrenCollapsible(True)
        h_split.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(2)

        left_bar = QHBoxLayout()
        left_bar.setContentsMargins(4, 1, 4, 0)
        self.btn_left_pane_toggle = QPushButton("◀")
        self.btn_left_pane_toggle.setFixedSize(22, 22)
        self.btn_left_pane_toggle.setToolTip("Collapse left pane")
        self.btn_left_pane_toggle.clicked.connect(self._toggle_left_pane)
        left_bar.addWidget(self.btn_left_pane_toggle)
        left_bar.addWidget(QLabel("Groups + Inspector"))
        left_bar.addStretch()
        self.btn_groups_toggle = QPushButton("▾")
        self.btn_groups_toggle.setCheckable(True)
        self.btn_groups_toggle.setChecked(True)
        self.btn_groups_toggle.setFixedSize(22, 22)
        self.btn_groups_toggle.setToolTip("Show Memory Groups below")
        self.btn_groups_toggle.clicked.connect(self._toggle_groups)
        left_bar.addWidget(self.btn_groups_toggle)
        self.btn_inspector_toggle = QPushButton("▾")
        self.btn_inspector_toggle.setCheckable(True)
        self.btn_inspector_toggle.setChecked(False)
        self.btn_inspector_toggle.setText("▸")
        self.btn_inspector_toggle.setFixedSize(22, 22)
        self.btn_inspector_toggle.setToolTip("Show inspector below")
        self.btn_inspector_toggle.clicked.connect(self._toggle_inspector)
        left_bar.addWidget(self.btn_inspector_toggle)
        left_layout.addLayout(left_bar)

        self._left_split = QSplitter(Qt.Orientation.Vertical)
        self._left_split.setChildrenCollapsible(True)
        self._left_split.setHandleWidth(4)

        self._groups_box = QGroupBox("Memory Groups")
        groups_layout = QVBoxLayout(self._groups_box)
        groups_layout.setContentsMargins(4, 4, 4, 4)
        groups_layout.setSpacing(2)
        self.sidebar_tree = QTreeWidget()
        self.sidebar_tree.setObjectName("sidebarTree")
        self.sidebar_tree.setHeaderHidden(True)
        apply_selection_palette(self.sidebar_tree)
        self.sidebar_tree.itemClicked.connect(self._on_sidebar_item_clicked)
        groups_layout.addWidget(self.sidebar_tree)
        self._left_split.addWidget(self._groups_box)

        self._inspector = InspectorPane(self.project.image)
        self._inspector.setObjectName("inspectorPane")
        self._inspector.hide()
        self._inspector.closed.connect(self._on_inspector_closed)
        self._inspector.endian_changed.connect(self._on_endian_changed)
        self._left_split.addWidget(self._inspector)
        self._left_split.setSizes([420, 0])
        left_layout.addWidget(self._left_split, stretch=1)
        h_split.addWidget(left)

        v_split = QSplitter(Qt.Orientation.Vertical)
        self._v_split = v_split
        v_split.setObjectName("vSplitter")
        # Collapsible so the datasheet (bottom section) can shrink to 0;
        # View -> Datasheet in the menu bar is the way back.
        v_split.setChildrenCollapsible(True)
        v_split.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        h_split.addWidget(v_split)
        h_split.setSizes([340, 1040])
        return h_split, v_split

    def _toggle_left_pane(self) -> None:
        """Collapse/expand the whole left pane (single press).

        Driven from the left-bar ◀/▶ button or the View menu's
        "Show Left Pane" action (the latter stays reachable when the
        pane is collapsed to 0, when the left-bar button is clipped).
        """
        h_split = self._h_split
        if h_split.count() < 2:
            return
        sizes = h_split.sizes()
        collapsed = sizes[0] <= 40
        if collapsed:
            h_split.setSizes([getattr(self, "_left_pane_width", 340), sizes[1]])
            self.btn_left_pane_toggle.setText("◀")
            self.btn_left_pane_toggle.setToolTip("Collapse left pane")
        else:
            self._left_pane_width = sizes[0]
            h_split.setSizes([0, sum(sizes)])
            self.btn_left_pane_toggle.setText("▶")
            self.btn_left_pane_toggle.setToolTip("Expand left pane")
        self._left_collapsed = not collapsed
        if hasattr(self, "act_left_pane"):
            self._sync_menu_check(self.act_left_pane, not self._left_collapsed)

    def _toggle_groups(self, checked: bool = True) -> None:
        self._groups_box.setVisible(checked)
        self.btn_groups_toggle.setText("▾" if checked else "▸")
        self.btn_groups_toggle.blockSignals(True)
        self.btn_groups_toggle.setChecked(checked)
        self.btn_groups_toggle.blockSignals(False)
        if hasattr(self, "act_groups"):
            self._sync_menu_check(self.act_groups, checked)

    def _toggle_inspector(self, checked: bool = True) -> None:
        self._inspector.setVisible(checked)
        self.btn_inspector_toggle.setText("▾" if checked else "▸")
        self.btn_inspector_toggle.blockSignals(True)
        self.btn_inspector_toggle.setChecked(checked)
        self.btn_inspector_toggle.blockSignals(False)
        if hasattr(self, "act_inspector"):
            self._sync_menu_check(self.act_inspector, checked)
        if checked:
            self._apply_left_split_sizes()

    def _on_inspector_closed(self) -> None:
        """Sync the left-bar toggle when the pane's own ✕ button hides it."""
        self.btn_inspector_toggle.setChecked(False)
        self.btn_inspector_toggle.setText("▸")
        if hasattr(self, "act_inspector"):
            self._sync_menu_check(self.act_inspector, False)
        self._apply_left_split_sizes()

    def _toggle_datasheet(self, checked: bool = True) -> None:
        """Show/hide the datasheet (bottom section of the form column).

        Collapsing gives the whole column height to the form/grid;
        the View menu's Datasheet action (or the splitter handle)
        brings it back. Dragging the splitter to 0 also syncs.
        """
        if checked:
            self._datasheet_box.show()
            height = getattr(self, "_datasheet_height", 310)
            total = sum(self._v_split.sizes()) or height
            self._v_split.setSizes([max(0, total - height), height])
        else:
            sizes = self._v_split.sizes()
            if len(sizes) >= 2 and sizes[1] > 0:
                self._datasheet_height = sizes[1]
            self._datasheet_box.hide()
        self._datasheet_collapsed = not checked
        if hasattr(self, "act_datasheet"):
            self._sync_menu_check(self.act_datasheet, checked)

    def _set_endian(self, endian: str) -> None:
        """Set the global inspector byte order (View menu driver)."""
        self._endian = endian
        self._sync_endian_actions()
        if self._inspector is not None:
            self._inspector.set_endian(endian, emit=False)

    def _on_endian_changed(self, endian: str) -> None:
        """Mirror an inspector-pane BE/LE toggle into the View menu."""
        self._endian = endian
        self._sync_endian_actions()

    def _sync_endian_actions(self) -> None:
        if not hasattr(self, "act_endian_be"):
            return
        self._sync_menu_check(self.act_endian_be, self._endian == ">")
        self._sync_menu_check(self.act_endian_le, self._endian == "<")

    def _on_vsplit_moved(self, _pos: int, _index: int) -> None:
        """Splitter drags that collapse/expand the datasheet sync the menu."""
        if not hasattr(self, "_datasheet_box"):
            return
        sizes = self._v_split.sizes()
        if len(sizes) < 2:
            return
        collapsed_now = sizes[1] <= 0
        if collapsed_now and not self._datasheet_collapsed:
            self._datasheet_height = getattr(self, "_datasheet_height", 310)
            self._datasheet_collapsed = True
            if hasattr(self, "act_datasheet"):
                self._sync_menu_check(self.act_datasheet, False)
        elif not collapsed_now and self._datasheet_collapsed:
            self._datasheet_collapsed = False
            if hasattr(self, "act_datasheet"):
                self._sync_menu_check(self.act_datasheet, True)

    def _build_form_header(self) -> QWidget:
        """Collapsible record header: one dense row + hidden detail rows."""
        header_card = QWidget()
        header_layout = QVBoxLayout(header_card)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(0)

        # Collapsed by default: the always-visible row carries only the
        # compact essentials; the chevron expands the detail rows.
        header_bar = QHBoxLayout()
        header_bar.setContentsMargins(0, 0, 0, 0)
        header_bar.setSpacing(4)
        self.btn_header_toggle = QPushButton("▸")
        self.btn_header_toggle.setToolTip("Show record bytes and selection details")
        self.btn_header_toggle.setFixedSize(24, 24)
        self.btn_header_toggle.clicked.connect(self._toggle_header)
        header_bar.addWidget(self.btn_header_toggle)

        self.form_title_lbl = selectable(QLabel("Form View"))
        self.form_title_lbl.setStyleSheet("font-size: 13px; font-weight: bold;")
        header_bar.addWidget(self.form_title_lbl)
        self.form_addr_lbl = selectable(QLabel("0x00000000"))
        self.form_addr_lbl.setStyleSheet(
            "font-family: Menlo, Consolas, monospace; color: #58a6ff;"
        )
        header_bar.addWidget(self.form_addr_lbl)
        header_bar.addStretch()

        # Visible Raw Gaps toggle: it also lives in View (Raw Gaps),
        # but a menu-only checkable is easily lost; this keeps the
        # unset/unknown byte ranges discoverable. Both stay in sync
        # via _set_show_raw -- the gap rows share the signature below.
        self.show_raw_chk = QCheckBox("Raw gaps")
        self.show_raw_chk.setChecked(True)
        self.show_raw_chk.setToolTip("Show unset/raw gaps (also in View menu)")
        self.show_raw_chk.stateChanged.connect(
            lambda _s: self._set_show_raw(self.show_raw_chk.isChecked())
        )
        header_bar.addWidget(self.show_raw_chk)

        # Icon-only List/Grid toggle (Football Manager-style grid is the
        # second icon). Tooltips spell out both modes.
        self.btn_view_list = QPushButton()
        self.btn_view_list.setIcon(_list_icon())
        self.btn_view_list.setIconSize(QSize(16, 16))
        self.btn_view_list.setToolTip("List view — one field per row")
        self.btn_view_grid = QPushButton()
        self.btn_view_grid.setIcon(_grid_icon())
        self.btn_view_grid.setIconSize(QSize(16, 16))
        self.btn_view_grid.setToolTip("Grid view — label/value pairs side by side")
        for b in (self.btn_view_list, self.btn_view_grid):
            b.setCheckable(True)
            b.setFixedSize(28, 24)
        self.btn_view_list.setChecked(False)
        self.btn_view_grid.setChecked(True)
        self.btn_view_list.clicked.connect(lambda: self._set_view_mode("list"))
        self.btn_view_grid.clicked.connect(lambda: self._set_view_mode("grid"))
        header_bar.addWidget(self.btn_view_list)
        header_bar.addWidget(self.btn_view_grid)

        self.btn_copy_record = QPushButton("Copy Record (TSV)")
        self.btn_copy_record.clicked.connect(self._copy_record_tsv)
        header_bar.addWidget(self.btn_copy_record)
        self.btn_edit_struct = QPushButton("Edit Struct")
        self.btn_edit_struct.setToolTip(
            "Define/rename/retype this struct's fields (writes the C header)"
        )
        self.btn_edit_struct.clicked.connect(self.edit_struct_definition)
        header_bar.addWidget(self.btn_edit_struct)
        # Testing switch for the struct editor: parked while hidden, so
        # the user can inspect the trial record free of the dialog and
        # turn testing off (revert) or commit from here. Shown only
        # while a preview is parked (see _sync_struct_testing_chrome).
        self.testing_bar = QWidget()
        testing_bar_layout = QHBoxLayout(self.testing_bar)
        testing_bar_layout.setContentsMargins(0, 0, 0, 0)
        self.testing_chk = QCheckBox("Testing")
        self.testing_chk.setToolTip(
            "Struct testing preview is active. Untick to revert to the "
            "saved struct — or use Commit/Discard to the right."
        )
        self.testing_chk.toggled.connect(self._on_main_testing_toggled)
        testing_bar_layout.addWidget(self.testing_chk)
        self.btn_commit_testing = QPushButton("Commit")
        self.btn_commit_testing.setToolTip(
            "Validate and write the tested struct to the C header"
        )
        self.btn_commit_testing.clicked.connect(self._commit_struct_testing)
        testing_bar_layout.addWidget(self.btn_commit_testing)
        self.btn_discard_testing = QPushButton("Discard")
        self.btn_discard_testing.setToolTip(
            "Drop the tested struct and revert the view (same as unticking)"
        )
        self.btn_discard_testing.clicked.connect(self._discard_struct_testing)
        testing_bar_layout.addWidget(self.btn_discard_testing)
        self.btn_edit_struct_again = QPushButton("Edit Struct…")
        self.btn_edit_struct_again.setToolTip(
            "Bring the parked Struct Editor back to keep editing the trial"
        )
        self.btn_edit_struct_again.clicked.connect(self._reshow_struct_editor)
        testing_bar_layout.addWidget(self.btn_edit_struct_again)
        testing_bar_layout.addStretch()
        self.testing_bar.hide()
        header_layout.addWidget(self.testing_bar)
        header_layout.addLayout(header_bar)

        self.record_raw_lbl = selectable(QLabel("Record Bytes: "))
        self.record_raw_lbl.setStyleSheet(
            "font-family: Menlo, Consolas, monospace; font-size: 12px;"
        )
        self.record_raw_lbl.setWordWrap(True)
        header_layout.addWidget(self.record_raw_lbl)

        self.field_hex_focus_lbl = selectable(
            QLabel("Selected Field Hex: (click any field row below)")
        )
        self.field_hex_focus_lbl.setStyleSheet(
            "font-family: Menlo, Consolas, monospace; font-size: 12px; color: #7ee787;"
        )
        header_layout.addWidget(self.field_hex_focus_lbl)
        self._set_header_expanded(False)
        return header_card

    def _build_form_panel(self, v_split: QSplitter) -> QVBoxLayout:
        # --- Access-style Form Panel ---
        form_container = QWidget()
        form_outer = QVBoxLayout(form_container)
        form_outer.setContentsMargins(0, 0, 0, 0)
        form_outer.setSpacing(2)
        form_outer.addWidget(self._build_form_header())

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.fields_widget = QWidget()
        self.fields_form_layout = QFormLayout(self.fields_widget)
        self.scroll.setWidget(self.fields_widget)
        self.scroll.hide()  # grid is the default view; list is opt-in
        form_outer.addWidget(self.scroll, stretch=1)

        # Grid view: a compact table of label/value pairs side by side
        # (Football Manager style), GRID_PAIRS pairs across. All
        # Description columns share one width, all Value columns stretch.
        # Dense 22px rows with no cell padding keep ~30 fields on screen.
        # Alternating rows get a slight background shade (set per item
        # in _render_grid_view) so consecutive fields are easy to tell
        # apart when reading down a column.
        self.grid_table = QTableWidget()
        self.grid_table.setObjectName("gridTable")
        self.grid_table.setColumnCount(2 * GRID_PAIRS)
        self.grid_table.setHorizontalHeaderLabels(["Description", "Value"] * GRID_PAIRS)
        self.grid_table.horizontalHeader().setVisible(False)
        self.grid_table.verticalHeader().setVisible(False)
        self.grid_table.verticalHeader().setDefaultSectionSize(22)
        self.grid_table.setShowGrid(False)
        self.grid_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        # Value cells are selectable/copyable; label captions are not.
        # Field selection still drives the yellow highlight via
        # itemClicked, independent of Qt's own cell selection.
        self.grid_table.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.grid_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectItems
        )
        apply_selection_palette(self.grid_table)
        self.grid_table.setStyleSheet("QTableWidget { border: none; }")
        self.grid_table.itemClicked.connect(self._on_grid_item_clicked)
        self.grid_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid_table.customContextMenuRequested.connect(self._grid_context_menu)
        form_outer.addWidget(self.grid_table, stretch=1)

        v_split.addWidget(form_container)
        return form_outer

    def _build_nav_bar(self, form_outer: QVBoxLayout) -> None:
        # Access-style Record Navigation Bar
        nav_bar = QHBoxLayout()
        self.btn_first = QPushButton("|<")
        self.btn_prev = QPushButton("<")
        self.btn_next = QPushButton(">")
        self.btn_last = QPushButton(">|")
        self.btn_first.setFixedWidth(36)
        self.btn_prev.setFixedWidth(36)
        self.btn_next.setFixedWidth(36)
        self.btn_last.setFixedWidth(36)

        self.record_jump_edit = QLineEdit("0")
        self.record_jump_edit.setFixedWidth(56)
        self.record_jump_edit.returnPressed.connect(self._on_record_jump)
        self.record_counter_lbl = QLabel("Record 0 of 1")

        self.btn_first.clicked.connect(lambda: self._go_to_record(0))
        self.btn_prev.clicked.connect(lambda: self._go_to_record(self.record_idx - 1))
        self.btn_next.clicked.connect(lambda: self._go_to_record(self.record_idx + 1))
        self.btn_last.clicked.connect(self._go_to_last_record)

        nav_bar.addWidget(self.btn_first)
        nav_bar.addWidget(self.btn_prev)
        nav_bar.addWidget(QLabel("Record:"))
        nav_bar.addWidget(self.record_jump_edit)
        nav_bar.addWidget(self.btn_next)
        nav_bar.addWidget(self.btn_last)
        nav_bar.addWidget(self.record_counter_lbl)
        nav_bar.addStretch()
        form_outer.addLayout(nav_bar)

    def _build_datasheet_panel(self, v_split: QSplitter) -> None:
        # --- Synchronized Datasheet / Table Panel ---
        table_box = QGroupBox("Datasheet View (Synced)")
        self._datasheet_box = table_box
        table_layout = QVBoxLayout(table_box)
        self.datasheet = QTableWidget()
        self.datasheet.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored
        )
        self.datasheet.verticalHeader().setDefaultSectionSize(26)
        # setSortIndicator() alone does not paint the arrow; the header
        # must be told to show it (section -1 = none when unsorted).
        self.datasheet.horizontalHeader().setSortIndicatorShown(True)
        self.datasheet.horizontalHeader().setSectionsClickable(True)
        self.datasheet.horizontalHeader().sectionClicked.connect(
            self._on_datasheet_header_clicked
        )
        self.datasheet.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.datasheet.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.datasheet.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        apply_selection_palette(self.datasheet)
        self.datasheet.itemSelectionChanged.connect(self._on_table_selection_changed)
        # Copy support: Ctrl+C copies the selected row; right-click offers
        # row / whole-sheet TSV. Selection mode stays row-based.
        self.datasheet.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.datasheet.customContextMenuRequested.connect(self._datasheet_context_menu)
        act_copy = QAction("Copy Row (TSV)", self)
        act_copy.setShortcut(QKeySequence.StandardKey.Copy)
        act_copy.triggered.connect(self._copy_datasheet_row)
        self.datasheet.addAction(act_copy)
        table_layout.addWidget(self.datasheet)
        v_split.addWidget(table_box)

        v_split.setSizes([430, 310])
        v_split.splitterMoved.connect(self._on_vsplit_moved)

    def _populate_sidebar(self) -> None:
        self.sidebar_tree.clear()
        categories: Dict[str, QTreeWidgetItem] = {}

        for idx, grp in enumerate(self.project.groups):
            cat_name = grp.get("category", "Entries")
            if cat_name not in categories:
                parent_item = QTreeWidgetItem([cat_name])
                parent_item.setFlags(
                    parent_item.flags() & ~Qt.ItemFlag.ItemIsSelectable
                )
                self.sidebar_tree.addTopLevelItem(parent_item)
                categories[cat_name] = parent_item

            child = QTreeWidgetItem([grp["title"]])
            child.setData(0, Qt.ItemDataRole.UserRole, idx)
            categories[cat_name].addChild(child)

        self.sidebar_tree.expandAll()

    def _select_group(self, group_idx: int, record_idx: int = 0) -> None:
        if not self.project.groups:
            return
        self.active_group_idx = max(0, min(group_idx, len(self.project.groups) - 1))
        grp = self.project.groups[self.active_group_idx]
        count = max(1, int(grp.get("count", 1)))
        self.record_idx = max(0, min(record_idx, count - 1))
        self.selected_field_name = None
        self._selected_key = None

        for i in range(self.sidebar_tree.topLevelItemCount()):
            parent = self.sidebar_tree.topLevelItem(i)
            for j in range(parent.childCount()):
                child = parent.child(j)
                if child.data(0, Qt.ItemDataRole.UserRole) == self.active_group_idx:
                    self.sidebar_tree.setCurrentItem(child)

        self._render_all(rebuild_table=True)

    def _go_to_record(self, target_idx: int) -> None:
        if not self.project.groups:
            return
        count = max(1, int(self.project.groups[self.active_group_idx].get("count", 1)))
        self.record_idx = max(0, min(target_idx, count - 1))
        self._render_all(rebuild_table=False)

    def _go_to_last_record(self) -> None:
        if not self.project.groups:
            return
        count = max(1, int(self.project.groups[self.active_group_idx].get("count", 1)))
        self.record_idx = count - 1
        self._render_all(rebuild_table=False)

    def _on_record_jump(self) -> None:
        try:
            zero_based = int(self.record_jump_edit.text().strip())
        except ValueError:
            return
        self._go_to_record(zero_based)

    def _on_sidebar_item_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        grp_idx = item.data(0, Qt.ItemDataRole.UserRole)
        if grp_idx is not None:
            self._select_group(int(grp_idx), record_idx=0)

    def _on_table_selection_changed(self) -> None:
        if self._syncing_selection:
            return
        selected_rows = self.datasheet.selectionModel().selectedRows()
        if not selected_rows:
            return
        visual = selected_rows[0].row()
        record_idx = self._record_at_visual_row(visual)
        if record_idx != self.record_idx:
            self.record_idx = record_idx
            self._render_form_only()
            self._update_nav_controls()

    def _ensure_form_entries(
        self, st_def: Dict[str, Any], fmt_map: Dict[str, Any], stride: int
    ) -> None:
        signature = (
            st_def.get("name", ""),
            stride,
            self.act_show_raw.isChecked(),
            tuple(
                (f["name"], int(f["offset"]), f["type"])
                for f in st_def.get("fields", [])
            ),
        )
        if self._form_signature == signature and self._form_entries:
            return

        # Rows are being rebuilt — clear connected-buttons tracking
        self._connected_buttons.clear()

        self._form_signature = signature
        self._form_entries = build_entries(
            st_def, stride, self.act_show_raw.isChecked()
        )

    def _set_header_expanded(self, expanded: bool) -> None:
        """Show/hide the record-bytes + selection detail rows.

        Collapsed (default) leaves just the title row, so the fields
        take nearly the pane's full height.
        """
        self._header_expanded = expanded
        self.record_raw_lbl.setVisible(expanded)
        self.field_hex_focus_lbl.setVisible(expanded)
        self.btn_header_toggle.setText("▾" if expanded else "▸")
        self.btn_header_toggle.setToolTip(
            "Hide record bytes and selection details"
            if expanded
            else "Show record bytes and selection details"
        )

    def _toggle_header(self) -> None:
        self._set_header_expanded(not self._header_expanded)

    def _set_view_mode(self, mode: str) -> None:
        self._view_mode = mode
        self.btn_view_list.setChecked(mode == "list")
        self.btn_view_grid.setChecked(mode == "grid")
        # List view lives in a QScrollArea; grid is a QTableWidget shown directly.
        self.scroll.setVisible(mode == "list")
        self.grid_table.setVisible(mode == "grid")
        self._render_form_only()

    def _grid_value(
        self, fmt_map: Dict[str, Any], kind: str, payload: Any, chunk: bytes
    ) -> Tuple[str, str, str]:
        """(label, pretty value, field hex) for one grid entry."""
        if kind == "raw":
            start_o, end_o, label = payload
            return (
                label,
                f"[RAW]  {chunk[start_o:end_o].hex(' ')}",
                chunk[start_o:end_o].hex(" "),
            )
        f_name = payload["name"]
        f_off = int(payload["offset"])
        f_type = payload["type"]
        size, code = BE_TYPES[f_type]
        rule = field_rule(fmt_map, f_name)
        label = field_label(fmt_map, f_name)
        if f_off + size > len(chunk):
            return label, "<oob>", ""
        raw_val = struct.unpack_from(f">{code}", chunk, f_off)[0]
        val_str = self.project.image.format_field_value(raw_val, f_type, rule, f_name)
        if len(val_str) > 48:
            val_str = val_str[:45] + "..."
        if self.act_show_hex.isChecked():
            field_hex = chunk[f_off : f_off + size].hex(" ")
            return label, f"{field_hex}  (+0x{f_off:02x})", field_hex
        return label, val_str, chunk[f_off : f_off + size].hex(" ")

    def _shade_brush(self) -> QBrush:
        """Slightly shaded brush for alternating grid rows.

        Derived from the palette base colour so it stays subtle on
        both light and dark themes (a fixed grey would clash with one).
        """
        base = self.palette().base().color()
        lum = 0.299 * base.red() + 0.587 * base.green() + 0.114 * base.blue()
        return QBrush(base.darker(108) if lum > 128 else base.lighter(118))

    def _grid_label_item(
        self, text: str, max_lab: int, shaded: bool = False
    ) -> QTableWidgetItem:
        item = QTableWidgetItem(text)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable)  # caption
        item.setTextAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        if shaded:
            item.setBackground(self._shade_brush())
        return item

    def _grid_value_item(
        self,
        val_str: str,
        font: QFont,
        selected: bool,
        is_raw: bool,
        shaded: bool = False,
    ) -> QTableWidgetItem:
        item = QTableWidgetItem(val_str)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsSelectable)
        item.setFont(font)
        item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter)
        item.setToolTip(val_str)
        if selected:
            item.setBackground(QBrush(SELECT_BG_QCOLOR))
            item.setForeground(QBrush(SELECT_FG_QCOLOR))
        else:
            if shaded:
                item.setBackground(self._shade_brush())
            if is_raw:
                item.setForeground(QBrush(Qt.GlobalColor.gray))
        return item

    @staticmethod
    def _field_key(field_name: str) -> str:
        return f"field:{field_name}"

    @staticmethod
    def _raw_key(start: int, end: int) -> str:
        return f"raw:{int(start)}:{int(end)}"

    def _entry_selected(self, kind: str, payload: Any) -> bool:
        """True if this form entry is the current selection (field or gap)."""
        if self._selected_key is None:
            return False
        if kind == "raw":
            return self._selected_key == self._raw_key(payload[0], payload[1])
        return self._selected_key == self._field_key(payload["name"])

    def _grid_index(self, row: int, col: int) -> int:
        """Column-major grid order: fill down the left pair column
        first, then the right (Item 3 below Item 2, Item 4 under
        Item 1's column-mate... i.e. 1,2,3 down then 4,5,6)."""
        rows = self.grid_table.rowCount()
        return (col // 2) * rows + row

    def _on_grid_item_clicked(self, item: QTableWidgetItem) -> None:
        """Value-cell click in the grid table: same as a list field click."""
        row, col = item.row(), item.column()
        if col % 2 == 0:  # label cells are inert
            return
        idx = self._grid_index(row, col)
        if idx >= len(self._grid_rows):
            return
        kind, payload, _item = self._grid_rows[idx]
        if kind == "raw":
            _s, _e, rawlabel = payload
            self._select_raw(
                _s,
                _e,
                rawlabel,
                self._row_elem_addr() + _s,
                item.data(Qt.ItemDataRole.UserRole) or "",
            )
            return
        self._on_field_clicked(
            payload["name"],
            field_label(self._current_fmt_map(), payload["name"]),
            self._row_elem_addr() + int(payload["offset"]),
            item.data(Qt.ItemDataRole.UserRole) or "",
            item.text(),
        )

    def _current_fmt_map(self) -> Dict[str, Any]:
        if not self.project.groups:
            return {}
        st_name = self.project.groups[self.active_group_idx]["struct"]
        return self.project.cfg.get("formats", {}).get(st_name, {})

    def _grid_context_menu(self, pos) -> None:
        """Right-click on a grid value cell opens the field context menu."""
        item = self.grid_table.itemAt(pos)
        if item is None or item.column() % 2 == 0:
            return
        idx = self._grid_index(item.row(), item.column())
        if idx >= len(self._grid_rows):
            return
        kind, payload, _item = self._grid_rows[idx]
        self._field_context_menu(
            kind, payload, self.grid_table.viewport().mapToGlobal(pos)
        )

    def _render_list_view(self, fmt_map) -> None:
        """Build list-view widgets once per signature; values are set by
        the update loop in _render_form_only."""
        if self._list_signature == self._form_signature and self._form_rows:
            return
        self._list_signature = self._form_signature
        while self.fields_form_layout.count():
            item = self.fields_form_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        self._form_rows = []
        entries = list(self._form_entries)

        for kind, payload in entries:
            if kind == "raw":
                _, _, label = payload
                lbl_widget = QLabel(label)  # caption: not selectable
                btn = QPushButton("")
                btn.setFixedHeight(34)
                btn.setStyleSheet(
                    "text-align: left; font-family: Menlo, Consolas, monospace; color: #8b949e; padding: 2px 6px;"
                )
                btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                btn.customContextMenuRequested.connect(
                    lambda pos, p=payload, b=btn: self._field_context_menu(
                        "raw", p, b.mapToGlobal(pos)
                    )
                )
                self.fields_form_layout.addRow(lbl_widget, btn)
                self._form_rows.append(("raw", payload, btn))
            else:
                f_name = payload["name"]
                label = field_label(fmt_map, f_name)
                lbl_widget = QLabel(f"{label}:")  # caption: not selectable
                btn = QPushButton("")
                btn.setFixedHeight(34)
                btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                btn.customContextMenuRequested.connect(
                    lambda pos, p=payload, b=btn: self._field_context_menu(
                        "field", p, b.mapToGlobal(pos)
                    )
                )
                self.fields_form_layout.addRow(lbl_widget, btn)
                self._form_rows.append(("field", payload, btn))

    def _render_grid_view(self, fmt_map, chunk, elem_addr) -> None:
        """Compact table: GRID_PAIRS label/value pairs per dense 22px row.

        All Description columns get the widest label's width; all Value
        columns stretch equally. Alternate physical rows are lightly
        shaded so consecutive fields read clearly. Value cells keep
        their field's payload in
        _grid_rows (in logical field order) so clicks and
        context menus behave like the list view.
        """
        self._grid_rows = []
        font = mono_font(10)
        computed = []
        fm = self.fontMetrics()
        max_label_width = 0
        for kind, payload in self._form_entries:
            label, val_str, field_hex = self._grid_value(fmt_map, kind, payload, chunk)
            max_label_width = max(
                max_label_width, fm.horizontalAdvance(f"{label}: ") + 16
            )
            computed.append((kind, payload, label, val_str, field_hex))
        max_lab = max(max_label_width, 120)

        n_pairs = GRID_PAIRS
        rows = (len(computed) + n_pairs - 1) // n_pairs if computed else 0
        if rows:
            self.grid_table.setRowCount(rows)
            for c in range(0, 2 * n_pairs, 2):
                self.grid_table.setColumnWidth(c, max_lab)
            for c in range(1, 2 * n_pairs, 2):
                self.grid_table.horizontalHeader().setSectionResizeMode(
                    c, QHeaderView.ResizeMode.Stretch
                )
            for i, (kind, payload, label, val_str, field_hex) in enumerate(computed):
                # Column-major: first column fills top-to-bottom, then
                # the second -- so scanning goes down, then up, across.
                pair, row = divmod(i, rows)
                lcol, vcol = pair * 2, pair * 2 + 1
                shaded = row % 2 == 1
                self.grid_table.setItem(
                    row,
                    lcol,
                    self._grid_label_item(f"{label}:", max_lab, shaded),
                )
                is_sel = self._entry_selected(kind, payload)
                vitem = self._grid_value_item(
                    val_str, font, is_sel, kind == "raw", shaded
                )
                vitem.setData(Qt.ItemDataRole.UserRole, field_hex)
                self.grid_table.setItem(row, vcol, vitem)
                self._grid_rows.append((kind, payload, vitem))
        else:
            self.grid_table.setRowCount(0)

    def _render_form_only(self) -> None:
        if not self.project.groups:
            return

        grp = self.project.groups[self.active_group_idx]
        st_name = grp["struct"]
        st_def = self.project.structs_map.get(
            st_name, {"name": st_name, "size": parse_int(grp["stride"]), "fields": []}
        )
        fmt_map = self.project.cfg.get("formats", {}).get(st_name, {})
        stride = parse_int(grp["stride"])
        elem_addr, chunk = self.project.image.get_record_bytes(grp, self.record_idx)

        self._ensure_form_entries(st_def, fmt_map, stride)
        self.form_title_lbl.setText(f"{grp['title']}  —  {st_name}")
        if self._trial_structs is not None:
            self.form_title_lbl.setText(
                f"{self.form_title_lbl.text()}  —  TESTING (unsaved)"
            )
        self.form_addr_lbl.setText(f"@ 0x{elem_addr:08x}")

        if chunk is None:
            self.record_raw_lbl.setText("Record Bytes: <out of dump bounds>")
            self.field_hex_focus_lbl.setText("Selected Field Hex: <out of bounds>")
            for _, _, btn in self._form_rows:
                btn.setText("<out of bounds>")
            return

        self.record_raw_lbl.setText(
            f"Record Bytes (+0x00..+0x{stride:02x}): {chunk.hex(' ')}"
        )

        if self._view_mode == "grid":
            self._render_grid_view(fmt_map, chunk, elem_addr)
            return
        self._render_list_view(fmt_map)
        self._update_list_rows(fmt_map, chunk, elem_addr)

    def _update_list_rows(self, fmt_map, chunk, elem_addr) -> None:
        """Refresh list-view button texts/styles/signals for this record."""

        for kind, payload, btn in self._form_rows:
            # Only disconnect if we previously connected this button; disconnecting
            # a clean signal emits a PySide6 RuntimeWarning that cannot be caught.
            if id(btn) in self._connected_buttons:
                try:
                    btn.clicked.disconnect()
                except (TypeError, RuntimeError):
                    pass

            if kind == "raw":
                start_o, end_o, label = payload
                hex_str = chunk[start_o:end_o].hex(" ")
                btn.setText(f"[RAW]  {hex_str}")
                is_raw_sel = self._entry_selected("raw", payload)
                btn.setStyleSheet(
                    "text-align: left; font-family: Menlo, Consolas, monospace; color: #8b949e; padding: 2px 6px;"
                    + (
                        f" background-color: {SELECT_BG}; color: {SELECT_FG};"
                        if is_raw_sel
                        else ""
                    )
                )
                btn.clicked.connect(
                    lambda _checked=False, s=start_o, e=end_o, lbl=label, addr=elem_addr + start_o, hx=hex_str: (
                        self._select_raw(s, e, lbl, addr, hx)
                    )
                )
                self._connected_buttons.add(id(btn))
            else:
                f_name = payload["name"]
                f_off = int(payload["offset"])
                f_type = payload["type"]
                size, code = BE_TYPES[f_type]
                rule = field_rule(fmt_map, f_name)
                label = field_label(fmt_map, f_name)

                if f_off + size > len(chunk):
                    val_str = "<oob>"
                    field_hex = ""
                else:
                    raw_val = struct.unpack_from(f">{code}", chunk, f_off)[0]
                    val_str = self.project.image.format_field_value(
                        raw_val, f_type, rule, f_name
                    )
                    # Form buttons are short; the full pretty value (incl.
                    # any ref preview) is in the focus label / TSV copy.
                    if len(val_str) > 64:
                        val_str = val_str[:61] + "..."
                    field_hex = chunk[f_off : f_off + size].hex(" ")

                # Pretty by default; "Hex view" swaps every field to its raw bytes.
                # Clicking a field still reports both (value + bytes) in the focus label.
                if self.act_show_hex.isChecked():
                    btn.setText(
                        f"{field_hex}  (+0x{f_off:02x}, {f_type})"
                        if field_hex
                        else "<oob>"
                    )
                else:
                    btn.setText(val_str)
                is_selected = self._selected_key == self._field_key(f_name)
                btn.setStyleSheet(
                    "text-align: left; font-family: Menlo, Consolas, monospace; padding: 2px 6px; "
                    + (
                        f"background-color: {SELECT_BG}; color: {SELECT_FG};"
                        if is_selected
                        else ""
                    )
                )
                btn.clicked.connect(
                    lambda _checked=False, fn=f_name, lbl=label, addr=elem_addr + f_off, hx=field_hex, fv=val_str: (
                        self._on_field_clicked(fn, lbl, addr, hx, fv)
                    )
                )
                self._connected_buttons.add(id(btn))

    # -- clipboard ---------------------------------------------------------

    def _copy_to_clipboard(self, text: str, msg: str = "Copied") -> None:
        QApplication.clipboard().setText(text)
        if hasattr(self, "status_label"):
            self.status_label.setText(msg)

    # -- byte inspector ----------------------------------------------------

    def _show_inspector(self, title: str, addr: int, data: bytes) -> None:
        """Show/retarget the byte inspector in the left pane's lower half.

        The inspector shares the left pane with Memory Groups, separated
        vertically; showing it rebalances the left vertical splitter
        without resizing the whole left pane.
        """
        assert self._inspector is not None
        was_hidden = self._inspector.isHidden()
        if was_hidden:
            if self._left_collapsed:
                self._toggle_left_pane()
            self._inspector.show()
            self.btn_inspector_toggle.setChecked(True)
            self.btn_inspector_toggle.setText("▾")
            self._sync_menu_check(self.act_inspector, True)
        self._inspector.set_data(title, addr, data)
        if was_hidden:
            # Now that the pane holds data, widen enough for one byte row.
            self._widen_left_for_inspector()
            self._apply_left_split_sizes()

    def _apply_left_split_sizes(self) -> None:
        """Keep both left sections usable: groups get the top share."""
        if not hasattr(self, "_left_split"):
            return
        total = self._left_split.size().height() or 700
        insp_on = self._inspector is not None and not self._inspector.isHidden()
        groups_on = self._groups_box.isVisible()
        if groups_on and insp_on:
            self._left_split.setSizes([int(total * 0.45), int(total * 0.55)])
        elif insp_on:
            self._left_split.setSizes([0, total])
        elif groups_on:
            self._left_split.setSizes([total, 0])
        self._inspector.refresh_grid() if self._inspector else None

    def _widen_left_for_inspector(self) -> None:
        """Widen the left pane (capped) so the byte row stays on one row."""
        if self._inspector is None:
            return
        needed = min(self._inspector.required_width(), 560)
        sizes = self._h_split.sizes()
        if len(sizes) >= 2 and sizes[0] < needed:
            self._h_split.setSizes([needed, sum(sizes) - needed])
            self._inspector.refresh_grid()

    def _widen_inspector(self) -> None:
        """Kept for compatibility: see _widen_left_for_inspector."""
        self._widen_left_for_inspector()
        if self._inspector is not None:
            self._inspector.refresh_grid()

    def _selected_bytes_for(self, kind: str, payload: Any) -> Tuple[str, int, bytes]:
        """Resolve a form row payload to (title, virtual addr, raw bytes)."""
        if not self.project.groups:
            return "", 0, b""
        grp = self.project.groups[self.active_group_idx]
        elem_addr, chunk = self.project.image.get_record_bytes(grp, self.record_idx)
        if chunk is None:
            return "", elem_addr, b""
        if kind == "raw":
            start_o, end_o, label = payload
            return label, elem_addr + start_o, chunk[start_o:end_o]
        f_off = int(payload["offset"])
        size, _ = BE_TYPES[payload["type"]]
        return payload["name"], elem_addr + f_off, chunk[f_off : f_off + size]

    # -- record TSV copy ---------------------------------------------------

    def _copy_record_tsv(self) -> None:
        if not self.project.groups:
            return
        lines = record_tsv_lines(
            self.project.image,
            self.project.structs_map,
            self.project.cfg,
            self.project.groups[self.active_group_idx],
            self.record_idx,
        )
        self._copy_to_clipboard("\n".join(lines), "Copied current record as TSV")

    # -- form row clicks / context menus -----------------------------------

    def _on_field_clicked(
        self, field_name: str, label: str, addr: int, hex_str: str, val_str: str
    ) -> None:
        self.selected_field_name = field_name
        self._selected_key = self._field_key(field_name)
        self.field_hex_focus_lbl.setText(
            f"Selected Field [{label}] @ 0x{addr:08x}: {val_str}  |  Bytes: {hex_str}"
        )
        _t, _a, raw = self._selected_bytes_for(
            "field",
            {
                "name": field_name,
                "offset": addr - self._row_elem_addr(),
                "type": self._row_field_type(field_name),
            },
        )
        self._show_inspector(label, addr, raw)
        self._render_form_only()

    def _row_elem_addr(self) -> int:
        if not self.project.groups:
            return 0
        return self.project.image.get_record_bytes(
            self.project.groups[self.active_group_idx], self.record_idx
        )[0]

    def _row_field_type(self, f_name: str) -> str:
        for kind, payload in self._form_entries:
            if kind == "field" and payload.get("name") == f_name:
                return payload.get("type", "u8")
        return "u8"

    def _select_raw(
        self, start: int, end: int, label: str, addr: int, hex_str: str
    ) -> None:
        """Select a [RAW] gap (highlight it) and show its bytes."""
        self._selected_key = self._raw_key(start, end)
        self._focus_hex(label, addr, hex_str)

    def _focus_hex(self, label: str, addr: int, hex_str: str) -> None:
        # Selection key is set by the caller (grid/list click handlers)
        # so the clicked [RAW] gap itself highlights yellow.
        self.selected_field_name = None
        self.field_hex_focus_lbl.setText(
            f"Selected [{label}] @ 0x{addr:08x}:  Bytes: {hex_str}"
        )
        _t, _a, raw = self._selected_bytes_for(
            "raw",
            [
                addr - self._row_elem_addr(),
                addr - self._row_elem_addr() + len(hex_str.replace(" ", "")) // 2,
                label,
            ],
        )
        self._show_inspector(label, addr, raw)
        self._render_form_only()

    # Bytes shown when following a pointer field into the inspector.
    _TARGET_PREVIEW_BYTES = 32

    def _pointer_target(
        self, kind: str, payload: Any
    ) -> Optional[Tuple[str, int, bytes]]:
        """(title, addr, bytes) at a pointer field's target, or None.

        For non-pointer/non-field rows, NULL/missing targets, and fields
        whose rule chases pointers (deref/DEREF formats -- the pretty
        value already *is* the target), there is nothing extra to follow.
        """
        if kind != "field" or payload.get("type") not in ("ptr", "ptr64"):
            return None
        grp = self.project.groups[self.active_group_idx]
        fmt_map = self.project.cfg.get("formats", {}).get(grp["struct"], {})
        rule = field_rule(fmt_map, payload["name"])
        if rule.get("deref") or rule.get("fmt") in DEREF_FORMATS:
            return None
        _ea, chunk = self.project.image.get_record_bytes(grp, self.record_idx)
        if chunk is None:
            return None
        f_off = int(payload["offset"])
        _size, code = BE_TYPES[payload["type"]]
        if f_off + _size > len(chunk):
            return None
        ptr = struct.unpack_from(f">{code}", chunk, f_off)[0]
        if ptr == 0:
            return None
        target = self.project.image.deref_chain(ptr, rule.get("deref") or [])
        if target is None:
            return None
        data = self.project.image.target_bytes(target, self._TARGET_PREVIEW_BYTES)
        if data is None:
            return None
        return (f"{payload['name']} target", target, data)

    # -- struct definition editing -------------------------------------
    # The C header (Player.h) is the layout source of truth, so every
    # *committed* edit here ends by re-exporting the structs map over
    # that header (with a .bak) -- mem_struct hot-reloads it, and the
    # same file is what Ghidra parses. The dump itself is never written.
    #
    # Testing mode is the exception: the editor dialog previews a trial
    # structs map live in this window (modeless), and nothing is written
    # to disk. _trial_structs holds the committed map while a preview is
    # active; untick/Cancel/close restores it, Save commits for real.

    def _current_struct_name(self) -> Optional[str]:
        if not self.project.groups:
            return None
        return self.project.groups[self.active_group_idx]["struct"]

    def _saving_header(self) -> bool:
        return getattr(self, "_saving_struct_header", False)

    def _connect_struct_editor(self, dialog: StructEditorDialog) -> None:
        dialog.preview_changed.connect(self._apply_struct_preview)
        dialog.preview_cleared.connect(self._revert_struct_preview)
        dialog.closed.connect(lambda: self._on_struct_editor_closed(dialog))
        dialog.testing_chk.toggled.connect(
            lambda on: self._sync_struct_testing_chrome(dialog, on)
        )
        # Park, don't close, while testing: hiding the editor keeps the
        # preview live and surfaces the main-window Testing switch.
        dialog.parked.connect(lambda: self._park_struct_editor(dialog))
        self._struct_editor = dialog
        self._struct_editor_hidden = False

    def _apply_struct_preview(self, trial: Dict[str, Any]) -> None:
        if self._trial_structs is None:
            self._trial_structs = copy_structs_map(self.project.structs_map)
        self.project.structs_map = trial
        self._form_signature = None
        self._render_all(rebuild_table=True)
        self.status_label.setText(
            "Testing struct preview — unsaved; hide the editor to inspect it "
            "here, untick Testing/Discard to revert, Commit/Save to write"
        )

    def _revert_struct_preview(self) -> None:
        if self._trial_structs is None:
            return
        self.project.structs_map = self._trial_structs
        self._trial_structs = None
        self._form_signature = None
        self._render_all(rebuild_table=True)
        self._sync_struct_testing_chrome_text()
        self.status_label.setText("Struct testing preview reverted")

    def _park_struct_editor(self, dialog: StructEditorDialog) -> None:
        """Hide (not close) the editor while testing; preview stays live."""
        if not dialog.testing:
            return
        self._struct_editor_hidden = True
        dialog.hide()
        self._sync_struct_testing_chrome(dialog, True)

    def _reshow_struct_editor(
        self,
        focus_field: Optional[str] = None,
        focus_gap: Optional[int] = None,
    ) -> None:
        """Bring an existing (possibly buried/parked) editor to the front."""
        dialog = self._struct_editor
        if dialog is None:
            self.edit_struct_definition()
            return
        self._struct_editor_hidden = False
        dialog.setVisible(True)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        if focus_field:
            dialog.select_field(focus_field)
        if focus_gap is not None:
            row = dialog.add_field("", focus_gap, "u8")
            dialog.table.setCurrentCell(row, 1)
            dialog.table.scrollToItem(
                dialog.table.item(row, 1),
                dialog.table.ScrollHint.EnsureVisible,
            )
        self._sync_struct_testing_chrome(dialog, dialog.testing)

    def _on_main_testing_toggled(self, on: bool) -> None:
        if on:
            return  # main switch is display/commit-oriented; editor owns on
        dialog = self._struct_editor
        if dialog is not None and dialog.testing:
            dialog.set_testing(False)  # -> preview_cleared -> revert
        else:
            self._revert_struct_preview()

    def _commit_struct_testing(self) -> None:
        """Validate the parked trial and write it (main-window Commit)."""
        dialog = self._struct_editor
        if dialog is None or not dialog.testing:
            return
        st = dialog.validated_collect()
        if st is None:
            self._reshow_struct_editor()
            return
        if self._struct_editor is dialog:
            self._struct_editor = None
        self._struct_editor_hidden = False
        self._trial_structs = None
        if hasattr(self, "testing_bar"):
            self.testing_bar.hide()
        # _saving_header() suppresses the hot-reload our own write causes.
        self._saving_struct_header = True
        try:
            self.project.structs_map = dialog.commit_validated(st)
        except OSError as exc:
            self.status_label.setText(f"Commit failed: {exc}")
            return
        finally:
            self._saving_struct_header = False
        self._form_signature = None
        self._render_all(rebuild_table=True)
        self._sync_struct_testing_chrome_text()
        self.status_label.setText(
            f"Saved struct {dialog._struct_name} to "
            f"{Path(self._header_path).name} (.bak kept)"
        )
        dialog.preview_committed = True
        dialog._emit_closed_once()
        dialog.close()

    def _discard_struct_testing(self) -> None:
        dialog = self._struct_editor
        if dialog is not None and dialog.testing:
            dialog.set_testing(False)  # -> preview_cleared -> revert
        else:
            self._revert_struct_preview()

    def _sync_struct_testing_chrome(self, dialog: Any, on: bool) -> None:
        # form_title_lbl is re-set by every _render_form_only(); the
        # TESTING suffix is (re)applied there via _testing_struct_active.
        parked = on and self._struct_editor_hidden
        if hasattr(self, "testing_bar"):
            self.testing_bar.setVisible(parked)
            if parked:
                self.testing_chk.blockSignals(True)
                self.testing_chk.setChecked(True)
                self.testing_chk.blockSignals(False)
        if hasattr(self, "btn_edit_struct"):
            self.btn_edit_struct.setText("Testing\u2026" if on else "Edit Struct")
            self.btn_edit_struct.setToolTip(
                "Struct editor is in Testing mode \u2014 previewing unsaved changes. "
                "Hide the editor to inspect the trial record here; "
                "untick Testing (or Cancel) to revert, Save to commit."
                if on
                else "Define/rename/retype this struct's fields (writes the C header)"
            )

    def _sync_struct_testing_chrome_text(self) -> None:
        if hasattr(self, "testing_bar"):
            self.testing_bar.hide()
        if hasattr(self, "testing_chk"):
            self.testing_chk.blockSignals(True)
            self.testing_chk.setChecked(False)
            self.testing_chk.blockSignals(False)
        if hasattr(self, "btn_edit_struct"):
            self.btn_edit_struct.setText("Edit Struct")
            self.btn_edit_struct.setToolTip(
                "Define/rename/retype this struct's fields (writes the C header)"
            )

    def _on_struct_editor_closed(self, dialog: StructEditorDialog) -> None:
        self._struct_editor_hidden = False
        if self._struct_editor is dialog:
            self._struct_editor = None
        if dialog.preview_committed and dialog.accepted_structs is not None:
            # Committed Save: header already written by the dialog.
            # Drop the trial snapshot rather than reverting to it.
            self._trial_structs = None
            self.project.structs_map = dialog.accepted_structs
            self._form_signature = None
            self._render_all(rebuild_table=True)
            self.status_label.setText(
                f"Saved struct {dialog._struct_name} to "
                f"{Path(self._header_path).name} (.bak kept)"
            )
        elif self._trial_structs is not None:
            self._revert_struct_preview()
        self._sync_struct_testing_chrome_text()

    def _open_struct_editor(
        self, *, field_name: Optional[str] = None, gap_start: Optional[int] = None
    ) -> Optional[StructEditorDialog]:
        """Create and show the editor modeless; ``closed`` cleans up.

        Always modeless: with the editor open the main window must stay
        interactive (that is the whole point of Testing mode -- preview
        the trial layout, navigate records, check the datasheet). The
        dialog's ``closed`` signal is the single cleanup point (commit
        on Save, revert otherwise) regardless of how it ends. Returns
        the dialog (already shown) or None if no struct is loaded.
        Re-invoking while an editor is already open just brings it back
        to the front (it may be behind the main window, or parked while
        testing) instead of erroring.
        """
        if self._struct_editor is not None:
            self._reshow_struct_editor(focus_field=field_name, focus_gap=gap_start)
            return self._struct_editor
        st_name = self._current_struct_name()
        if not st_name or st_name not in self.project.structs_map:
            QMessageBox.information(
                self, "No struct", "No struct is loaded for the current group."
            )
            return None
        grp = self.project.groups[self.active_group_idx]
        stride = parse_int(grp["stride"]) if grp.get("stride") else None
        dialog = StructEditorDialog(
            self,
            self.project.structs_map,
            st_name,
            stride=stride,
            header_path=self._header_path,
        )
        self._connect_struct_editor(dialog)
        if field_name:
            dialog.select_field(field_name)
        if gap_start is not None:
            new_row = dialog.add_field("", gap_start, "u8")
            dialog.table.setCurrentCell(new_row, 1)
            dialog.table.scrollToItem(
                dialog.table.item(new_row, 1),
                dialog.table.ScrollHint.EnsureVisible,
            )
        dialog.setModal(False)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    def edit_struct_definition(self, field_name: Optional[str] = None) -> None:
        self._open_struct_editor(field_name=field_name)

    def _define_field_in_gap(self, start: int, end: int) -> None:
        self._open_struct_editor(gap_start=start)

    def _field_context_menu(self, kind: str, payload: Any, pos) -> None:
        """Right-click menu on a form row: inspect + copy helpers."""
        title, addr, raw = self._selected_bytes_for(kind, payload)
        menu = QMenu(self)
        act_inspect = menu.addAction(f"Inspect bytes ({title})")
        act_inspect.triggered.connect(lambda: self._show_inspector(title, addr, raw))
        target = self._pointer_target(kind, payload)
        if target is not None:
            t_title, t_addr, t_data = target
            act_target = menu.addAction(f"Inspect target… (0x{t_addr:08x})")
            act_target.triggered.connect(
                lambda: self._show_inspector(t_title, t_addr, t_data)
            )
        if kind == "raw":
            _s, _e, _lbl = payload
            act_def = menu.addAction(f"Define field in gap (+0x{_s:x})\u2026")
            act_def.triggered.connect(lambda: self._define_field_in_gap(_s, _e))
        else:
            act_editf = menu.addAction("Edit field definition\u2026")
            act_editf.triggered.connect(
                lambda: self.edit_struct_definition(payload["name"])
            )
        act_copy_val = menu.addAction("Copy pretty value")

        def _copy_val():
            # Recompute the pretty value for this row
            if kind != "field":
                self._copy_to_clipboard(raw.hex(" "), "Copied raw bytes")
                return
            grp = self.project.groups[self.active_group_idx]
            fmt_map = self.project.cfg.get("formats", {}).get(grp["struct"], {})
            f_off = int(payload["offset"])
            _sz, code = BE_TYPES[payload["type"]]
            _ea, chunk = self.project.image.get_record_bytes(grp, self.record_idx)
            rv = struct.unpack_from(f">{code}", chunk, f_off)[0] if chunk else 0
            self._copy_to_clipboard(
                self.project.image.format_field_value(
                    rv,
                    payload["type"],
                    field_rule(fmt_map, payload["name"]),
                    payload["name"],
                ),
                f"Copied {payload['name']}",
            )

        act_copy_val.triggered.connect(_copy_val)
        menu.addAction("Copy hex bytes").triggered.connect(
            lambda: self._copy_to_clipboard(raw.hex(" "), "Copied hex bytes")
        )
        menu.addAction("Copy address").triggered.connect(
            lambda: self._copy_to_clipboard(f"0x{addr:08x}", "Copied address")
        )
        menu.addAction("Copy inspector text").triggered.connect(
            lambda: self._copy_to_clipboard(
                inspect_bytes(self.project.image, title, addr, raw, self._endian),
                "Copied inspector text",
            )
        )
        menu.exec(pos)

    # -- datasheet copy ----------------------------------------------------

    def _datasheet_tsv(self, rows: List[int]) -> str:
        headers = [
            self.datasheet.horizontalHeaderItem(c).text()
            if self.datasheet.horizontalHeaderItem(c)
            else ""
            for c in range(self.datasheet.columnCount())
        ]
        lines = ["\t".join(headers)]
        for r in rows:
            cells = []
            for c in range(self.datasheet.columnCount()):
                item = self.datasheet.item(r, c)
                cells.append(item.text() if item else "")
            lines.append("\t".join(cells))
        return "\n".join(lines)

    def _copy_datasheet_row(self) -> None:
        visual = [idx.row() for idx in self.datasheet.selectionModel().selectedRows()]
        rows = [self._record_at_visual_row(v) for v in visual] or [self.record_idx]
        self._copy_to_clipboard(self._datasheet_tsv(rows), "Copied datasheet row (TSV)")

    def _copy_datasheet_all(self) -> None:
        if not self.project.groups:
            return
        grp = self.project.groups[self.active_group_idx]
        count = max(1, int(grp.get("count", 1)))
        rows = [
            record_tsv_lines(
                self.project.image, self.project.structs_map, self.project.cfg, grp, r
            )
            for r in range(count)
        ]
        header = rows[0][0] if rows else "Address"
        body = [r[1] for r in rows]
        self._copy_to_clipboard(
            "\n".join([header] + body), f"Copied all {count} records (TSV)"
        )

    def _datasheet_context_menu(self, pos) -> None:
        menu = QMenu(self)
        menu.addAction("Copy Row (TSV)").triggered.connect(self._copy_datasheet_row)
        menu.addAction("Copy All Records (TSV)").triggered.connect(
            self._copy_datasheet_all
        )
        menu.addAction("Copy Record (form TSV)").triggered.connect(
            self._copy_record_tsv
        )
        menu.exec(self.datasheet.viewport().mapToGlobal(pos))

    # -- datasheet ------------------------------------------------------
    # Rows are built once per rebuild in array order, each cell carrying
    # its record index (UserRole on col 0) and a hidden sort key. A sort
    # permutes visual rows only: _datasheet_order[visual] is the record
    # index, the vertical header shows that index, and selection/copy
    # map through it -- so a record keeps its number wherever it sorts.

    def _record_at_visual_row(self, visual: int) -> int:
        if 0 <= visual < len(self._datasheet_order):
            return self._datasheet_order[visual]
        return visual

    def _visual_row_for_record(self, record_idx: int) -> int:
        try:
            return self._datasheet_order.index(record_idx)
        except ValueError:
            return record_idx

    def _on_datasheet_header_clicked(self, column: int) -> None:
        """Header click cycles: asc -> desc -> array order (unsorted)."""
        cur = self._datasheet_sort
        if cur is None or cur[0] != column:
            self._datasheet_sort = (column, False)
        elif not cur[1]:
            self._datasheet_sort = (column, True)
        else:
            self._datasheet_sort = None
        self._apply_datasheet_sort()
        self._sync_datasheet_sort_indicator()

    def _sync_datasheet_sort_indicator(self) -> None:
        header = self.datasheet.horizontalHeader()
        if self._datasheet_sort is None:
            header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        else:
            column, descending = self._datasheet_sort
            header.setSortIndicator(
                column,
                Qt.SortOrder.DescendingOrder
                if descending
                else Qt.SortOrder.AscendingOrder,
            )

    def _apply_datasheet_sort(self) -> None:
        """Permute visual rows per _datasheet_sort, keeping indices true."""
        if not self.project.groups:
            return
        count = self.datasheet.rowCount()
        if count == 0:
            return
        # Snapshot rows in array order with their sort keys.
        by_record: Dict[int, List[Tuple[str, Any]]] = {}
        for visual in range(count):
            rec = self._record_at_visual_row(visual)
            cells = []
            for c in range(self.datasheet.columnCount()):
                item = self.datasheet.item(visual, c)
                text = item.text() if item else ""
                key = item.data(Qt.ItemDataRole.UserRole + 1) if item else None
                if key is None:
                    key = sort_key_for(text, None)
                cells.append((text, key))
            by_record[rec] = cells
        order = list(range(count))
        if self._datasheet_sort is not None:
            column, descending = self._datasheet_sort
            rows = [by_record[i] for i in order]
            sorted_rows = sort_rows(rows, column, descending)
            pos = {id(r): i for i, r in enumerate(rows)}
            order = [pos[id(r)] for r in sorted_rows]
        self._syncing_selection = True
        try:
            self._datasheet_order = order
            self.datasheet.setVerticalHeaderLabels([str(i) for i in order])
            for visual, rec in enumerate(order):
                for c, (text, key) in enumerate(by_record[rec]):
                    item = self.datasheet.item(visual, c)
                    if item is None:
                        item = QTableWidgetItem(text)
                        self.datasheet.setItem(visual, c, item)
                    else:
                        item.setText(text)
                    if c == 0:
                        item.setData(Qt.ItemDataRole.UserRole, rec)
                    item.setData(Qt.ItemDataRole.UserRole + 1, key)
            self.datasheet.selectRow(self._visual_row_for_record(self.record_idx))
        finally:
            self._syncing_selection = False

    def _render_datasheet(self, force_rebuild: bool = True) -> None:
        if not self.project.groups:
            return

        grp = self.project.groups[self.active_group_idx]
        count = max(1, int(grp.get("count", 1)))

        self._syncing_selection = True
        try:
            if force_rebuild:
                self._datasheet_sort = None
                self._sync_datasheet_sort_indicator()
                st_name = grp["struct"]
                st_def = self.project.structs_map.get(
                    st_name,
                    {"name": st_name, "size": parse_int(grp["stride"]), "fields": []},
                )
                fmt_map = self.project.cfg.get("formats", {}).get(st_name, {})
                stride = parse_int(grp["stride"])
                entries = build_entries(st_def, stride, self.act_show_raw.isChecked())

                headers: List[str] = ["Address"]
                for kind, payload in entries:
                    if kind == "raw":
                        headers.append(payload[2])
                    else:
                        headers.append(field_label(fmt_map, payload["name"]))

                self.datasheet.setColumnCount(len(headers))
                self.datasheet.setRowCount(count)
                self.datasheet.setHorizontalHeaderLabels(headers)
                self._datasheet_order = list(range(count))
                # Vertical header is the (zero-based) array index — C-style.

                for r_idx in range(count):
                    elem_addr, chunk = self.project.image.get_record_bytes(grp, r_idx)
                    row_vals: List[str] = [f"0x{elem_addr:08x}"]
                    raw_keys: List[Any] = [elem_addr]

                    if chunk is None:
                        row_vals.extend(["<oob>"] * len(entries))
                        raw_keys.extend([None] * len(entries))
                    else:
                        for kind, payload in entries:
                            if kind == "raw":
                                s_o, e_o, _ = payload
                                blob = bytes(chunk[s_o:e_o])
                                row_vals.append(blob.hex(" "))
                                raw_keys.append(blob)
                            else:
                                f_off = int(payload["offset"])
                                f_type = payload["type"]
                                f_name = payload["name"]
                                fsize, code = BE_TYPES[f_type]
                                if f_off + fsize > len(chunk):
                                    row_vals.append("<oob>")
                                    raw_keys.append(None)
                                else:
                                    raw_val = struct.unpack_from(
                                        f">{code}", chunk, f_off
                                    )[0]
                                    rule = field_rule(fmt_map, f_name)
                                    display = self.project.image.format_field_value(
                                        raw_val, f_type, rule, f_name
                                    )
                                    row_vals.append(display)
                                    # Pointer fields whose display is a
                                    # dereferenced string (first_name ->
                                    # str16be) must sort by that string,
                                    # not by the raw pointer address.
                                    raw_keys.append(
                                        self.project.image.sort_key_value(
                                            raw_val, f_type, rule, f_name, display
                                        )
                                    )

                    for c_idx, text in enumerate(row_vals):
                        item = QTableWidgetItem(text)
                        if entries and c_idx >= 1 and entries[c_idx - 1][0] == "raw":
                            item.setForeground(Qt.GlobalColor.gray)
                        if c_idx == 0:
                            item.setData(Qt.ItemDataRole.UserRole, r_idx)
                        item.setData(
                            Qt.ItemDataRole.UserRole + 1,
                            sort_key_for(text, raw_keys[c_idx]),
                        )
                        self.datasheet.setItem(r_idx, c_idx, item)

                self._apply_datasheet_sort()

            self.datasheet.selectRow(self._visual_row_for_record(self.record_idx))
        finally:
            self._syncing_selection = False

    def _update_nav_controls(self) -> None:
        if not self.project.groups:
            return
        count = max(1, int(self.project.groups[self.active_group_idx].get("count", 1)))
        self.record_jump_edit.setText(str(self.record_idx))
        self.record_counter_lbl.setText(f"Record {self.record_idx} of {count - 1}")
        self.btn_first.setEnabled(self.record_idx > 0)
        self.btn_prev.setEnabled(self.record_idx > 0)
        self.btn_next.setEnabled(self.record_idx < count - 1)
        self.btn_last.setEnabled(self.record_idx < count - 1)

    def _render_all(self, rebuild_table: bool = True) -> None:
        self._render_form_only()
        self._render_datasheet(force_rebuild=rebuild_table)
        self._update_nav_controls()

    def apply_mem_base(self) -> None:
        """Prompt for the memory base (Memory menu; macOS has no room
        for a persistent text field in the native menu bar)."""
        text, ok = QInputDialog.getText(
            self,
            "Memory Base",
            "Base address (hex ok):",
            text=f"0x{self.project.mem_base:08x}",
        )
        if not ok:
            return
        try:
            base = parse_hex_int(text)
        except ValueError as exc:
            QMessageBox.critical(self, "Invalid Mem Base", str(exc))
            return
        self.project.mem_base = base
        self.project.image.mem_base = base
        self._update_mem_base_action()
        self._render_all(rebuild_table=True)

    def load_structs_json(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self, "Select Ghidra Structs JSON", "", "JSON (*.json);;All (*)"
        )
        if not path_str:
            return
        data = json.loads(Path(path_str).read_text())
        if (
            isinstance(data, dict)
            and "structs" in data
            and isinstance(data["structs"], list)
        ):
            self.project.structs_map = {
                item["name"]: item for item in data["structs"] if "name" in item
            }
        elif isinstance(data, dict):
            self.project.structs_map = data
        self.status_label.setText(f"Loaded structs: {Path(path_str).name}")
        self._render_all(rebuild_table=True)

    def load_c_header(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self, "Select Ghidra C Header", "", "C Header (*.h *.c *.txt);;All (*)"
        )
        if not path_str:
            return
        parsed = parse_c_header(Path(path_str).read_text())
        if not parsed:
            self.status_label.setText(f"No structs found in {Path(path_str).name}")
            return
        self._header_path = Path(path_str)
        self.project.structs_map = {
            item["name"]: item for item in parsed if "name" in item
        }
        self.status_label.setText(
            f"Loaded {len(self.project.structs_map)} structs from {Path(path_str).name}"
        )
        self._render_all(rebuild_table=True)

    def export_c_header(self) -> None:
        """Write loaded structs as a Ghidra-parseable C header.

        Import it in Ghidra via File > Parse C Source... (or Data
        Type Manager > Import > C Header), edit the types there,
        then re-export (Copy as C) back over data/Player.h -- the
        app hot-reloads it. Suggeting that path as the default
        filename keeps the round-trip a two-click affair.
        """
        if not self.project.structs_map:
            self.status_label.setText("No structs loaded to export")
            return
        default = str(DEFAULT_STRUCT_HEADER)
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Export C Header for Ghidra",
            default,
            "C Header (*.h);;All (*)",
        )
        if not path_str:
            return
        Path(path_str).write_text(structs_map_to_c_header(self.project.structs_map))
        self.status_label.setText(
            f"Exported {len(self.project.structs_map)} structs to "
            f"{Path(path_str).name} -- Ghidra: File > Parse C Source..."
        )

    def _project_boilerplate(self) -> str:
        """Template for a fresh project.json: the shipped example if
        present (kept in sync with the schema), else a minimal config."""
        example = DATA_DIR / "project.example.json"
        if example.exists():
            return example.read_text()
        cfg = {
            "mem_base": "0x80000000",
            "dump_path": "/absolute/path/to/your/mem1_dump.raw",
            "groups": [
                {
                    "category": "Player Arrays",
                    "title": "Array<Player>[53] @ 0x8047B7A4",
                    "struct": "Player",
                    "base_addr": "0x8047B7A4",
                    "count": 53,
                    "stride": "0x54",
                }
            ],
            "formats": {},
        }
        return json.dumps(cfg, indent=2) + "\n"

    def ensure_project_json(self) -> bool:
        """Create data/project.json from boilerplate if it doesn't exist.

        Returns True if the file exists afterwards. Asks first when
        creating; never overwrites an existing file. The new file is
        picked up by the hot-reload watcher (re-armed here, since the
        watcher only watches files that existed at setup).
        """
        path = Path(DEFAULT_PROJECT)
        if path.exists():
            return True
        answer = QMessageBox.question(
            self,
            "Create project.json?",
            f"No project config at:\n{path}\n\n"
            "Create one from the boilerplate template? You can point "
            "dump_path at your dump and edit groups/formats from there.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self._project_boilerplate())
        self._refresh_watched_files()
        self.status_label.setText(f"Created project.json: {path.name}")
        return True

    def open_project_json(self) -> None:
        """Open data/project.json in the default editor.

        Saving it in the editor hot-reloads the app (the file is
        watched), so edits apply without restarting. Creates the
        boilerplate first if none exists yet.
        """
        if not self.ensure_project_json():
            return
        path = Path(DEFAULT_PROJECT)
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.warning(
                self,
                "Could not open editor",
                f"No application is associated with .json files, or "
                f"opening failed for:\n{path}",
            )
            return
        self._refresh_watched_files()
        self.status_label.setText(f"Editing {path.name} (hot-reloads on save)")

    def new_project_json(self) -> None:
        """Create a fresh project.json, then open it for editing."""
        path = Path(DEFAULT_PROJECT)
        if path.exists():
            answer = QMessageBox.question(
                self,
                "project.json exists",
                f"{path} already exists.\n\n"
                "Overwrite it with the boilerplate template?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                self.open_project_json()
                return
            path.write_text(self._project_boilerplate())
            self._refresh_watched_files()
            self._schedule_reload()
            self.status_label.setText(f"Reset project.json: {path.name}")
            return
        self.ensure_project_json()
        self.open_project_json()

    def load_project_json(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self, "Select Project Config JSON", "", "JSON (*.json);;All (*)"
        )
        if not path_str:
            return
        self.project.cfg = json.loads(Path(path_str).read_text())
        if "mem_base" in self.project.cfg:
            self.project.mem_base = parse_int(self.project.cfg["mem_base"])
            self.project.image.mem_base = self.project.mem_base
            self._update_mem_base_action()
        groups = self.project.cfg.get("groups")
        if isinstance(groups, list) and groups:
            self.project.groups = groups
            self._populate_sidebar()
            self._select_group(0, record_idx=0)
        else:
            self._render_all(rebuild_table=True)
        self.status_label.setText(f"Loaded project config: {Path(path_str).name}")

    def load_dump_file(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self, "Select RAM Dump", "", "Dump (*.raw *.bin *.dmp);;All (*)"
        )
        if not path_str:
            return
        data = Path(path_str).read_bytes()
        self.project.image = type(self.project.image)(data, self.project.mem_base)
        self.project.dump_path = Path(path_str)
        self.project.dump_source = str(Path(path_str))
        self.status_label.setText(
            f"Loaded dump: {Path(path_str).name} ({len(data)} bytes)"
        )
        self._render_all(rebuild_table=True)
