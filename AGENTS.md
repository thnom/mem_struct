# AGENTS.md — design notes (not user documentation)

Rationale and working conventions salvaged from the old README and the
commit history. For how to use/build the app, see `README.md`.

## Decisions

- **C header is the single source of truth for layout.** `data/Player.h`
  is parsed directly; there is deliberately no generated JSON copy of
  the struct to drift out of sync. The loop back into Ghidra is
  `cheader_export.py` (File → Export C Header, Ghidra vocab +
  explicit `undefined pad_0x…` gaps) → Ghidra File → Parse C Source.
  Ghidra's parser must use a 4-byte pointer config for this target.
  Note Ghidra categorises parsed types by source filename, so plain
  Parse to Program duplicates `Player` under `<file>.h/`; the shipped
  `ghidra_scripts/ImportCHeaderReplace.java` parses into the program
  and resolve(REPLACE_EXISTING)s each type at root/category instead —
  that's the supported round-trip, not manual DTM merging. `project.json` holds only groups,
  `mem_base`/`dump_path`, and per-field display overrides that can't be
  derived from the header/types.
- **Defaults are externalised, not generated in code.** Anything that
  looks like configuration (groups, formats, paths) lives in
  `data/project.json` / `data/project.example.json`.
- **Real dumps stay outside the repo.** `data/project.json` (absolute
  `dump_path`), `*.raw`/`*.bin`/`*.dmp` are gitignored; only
  `data/demo.raw` (synthetic, 4 KiB) is tracked. The one exception to
  the no-binaries flavour is `docs/screenshot.png`, regenerated only
  manually via `make screenshot` (`tools/screenshot.py`, offscreen,
  synthetic temp project — never the real dump/config) whenever the
  UI changes enough to warrant it; not part of `make check`/CI. Never commit a dump
  or anything personal — including author identity (repo-local git
  config only: `thnom <thnom@users.noreply.github.com>`).
- **Menus live in the native (macOS) menu bar, not in a toolbar or the
  status strip.** It costs zero window height; the status bar is
  text-only. Consequence: actions needing a prompt (Set Mem Base)
  use dialogs, since the menu bar can't host widgets.
- **One global byte order for the inspector** (BE default — the dump is
  GameCube BE), toggled via View menu or pane BE/LE buttons. Rows show
  a single value, never a BE/LE pair like `6149 / 1304`.
- **Inspector conversions always list every type.** Types the
  selection is too short for render greyed as `N/A` rather than
  popping in/out; the table is two Type/Value pairs (7 rows) so it
  never needs scrolling. Float/double use exact `repr` (round-trip),
  labelled `float (f32)` / `double (f64)`.
- **Grid view is the default**: three label/value pairs across, filled
  column-major (down, then across — like reading columns), dense 22px
  rows, alternating row shading. All ~45 fields fit without scrolling.
- **Selection colour is one shared muted yellow `#ccc295` on black**
  (`src/mem_struct/ui/theme.py` — constants + `apply_selection_palette`).
  Everything (grid cells, list buttons, inspector byte cells, Memory
  Groups tree, datasheet) must use it; no blue/native highlights.
  This replaced an earlier bright yellow `#f5c518` and the native
  macOS blue — change it only in `theme.py`.
- **`[RAW]` gaps are first-class**: they highlight when selected and
  open in the inspector, same as named fields.
- **Left pane** stacks Memory Groups over the inspector in one
  vertical splitter; both sections and the whole pane collapse with
  one press (header buttons or View menu). Datasheet is likewise
  collapsible via View → Datasheet.
- **Pointer convention**: `p_`/`ptr_`-prefixed pointer fields default
  to `ref` display (follow + preview) — `p_history` means "pointer to
  history data". Explicit `fmt` in project.json always wins. NULL /
  out-of-bounds / all-zero targets degrade to the bare address.
  Right-click → Inspect target… jumps the inspector to the target.
- **Labels are humanised** from C names (`first_name`/`firstName` →
  "First name", `p_` prefix stripped). Datasheet indexing is
  zero-based (C-style); there is no `#` column.
- **Hot reload**: `project.json`, `Player.h` and the dump are watched
  (250 ms debounce); selection is preserved across reloads.
- **Struct editing**: defining fields happens in the Struct Editor dialog
  (`ui/struct_editor.py` + `structedit.py` validation); Save re-exports the
  whole structs map over `Player.h` atomically with a `.bak` (the same
  lossless export as the Ghidra round-trip). The dump is never written.
  The dialog is always modeless; its **Testing mode** previews a trial
  structs map live in the main window (`preview_changed`/`preview_cleared`
  signals; committed map stashed in `_trial_structs`, form title shows
  "TESTING (unsaved)", hot-reload blocked while active) without
  touching the header — untick/Cancel/close reverts, Save commits.
  Hiding the dialog while testing **parks** it (`parked` signal): the
  preview stays live, a Testing switch + Commit/Discard appears in the
  main-window header, and re-invoking Edit Struct re-shows/raises the
  same editor instead of opening a second one (no "already open" error,
  even if it's merely buried under the main window). The editor's field
  table is ExtendedSelection whole-rows: the remove button reads
  "Remove Field" / "Remove Fields (N)" and deletes all selected rows.

## Conventions

- Conventional commits (`feat(ui): …`, `fix(inspector): …`,
  `style(ui): …`); push to `origin/main`
  (https://github.com/thnom/mem_struct).
- Max 100 LOC per function; PEP 8 via Ruff (line-length 88, `E501`
  ignored, `UP` omitted to keep `typing.*` for py3.9). Run
  `make check` (ruff check + format --check + pytest) before
  committing; verify with an offscreen Qt probe (`QT_QPA_PLATFORM=offscreen`)
  when touching UI behaviour.
- UI tests are headless; seed a temp project/dump (see
  `tests/test_ui_smoke.py:seed_project`) instead of depending on the
  gitignored `data/project.json`.
- Known Qt test pitfalls: `QTableWidgetItem`s held across re-renders
  get deleted — refetch by row/column; don't retain `QMenu` objects
  across `processEvents()`.

## Project facts

- Target dump: NFL 2K3 GameCube `mem1` dump, `mem_base 0x80000000`,
  big-endian. Player arrays: `0x8047b7a4` [53], `0x8047ccf8` [53],
  `0x80946f28` [1092]; stride `0x54` (`Player` in `data/Player.h`).
- College is a pointer to a string-table entry (`{"fmt": "str16be",
  "deref": [0]}`); weight is offset-encoded (`base_value: 150`);
  height shows feet/inches via `also: ["feet_inches"]`.
- Example raw gap: Robbie Tobeck's unset bytes
  `18 05 00 3e 00 3e 04 77 40 38 00 00`.
