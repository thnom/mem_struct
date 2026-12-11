import json
import re
import struct
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

DATA_DIR = Path(__file__).resolve().parent / "data"
DEFAULT_STRUCT_HEADER = DATA_DIR / "Player.h"
DEFAULT_PROJECT = DATA_DIR / "project.json"
DEFAULT_DUMP = DATA_DIR / "demo.raw"
DEFAULT_MEM_BASE = 0x80000000

from PySide6.QtCore import QFileSystemWatcher, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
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

BE_TYPES: Dict[str, Tuple[int, str]] = {
    "u8": (1, "B"),
    "i8": (1, "b"),
    "u16": (2, "H"),
    "i16": (2, "h"),
    "u32": (4, "I"),
    "i32": (4, "i"),
    "u64": (8, "Q"),
    "i64": (8, "q"),
    "f32": (4, "f"),
    "f64": (8, "d"),
    "ptr": (4, "I"),
    "ptr64": (8, "Q"),
}

# Ghidra C type -> app type mapping
GHIDRA_TYPE_MAP: Dict[str, str] = {
    # GameCube / 32-bit target: Ghidra `pointer` is 4 bytes. Verified
    # against mem1 dump: 0x54 stride, first_name @0x10, surname @0x14.
    # (For a 64-bit target this would be "ptr64" / 0x58.)
    "pointer": "ptr",
    "byte": "u8",
    "ubyte": "u8",
    "char": "u8",
    "short": "i16",
    "ushort": "u16",
    "int": "i32",
    "uint": "u32",
    "long": "i64",
    "ulong": "u64",
    "float": "f32",
    "double": "f64",
    "undefined": "undefined",  # padding — skipped during parse
}


def parse_hex_int(text: str) -> int:
    s = text.strip().lower()
    if s.startswith("0x"):
        return int(s, 16)
    return int(s, 16)


def parse_int(value: Any) -> int:
    """Parse an int from JSON-ish data: number, decimal string, or "0x…" string.

    JSON numbers are decimal-only, so addresses in project.json are written
    as hex strings ("0x80000000") for readability; plain ints still work.
    """
    if isinstance(value, int):
        return value
    s = str(value).strip()
    if s.lower().startswith("0x"):
        return int(s, 16)
    return int(s, 10)


def parse_c_header(text: str) -> List[Dict[str, Any]]:
    """Parse Ghidra-exported C header struct definitions.

    Handles the Ghidra output format like:

        typedef struct Player Player, *PPlayer;

        struct Player {
            pointer college;
            undefined field1_0x4;
            byte weight_above_150_lbs;
            ...
            pointer p_history;
        };

    `undefined` fields (Ghidra padding) are skipped — they become raw gaps
    in the UI due to offset jumps. Offsets are taken from field-name
    suffixes when present (e.g. ``field1_0x4``), otherwise computed
    sequentially from known field sizes.
    """
    structs: List[Dict[str, Any]] = []

    # Match: struct Name { body };
    struct_re = re.compile(r"struct\s+(\w+)\s*\{(.*?)\};", re.DOTALL)

    for match in struct_re.finditer(text):
        name = match.group(1)
        body = match.group(2)
        fields: List[Dict[str, Any]] = []
        cursor = 0

        for raw_line in body.split(";"):
            line = raw_line.strip()
            if not line:
                continue
            # Strip inline comments
            line = re.sub(r"//.*", "", line).strip()
            if not line:
                continue
            # Strip array dimensions like [10]
            line = re.sub(r"\s*\[\s*\d+\s*\]", "", line)
            # Match: type name
            fm = re.match(r"(\w+(?:\s*\*)?)\s+(\w+)", line)
            if not fm:
                continue
            c_type = fm.group(1).strip().replace("*", "").strip()
            field_name = fm.group(2)

            app_type = GHIDRA_TYPE_MAP.get(c_type)

            if app_type is None or app_type == "undefined":
                # Padding / unknown tag — advance 1 byte, skip field
                cursor += 1
                continue

            if app_type not in BE_TYPES:
                cursor += 1
                continue

            size, _code = BE_TYPES[app_type]

            # Prefer explicit offset from field name suffix (e.g. field1_0x4)
            off_hint = re.search(r"_0x([0-9a-fA-F]+)$", field_name)
            offset = int(off_hint.group(1), 16) if off_hint else cursor

            fields.append({
                "name": field_name,
                "offset": offset,
                "type": app_type,
            })
            cursor = offset + size

        structs.append({
            "name": name,
            "size": cursor,
            "fields": fields,
        })

    return structs


def humanize_label(name: str) -> str:
    """Turn a C field name into a display label.

    Handles snake_case, camelCase, PascalCase, acronyms and digits:

        first_name             -> First name
        firstName / FirstName  -> First name
        weight_above_150_lbs   -> Weight above 150 lbs
        college                -> College
        p_history              -> P history
        nflTeam                -> Nfl team  (acronyms after the first word are kept)
    """
    # Split on underscores/hyphens, then camel-case boundaries within each part.
    # `0xNN` suffixes (Ghidra auto-names) stay intact as one token.
    tokens: List[str] = []
    for part in re.split(r"[_\-\s]+", name.strip()):
        if not part:
            continue
        if re.fullmatch(r"0[xX][0-9a-fA-F]+", part):
            tokens.append(part.lower())
            continue
        tokens.extend(re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+", part))
    if not tokens:
        return name

    words: List[str] = []
    for i, tok in enumerate(tokens):
        if tok.isupper() and len(tok) > 1 and tok.isalpha():
            words.append(tok)  # preserve acronyms (e.g. NFL)
        elif i == 0:
            words.append(tok[:1].upper() + tok[1:].lower())
        else:
            words.append(tok.lower())
    return " ".join(words)


def _field_rule(fmt_map: Dict[str, Any], f_name: str) -> Dict[str, Any]:
    """Normalise a per-field format override: {"fmt": ..., "label": ...} or a bare fmt string."""
    rule = fmt_map.get(f_name, {})
    if isinstance(rule, str):
        return {"fmt": rule}
    return rule if isinstance(rule, dict) else {}


def _field_label(fmt_map: Dict[str, Any], f_name: str) -> str:
    """Explicit label override wins; otherwise derive one from the C name."""
    return _field_rule(fmt_map, f_name).get("label") or humanize_label(f_name)


# Format names that mean "treat this field as a pointer and show the string
# it points at in the dump" (resolved against mem_base at render time).
DEREF_FORMATS = {"str", "ascii", "str16", "str16be", "str16le", "utf16be", "utf16le"}


def default_fmt_for_type(field_type: str) -> str:
    """Sensible display format derived solely from the field type.

    This is what makes per-field `formats` in project.json unnecessary in
    the common case — they remain an override mechanism only (e.g. to give
    a field a nicer label than its C name).
    """
    if field_type in ("f32", "f64"):
        return "float"
    if field_type in ("ptr", "ptr64"):
        return "ptr"
    if field_type in ("u8", "i8"):
        return "dec"
    return "hex"


def derived_value(raw_val: Any, kind: str) -> Optional[str]:
    """Render an alternate/derived view of a numeric value, for the
    `"also": [...]` annotation list in a field's format rule.

    Kinds:
      "feet_inches"  -- total inches -> 6'2"
      "hex" / "dec"  -- the other numeric base
    Returns None for unknown kinds / non-numeric input (annotation skipped).
    """
    try:
        n = float(raw_val)  # bytes/ints/floats coming from struct.unpack
    except (TypeError, ValueError):
        return None
    if kind == "feet_inches":
        total = int(round(n))
        ft, inch = divmod(total, 12)
        return f"{ft}'{inch}\""
    if kind == "hex":
        return f"0x{int(n):x}"
    if kind == "dec":
        return str(int(n)) if float(n).is_integer() else str(n)
    return None


def format_value(raw_val: Any, field_type: str, fmt: Optional[str]) -> str:
    chosen_fmt = fmt if fmt else default_fmt_for_type(field_type)
    if field_type == "f32":
        if chosen_fmt == "float":
            return f"{raw_val:.4f}"
        bits = struct.unpack(">I", struct.pack(">f", raw_val))[0]
        return f"0x{bits:08x}"
    if field_type == "f64":
        if chosen_fmt == "float":
            return f"{raw_val:.4f}"
        bits = struct.unpack(">Q", struct.pack(">d", raw_val))[0]
        return f"0x{bits:016x}"
    if chosen_fmt == "dec":
        return str(raw_val)
    if field_type in ("ptr", "ptr64"):
        if chosen_fmt == "ptr":
            if raw_val == 0:
                return "NULL"
            width = BE_TYPES[field_type][0] * 2
            return f"0x{raw_val:0{width}x}"
        # fall through to generic hex below
    width = BE_TYPES[field_type][0] * 2
    return f"0x{raw_val:0{width}x}"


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
        self._syncing_selection: bool = False
        self._form_signature: Optional[Tuple[Any, ...]] = None
        self._form_rows: List[Tuple[str, Any, QPushButton]] = []
        self._connected_buttons: set = set()

        self._load_defaults()

        self._build_ui()
        self._populate_sidebar()
        self._select_group(0, record_idx=0)
        self._setup_hot_reload()

    # -- default loading / hot reload ------------------------------------

    def _load_defaults(self) -> None:
        """(Re)load project.json + the dump it points at + Player.h.

        `dump_path` in project.json (absolute) wins over data/demo.raw —
        lets a 24 MiB mem1 dump stay in the decomp repo, not be copied here.
        Structs come from the C header (single source of truth — no
        generated JSON copy to drift). Used at startup and by hot-reload.
        """
        if DEFAULT_PROJECT.exists():
            cfg = json.loads(DEFAULT_PROJECT.read_text())
            self.mem_base = parse_int(cfg.get("mem_base", DEFAULT_MEM_BASE))
        else:
            self.mem_base = DEFAULT_MEM_BASE
            cfg = {"groups": [], "formats": {}, "mem_base": self.mem_base}
        self.project_cfg = cfg
        self.groups: List[Dict[str, Any]] = cfg.get("groups", [])

        dump_path = Path(cfg["dump_path"]).expanduser() if cfg.get("dump_path") else DEFAULT_DUMP
        self._dump_path = dump_path
        if dump_path.exists():
            self.dump_bytes = dump_path.read_bytes()
            self._dump_source = str(dump_path)
        else:
            self.dump_bytes = bytearray(0x1000)
            self._dump_source = f"(missing: {dump_path}; empty fallback)"

        self.structs_map: Dict[str, Any] = {}
        if DEFAULT_STRUCT_HEADER.exists():
            parsed = parse_c_header(DEFAULT_STRUCT_HEADER.read_text())
            self.structs_map = {item["name"]: item for item in parsed if "name" in item}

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
        dump = getattr(self, "_dump_path", None)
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

    def _schedule_reload(self) -> None:
        # Editors often save non-atomically / emit several events; debounce.
        self._reload_timer.start()

    def _hot_reload(self) -> None:
        """Reload defaults from disk, preserving the current selection if possible."""
        prev_group, prev_record = self.active_group_idx, self.record_idx
        prev_title = None
        if self.groups and 0 <= prev_group < len(self.groups):
            prev_title = self.groups[prev_group].get("title")
        try:
            self._load_defaults()
        except Exception as exc:  # e.g. half-written JSON during save
            self.status_label.setText(f"Hot-reload failed: {exc}")
            self._reload_timer.start()  # retry once the save settles
            return

        self._refresh_watched_files()
        self._form_signature = None  # force form rows to rebuild with new labels/fmts
        if hasattr(self, "mem_base_edit"):
            self.mem_base_edit.setText(f"0x{self.mem_base:08x}")

        # Restore selection: prefer the same group title, else same index.
        self._populate_sidebar()
        restored = False
        if prev_title is not None:
            for i, g in enumerate(self.groups):
                if g.get("title") == prev_title:
                    self._select_group(i, record_idx=prev_record)
                    restored = True
                    break
        if not restored and self.groups:
            self._select_group(
                max(0, min(prev_group, len(self.groups) - 1)), record_idx=prev_record
            )
        elif not self.groups:
            self._render_all(rebuild_table=True)
        self.status_label.setText(
            f"Reloaded {Path(DEFAULT_PROJECT).name} + {Path(self._dump_source).name}"
            if Path(self._dump_source).exists()
            else f"Reloaded project ({self._dump_source})"
        )

    def _read_cstring(self, addr: int, fmt: str, max_len: int = 64) -> Optional[str]:
        """Read a NUL-terminated string at `addr` (virtual) from the dump.

        fmt: "str"/"ascii" (bytes), "str16be"/"utf16be", "str16le"/"utf16le",
        or a bare "str16" (defaults to big-endian — matches this BE dump).
        Returns None if the address is outside the dump.
        """
        offset = addr - self.mem_base
        if offset < 0 or offset >= len(self.dump_bytes):
            return None
        raw = bytes(self.dump_bytes[offset : offset + max_len * 2])

        if fmt in ("str16", "str16be", "utf16be"):
            units = struct.unpack(f">{len(raw) // 2}H", raw[: len(raw) - (len(raw) % 2)])
            chars: List[str] = []
            for u in units:
                if u == 0:
                    break
                chars.append(chr(u) if 32 <= u < 127 else "�")
            return "".join(chars)
        if fmt in ("str16le", "utf16le"):
            units = struct.unpack(f"<{len(raw) // 2}H", raw[: len(raw) - (len(raw) % 2)])
            chars = []
            for u in units:
                if u == 0:
                    break
                chars.append(chr(u) if 32 <= u < 127 else "�")
            return "".join(chars)

        # ASCII / Latin-1 up to the NUL terminator
        end = raw.find(b"\x00")
        if end >= 0:
            raw = raw[:end]
        return raw.decode("latin-1")


    def _deref_chain(self, ptr: int, offsets: List[int]) -> Optional[int]:
        """Follow a pointer chain: for each offset, read the BE u32 pointer
        stored at (current + offset). Offsets may be ints or "0x…" strings.
        Returns the final address, or None if any hop leaves the dump."""
        cur = ptr
        for off in offsets or []:
            o = cur - self.mem_base + parse_int(off)
            if o < 0 or o + 4 > len(self.dump_bytes):
                return None
            cur = struct.unpack_from(">I", self.dump_bytes, o)[0]
        return cur

    def _format_field_value(self, raw_val: Any, f_type: str, rule: Dict[str, Any]) -> str:
        """Format a field value, dereferencing pointers when the fmt asks for it.

        Formats may also be a dict with pointer-specific detail, e.g.
        {"fmt": "str16be", "max_len": 32, "deref": [0]} — extra keys are
        simply ignored by format_value() for non-pointer types.

        "deref": [offsets…] follows pointer→pointer hops first. E.g. Player.
        college points into a string-table entry whose +0x00 word is the
        name string pointer: {"fmt": "str16be", "deref": [0]}.

        "base_value": N adds N to numeric values before formatting, for
        offset-encoded fields the game stores relative to a base — e.g.
        Player.weight_above_150_lbs stores (weight - 150), so stored 25
        displays as 175 with {"base_value": 150}. A negative base works too.

        "also": ["feet_inches", ...] appends derived annotations *after*
        the primary value instead of replacing it — e.g. height_inches
        (74) with {"fmt": "dec", "also": ["feet_inches"]} shows 74 (6'2").
        """
        fmt = rule.get("fmt")
        deref = rule.get("deref") or []
        also = rule.get("also") or []
        if isinstance(also, str):
            also = [also]
        base = rule.get("base_value")
        if base is not None and f_type not in ("ptr", "ptr64") and fmt not in DEREF_FORMATS:
            try:
                raw_val = raw_val + parse_int(base)  # type: ignore[operator]
            except (TypeError, ValueError):
                pass  # non-numeric base_value — ignore rather than crash the view
        if f_type in ("ptr", "ptr64") and (fmt in DEREF_FORMATS or fmt == "ptr" or deref):
            ptr = int(raw_val)
            width = BE_TYPES[f_type][0] * 2
            if ptr == 0:
                return "NULL"
            target = self._deref_chain(ptr, deref) if deref else ptr
            if target is None:
                return f"0x{ptr:0{width}x} <oob>"
            if fmt in DEREF_FORMATS:
                text = self._read_cstring(target, fmt, int(rule.get("max_len", 64)))
                if text is None:
                    return f"0x{target:0{width}x} <oob>"
                return text if text else f"0x{target:0{width}x} <empty>"
            # fmt == "ptr" with a deref chain: show just the final pointer
            return "NULL" if target == 0 else f"0x{target:0{width}x}"
        primary = format_value(raw_val, f_type, fmt)
        extras = [d for d in (derived_value(raw_val, k) for k in also) if d]
        return f"{primary} ({', '.join(extras)})" if extras else primary


    def _build_ui(self) -> None:
        root = QWidget()
        root.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setCentralWidget(root)
        main_layout = QVBoxLayout(root)
        # Larger, more legible default font for the whole window
        app_font = self.font()
        app_font.setPointSize(11)
        self.setFont(app_font)

        # Top file / dump bar
        top_bar = QHBoxLayout()
        btn_structs = QPushButton("Load Structs JSON...")
        btn_structs.clicked.connect(self.load_structs_json)
        btn_c_header = QPushButton("Load C Header...")
        btn_c_header.clicked.connect(self.load_c_header)
        btn_cfg = QPushButton("Load Project JSON...")
        btn_cfg.clicked.connect(self.load_project_json)
        btn_reload = QPushButton("Reload Defaults")
        btn_reload.clicked.connect(self._hot_reload)
        btn_dump = QPushButton("Load RAM Dump...")
        btn_dump.clicked.connect(self.load_dump_file)

        self.mem_base_edit = QLineEdit(f"0x{self.mem_base:08x}")
        self.mem_base_edit.setFixedWidth(105)
        btn_apply_base = QPushButton("Set Mem Base")
        btn_apply_base.clicked.connect(self.apply_mem_base)

        self.show_raw_chk = QCheckBox("Show Unset/Raw Gaps")
        self.show_raw_chk.setChecked(True)
        self.show_raw_chk.stateChanged.connect(lambda _state: self._render_all(rebuild_table=True))

        self.show_hex_chk = QCheckBox("Hex view")
        self.show_hex_chk.setChecked(False)
        self.show_hex_chk.setToolTip("Pretty values (dereferenced strings, feet/inches…) by default; tick to show raw field bytes instead")
        self.show_hex_chk.stateChanged.connect(lambda _state: self._render_form_only())

        self.status_label = QLabel(f"{Path(self._dump_source).name} ({len(self.dump_bytes)} bytes)")
        self.status_label.setStyleSheet("color: #8b949e;")
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.status_label.setToolTip(f"{self._dump_source}\nEditing project.json / Player.h reloads automatically")

        top_bar.addWidget(btn_structs)
        top_bar.addWidget(btn_c_header)
        top_bar.addWidget(btn_cfg)
        top_bar.addWidget(btn_reload)
        top_bar.addWidget(btn_dump)
        top_bar.addWidget(QLabel("Mem Base:"))
        top_bar.addWidget(self.mem_base_edit)
        top_bar.addWidget(btn_apply_base)
        top_bar.addWidget(self.show_raw_chk)
        top_bar.addWidget(self.show_hex_chk)
        top_bar.addWidget(self.status_label, stretch=1)
        main_layout.addLayout(top_bar)

        # Horizontal split: Left Sidebar | Right (Access Form + Datasheet)
        h_split = QSplitter(Qt.Orientation.Horizontal)
        h_split.setChildrenCollapsible(False)
        h_split.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        main_layout.addWidget(h_split, stretch=1)

        # Left Sidebar: Grouped Address Tree
        sidebar_box = QGroupBox("Memory Groups")
        sidebar_layout = QVBoxLayout(sidebar_box)
        self.sidebar_tree = QTreeWidget()
        self.sidebar_tree.setHeaderHidden(True)
        self.sidebar_tree.itemClicked.connect(self._on_sidebar_item_clicked)
        sidebar_layout.addWidget(self.sidebar_tree)
        h_split.addWidget(sidebar_box)

        # Right vertical split: Top Access Form | Bottom Datasheet Table
        v_split = QSplitter(Qt.Orientation.Vertical)
        v_split.setChildrenCollapsible(False)
        v_split.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        h_split.addWidget(v_split)
        h_split.setSizes([270, 1100])

        # --- Access-style Form Panel ---
        form_container = QWidget()
        form_outer = QVBoxLayout(form_container)
        form_outer.setContentsMargins(0, 0, 0, 0)

        header_card = QFrame()
        header_card.setFrameShape(QFrame.Shape.StyledPanel)
        header_layout = QVBoxLayout(header_card)

        title_row = QHBoxLayout()
        self.form_title_lbl = QLabel("Form View")
        self.form_title_lbl.setStyleSheet("font-size: 15px; font-weight: bold;")
        self.form_addr_lbl = QLabel("0x00000000")
        self.form_addr_lbl.setStyleSheet("font-family: monospace; color: #58a6ff;")
        title_row.addWidget(self.form_title_lbl)
        title_row.addWidget(self.form_addr_lbl)
        title_row.addStretch()
        header_layout.addLayout(title_row)

        self.record_raw_lbl = QLabel("Record Bytes: ")
        self.record_raw_lbl.setStyleSheet("font-family: monospace; font-size: 12px;")
        self.record_raw_lbl.setWordWrap(True)
        header_layout.addWidget(self.record_raw_lbl)

        self.field_hex_focus_lbl = QLabel("Selected Field Hex: (click any field row below)")
        self.field_hex_focus_lbl.setStyleSheet("font-family: monospace; font-size: 12px; color: #7ee787;")
        header_layout.addWidget(self.field_hex_focus_lbl)

        # Byte inspector for raw/unset gaps (and any clicked field):
        # offsets, hex, ASCII and typed views of the selected bytes.
        self.inspect_lbl = QLabel("Inspector: click a field or a raw/unset row to explore its bytes")
        self.inspect_lbl.setStyleSheet("font-family: monospace; font-size: 11px; color: #d6e4f0;")
        self.inspect_lbl.setWordWrap(True)
        self.inspect_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        header_layout.addWidget(self.inspect_lbl)

        insp_bar = QHBoxLayout()
        self.btn_copy_inspect = QPushButton("Copy Inspector Text")
        self.btn_copy_inspect.clicked.connect(
            lambda: self._copy_to_clipboard(self.inspect_lbl.text(), "Inspector text copied")
        )
        self.btn_copy_record = QPushButton("Copy Record (TSV)")
        self.btn_copy_record.clicked.connect(self._copy_record_tsv)
        insp_bar.addWidget(self.btn_copy_inspect)
        insp_bar.addWidget(self.btn_copy_record)
        insp_bar.addStretch()
        header_layout.addLayout(insp_bar)

        form_outer.addWidget(header_card)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.fields_widget = QWidget()
        self.fields_form_layout = QFormLayout(self.fields_widget)
        scroll.setWidget(self.fields_widget)
        form_outer.addWidget(scroll, stretch=1)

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

        v_split.addWidget(form_container)

        # --- Synchronized Datasheet / Table Panel ---
        table_box = QGroupBox("Datasheet View (Synced)")
        table_layout = QVBoxLayout(table_box)
        self.datasheet = QTableWidget()
        self.datasheet.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.datasheet.verticalHeader().setDefaultSectionSize(26)
        self.datasheet.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.datasheet.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.datasheet.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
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

    def _populate_sidebar(self) -> None:
        self.sidebar_tree.clear()
        categories: Dict[str, QTreeWidgetItem] = {}

        for idx, grp in enumerate(self.groups):
            cat_name = grp.get("category", "Entries")
            if cat_name not in categories:
                parent_item = QTreeWidgetItem([cat_name])
                parent_item.setFlags(parent_item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
                self.sidebar_tree.addTopLevelItem(parent_item)
                categories[cat_name] = parent_item

            child = QTreeWidgetItem([grp["title"]])
            child.setData(0, Qt.ItemDataRole.UserRole, idx)
            categories[cat_name].addChild(child)

        self.sidebar_tree.expandAll()

    def _select_group(self, group_idx: int, record_idx: int = 0) -> None:
        if not self.groups:
            return
        self.active_group_idx = max(0, min(group_idx, len(self.groups) - 1))
        grp = self.groups[self.active_group_idx]
        count = max(1, int(grp.get("count", 1)))
        self.record_idx = max(0, min(record_idx, count - 1))
        self.selected_field_name = None

        for i in range(self.sidebar_tree.topLevelItemCount()):
            parent = self.sidebar_tree.topLevelItem(i)
            for j in range(parent.childCount()):
                child = parent.child(j)
                if child.data(0, Qt.ItemDataRole.UserRole) == self.active_group_idx:
                    self.sidebar_tree.setCurrentItem(child)

        self._render_all(rebuild_table=True)

    def _go_to_record(self, target_idx: int) -> None:
        if not self.groups:
            return
        count = max(1, int(self.groups[self.active_group_idx].get("count", 1)))
        self.record_idx = max(0, min(target_idx, count - 1))
        self._render_all(rebuild_table=False)

    def _go_to_last_record(self) -> None:
        if not self.groups:
            return
        count = max(1, int(self.groups[self.active_group_idx].get("count", 1)))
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
        row_idx = selected_rows[0].row()
        if row_idx != self.record_idx:
            self.record_idx = row_idx
            self._render_form_only()
            self._update_nav_controls()

    def _get_record_bytes(self, grp: Dict[str, Any], rec_idx: int) -> Tuple[int, Optional[bytes]]:
        base_addr = parse_int(grp["base_addr"])
        stride = parse_int(grp["stride"])
        elem_addr = base_addr + rec_idx * stride
        offset = elem_addr - self.mem_base
        if offset < 0 or offset + stride > len(self.dump_bytes):
            return elem_addr, None
        return elem_addr, self.dump_bytes[offset : offset + stride]

    def _build_entries(self, st_def: Dict[str, Any], fmt_map: Dict[str, Any], stride: int) -> List[Tuple[str, Any]]:
        """Return ordered entries: ('raw', (start, end, label)) or ('field', field_dict)."""
        fields = sorted(st_def.get("fields", []), key=lambda f: int(f["offset"]))
        entries: List[Tuple[str, Any]] = []
        cursor = 0
        show_raw = self.show_raw_chk.isChecked()

        for f in fields:
            f_off = int(f["offset"])
            f_type = f["type"]
            size, _ = BE_TYPES[f_type]
            if show_raw and f_off > cursor:
                entries.append(("raw", (cursor, f_off, f"Unset +0x{cursor:02x}..0x{f_off:02x}")))
            entries.append(("field", f))
            cursor = max(cursor, f_off + size)

        if show_raw and cursor < stride:
            entries.append(("raw", (cursor, stride, f"Unset +0x{cursor:02x}..0x{stride:02x}")))

        return entries

    def _ensure_form_rows(self, st_def: Dict[str, Any], fmt_map: Dict[str, Any], stride: int) -> None:
        signature = (
            st_def.get("name", ""),
            stride,
            self.show_raw_chk.isChecked(),
            tuple((f["name"], int(f["offset"]), f["type"]) for f in st_def.get("fields", [])),
        )
        if self._form_signature == signature and self._form_rows:
            return

        # Rows are being rebuilt — clear connected-buttons tracking
        self._connected_buttons.clear()

        self._form_signature = signature
        while self.fields_form_layout.count():
            item = self.fields_form_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        self._form_rows = []
        entries = self._build_entries(st_def, fmt_map, stride)

        for kind, payload in entries:
            if kind == "raw":
                _, _, label = payload
                lbl_widget = QLabel(label)
                btn = QPushButton("")
                btn.setFixedHeight(34)
                btn.setStyleSheet("text-align: left; font-family: monospace; color: #8b949e; padding: 2px 6px;")
                btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                btn.customContextMenuRequested.connect(
                    lambda pos, p=payload, b=btn: self._field_context_menu("raw", p, b.mapToGlobal(pos))
                )
                self.fields_form_layout.addRow(lbl_widget, btn)
                self._form_rows.append(("raw", payload, btn))
            else:
                f_name = payload["name"]
                label = _field_label(fmt_map, f_name)
                lbl_widget = QLabel(f"{label}:")
                btn = QPushButton("")
                btn.setFixedHeight(34)
                btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                btn.customContextMenuRequested.connect(
                    lambda pos, p=payload, b=btn: self._field_context_menu("field", p, b.mapToGlobal(pos))
                )
                self.fields_form_layout.addRow(lbl_widget, btn)
                self._form_rows.append(("field", payload, btn))

    def _render_form_only(self) -> None:
        if not self.groups:
            return

        grp = self.groups[self.active_group_idx]
        st_name = grp["struct"]
        st_def = self.structs_map.get(st_name, {"name": st_name, "size": parse_int(grp["stride"]), "fields": []})
        fmt_map = self.project_cfg.get("formats", {}).get(st_name, {})
        stride = parse_int(grp["stride"])
        elem_addr, chunk = self._get_record_bytes(grp, self.record_idx)

        self._ensure_form_rows(st_def, fmt_map, stride)
        self.form_title_lbl.setText(f"{grp['title']}  —  {st_name}")
        self.form_addr_lbl.setText(f"@ 0x{elem_addr:08x}")

        if chunk is None:
            self.record_raw_lbl.setText("Record Bytes: <out of dump bounds>")
            self.field_hex_focus_lbl.setText("Selected Field Hex: <out of bounds>")
            for _, _, btn in self._form_rows:
                btn.setText("<out of bounds>")
            return

        self.record_raw_lbl.setText(f"Record Bytes (+0x00..+0x{stride:02x}): {chunk.hex(' ')}")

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
                btn.clicked.connect(
                    lambda _checked=False, lbl=label, addr=elem_addr + start_o, hx=hex_str: self._focus_hex(
                        lbl, addr, hx
                    )
                )
                self._connected_buttons.add(id(btn))
            else:
                f_name = payload["name"]
                f_off = int(payload["offset"])
                f_type = payload["type"]
                size, code = BE_TYPES[f_type]
                rule = _field_rule(fmt_map, f_name)
                label = _field_label(fmt_map, f_name)

                if f_off + size > len(chunk):
                    val_str = "<oob>"
                    field_hex = ""
                else:
                    raw_val = struct.unpack_from(f">{code}", chunk, f_off)[0]
                    val_str = self._format_field_value(raw_val, f_type, rule)
                    if len(val_str) > 24:
                        val_str = val_str[:21] + "..."
                    field_hex = chunk[f_off : f_off + size].hex(" ")

                # Pretty by default; "Hex view" swaps every field to its raw bytes.
                # Clicking a field still reports both (value + bytes) in the focus label.
                if self.show_hex_chk.isChecked():
                    btn.setText(f"{field_hex}  (+0x{f_off:02x}, {f_type})" if field_hex else "<oob>")
                else:
                    btn.setText(val_str)
                is_selected = self.selected_field_name == f_name
                btn.setStyleSheet(
                    "text-align: left; font-family: monospace; padding: 2px 6px; "
                    + ("background-color: #1f3a5f; color: #ffffff;" if is_selected else "")
                )
                btn.clicked.connect(
                    lambda _checked=False, fn=f_name, lbl=label, addr=elem_addr + f_off, hx=field_hex, fv=val_str: self._on_field_clicked(
                        fn, lbl, addr, hx, fv
                    )
                )
                self._connected_buttons.add(id(btn))

    # -- clipboard ---------------------------------------------------------

    def _copy_to_clipboard(self, text: str, msg: str = "Copied") -> None:
        QApplication.clipboard().setText(text)
        if hasattr(self, "status_label"):
            self.status_label.setText(msg)

    # -- byte inspector ----------------------------------------------------

    def _inspect_bytes(self, title: str, addr: int, data: bytes) -> None:
        """Show typed views of `data` (at virtual `addr`) in the inspector.

        Helps make sense of raw/unset gaps: every plausible interpretation
        (ints, floats, pointers, strings) is shown side by side.
        """
        if not data:
            self.inspect_lbl.setText(f"Inspector — {title}: (no bytes)")
            return
        lines: List[str] = [f"Inspector — {title} @ 0x{addr:08x}  ({len(data)} bytes)"]
        # Per-byte rows: offset | hex | dec | ascii char
        for i, b in enumerate(data):
            lines.append(
                f"  +0x{i:02x} @0x{addr + i:08x}: {b:02x}  {b:3d}  {chr(b) if 32 <= b < 127 else '.'}"
            )

        def words(fmt: str, size: int) -> List[Any]:
            return [struct.unpack_from(fmt, data, o)[0] for o in range(0, len(data) - size + 1, size)]

        def hexwords(size: int) -> List[str]:
            return [data[o : o + size].hex() for o in range(0, len(data) - size + 1, size)]

        if len(data) >= 2:
            lines.append("  u16BE: " + ", ".join(str(v) for v in words(">H", 2)) + " | " + ", ".join(f"0x{h}" for h in hexwords(2)))
            lines.append("  i16BE: " + ", ".join(str(v) for v in words(">h", 2)))
        if len(data) >= 4:
            lines.append("  u32BE: " + ", ".join(str(v) for v in words(">I", 4)) + " | " + ", ".join(f"0x{h}" for h in hexwords(4)))
            lines.append("  f32BE: " + ", ".join(f"{v:.4f}" for v in words(">f", 4)))
            # Pointer candidates + string dereference at each aligned u32
            ptrs: List[str] = []
            for o in range(0, len(data) - 3, 4):
                v = struct.unpack_from(">I", data, o)[0]
                if v == 0:
                    ptrs.append(f"+0x{o:02x}=NULL")
                    continue
                t16 = self._read_cstring(v, "str16be", 32)
                ta = self._read_cstring(v, "str", 32)
                note = ""
                if t16:
                    note += f' str16="{t16}"'
                if ta:
                    note += f' ascii="{ta}"'
                ptrs.append(f"+0x{o:02x}=0x{v:08x}{note}")
            lines.append("  ptrs : " + "; ".join(ptrs))

        ascii_repr = "".join(chr(b) if 32 <= b < 127 else "." for b in data)
        lines.append(f"  ascii: {ascii_repr}")
        if len(data) >= 2:
            s16 = self._read_cstring(addr, "str16be", len(data) // 2 + 1)
            lines.append(f"  str16be(at addr): {s16!r}" if s16 else "  str16be(at addr): (not printable)")

        self.inspect_lbl.setText("\n".join(lines))

    def _selected_bytes_for(self, kind: str, payload: Any) -> Tuple[str, int, bytes]:
        """Resolve a form row payload to (title, virtual addr, raw bytes)."""
        if not self.groups:
            return "", 0, b""
        grp = self.groups[self.active_group_idx]
        elem_addr, chunk = self._get_record_bytes(grp, self.record_idx)
        if chunk is None:
            return "", elem_addr, b""
        if kind == "raw":
            start_o, end_o, label = payload
            return label, elem_addr + start_o, chunk[start_o:end_o]
        f_off = int(payload["offset"])
        size, _ = BE_TYPES[payload["type"]]
        return payload["name"], elem_addr + f_off, chunk[f_off : f_off + size]

    # -- record TSV copy ---------------------------------------------------

    def _record_tsv_lines(self, grp: Dict[str, Any], rec_idx: int) -> List[str]:
        st_name = grp["struct"]
        st_def = self.structs_map.get(st_name, {"name": st_name, "size": parse_int(grp["stride"]), "fields": []})
        fmt_map = self.project_cfg.get("formats", {}).get(st_name, {})
        stride = parse_int(grp["stride"])
        entries = self._build_entries(st_def, fmt_map, stride)
        headers = ["Address"] + [
            p[2] if k == "raw" else _field_label(fmt_map, p["name"]) for k, p in entries
        ]
        elem_addr, chunk = self._get_record_bytes(grp, rec_idx)
        vals: List[str] = [f"0x{elem_addr:08x}"]
        if chunk is None:
            vals += ["<oob>"] * len(entries)
        else:
            for k, p in entries:
                if k == "raw":
                    vals.append(chunk[p[0] : p[1]].hex(" "))
                else:
                    f_off = int(p["offset"]); fsize, code = BE_TYPES[p["type"]]
                    if f_off + fsize > len(chunk):
                        vals.append("<oob>")
                    else:
                        rv = struct.unpack_from(f">{code}", chunk, f_off)[0]
                        vals.append(self._format_field_value(rv, p["type"], _field_rule(fmt_map, p["name"])))
        return ["\t".join(headers), "\t".join(vals)]

    def _copy_record_tsv(self) -> None:
        if not self.groups:
            return
        lines = self._record_tsv_lines(self.groups[self.active_group_idx], self.record_idx)
        self._copy_to_clipboard("\n".join(lines), "Copied current record as TSV")

    # -- form row clicks / context menus -----------------------------------

    def _on_field_clicked(self, field_name: str, label: str, addr: int, hex_str: str, val_str: str) -> None:
        self.selected_field_name = field_name
        self.field_hex_focus_lbl.setText(f"Selected Field [{label}] @ 0x{addr:08x}: {val_str}  |  Bytes: {hex_str}")
        _t, _a, raw = self._selected_bytes_for("field", {"name": field_name, "offset": addr - self._row_elem_addr(), "type": self._row_field_type(field_name)})
        self._inspect_bytes(label, addr, raw)
        self._render_form_only()

    def _row_elem_addr(self) -> int:
        if not self.groups:
            return 0
        return self._get_record_bytes(self.groups[self.active_group_idx], self.record_idx)[0]

    def _row_field_type(self, f_name: str) -> str:
        for _k, payload, _b in self._form_rows:
            if _k == "field" and payload.get("name") == f_name:
                return payload.get("type", "u8")
        return "u8"

    def _focus_hex(self, label: str, addr: int, hex_str: str) -> None:
        self.selected_field_name = None
        self.field_hex_focus_lbl.setText(f"Selected [{label}] @ 0x{addr:08x}:  Bytes: {hex_str}")
        _t, _a, raw = self._selected_bytes_for("raw", [addr - self._row_elem_addr(), addr - self._row_elem_addr() + len(hex_str.replace(" ", "")) // 2, label])
        self._inspect_bytes(label, addr, raw)
        self._render_form_only()

    def _field_context_menu(self, kind: str, payload: Any, pos) -> None:
        """Right-click menu on a form row: inspect + copy helpers."""
        title, addr, raw = self._selected_bytes_for(kind, payload)
        menu = QMenu(self)
        act_inspect = menu.addAction(f"Inspect bytes ({title})")
        act_inspect.triggered.connect(lambda: self._inspect_bytes(title, addr, raw))
        act_copy_val = menu.addAction("Copy pretty value")
        def _copy_val():
            # Recompute the pretty value for this row
            if kind != "field":
                self._copy_to_clipboard(raw.hex(" "), "Copied raw bytes")
                return
            grp = self.groups[self.active_group_idx]
            fmt_map = self.project_cfg.get("formats", {}).get(grp["struct"], {})
            f_off = int(payload["offset"]); _sz, code = BE_TYPES[payload["type"]]
            _ea, chunk = self._get_record_bytes(grp, self.record_idx)
            rv = struct.unpack_from(f">{code}", chunk, f_off)[0] if chunk else 0
            self._copy_to_clipboard(
                self._format_field_value(rv, payload["type"], _field_rule(fmt_map, payload["name"])),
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
            lambda: self._copy_to_clipboard(self.inspect_lbl.text(), "Copied inspector text")
        )
        menu.exec(pos)

    # -- datasheet copy ----------------------------------------------------

    def _datasheet_tsv(self, rows: List[int]) -> str:
        headers = [
            self.datasheet.horizontalHeaderItem(c).text() if self.datasheet.horizontalHeaderItem(c) else ""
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
        rows = [idx.row() for idx in self.datasheet.selectionModel().selectedRows()]
        if not rows:
            rows = [self.record_idx]
        self._copy_to_clipboard(self._datasheet_tsv(rows), "Copied datasheet row (TSV)")

    def _copy_datasheet_all(self) -> None:
        if not self.groups:
            return
        grp = self.groups[self.active_group_idx]
        count = max(1, int(grp.get("count", 1)))
        rows = [self._record_tsv_lines(grp, r) for r in range(count)]
        header = rows[0][0] if rows else "Address"
        body = [r[1] for r in rows]
        self._copy_to_clipboard("\n".join([header] + body), f"Copied all {count} records (TSV)")

    def _datasheet_context_menu(self, pos) -> None:
        menu = QMenu(self)
        menu.addAction("Copy Row (TSV)").triggered.connect(self._copy_datasheet_row)
        menu.addAction("Copy All Records (TSV)").triggered.connect(self._copy_datasheet_all)
        menu.addAction("Copy Record (form TSV)").triggered.connect(self._copy_record_tsv)
        menu.exec(self.datasheet.viewport().mapToGlobal(pos))

    def _render_datasheet(self, force_rebuild: bool = True) -> None:
        if not self.groups:
            return

        grp = self.groups[self.active_group_idx]
        count = max(1, int(grp.get("count", 1)))

        self._syncing_selection = True
        try:
            if force_rebuild:
                st_name = grp["struct"]
                st_def = self.structs_map.get(st_name, {"name": st_name, "size": parse_int(grp["stride"]), "fields": []})
                fmt_map = self.project_cfg.get("formats", {}).get(st_name, {})
                stride = parse_int(grp["stride"])
                entries = self._build_entries(st_def, fmt_map, stride)

                headers: List[str] = ["Address"]
                for kind, payload in entries:
                    if kind == "raw":
                        headers.append(payload[2])
                    else:
                        headers.append(_field_label(fmt_map, payload["name"]))

                self.datasheet.setColumnCount(len(headers))
                self.datasheet.setRowCount(count)
                self.datasheet.setHorizontalHeaderLabels(headers)
                # Vertical header is the (zero-based) array index — C-style.
                self.datasheet.setVerticalHeaderLabels([str(i) for i in range(count)])

                for r_idx in range(count):
                    elem_addr, chunk = self._get_record_bytes(grp, r_idx)
                    row_vals = [f"0x{elem_addr:08x}"]

                    if chunk is None:
                        row_vals.extend(["<oob>"] * len(entries))
                    else:
                        for kind, payload in entries:
                            if kind == "raw":
                                s_o, e_o, _ = payload
                                row_vals.append(chunk[s_o:e_o].hex(" "))
                            else:
                                f_off = int(payload["offset"])
                                f_type = payload["type"]
                                f_name = payload["name"]
                                fsize, code = BE_TYPES[f_type]
                                if f_off + fsize > len(chunk):
                                    row_vals.append("<oob>")
                                else:
                                    raw_val = struct.unpack_from(f">{code}", chunk, f_off)[0]
                                    rule = _field_rule(fmt_map, f_name)
                                    row_vals.append(self._format_field_value(raw_val, f_type, rule))

                    for c_idx, text in enumerate(row_vals):
                        item = QTableWidgetItem(text)
                        if entries and c_idx >= 1 and entries[c_idx - 1][0] == "raw":
                            item.setForeground(Qt.GlobalColor.gray)
                        self.datasheet.setItem(r_idx, c_idx, item)

            self.datasheet.selectRow(self.record_idx)
        finally:
            self._syncing_selection = False

    def _update_nav_controls(self) -> None:
        if not self.groups:
            return
        count = max(1, int(self.groups[self.active_group_idx].get("count", 1)))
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
        try:
            self.mem_base = parse_hex_int(self.mem_base_edit.text())
        except ValueError as exc:
            QMessageBox.critical(self, "Invalid Mem Base", str(exc))
            return
        self._render_all(rebuild_table=True)

    def load_structs_json(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(self, "Select Ghidra Structs JSON", "", "JSON (*.json);;All (*)")
        if not path_str:
            return
        data = json.loads(Path(path_str).read_text())
        if isinstance(data, dict) and "structs" in data and isinstance(data["structs"], list):
            self.structs_map = {item["name"]: item for item in data["structs"] if "name" in item}
        elif isinstance(data, dict):
            self.structs_map = data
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
        self.structs_map = {item["name"]: item for item in parsed if "name" in item}
        self.status_label.setText(f"Loaded {len(self.structs_map)} structs from {Path(path_str).name}")
        self._render_all(rebuild_table=True)

    def load_project_json(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(self, "Select Project Config JSON", "", "JSON (*.json);;All (*)")
        if not path_str:
            return
        cfg = json.loads(Path(path_str).read_text())
        self.project_cfg = cfg
        if "mem_base" in cfg:
            self.mem_base = parse_int(cfg["mem_base"])
            self.mem_base_edit.setText(f"0x{self.mem_base:08x}")
        if "groups" in cfg and isinstance(cfg["groups"], list) and cfg["groups"]:
            self.groups = cfg["groups"]
            self._populate_sidebar()
            self._select_group(0, record_idx=0)
        else:
            self._render_all(rebuild_table=True)
        self.status_label.setText(f"Loaded project config: {Path(path_str).name}")

    def load_dump_file(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(self, "Select RAM Dump", "", "Dump (*.raw *.bin *.dmp);;All (*)")
        if not path_str:
            return
        self.dump_bytes = Path(path_str).read_bytes()
        self._dump_source = str(Path(path_str))
        self.status_label.setText(f"Loaded dump: {Path(path_str).name} ({len(self.dump_bytes)} bytes)")
        self._render_all(rebuild_table=True)


def main() -> None:
    app = QApplication(sys.argv)
    win = MemStructFormApp()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()