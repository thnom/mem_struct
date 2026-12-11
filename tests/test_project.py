"""Tests for project loading (project.json + dump + C header)."""

import json
from pathlib import Path

from mem_struct.project import load_project


def write_project(tmp_path: Path) -> tuple[Path, Path, Path]:
    header = tmp_path / "Player.h"
    header.write_text("struct Player { pointer first_name; byte height_inches; };")
    dump = tmp_path / "dump.raw"
    dump.write_bytes(bytes(0x1000))
    project = tmp_path / "project.json"
    project.write_text(
        json.dumps(
            {
                "mem_base": "0x80000000",
                "dump_path": str(dump),
                "groups": [
                    {
                        "title": "Test",
                        "struct": "Player",
                        "base_addr": "0x80000000",
                        "count": 1,
                        "stride": "0x54",
                    }
                ],
                "formats": {},
            }
        )
    )
    return project, header, dump


def test_load_project(tmp_path: Path) -> None:
    project_path, header_path, dump_path = write_project(tmp_path)
    project = load_project(project_path, header_path, dump_path)
    assert project.mem_base == 0x80000000
    assert len(project.groups) == 1
    assert "Player" in project.structs_map
    assert len(project.image.data) == 0x1000
    assert project.dump_source == str(dump_path)


def test_load_project_missing_dump(tmp_path: Path) -> None:
    project_path, header_path, dump_path = write_project(tmp_path)
    cfg = json.loads(project_path.read_text())
    cfg["dump_path"] = str(tmp_path / "nope.raw")
    project_path.write_text(json.dumps(cfg))
    # No dump_path fallback either: pass a missing fallback dump.
    project = load_project(project_path, header_path, tmp_path / "gone.raw")
    assert project.dump_source.startswith("(missing:")
    assert len(project.image.data) == 0x1000  # empty fallback
