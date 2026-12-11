# mem_struct

View memory dumps as typed structs — Ghidra C headers as the single
source of truth for layout, `data/project.json` for groups and
per-field display overrides.

## Run

```sh
uv sync            # installs PySide6 + dev deps (pytest, ruff)
uv run mem-struct
```

Defaults are loaded from `data/`:

- `data/project.json` — `mem_base`, `dump_path` (absolute ok, so a
  large dump can stay in your decomp repo), `groups[]`
  (`base_addr`/`stride` may be `"0x…"` hex strings), and `formats`
  overrides (only where needed — everything else is derived from the
  header/types).
- `data/Player.h` — Ghidra-exported C struct(s), parsed at startup
  (no generated JSON copy to drift).
- `data/demo.raw` — fallback dump if `dump_path` is unset.

Editing `project.json`, `Player.h`, or the watched dump hot-reloads
(debounced 250 ms, selection preserved).

## Per-field formatting (`formats` overrides)

- `fmt`: `dec`/`hex`/`float`/`ptr`, or a string format that
  dereferences the pointer: `str16be`, `str16le`, `str`, `ascii`.
- `deref`: `[offsets…]` — follow pointer→pointer hops first, e.g.
  college → string-table entry → name:
  `{"fmt": "str16be", "deref": [0]}`.
- `base_value`: added before display, for offset-encoded fields
  (stored 25 with base 150 shows 175).
- `also`: derived annotations appended after the value, e.g.
  `{"fmt": "dec", "also": ["feet_inches"]}` shows `74 (6'2")`.
- `label`: explicit label; otherwise C names are humanised
  (`first_name`/`firstName` → "First name").

Unset/raw gaps can be explored in the byte inspector (right-click a
row), and records copy out as TSV (buttons, Ctrl+C, context menus).

## Develop

```sh
uv run ruff check src tests
uv run ruff format src tests
uv run pytest
```
