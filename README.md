# mem_struct

View memory dumps as typed structs — Ghidra C headers as the single
source of truth for layout, `data/project.json` for groups and
per-field display overrides.

## Run

```sh
uv sync --group dev   # installs PySide6 + dev deps (pytest, ruff)
uv run mem-struct     # or: make run
```

Requires Python ≥3.9 and [uv](https://docs.astral.sh/uv/). CI
(`.github/workflows/ci.yml`) runs lint + tests + build on every push.

Defaults are loaded from `data/`:

- `data/project.json` — your local config (gitignored; copy
  `data/project.example.json` and set `dump_path` to your dump).
  `mem_base`, `dump_path` (absolute ok, so a large dump can stay
  outside this repo), `groups[]` (`base_addr`/`stride` may be
  `"0x…"` hex strings), and `formats` overrides (only where needed
  — everything else is derived from the header/types).
- `data/Player.h` — Ghidra-exported C struct(s), parsed at startup
  (no generated JSON copy to drift).
- `data/demo.raw` — 4 KiB synthetic fallback dump if `dump_path`
  is unset. Real dumps (`*.raw`/`*.bin`/`*.dmp`) are gitignored —
  never commit one.

Editing `project.json`, `Player.h`, or the watched dump hot-reloads
(debounced 250 ms, selection preserved).

There is no top toolbar either: **File → Open Project JSON…**
opens `data/project.json` in your default editor (saving hot-reloads
the app; if the file doesn't exist yet you're offered boilerplate
from `data/project.example.json` — File → New Project JSON does the
same on demand), plus the Load actions (Structs JSON, C Header,
Load Project JSON, Reload Defaults, RAM Dump under **File**),
Raw Gaps / Hex View, pane toggles, the collapsible
**Datasheet** (under **View** — hiding it gives the form the full
column height) and the inspector **Big-/Little-Endian** choice
(under **View**, mirrored by BE/LE buttons in the inspector pane), and
Set Mem Base (under **Memory**, prompts for the address) live in
the **native macOS menu bar at the top of the screen** — outside
the window, so they cost no window height at all. The bottom strip
is text-only (dump name/status). The form header is collapsible (chevron in its top-left): collapsed it
shows just the group title/address, the List/Grid icon toggles, and
Copy Record; expanded it also shows the record-bytes and selected-field
hex detail rows. Giving the fields the full height matters — the view
toggles between **Grid view** (the default: a compact table of
Football Manager-style label/value pairs side by side — three
pairs across (six columns), filled column-major — down the left
column, then the middle, then the right:
`Stat 1 | Value | Stat 16 | Value | Stat 31 | Value` /
`Stat 2 | Value | Stat 17 …`, ⊞ icon, dense 22px rows with no
per-field button gaps, alternate rows lightly shaded so consecutive
fields are easy to tell apart) and **List view** (one field per row, ☰ icon).
All ~45 fields fit on screen at three-wide without scrolling; all
Description columns share one computed width and all Value columns
stretch equally. Field
clicks, right-click menus, the inspector pane, and Hex view behave the
same in both views.

## Per-field formatting (`formats` overrides)

- `fmt`: `dec`/`hex`/`float`/`ptr`, or a string format that
  dereferences the pointer: `str16be`, `str16le`, `str`, `ascii`.
- `ref`: follow the pointer and preview its target —
  `0x8099546c -> 00 80 00 0a …` (or the target's text, if it plainly
  is a string). This is the **default for `p_`/`ptr_`-named pointer
  fields** (e.g. `p_history` → label "History"), so no `formats`
  entry is needed for them; an explicit `fmt` always wins. NULL,
  out-of-bounds, and all-zero targets degrade to the bare address.
  Right-click such a field → **Inspect target…** opens its bytes in
  the inspector pane. When the target area gets a type defined in
  Ghidra (a real struct), point the field at it and it will render
  typed instead of as a hex preview.
- `deref`: `[offsets…]` — follow pointer→pointer hops first, e.g.
  college → string-table entry → name:
  `{"fmt": "str16be", "deref": [0]}`.
- `base_value`: added before display, for offset-encoded fields
  (stored 25 with base 150 shows 175).
- `also`: derived annotations appended after the value, e.g.
  `{"fmt": "dec", "also": ["feet_inches"]}` shows `74 (6'2")`.
- `label`: explicit label; otherwise C names are humanised
  (`first_name`/`firstName` → "First name").

The left pane stacks **Memory Groups** (top) and the **byte
inspector** (bottom) in one vertical splitter, sharing the pane
width; the small ▾/▸ buttons in that pane's header collapse either
section with a single press, ◀/▶ collapses the whole pane (or use
View → Show Left Pane), and clicking a field re-opens the
inspector section. Clicking any field or raw/unset row opens the
byte inspector: a compact grid of the raw hex bytes
where you click one byte (or shift-click for a range) and the table
below converts *exactly those bytes* to the standard types. It
always lists all ~14 types in two side-by-side Type/Value column
pairs (so everything fits without scrolling); types the selection
is too short for stay listed, greyed out as `N/A` — `05` gives
u8/i8/char with float (f32), double (f64), u32/ptr, etc. greyed.
A 4-byte selection also gives u32/i32/float (f32) and pointer
candidates dereferenced against the dump (str16/ascii).
Conversions use one global byte order —
big-endian by default (the GameCube dump is BE), switchable to
little-endian via View → Little-Endian or the BE/LE buttons in the
inspector header — so each row shows a single value
(`u16: 6149`) instead of a BE/LE pair.
The pane retargets when you click another row, and can be hidden
with its ✕ button. Records copy out as TSV (buttons, Ctrl+C,
context menus).

## Develop

```sh
make check      # ruff check + format --check + pytest
make format     # auto-fix lint/format
make test
make build      # check, then uv build (wheel + sdist)
```

Or directly: `uv run ruff check src tests`, `uv run pytest`.
