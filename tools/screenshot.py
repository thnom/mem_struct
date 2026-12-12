"""Manual README screenshot: ``make screenshot`` -> docs/screenshot.png.

Builds a small synthetic NFL-2K3-flavoured project in a temp dir
(never your real ``data/project.json`` or dump), opens the real
main window offscreen on it at a fixed size, selects a record,
opens the byte inspector on its first name, and grabs the window.

Only run it when you want a fresh shot (``make screenshot``) --
deliberately not wired into ``make check``/commits, so the repo
doesn't churn a binary diff on every change.
"""

import json
import os
import struct
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

import mem_struct.ui.main_window as mw  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "docs" / "screenshot.png"
STRIDE = 0x54
BASE = 0x80000000


def _str16(text: str) -> bytes:
    return text.encode("utf-16-be") + b"\x00\x00"


def seed(tmp: Path) -> None:
    """3 players: name strings + college table + ratings, in a 0x2000 dump."""
    data = bytearray(0x2000)
    players = [
        ("Jeremy", "Newberry", "Washington State", 25, 74, 0x1000, 0x1100, 0x1200),
        ("Tom", "Brady", "Michigan", 78, 76, 0x1300, 0x1400, 0x1500),
        ("Deion", "Sanders", "Florida State", 42, 71, 0x1600, 0x1700, 0x1800),
    ]
    for i, (first, last, college, stored_w, height, fo, so, co) in enumerate(players):
        rec = 0x800 + i * STRIDE
        struct.pack_into(">I", data, rec + 0x00, BASE + co)
        struct.pack_into(">I", data, rec + 0x10, BASE + fo)
        struct.pack_into(">I", data, rec + 0x14, BASE + so)
        struct.pack_into(
            ">I", data, 0x1800 + i * 0x10, BASE + 0x1900 + i
        )  # placeholder
        data[rec + 0x26] = stored_w
        data[rec + 0x27] = height
        # Plausible ratings across 0x2a..0x49 (years_pro..scramble), so
        # the grid doesn't read as a field of zeros.
        ratings = [
            6,
            88,
            82,
            76,
            74,
            82,
            78,
            85,
            81,
            79,
            84,
            72,
            80,
            77,
            83,
            75,
            86,
            84,
            79,
            71,
            78,
            80,
            82,
            76,
            85,
            88,
            91,
            84,
            79,
            87,
            90,
            83,
        ]
        for j, val in enumerate(ratings):
            data[rec + 0x2A + j] = (val + i * (j % 5 - 2)) % 100
        data[fo : fo + 64] = _str16(first).ljust(64, b"\x00")
        data[so : so + 64] = _str16(last).ljust(64, b"\x00")
        # college string-table entry: ptr -> long name ptr, then name.
        struct.pack_into(">I", data, co, BASE + 0x1A00 + i * 0x100)
        data[0x1A00 + i * 0x100 : 0x1A40 + i * 0x100] = _str16(college).ljust(
            0x40, b"\x00"
        )
    dump = tmp / "dump.raw"
    dump.write_bytes(bytes(data))
    cfg = {
        "mem_base": "0x80000000",
        "dump_path": str(dump),
        "groups": [
            {
                "category": "Player Arrays",
                "title": f"Array<Player>[3] @ 0x{BASE + 0x800:08X}",
                "struct": "Player",
                "base_addr": f"0x{BASE + 0x800:08x}",
                "count": 3,
                "stride": "0x54",
            }
        ],
        "formats": {
            "Player": {
                "college": {"fmt": "str16be", "deref": [0]},
                "first_name": {"fmt": "str16be"},
                "surname": {"fmt": "str16be"},
                "weight_above_150_lbs": {"base_value": 150},
                "height_inches": {"fmt": "dec", "also": ["feet_inches"]},
            }
        },
    }
    (tmp / "project.json").write_text(json.dumps(cfg))
    (tmp / "Player.h").write_text((REPO / "data" / "Player.h").read_text())


def main() -> None:
    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        seed(tmp)
        orig_header, orig_project = mw.DEFAULT_STRUCT_HEADER, mw.DEFAULT_PROJECT
        mw.DEFAULT_STRUCT_HEADER = tmp / "Player.h"
        mw.DEFAULT_PROJECT = tmp / "project.json"
        try:
            window = mw.MemStructFormApp()
        finally:
            mw.DEFAULT_STRUCT_HEADER = orig_header
            mw.DEFAULT_PROJECT = orig_project
        window.resize(1380, 780)
        window.show()
        app.processEvents()
        # Open the inspector on the selected record's first-name bytes
        # via the same path a grid click takes (field selection).
        try:
            addrs = {}
            for kind, payload in window._form_entries:
                if kind == "field":
                    addrs[payload["name"]] = payload
            # Jeremy's first-name pointer bytes at record 0 +0x10.
            window._show_inspector(
                "First name", BASE + 0x800 + 0x10, struct.pack(">I", BASE + 0x1000)
            )
        except Exception:
            pass
        app.processEvents()
        OUT.parent.mkdir(parents=True, exist_ok=True)
        pix = window.grab()
        if pix.isNull() or not pix.save(str(OUT)):
            raise SystemExit(f"failed to save screenshot to {OUT}")
        window.close()
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
