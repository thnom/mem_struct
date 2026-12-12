# mem_struct

A desktop viewer for binary memory dumps, presented as typed records.

You point it at a raw dump file (for example a GameCube RAM dump) and
at a C struct describing one record. The program lays the dump out as
an array of those records and shows each record as labelled fields
with human-readable values — dereferenced strings, pointers followed
to what they point at, offset-encoded numbers decoded, and so on —
instead of a hex editor's offsets and raw bytes. Fields the struct
doesn't cover are shown as raw gaps, and any bytes can be opened in a
byte inspector that interprets them as standard integer, float and
pointer types.

Typical use: reverse-engineering or modding a game's memory layout,
where the struct comes from a Ghidra export and the dump is a snapshot
of RAM. The bundled example is the `Player` struct from an NFL 2K3
dump.

![mem_struct showing a Player record, the byte inspector, and the synced datasheet](docs/screenshot.png)

## Requirements

- Python ≥ 3.9
- [uv](https://docs.astral.sh/uv/) (installs dependencies and runs the app)

## Quick start

```sh
uv sync --group dev   # installs PySide6 + dev tools (pytest, ruff)
uv run mem-struct     # or: make run
```

On first run, if `data/project.json` doesn't exist, the app offers to
create it from `data/project.example.json`. Edit its `dump_path` to
point at your dump, and it reloads live — no restart needed.

## Data files

Everything the program needs lives in `data/`:

| File | Purpose |
| --- | --- |
| `Player.h` | Ghidra-exported C header. The single source of truth for record layout; parsed at startup. |
| `project.json` | Your local configuration (gitignored): which dump to load, where the record arrays are, and per-field display overrides. |
| `project.example.json` | Template for `project.json`. |
| `demo.raw` | 4 KiB synthetic dump used when no `dump_path` is configured, so the app runs out of the box. |

Real dumps (`*.raw`, `*.bin`, `*.dmp`) and `data/project.json` are
gitignored — keep dumps outside the repo and reference them by
absolute path.

### `project.json`

```json
{
  "mem_base": "0x80000000",
  "dump_path": "/absolute/path/to/your/mem1_dump.raw",
  "groups": [
    {
      "category": "Player Arrays",
      "title": "Array<Player>[53] @ 0x8047B7A4",
      "struct": "Player",
      "base_addr": "0x8047B7A4",
      "count": 53,
      "stride": "0x54"
    }
  ],
  "formats": {
    "Player": {
      "college": { "fmt": "str16be", "deref": [0] }
    }
  }
}
```

- `mem_base` — memory address of byte 0 of the dump. File offset of an
  address is `address - mem_base`. (Menu: **Memory → Set Mem Base…**.)
- `dump_path` — path to the dump file; absolute paths are fine.
- `groups` — the record arrays shown in the Memory Groups pane. Each
  names a struct, a `base_addr`, a `count` and a `stride` (record
  size). Addresses and sizes may be hex strings (`"0x…"`) or numbers.
- `formats` — optional per-field display overrides (below). Only
  include fields that need them; everything else is derived from the
  header and field types.

Editing `project.json`, the C header, or the dump reloads the view
automatically (debounced, current selection preserved).

### C header

Export structs from Ghidra (`struct Player { ... };`) and save them as
a `.h` file, either as `data/Player.h` or loaded at runtime via
**File → Load C Header…**.

Working in Ghidra instead? Just edit the type there: double-click
`Player` in the Data Type Manager (`mem1_midgame.raw` archive) and
change fields directly. When you're done, right-click `Player` →
**Export C Header…** and save it over `data/Player.h` — mem_struct
hot-reloads it, no import back the other way needed. (Its
**File → Export C Header (for Ghidra)…** does the reverse for
seeding Ghidra from a hand-written header; see below.)

If you do import a header via **File → Parse C Source…** (older
versions: Data Type Manager → Import ▸ C Header): add the file under
*Source files to parse*, leave *Parse Options* blank, choose
*Parse to Program*, and make sure the *Parse Configuration* is a
32-bit one — `pointer` must be 4 bytes (your program's
`PowerPC:BE:32:Gekko_Broadway` language normally selects a matching
config automatically; with a 64-bit config the struct comes out
bigger than `0x54`). Sanity-check `Player` reports size `0x54` with
`first_name` at `0x10`.

Note Parse C Source categorises by filename, so it creates e.g.
`mem1_midgame.raw.h/Player` alongside your existing `Player` with no
conflict prompt — hand-merging the duplicate is tedious (and
drag-and-drop there is unreliable), so prefer editing/exporting in
Ghidra as above. `ghidra_scripts/ImportCHeaderReplace.java` is
shipped for anyone who wants scripted replace-in-place imports
instead. Field types map to big-endian interpretations: `byte`/
`undefined` → 1 byte, `short`, `int`, `long long`, `float`, `double`,
and `pointer` → 4-byte pointer (`ptr64` for 8-byte).

### Per-field formatting

Without a `formats` entry, fields display by type: integers decimal,
`float`/`double` as numbers, pointers as `0x…` addresses — with
`p_`/`ptr_`-prefixed pointer fields (e.g. `p_history`) following the
pointer and previewing the target by default. Labels are humanised
from C names (`first_name`, `firstName` → "First name"; `p_history`
→ "History").

`formats` overrides, per struct and field:

- `fmt` — `dec`, `hex`, `float`, `ptr`, or a dereferencing string
  format: `str16be`, `str16le`, `str`, `ascii`.
- `ref` — follow a pointer (through any `deref` hops) and preview its
  target: `0x8099546c -> 00 80 00 0a …`, or its text if the target is
  plainly a string. NULL, out-of-bounds and all-zero targets degrade
  to the bare address.
- `deref` — list of offsets to follow before reading, for
  pointer-to-pointer chains, e.g. college → string-table entry → name:
  `"college": {"fmt": "str16be", "deref": [0]}`.
- `base_value` — added before display, for offset-encoded fields
  (stored 25 with base 150 displays 175).
- `also` — derived annotations appended to the value, e.g.
  `{"fmt": "dec", "also": ["feet_inches"]}` displays `74 (6'2")`.
  Other kinds: `hex`, `dec`.
- `label` — explicit label instead of the humanised name.

## Using the app

The window has three areas:

- **Left pane** — **Memory Groups** (tree of record arrays; select one
  to browse its records) above the **byte inspector**. Either section
  collapses with its ▾/▸ button, the whole pane with ◀/▶, or via
  **View** menu toggles.
- **Record form** (centre) — the selected record's fields. Grid view
  (default) shows three label/value pairs side by side; List view
  shows one field per row. Toggle with the ⊞/☰ icon buttons, or
  collapse the header (chevron, top-left) to give fields full height.
  Navigate records with the |< ◀ ▶ >| buttons or by typing a record
  number. Fields the struct doesn't cover appear as `[RAW]` gaps.
- **Datasheet** (bottom, collapsible via **View → Datasheet**) — all
  records in the group as a table; select a row to load that record.
  Click a column header to sort (again for descending, again to
  restore array order; the header arrow shows the sorted column
  and direction) — sorting is by the displayed value, so
  pointer-to-string fields (first name, surname, college) sort by
  the string, not the address. The row numbers always show the
  true array index, wherever a record sorts.
  Zero-based, C-style indexing.

Everything else is in the native menu bar at the top of the screen
(macOS system menu bar; menu bar in the window elsewhere):

- **File** — Open/New Project JSON (opens `data/project.json` in your
  editor; boilerplate is created if missing), Load Structs JSON…,
  Load C Header…, Export C Header (for Ghidra)…, Load Project JSON…,
  Reload Defaults, Load RAM Dump…, Edit Struct Definition….
- **View** — Raw Gaps (show/hide `[RAW]` rows; also the “Raw gaps” checkbox in the record header), Hex View (raw field
  bytes instead of pretty values), pane/datasheet toggles, and the
  inspector byte order: Big-/Little-Endian.
- **Memory** — Set Mem Base….

The status strip at the bottom is text-only (loaded dump and size).

### Defining fields (editing the struct)

When you figure out what an unknown `[RAW]` gap means, define it
right there: right-click the gap → **Define field in gap…**, or use
**Edit Struct** in the record header / **File → Edit Struct
Definition…**. The dialog lists the struct's fields (offset, name,
type); rename, retype, move or delete rows (Ctrl/Shift-click selects
several at once — the button becomes **Remove Fields (N)**), or Add
Field (the gap button starts one in the first free range). Clicking
Edit Struct while the editor is already open just brings it back to
the front. Save validates
identifiers, overlaps and the record stride, then writes the C
header back (`data/Player.h`, previous version kept as `.bak`) —
the app re-renders with the new labelled field, and the same header
is what you Parse C Source into Ghidra. The dump itself is never
modified. Display rules (labels, `base_value`, deref strings) stay
in `project.json` formats.

Ticking **Testing mode** in the editor previews the trial layout
live in the main window (form + datasheet, records fully navigable)
without writing anything. Hide the editor (its ✕/minimise, keeping
Testing on) to inspect the trial record on its own: the main window
gains a **Testing** switch with **Commit**/**Discard** — untick (or
Discard/Cancel/close) and the view reverts to the saved struct;
Commit (or Save in the editor) is the only way the header — and
Ghidra's view of it — changes. Widening a field (or dragging one
onto a neighbour) auto-pushes the following fields forward so they
never overlap — e.g. a field at 0x4 made 4 bytes wide moves the
next field from 0x5 to 0x8.

### Byte inspector

Click any field, `[RAW]` gap, or datasheet cell to open its bytes in
the inspector (bottom-left pane). Click a byte cell to select it;
shift-click to extend the selection to a range. Below the bytes, a
table interprets exactly the selected bytes as standard types —
u8/i8/char, u16/i16, u32/i32, float (f32) and pointer, u64/i64,
double (f64), UTF-16 and ASCII strings — in the chosen byte order
(big-endian by default; toggle in the pane header or **View** menu).
All types are always listed in two side-by-side Type/Value columns;
ones the selection is too short for are greyed out as `N/A`.
Pointer values are dereferenced against the dump where possible.
Right-click a pointer field → **Inspect target…** opens the bytes it
points at. Close the pane with its ✕ button.

### Copying

Records copy out as TSV: **Copy Record** button, Ctrl+C, or
right-click menus (copy pretty value, hex bytes, address, or
inspector conversions; datasheet rows copy as TSV too).

## Develop

```sh
make check      # ruff check + format --check + pytest (run before committing)
make format     # auto-fix lint/format
make test
make build      # check, then uv build (wheel + sdist into dist/)
make run        # run the app
make screenshot # manual: regenerate docs/screenshot.png (synthetic data)
```

Or directly: `uv run ruff check src tests`, `uv run pytest`.
CI (`.github/workflows/ci.yml`) runs lint + tests + build on every push.

## Layout

```
src/mem_struct/
  app.py            entry point
  cheader.py        Ghidra C header parser
  dump.py           dump image, pointer dereferencing, record TSV
  structedit.py     struct definition validation + header write-back
  formatting.py     field formatting rules (fmt/ref/deref/base_value/also)
  labels.py         label humanising, pointer-name detection
  datasheet_sort.py datasheet column sort keys (numeric/address/text)
  project.py        project.json loading
  types.py          struct types, address parsing
  inspector.py      byte conversions (pure logic)
  ui/
    theme.py        shared colours (selection yellow #ccc295)
    inspector_pane.py  byte inspector pane
    struct_editor.py   struct definition editor dialog
    main_window.py  main window (menus, panes, form, datasheet)
tests/              pytest suite (UI tests run headless/offscreen)
data/               Player.h, project.example.json, demo.raw
docs/               screenshot.png (README image; regenerate with make screenshot)
tools/              screenshot.py (manual offscreen README shot; synthetic data)
ghidra_scripts/     ImportCHeaderReplace.java (Ghidra import script)
```
